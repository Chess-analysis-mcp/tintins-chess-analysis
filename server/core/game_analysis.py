"""PGN -> ordered mistake list -> ReviewSession.

We analyse every position along the mainline exactly once (results are cached in the
engine pool), then derive each move's before/after win% from consecutive positions:

    win_before(my move at P)  = best win% at P            (I am to move at P)
    win_after (my move at P)  = 100 - best win% at P+1    (opponent is to move at P+1)

Terminal positions (checkmate/stalemate/draw) are scored directly without the engine.
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Callable

import chess
import chess.pgn

from server import config
from server.core import engine, history, openings
from server.core.evaluation import (
    aggregate_accuracy,
    classify,
    classify_speed,
    cp_from_win_percent,
    move_accuracy,
    performance_rating,
    thresholds_for_elo,
    thresholds_for_speed,
    time_control_clock,
    win_percent_from_score,
)
from server.core.session import MoveReview, ReviewSession


class UnsupportedGame(ValueError):
    """A game that can never be reviewed (a variant), so trying again won't help."""


@dataclass
class _PosEval:
    """Evaluation of a single position, from the side-to-move's perspective."""

    win_stm: float  # win% for the side to move
    cp_stm: float  # signed centipawns for the side to move (mate -> +/-MATE_SCORE_CP)
    best_pv_uci: list[str]  # principal variation (empty if terminal)
    is_terminal: bool
    mate: int | None = None  # forced mate-in-N from the side-to-move's view (+ = stm mates)


def _signed_cp(cp: int | None, mate: int | None) -> float:
    if mate is not None:
        return float(config.MATE_SCORE_CP) if mate > 0 else float(-config.MATE_SCORE_CP)
    return float(cp if cp is not None else 0)


def _evaluate_position(board: chess.Board, *, depth: int) -> _PosEval:
    """Evaluate `board` from the side-to-move's perspective, handling terminal cases."""
    outcome = board.outcome(claim_draw=False)
    if outcome is not None:
        if outcome.winner is None:  # draw of any kind
            return _PosEval(win_stm=50.0, cp_stm=0.0, best_pv_uci=[], is_terminal=True)
        # There is a winner; the side to move is the one who is checkmated -> losing.
        side_to_move_won = outcome.winner == board.turn
        win = 100.0 if side_to_move_won else 0.0
        cp = float(config.MATE_SCORE_CP) if side_to_move_won else float(-config.MATE_SCORE_CP)
        return _PosEval(win_stm=win, cp_stm=cp, best_pv_uci=[], is_terminal=True)

    res = engine.analyse(board.fen(), depth=depth, multipv=1, chess960=board.chess960)
    best = res.best
    return _PosEval(
        win_stm=win_percent_from_score(best.cp, best.mate),
        cp_stm=_signed_cp(best.cp, best.mate),
        mate=best.mate,
        best_pv_uci=list(best.pv_uci),
        is_terminal=False,
    )


def _drawn_at_end(board: chess.Board, result: str) -> bool:
    """Did the game end here as a draw by repetition or the fifty-move rule?

    Only for the final position: mid-game, a draw that could be claimed is not a draw yet.
    """
    return result == "1/2-1/2" and (board.is_repetition(3) or board.is_fifty_moves())


def _grade(
    before: chess.Board, move: chess.Move, best_uci: str | None, win_before: float,
    win_after: float, *, book: bool, thresholds, ends_in_draw: bool = False,
) -> dict:
    """Judge one move from the mover's win chances before and after it."""
    raw_drop = win_before - win_after
    forced = before.legal_moves.count() == 1
    # Fixed-depth searches can disagree after playing the recommendation. Preserve the raw
    # difference on the graph without penalising the player. The engine doesn't see repetitions
    # though, so a "best" move that throws away a win by completing one still counts.
    optimal = forced or (move.uci() == best_uci and not (ends_in_draw and raw_drop >= 5))
    drop = 0.0 if optimal else raw_drop
    classification = "best" if optimal else classify(win_before, win_after, thresholds=thresholds)
    if classification == "best" and not optimal:
        classification = "good"
    return {
        "classification": classification,
        "forced": forced,
        "accuracy": 100.0 if optimal else move_accuracy(win_before, win_after),
        "drop": drop,
        # Ignore trivial conversions / hopeless positions unless the move actually surrendered a
        # meaningful chance. Keep real opening errors.
        "decision": not forced and (drop >= 5 or (not book and 5 < win_before < 95)),
    }


def _pv_to_san(board: chess.Board, pv_uci: list[str], *, max_plies: int = 12) -> list[str]:
    """Convert a UCI principal variation to SAN by replaying on a copy of `board`."""
    b = board.copy(stack=False)
    sans: list[str] = []
    for uci in pv_uci[:max_plies]:
        try:
            move = chess.Move.from_uci(uci)
            sans.append(b.san(move))
            b.push(move)
        except (ValueError, AssertionError):
            break
    return sans


def resolve_player(headers: dict[str, str], player: str) -> str:
    """Resolve player='white'|'black'|'auto' to a concrete color."""
    p = (player or "auto").lower()
    if p in ("white", "black"):
        return p
    # auto: match any of my handles (CHESS_USERNAME + CHESS_ALIASES, plus handles learned from
    # uploads in identities.json) against the PGN headers.
    mine = {config.USERNAME.lower().strip()} | {a for _, a in config.USERNAME_ALIASES}
    try:
        mine |= history.my_handles()
    except Exception:  # noqa: BLE001 - identity lookup must never break side detection
        pass
    mine.discard("")
    if headers.get("White", "").lower().strip() in mine:
        return "white"
    if headers.get("Black", "").lower().strip() in mine:
        return "black"
    return "white"


# Lichess ratings run noticeably higher than chess.com / FIDE for the same player, so we pull
# them down to a common scale before mapping Elo -> thresholds. Rough and time-control-dependent;
# tune to taste. (chess.com is taken as the baseline at offset 0.)
_ELO_OFFSETS = {"lichess": -200, "chesscom": 0}

# Named sensitivity presets -> a representative normalized Elo.
_SENSITIVITY_ELO = {"casual": 1000.0, "default": 1500.0, "strong": 2000.0, "master": 2400.0}


def _detect_platform(headers: dict[str, str]) -> str | None:
    blob = " ".join(headers.get(k, "") for k in ("Site", "Link", "Event")).lower()
    if "lichess" in blob:
        return "lichess"
    if "chess.com" in blob or "chesscom" in blob:
        return "chesscom"
    return None


def _resolve_review_elo(
    headers: dict[str, str], me: str, elo: int | None, sensitivity: str | None
) -> tuple[float | None, str | None]:
    """Resolve the normalized review Elo + where it came from.

    Priority: explicit `elo` (taken as already-normalized) > named `sensitivity` > the user's
    configured skill (`config.PLAYER_ELO`, the Settings "Skill level") > the PGN's WhiteElo/BlackElo
    for the reviewed side (normalized by detected platform) > None (default).
    """
    if elo is not None:
        return float(elo), "explicit"
    if sensitivity and sensitivity.lower() in _SENSITIVITY_ELO:
        return _SENSITIVITY_ELO[sensitivity.lower()], f"sensitivity:{sensitivity.lower()}"
    if config.PLAYER_ELO is not None:
        return float(config.PLAYER_ELO), "settings"
    raw = headers.get("WhiteElo" if me == "white" else "BlackElo", "").strip()
    if raw.isdigit():
        platform = _detect_platform(headers)
        return float(int(raw) + _ELO_OFFSETS.get(platform, 0)), (platform or "pgn")
    return None, None


def analyze_game(
    pgn: str,
    player: str = "auto",
    *,
    depth: int | None = None,
    elo: int | None = None,
    sensitivity: str | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> ReviewSession:
    """Analyse a PGN and build a ReviewSession for `player`'s mistakes.

    Mistake thresholds adapt to skill: pass `elo` (normalized scale) or a named `sensitivity`
    ("casual"/"default"/"strong"/"master"), else the reviewed side's Elo is read from the PGN
    (normalized for the detected platform). Only coaching labels adapt to rating.

    `on_progress(done, total)` is called after each position is evaluated (the slow, ~linear part
    of the sweep), so a caller can drive a progress bar. Best-effort: exceptions in the callback
    are swallowed so a misbehaving reporter can never break a review.
    """
    game = chess.pgn.read_game(io.StringIO(pgn))
    if game is None:
        raise ValueError("Could not parse a game from the provided PGN.")

    headers = dict(game.headers)
    try:
        board = game.board()
    except ValueError:  # a variant python-chess doesn't know, or an unusable starting position
        board = None
    if board is None or board.uci_variant != "chess":
        raise UnsupportedGame(
            f"This is a {headers['Variant']} game. Only standard chess and Chess960 can be reviewed."
            if headers.get("Variant") else "This game starts from a position that isn't valid."
        )
    me = resolve_player(headers, player)
    my_turn = chess.WHITE if me == "white" else chess.BLACK

    review_elo, elo_source = _resolve_review_elo(headers, me, elo, sensitivity)
    speed = classify_speed(headers.get("TimeControl"), headers.get("Event"))
    # Cutoffs adapt to BOTH skill (Elo) and mode: faster time controls are more forgiving,
    # slower ones stricter, with blitz as the unchanged anchor.
    thresholds = thresholds_for_speed(thresholds_for_elo(review_elo), speed)
    depth = depth or config.SWEEP_DEPTH

    # Replay the mainline, collecting (board_before, move) pairs plus each move's remaining
    # clock from [%clk] comments (None when the PGN has no clocks). We still ignore NAGs and
    # variations by only following the first variation (== the mainline).
    steps: list[tuple[chess.Board, chess.Move]] = []
    clocks: list[float | None] = []  # remaining seconds for the side that just moved, per ply
    node = game
    while node.variations:
        node = node.variations[0]
        steps.append((board.copy(stack=False), node.move))
        clocks.append(node.clock())
        board.push(node.move)
    final_board = board

    # Time control base/increment, used to turn remaining-clock readings into time *spent* per
    # move. None when the PGN has no sudden-death clock (correspondence, "-", etc.).
    tc = time_control_clock(headers.get("TimeControl"))
    tc_base, tc_increment = tc if tc else (None, 0.0)

    # Evaluate every position once: the position before each move, plus the final one. This is
    # the slow part of the sweep (one fixed-depth engine call per ply ⇒ roughly linear time), so
    # we report progress here for the web board's progress bar.
    pos_evals: list[_PosEval] = []
    engine.new_game()
    total_positions = len(steps) + 1

    def _report(done: int) -> None:
        if on_progress is None:
            return
        try:
            on_progress(done, total_positions)
        except Exception:  # pragma: no cover - a broken reporter must never break a review
            pass

    for before, _move in steps:
        pos_evals.append(_evaluate_position(before, depth=depth))
        _report(len(pos_evals))
    pos_evals.append(_evaluate_position(final_board, depth=depth))
    _report(len(pos_evals))
    drawn = _drawn_at_end(final_board, headers.get("Result", "*"))
    if drawn:
        pos_evals[-1] = _PosEval(win_stm=50.0, cp_stm=0.0, best_pv_uci=[], is_terminal=True)

    all_my_moves: list[MoveReview] = []
    white_accs: list[float] = []
    black_accs: list[float] = []
    decisions: dict[str, list[float]] = {"white": [], "black": []}
    annotations = []

    for i, (before, move) in enumerate(steps):
        mover_is_white = before.turn == chess.WHITE
        eval_at = pos_evals[i]
        eval_next = pos_evals[i + 1]

        # From the mover's perspective.
        win_before = eval_at.win_stm
        win_after = 100.0 - eval_next.win_stm
        cp_before = eval_at.cp_stm
        cp_after = -eval_next.cp_stm
        best_uci = eval_at.best_pv_uci[0] if eval_at.best_pv_uci else None
        side = "white" if mover_is_white else "black"
        after = steps[i + 1][0] if i + 1 < len(steps) else final_board
        book = i < 30 and openings.is_named_position(after)
        grade = _grade(
            before, move, best_uci, win_before, win_after, book=book,
            thresholds=thresholds if before.turn == my_turn else None,
            ends_in_draw=drawn and i == len(steps) - 1,
        )
        acc, drop, classification = grade["accuracy"], grade["drop"], grade["classification"]
        if grade["decision"]:
            decisions[side].append(acc)

        if mover_is_white:
            white_accs.append(acc)
        else:
            black_accs.append(acc)

        annotations.append({
            "classification": classification, "forced": grade["forced"], "book": book,
            "accuracy": round(acc, 1), "clock": clocks[i],
            "win_loss": round(max(0.0, drop), 2),
            "line": _pv_to_san(before, eval_at.best_pv_uci, max_plies=8),
            "phase": history._phase(before.fen(), before.fullmove_number),
        })
        if before.turn != my_turn:
            continue

        best_line_san = _pv_to_san(before, eval_at.best_pv_uci)
        best_move_san = best_line_san[0] if best_line_san else before.san(move)

        # Engine-grounded explanation for flagged moves. Uses only data already computed
        # in the sweep (eval_next is the cached eval of the position after the played move),
        # so this adds no engine calls and no LLM calls.
        comment = ""
        if classification in ("inaccuracy", "mistake", "blunder"):
            after_board = before.copy(stack=False)
            after_board.push(move)
            followup_san = _pv_to_san(after_board, eval_next.best_pv_uci, max_plies=6)
            comment = _mistake_comment(
                round(win_before, 1),
                round(win_after, 1),
                best_move_san,
                best_line_san,
                followup_san,
            )

        # Time spent on this move = clock_before - clock_after + increment. clock_before is my
        # remaining time after my *previous* move (two plies back), or the base for my first move.
        # Needs [%clk] data; left None otherwise. Clamp to >= 0 to absorb clock-reading noise.
        seconds_spent: float | None = None
        if clocks[i] is not None:
            prev_clock = clocks[i - 2] if i >= 2 else tc_base
            if prev_clock is not None:
                spent = prev_clock - clocks[i] + tc_increment
                seconds_spent = round(spent, 1) if spent >= 0 else None

        review = MoveReview(
            ply=i + 1,
            move_number=before.fullmove_number,
            color="white" if mover_is_white else "black",
            move_san=before.san(move),
            move_uci=move.uci(),
            fen_before=before.fen(),
            fen_after=_fen_after(before, move),
            eval_before=round(cp_before, 1),
            eval_after=round(cp_after, 1),
            win_before=round(win_before, 1),
            win_after=round(win_after, 1),
            win_swing=round(drop, 1),
            classification=classification,
            best_move_san=best_move_san,
            best_line_uci=eval_at.best_pv_uci[:12],
            best_line_san=best_line_san,
            accuracy=round(acc, 1),
            comment=comment,
            clock_after=clocks[i],
            opp_clock=clocks[i - 1] if i >= 1 else None,
            seconds_spent=seconds_spent,
        )
        all_my_moves.append(review)

    mistakes = [
        m for m in all_my_moves if m.classification in ("inaccuracy", "mistake", "blunder")
    ]

    timeline = _build_timeline(steps, pos_evals, final_board, all_my_moves, mistakes, my_turn)
    for node, annotation in zip(timeline, annotations):
        node.update(annotation)

    session = ReviewSession(
        pgn=pgn,
        player=me,
        headers=headers,
        result=headers.get("Result", "*"),
        speed=speed,
        accuracy_white=round(aggregate_accuracy(white_accs), 1),
        accuracy_black=round(aggregate_accuracy(black_accs), 1),
        performance={side: performance_rating(accs) for side, accs in decisions.items()},
        decisions={side: len(accs) for side, accs in decisions.items()},
        engine_name=engine.engine_name(),
        all_moves=all_my_moves,
        mistakes=mistakes,
        current_index=0,
        timeline=timeline,
        review_elo=review_elo,
        elo_source=elo_source,
        thresholds=list(thresholds),
        sweep_depth=depth,
    )
    from .move_coach import annotate
    annotate(session)
    return session


def rescore(sess: ReviewSession) -> ReviewSession:
    """Bring a review saved by an older version up to the current scoring, without the engine.

    The win chances and best moves are already in the saved timeline. What it never stored (the
    engine lines for the opponent's moves) stays missing until the game is analysed again.
    """
    game = chess.pgn.read_game(io.StringIO(sess.pgn))
    mainline = list(game.mainline())
    timeline = sess.timeline
    if len(timeline) != len(mainline) + 1:
        raise ValueError("The saved review doesn't match its game.")
    reviews = {m.ply: m for m in sess.all_moves}
    accuracies: dict[str, list[float]] = {"white": [], "black": []}
    decisions: dict[str, list[float]] = {"white": [], "black": []}
    board = game.board()
    for i, played in enumerate(mainline):
        node, following, move = timeline[i], timeline[i + 1], played.move
        side = node["color"]
        white = side == "white"
        before = board.copy(stack=False)
        board.push(move)
        book = i < 30 and openings.is_named_position(board)
        win = [n["win_white"] if white else 100.0 - n["win_white"] for n in (node, following)]
        mine = reviews.get(i + 1)
        grade = _grade(
            before, move, node.get("best_uci"), *win, book=book,
            thresholds=sess.thresholds if mine else None,
            ends_in_draw=i == len(mainline) - 1 and _drawn_at_end(board, sess.result),
        )
        accuracies[side].append(grade["accuracy"])
        if grade["decision"]:
            decisions[side].append(grade["accuracy"])
        node.update(
            classification=grade["classification"], forced=grade["forced"], book=book,
            accuracy=round(grade["accuracy"], 1), clock=played.clock(),
            win_loss=round(max(0.0, grade["drop"]), 2), mistake_index=None,
            phase=history._phase(before.fen(), before.fullmove_number),
        )
        if mine:
            # My own moves saved the evaluation on both sides of them.
            sign = 1 if white else -1
            node["cp_white"], following["cp_white"] = mine.eval_before * sign, mine.eval_after * sign
            node["line"] = mine.best_line_san[:8]
            mine.classification = grade["classification"]
            mine.accuracy = round(grade["accuracy"], 1)
            mine.win_swing = round(grade["drop"], 1)
    for node in timeline:  # a first or last position next to none of my moves
        node.setdefault("cp_white", cp_from_win_percent(node["win_white"]))
    sess.mistakes = [
        m for m in sess.all_moves if m.classification in ("inaccuracy", "mistake", "blunder")
    ]
    for index, m in enumerate(sess.mistakes):
        timeline[m.ply - 1]["mistake_index"] = index
        m.comment = m.comment or _mistake_comment(
            m.win_before, m.win_after, m.best_move_san, m.best_line_san, [])
    sess.accuracy_white = round(aggregate_accuracy(accuracies["white"]), 1)
    sess.accuracy_black = round(aggregate_accuracy(accuracies["black"]), 1)
    sess.performance = {side: performance_rating(accs) for side, accs in decisions.items()}
    sess.decisions = {side: len(accs) for side, accs in decisions.items()}
    return sess


def _win_white(pe: "_PosEval", turn: chess.Color) -> float:
    """Win% from White's perspective, given whose move it is at that position."""
    return pe.win_stm if turn == chess.WHITE else 100.0 - pe.win_stm


def _mate_white(pe: "_PosEval", turn: chess.Color) -> int | None:
    """Forced mate-in-N from White's perspective (+ = White mates, - = White gets mated),
    or None if there's no forced mate. `pe.mate` is from the side-to-move's view."""
    if pe.mate is None:
        return None
    return pe.mate if turn == chess.WHITE else -pe.mate


def _build_timeline(
    steps: list[tuple[chess.Board, chess.Move]],
    pos_evals: list["_PosEval"],
    final_board: chess.Board,
    all_my_moves: list[MoveReview],
    mistakes: list[MoveReview],
    my_turn: chess.Color,
) -> list[dict]:
    """One entry per position (node 0..N). Each non-final node carries its OUTGOING move,
    the engine's best move there, and (for the player's moves) the classification."""
    cls_by_ply = {m.ply: m.classification for m in all_my_moves}
    mistake_index_by_ply = {m.ply: i for i, m in enumerate(mistakes)}

    nodes: list[dict] = []
    for k in range(len(steps) + 1):
        is_final = k == len(steps)
        board = final_board if is_final else steps[k][0]
        turn = board.turn
        node: dict = {
            "node": k,
            "fen": board.fen(),
            "win_white": round(_win_white(pos_evals[k], turn), 1),
            "cp_white": pos_evals[k].cp_stm * (1 if turn == chess.WHITE else -1),
            "mate_white": _mate_white(pos_evals[k], turn),
            "color": "white" if turn == chess.WHITE else "black",
            "move_number": board.fullmove_number,
        }
        if not is_final:
            before, move = steps[k]
            eval_at = pos_evals[k]
            best_uci = eval_at.best_pv_uci[0] if eval_at.best_pv_uci else None
            ply = k + 1
            node.update(
                {
                    "ply": ply,
                    "move_san": before.san(move),
                    "move_uci": move.uci(),
                    "best_uci": best_uci,
                    "best_san": before.san(chess.Move.from_uci(best_uci)) if best_uci else None,
                    "is_my_move": before.turn == my_turn,
                    "classification": cls_by_ply.get(ply),
                    "mistake_index": mistake_index_by_ply.get(ply),
                }
            )
        else:
            node["line"] = _pv_to_san(board, pos_evals[k].best_pv_uci, max_plies=8)
        nodes.append(node)
    return nodes


def _mistake_comment(
    win_before: float,
    win_after: float,
    best_move_san: str,
    best_line_san: list[str],
    followup_san: list[str],
) -> str:
    """Concrete written explanation of a mistake, stitched from engine data we already have.

    Kept terse and free of the verdict/swing (the header already states those) — this block is
    just the engine substance: the win-chance swing, the better move + its line, and the
    refutation the played move runs into.
    """
    parts = [f"Win chance {win_before}% → {win_after}%."]
    if best_move_san:
        cont = " ".join(best_line_san[1:5])  # best_move_san is best_line_san[0]; don't repeat it
        parts.append(f"Better was {best_move_san}" + (f", then {cont}." if cont else "."))
    if followup_san:
        parts.append(f"Played line: {' '.join(followup_san)}.")
    return " ".join(parts)


def _fen_after(before: chess.Board, move: chess.Move) -> str:
    b = before.copy(stack=False)
    b.push(move)
    return b.fen()
