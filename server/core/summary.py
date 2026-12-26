"""The summary of a review that the board and the terminal both show, with its short coaching blurb."""
from __future__ import annotations

from collections import Counter
from typing import Optional

from server import config
from server.core import history
from server.core.evaluation import aggregate_accuracy
from server.core.motifs import LABELS, tag_motifs
from server.core.session import ReviewSession, resolve_opening, user_side


def _grade_phrase(acc: float) -> str:
    if acc >= 90:
        return "Excellent game"
    if acc >= 80:
        return "Solid game"
    if acc >= 70:
        return "A mixed game"
    return "A rough game"


def _tally_phrase(blunders: int, mistakes: int, inaccuracies: int) -> str:
    """e.g. '1 blunder, 3 mistakes and 2 inaccuracies' — zeros dropped, plurals handled."""
    parts = []
    for n, noun in ((blunders, "blunder"), (mistakes, "mistake"), (inaccuracies, "inaccuracy")):
        if n:
            word = noun if n == 1 else (noun[:-1] + "ies" if noun.endswith("y") else noun + "s")
            parts.append(f"{n} {word}")
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _dominant_motif(mistakes: list) -> Optional[str]:
    """The most common motif across this game's flagged moves (engine-free; reuses tag_motifs)."""
    counts: Counter = Counter()
    for m in mistakes:
        best_uci = m.best_line_uci[0] if m.best_line_uci else None
        for motif in tag_motifs(m.fen_before, m.move_uci, best_uci, m.win_swing, m.eval_before):
            counts[motif] += 1
    return counts.most_common(1)[0][0] if counts else None


def coach_summary(sess: ReviewSession, data_dir: Optional[str] = None) -> Optional[str]:
    """A short, engine-free end-of-game coaching blurb grounded in this game's flagged moves.

    Same philosophy as MoveReview.comment: templated + deterministic, no engine and no Claude
    call, so it's free and always available. Three beats — overall accuracy/tally, the single
    costliest moment (with the better move), and the recurring thread to watch (tied to the
    player's profile when the same theme shows up across games). Returns None for a clean game.
    """
    side = "White" if sess.player == "white" else "Black"
    acc = sess.accuracy_white if sess.player == "white" else sess.accuracy_black
    mistakes = sess.mistakes
    if not mistakes:
        return f"Clean game — {acc}% accuracy as {side}, no inaccuracies, mistakes or blunders flagged."

    counts = Counter(m.classification for m in mistakes)
    tally = _tally_phrase(
        counts.get("blunder", 0), counts.get("mistake", 0), counts.get("inaccuracy", 0)
    )
    parts = [f"{_grade_phrase(acc)} — {acc}% accuracy as {side}, with {tally}."]

    worst = max(mistakes, key=lambda m: m.win_swing)
    num = f"{worst.move_number}{'.' if worst.color == 'white' else '...'}"
    better = f" {worst.best_move_san} was stronger." if worst.best_move_san else ""
    parts.append(
        f"Your costliest moment was {num}{worst.move_san} "
        f"({worst.classification}, −{round(worst.win_swing)}%).{better}"
    )

    motif = _dominant_motif(mistakes)
    if motif:
        label = LABELS.get(motif, motif)
        tie = " — also a recurring theme across your recent games" if history.is_recurring(motif, data_dir) else ""
        parts.append(f"The thread to watch: {label}{tie}.")

    return " ".join(parts)


def summarize_session(sess: ReviewSession) -> dict:
    """Compact, JSON-friendly summary of a session.

    Shared by the MCP `analyze_game` tool and the web `GET /api/session` route so both
    surfaces present an identical mistake list.
    """
    phases = {}
    for phase in ("opening", "middlegame", "endgame"):
        scores = {}
        for color in ("white", "black"):
            values = [node["accuracy"] for node in sess.timeline if node.get("phase") == phase
                      and node.get("color") == color and node.get("accuracy") is not None]
            if values:
                scores[color] = round(aggregate_accuracy(values), 1)
        if scores:
            phases[phase] = scores
    mistakes = [
        {
            "index": i,
            "ply": m.ply,
            "move_number": m.move_number,
            "color": m.color,
            "move_san": m.move_san,
            "classification": m.classification,
            "win_swing": m.win_swing,
            "eval_before": round(m.eval_before / 100.0, 2),
            "eval_after": round(m.eval_after / 100.0, 2),
            "best_move_san": m.best_move_san,
            "fen_before": m.fen_before,
            "move_uci": m.move_uci,
            "comment": m.comment,
            "explanation": m.explanation,
            "node_index": m.ply - 1,  # the timeline node whose outgoing move is this mistake
        }
        for i, m in enumerate(sess.mistakes)
    ]
    # Engine-free coaching blurb: always computed (it's free), never allowed to break the summary.
    try:
        coach = coach_summary(sess)
    except Exception:
        coach = None
    return {
        "result": sess.result,
        "player": sess.player,
        "user_side": user_side(sess),
        "white": sess.headers.get("White", "?"),
        "black": sess.headers.get("Black", "?"),
        "player_ratings": {"white": sess.headers.get("WhiteElo"), "black": sess.headers.get("BlackElo")},
        "opening": resolve_opening(sess),
        "speed": sess.speed,
        "time_control": sess.headers.get("TimeControl") or None,
        "accuracy_white": sess.accuracy_white,
        "accuracy_black": sess.accuracy_black,
        "performance": sess.performance if config.SHOW_GAME_RATING else {},
        "phase_accuracy": phases,
        "decisions": sess.decisions,
        "engine_name": sess.engine_name,
        "num_my_moves": len(sess.all_moves),
        "num_mistakes": len(sess.mistakes),
        "mistakes": mistakes,
        "coach_summary": coach,
        "current_index": sess.current_index,
        "review_elo": sess.review_elo,
        "elo_source": sess.elo_source,
        "trial": sess.is_trial,
        "thresholds": sess.thresholds,
        "sweep_depth": sess.sweep_depth,
    }
