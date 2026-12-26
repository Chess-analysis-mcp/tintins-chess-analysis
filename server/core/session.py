"""Process-wide review session state shared between the MCP tools and (later) the web layer.

The MCP `analyze_game` tool *writes* the session; `goto_mistake` mutates `current_index`;
the future FastAPI board will *read* it. Keeping this a single in-memory singleton is the
explicit design choice from the plan (one process, one session)."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field, PrivateAttr

from server import config
from server.core import openings
from server.core.evaluation import Classification, aggregate_accuracy


class MoveReview(BaseModel):
    """Full review of a single one of *my* moves."""

    ply: int  # 1-based half-move number in the game
    move_number: int  # full-move number (e.g. 4 for "4. Nf3")
    color: str  # "white" | "black" (whose move this is)
    move_san: str
    move_uci: str
    fen_before: str
    fen_after: str
    eval_before: float  # centipawns from my perspective (best available), mate -> +/-MATE
    eval_after: float  # centipawns from my perspective after my move
    win_before: float  # win% from my perspective (best available)
    win_after: float  # win% from my perspective after my move
    win_swing: float  # win_before - win_after (>=0 means I lost ground)
    classification: Classification
    best_move_san: str
    best_line_uci: list[str] = Field(default_factory=list)
    best_line_san: list[str] = Field(default_factory=list)
    accuracy: float
    comment: str = ""  # engine facts (mistakes only): win chances, better move and lines
    explanation: str = ""  # plain-English sentence for people; the board shows it, the AI doesn't use it
    # Clock context (seconds), parsed from PGN [%clk] when present — both None if the PGN has no
    # clocks. clock_after = my remaining time after this move; opp_clock = opponent's remaining
    # at their previous move. Powers the time-trouble motif.
    clock_after: Optional[float] = None
    opp_clock: Optional[float] = None
    # Seconds the player actually spent on this move (clock_before - clock_after + increment),
    # derived from [%clk] + the TimeControl increment. None when the PGN has no clocks. Lets the
    # coach tell a long-think misjudgement from a blitzed-out / time-scramble blunder.
    seconds_spent: Optional[float] = None


class ReviewSession(BaseModel):
    """Everything about one analysed game."""

    pgn: str
    player: str  # "white" | "black" — whose mistakes we reviewed
    headers: dict[str, str] = Field(default_factory=dict)
    result: str = "*"
    # Game speed bucket (bullet/blitz/rapid/classical/correspondence/unknown), from the
    # TimeControl header. Lets coaching apply mode-appropriate expectations.
    speed: str = "unknown"
    accuracy_white: float = 100.0
    accuracy_black: float = 100.0
    performance: dict[str, int | None] = Field(default_factory=dict)
    decisions: dict[str, int] = Field(default_factory=dict)
    engine_name: Optional[str] = None
    annotation_version: int = 0
    all_moves: list[MoveReview] = Field(default_factory=list)  # every move by `player`
    mistakes: list[MoveReview] = Field(default_factory=list)  # inaccuracy/mistake/blunder
    current_index: int = 0  # index into `mistakes`
    explore_fen: Optional[str] = None
    # Cache for the opt-in Claude-written coaching summary (generated once on demand via
    # /api/coach, then reused). Cleared naturally when a new game replaces the session.
    coach_ai_text: Optional[str] = None
    # Skill-adaptive review: the Elo we tuned the mistake thresholds to (normalized scale),
    # where it came from, the resulting (inaccuracy, mistake, blunder) win%-drop cutoffs, and
    # the sweep depth used. review_elo None -> default 5/10/15 thresholds.
    review_elo: Optional[float] = None
    elo_source: Optional[str] = None
    thresholds: Optional[list[float]] = None
    sweep_depth: Optional[int] = None
    # Per-node timeline of the whole game (both sides): one entry per position from the
    # start (node 0) to the final position. Powers the win graph, arrow-key navigation,
    # and the move/best arrows on the board. Each entry is a plain dict (see build_timeline).
    timeline: list[dict] = Field(default_factory=list)
    # The settings a saved review was made with (see analysis_cache).
    _signature: Optional[list] = PrivateAttr(default=None)

    @property
    def is_trial(self) -> bool:
        """Made at a one-off skill level instead of the user's own: shown, never saved."""
        return (self.elo_source or "").startswith(("explicit", "sensitivity:"))


# Module-level singleton.
_SESSION: Optional[ReviewSession] = None


def set_session(session: ReviewSession) -> None:
    global _SESSION
    _SESSION = session


def get_session() -> Optional[ReviewSession]:
    return _SESSION


def clear_session() -> None:
    global _SESSION
    _SESSION = None


def resolve_opening(sess: ReviewSession) -> str:
    """Display opening name for a session: PGN `Opening` header if present, else a local
    lookup over the timeline FENs (so Chess.com exports without opening tags still get named),
    else the bare `ECO` header, else "". Header-first keeps Lichess's own labels authoritative;
    the engine-free fallback (`openings.classify_from_fens`) mirrors what history records."""
    name = (sess.headers.get("Opening") or "").strip()
    if name:
        return name
    fens = [n.get("fen") for n in sess.timeline if n.get("fen")]
    _, classified = openings.classify_from_fens(fens)
    return classified or (sess.headers.get("ECO") or "").strip()


def user_side(sess: ReviewSession) -> Optional[str]:
    """Which colour the user played, from their saved handles. None if they aren't in this game."""
    try:
        from server.core import history

        is_me = history._me_matcher()[0]
        platform = history._platform_from_headers(sess.headers)
        sides = [s for s in ("white", "black") if is_me(sess.headers.get(s.capitalize(), ""), platform)]
    except Exception:  # identity lookup must never break a review
        return None
    return sess.player if sess.player in sides else (sides[0] if sides else None)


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
    # Engine-free coaching blurb (history.coach_summary) — always computed (it's free). Lazy import
    # avoids a circular dependency (history imports session); never allowed to break the summary.
    coach = None
    try:
        from server.core import history

        coach = history.coach_summary(sess)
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


def goto_core(index: int) -> dict:
    """Move the review cursor to mistake `index` and return the position before it.

    Shared by the MCP `goto_mistake` tool and the web `GET /api/position/{index}` route.
    Returns an `error` key (rather than raising) so both surfaces handle it uniformly.
    """
    sess = get_session()
    if sess is None:
        return {"error": "No game analysed yet. Call analyze_game first."}
    if not sess.mistakes:
        return {"error": "The analysed game has no flagged mistakes."}
    if index < 0 or index >= len(sess.mistakes):
        return {"error": f"index out of range 0..{len(sess.mistakes) - 1}"}

    sess.current_index = index
    sess.explore_fen = None
    m = sess.mistakes[index]
    prompt = (
        f"Move {m.move_number} ({m.color}): {m.move_san} — "
        f"{m.classification} (−{m.win_swing}% win chance)"
    )
    return {
        "index": index,
        "ply": m.ply,
        "move_number": m.move_number,
        "color": m.color,
        "fen": m.fen_before,
        "move_played_san": m.move_san,
        "classification": m.classification,
        "best_move_san": m.best_move_san,
        "best_line_san": m.best_line_san,
        "prompt": prompt,
    }
