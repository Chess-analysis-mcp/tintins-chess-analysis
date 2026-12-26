"""Puzzle-trainer API routes (all under /api/puzzle).

Sync handlers, like the board routes: selection/validation is pure-Python (engine-free) and the
optional coach runs in the threadpool. Everything is wrapped so a puzzle bug can
never break the analysis board — a failure returns `{error}` rather than raising. The request
middleware already calls `lifecycle.touch()`, so handlers don't.
"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from server import config
from server import ai_coach
from server.core import ai
from server.core import puzzle_flow
from server.core import puzzle_mistakes
from server.core import puzzle_rating
from server.core import puzzle_session
from server.core import puzzle_storm
from server.core import puzzles as puzzles_mod

router = APIRouter()


def _disabled() -> JSONResponse:
    return JSONResponse({"error": "Puzzle mode is disabled."}, status_code=404)


@router.get("/puzzle/config")
def puzzle_config() -> dict:
    """Gate the frontend: whether puzzles exist + the user's rating/streak + engine/LLM presence."""
    if not config.PUZZLES_ENABLED:
        return {"enabled": False}
    state = puzzle_rating.load_state()
    return {
        "enabled": bool(puzzles_mod._baseline()),
        "your_rating": int(round(state["rating"])),
        "rd": int(round(state["rd"])),
        "streak": state.get("streak", 0),
        "best_streak": state.get("best_streak", 0),
        "daily_streak": state.get("daily_streak", 0),
        "best_daily_streak": state.get("best_daily_streak", 0),
        "storm_high": state.get("storm_high", 0),
        "storm_best_combo": state.get("storm_best_combo", 0),
        "storm_duration": config.PUZZLE_STORM_DURATION,
        "themes_available": puzzles_mod.available_themes(),
        "has_engine": bool(config.find_stockfish()),
        "has_llm": ai.available(),
        "non_motif_themes": sorted(puzzles_mod.NON_MOTIF_THEMES),
    }


def _mistake_puzzle_response(puzzle: dict, state: dict) -> JSONResponse:
    """The board's view of a 'from your games' mistake puzzle (P3.5)."""
    # Play in the opponent's preceding move (when we could reconstruct it) so the solver sees the
    # move that created the position, exactly like a curated puzzle's setup move. `solve_fen` stays
    # the mistake position (the engine validates from `puzzle["fen"]`, which is unchanged).
    setup_uci = puzzle.get("setup_uci")
    prev_fen = puzzle.get("prev_fen")
    start_fen = prev_fen if (setup_uci and prev_fen) else puzzle["fen"]
    return JSONResponse({
        "id": puzzle["id"],
        "source": "your_games",
        "fen": start_fen,
        "solve_fen": puzzle["fen"],  # the mistake position the solver actually answers from
        "setup_move": setup_uci if (setup_uci and prev_fen) else None,
        "setup_san": puzzle.get("setup_san") if (setup_uci and prev_fen) else None,
        "side_to_move": puzzle.get("side_to_move", "white"),
        "themes": puzzle.get("motifs", []),
        "your_rating": int(round(state["rating"])),
        "game_url": puzzle.get("game_url"),
        # The move the player actually made in that game — shown as a grey "you played" arrow.
        "played_uci": puzzle.get("played_uci"),
        "played_san": puzzle.get("played_san"),
        # Replay-link + badge metadata.
        "game_id": puzzle.get("game_id"),
        "reviewed_side": puzzle.get("reviewed_side"),
        "ply": puzzle.get("ply"),
        # How much win% the original mistake cost — shown small in the badge for context.
        "win_drop": round(float(puzzle.get("win_drop", 0.0) or 0.0), 1),
        "badge": {
            "white": puzzle.get("white"),
            "black": puzzle.get("black"),
            "speed": puzzle.get("speed"),
            "date": puzzle.get("date"),
        },
    })


@router.get("/puzzle/next")
def puzzle_next(
    theme: str | None = None,
    difficulty: str | None = None,
    weakness: bool = False,
    source: str = "lichess",
) -> JSONResponse:
    """Select a puzzle near the user's rating; auto-play the setup move; never reveal the solution.

    `weakness=1` biases selection toward the player's weak themes (game history + puzzle stats),
    overriding an explicit `theme`. `source=your_games` serves an engine-validated position from one
    of the player's own past games instead (unrated). The resolved themes are echoed as
    `trained_themes`.
    """
    if not config.PUZZLES_ENABLED:
        return _disabled()
    try:
        puzzle, state, themes = puzzle_flow.next_puzzle(theme, difficulty, weakness, source)
    except puzzle_flow.NoPuzzle as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    if puzzle.get("source") == "your_games":
        return _mistake_puzzle_response(puzzle, state)
    return JSONResponse({
        "id": puzzle["id"],
        "fen": puzzle["fen"],
        "setup_move": puzzle["moves"][0] if puzzle.get("moves") else None,
        "solve_fen": puzzle.get("solve_fen"),
        "side_to_move": puzzle.get("side_to_move", "white"),
        "themes": puzzle.get("themes", []),
        "rating": int(round(float(puzzle.get("rating", 1500)))),
        "your_rating": int(round(state["rating"])),
        "game_url": puzzle.get("game_url"),
        "trained_themes": themes,
    })


class MoveBody(BaseModel):
    id: str
    uci: str


@router.post("/puzzle/move")
def puzzle_move(body: MoveBody) -> JSONResponse:
    """Validate the solver's move at the current step; advance, fail, or complete the puzzle."""
    if not config.PUZZLES_ENABLED:
        return _disabled()
    prog = puzzle_session.get_current()
    if prog is None or prog.id != body.id:
        return JSONResponse({"error": "No active puzzle (load one first)."}, status_code=409)

    # The solution is never sent on a miss: the user can keep trying, or press "Show solution".
    return JSONResponse(puzzle_flow.play(prog, [body.uci]))


class PuzzleIdBody(BaseModel):
    id: str


@router.post("/puzzle/hint")
def puzzle_hint(body: PuzzleIdBody) -> JSONResponse:
    """Reveal the piece to move at the current step (and make the attempt unrated)."""
    if not config.PUZZLES_ENABLED:
        return _disabled()
    prog = puzzle_session.get_current()
    if prog is None or prog.id != body.id:
        return JSONResponse({"error": "No active puzzle."}, status_code=409)
    # "From your games" mistake puzzles have no forced `moves` line — hint the engine's best move
    # (from the original analysis) instead. They're already unrated, so no rating consequence.
    if prog.puzzle.get("source") == "your_games":
        best = prog.puzzle.get("best_uci")
        if not best:
            return JSONResponse({"error": "No hint available for this position."}, status_code=400)
        prog.hints_used += 1
        return JSONResponse({"from_square": best[:2], "rated": False})
    moves = prog.puzzle.get("moves", [])
    if prog.ply_index >= len(moves):
        return JSONResponse({"error": "Nothing to hint."}, status_code=400)
    prog.hints_used += 1
    expected = moves[prog.ply_index]
    return JSONResponse({"from_square": expected[:2], "rated": False})


@router.post("/puzzle/giveup")
def puzzle_giveup(body: PuzzleIdBody) -> JSONResponse:
    """Reveal the full remaining solution and score the puzzle 0 (unrated)."""
    if not config.PUZZLES_ENABLED:
        return _disabled()
    prog = puzzle_session.get_current()
    if prog is None or prog.id != body.id:
        return JSONResponse({"error": "No active puzzle."}, status_code=409)

    if prog.puzzle.get("source") == "your_games":
        # Reveal the engine's best move (from the original analysis) + record a spaced-rep miss.
        # Never touches Glicko.
        if not prog.scored:
            prog.failed = True
            state = puzzle_rating.load_state()
            puzzle_mistakes.record_practice_result(state, prog.puzzle["key"], solved=False)
            puzzle_rating.save_state(state)
            prog.scored = True
        prog.finished = True
        best_uci = prog.puzzle.get("best_uci")
        best_san = prog.puzzle.get("best_san")
        return JSONResponse({
            "solution_uci": [best_uci] if best_uci else [],
            "solution_san": [best_san] if best_san else [],
        })

    if not prog.scored:
        prog.failed = True
        puzzle_flow.score_attempt(prog, score=0.0, hinted_or_given=True)
    prog.finished = True
    moves = prog.puzzle.get("moves", [])
    return JSONResponse({
        "solution_uci": moves[prog.ply_index:],
        "solution_san": puzzles_mod.solution_san(prog.puzzle),
    })


@router.get("/puzzle/state")
def puzzle_state() -> dict:
    """Rating curve + per-theme stats for a stats card."""
    state = puzzle_rating.load_state()
    return {
        "rating": int(round(state["rating"])),
        "rd": int(round(state["rd"])),
        "streak": state.get("streak", 0),
        "best_streak": state.get("best_streak", 0),
        "daily_streak": state.get("daily_streak", 0),
        "best_daily_streak": state.get("best_daily_streak", 0),
        "by_theme": state.get("by_theme", {}),
        # The "Work on" list: only trainable motifs (metadata tags like master/oneMove filtered out).
        "weak_themes": puzzles_mod.weak_theme_stats(state.get("by_theme", {})),
        "history": state.get("history", [])[-50:],
    }


@router.get("/puzzle/current")
def puzzle_current() -> JSONResponse:
    """The in-progress puzzle, so a browser reload can resume the same puzzle at the same spot.

    Returns the position the solver is currently facing (the forced line replayed up to the current
    ply) plus the solving colour, never the solution. `{active: false}` if nothing is in progress
    (e.g. the server restarted) -> the frontend just loads a fresh puzzle.
    """
    if not config.PUZZLES_ENABLED:
        return JSONResponse({"active": False})
    prog = puzzle_session.get_current()
    if prog is None:
        return JSONResponse({"active": False})
    p = prog.puzzle
    state = puzzle_rating.load_state()

    if p.get("source") == "your_games":
        return JSONResponse({
            "active": True,
            "finished": prog.finished,
            "source": "your_games",
            "id": p.get("id"),
            "fen": p.get("fen"),  # the mistake position is the solve position (no forced line)
            "side_to_move": p.get("side_to_move", "white"),
            "themes": p.get("motifs", []),
            "your_rating": int(round(state["rating"])),
            "failed": prog.failed,
            "played_uci": p.get("played_uci"),
            "played_san": p.get("played_san"),
            "game_url": p.get("game_url"),
            "game_id": p.get("game_id"),
            "reviewed_side": p.get("reviewed_side"),
            "ply": p.get("ply"),
            "win_drop": round(float(p.get("win_drop", 0.0) or 0.0), 1),
            "badge": {
                "white": p.get("white"), "black": p.get("black"),
                "speed": p.get("speed"), "date": p.get("date"),
            },
        })

    enriched = puzzles_mod._with_side(p)  # gives the solver's colour
    return JSONResponse({
        "active": True,
        "finished": prog.finished,
        "id": p.get("id"),
        "fen": puzzles_mod.position_fen(p, prog.ply_index),  # the spot to resume at
        "side_to_move": enriched.get("side_to_move", "white"),
        "themes": p.get("themes", []),
        "rating": int(round(float(p.get("rating", 1500)))),
        "your_rating": int(round(state["rating"])),
        "failed": prog.failed,
        "game_url": p.get("game_url"),
    })


class ExplainBody(BaseModel):
    id: str
    outcome: str  # as named by puzzle_flow.play
    your_move: str | None = None


@router.post("/puzzle/explain")
def puzzle_explain(body: ExplainBody) -> JSONResponse:
    """The puzzle coach: name the motif (solved) or refute the user's move then teach (failed)."""
    if not config.PUZZLES_ENABLED:
        return _disabled()
    prog = puzzle_session.get_current()
    in_session = bool(prog and prog.id == body.id)
    puzzle = prog.puzzle if in_session else puzzles_mod.get_puzzle(body.id)
    if not puzzle:
        return JSONResponse({"error": "Unknown puzzle."}, status_code=404)
    # A Storm puzzle comes with the move that was played. The trainer may have the same puzzle.
    tried = prog.tried if in_session and not body.your_move else None
    try:
        result = ai_coach.explain_puzzle(
            puzzle, body.outcome, your_move=body.your_move, tried=tried
        )
    except ai.ChatError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)
    # The position the follow-up chat should ground on: the solve position (mistake puzzles have
    # no forced line, so `fen` is it). `session_id` lets the chat thread onto this explanation.
    chat_fen = puzzle.get("solve_fen") or puzzle.get("fen")
    return JSONResponse({**result, "chat_fen": chat_fen})


# --- Puzzle storm (timed rush, P4) --------------------------------------------------------------
# Unrated: reuses the tactic selection but never touches Glicko. All best-effort.


@router.post("/puzzle/storm/start")
def storm_start() -> JSONResponse:
    """Begin a timed storm run and serve the first puzzle."""
    if not config.PUZZLES_ENABLED:
        return _disabled()
    if not puzzles_mod._baseline():
        return JSONResponse({"error": "No puzzles available."}, status_code=404)
    state = puzzle_rating.load_state()
    return JSONResponse(puzzle_storm.start(state))


class StormMoveBody(BaseModel):
    uci: str


@router.post("/puzzle/storm/move")
def storm_move(body: StormMoveBody) -> JSONResponse:
    """Submit one move in the current storm puzzle (storm scoring; never rated)."""
    if not config.PUZZLES_ENABLED:
        return _disabled()
    state = puzzle_rating.load_state()
    return JSONResponse(puzzle_storm.submit_move(state, body.uci))


@router.get("/puzzle/storm/next")
def storm_next() -> JSONResponse:
    """Serve the next storm puzzle once the current one has resolved."""
    if not config.PUZZLES_ENABLED:
        return _disabled()
    state = puzzle_rating.load_state()
    return JSONResponse(puzzle_storm.next_puzzle(state))


@router.get("/puzzle/storm/state")
def storm_state() -> JSONResponse:
    """The live storm scoreboard + personal bests (for the timer/scoreboard + a between-runs card)."""
    if not config.PUZZLES_ENABLED:
        return _disabled()
    state = puzzle_rating.load_state()
    view = puzzle_storm.state_view()
    view["high"] = state.get("storm_high", 0)
    view["best_combo_ever"] = state.get("storm_best_combo", 0)
    return JSONResponse(view)


@router.get("/puzzle/storm/review")
def storm_review() -> JSONResponse:
    """The finished run's per-puzzle log (id/fen/themes/result), for the post-run review list.

    Refresh-safe: the run object lingers (ended) until the user starts a new run or leaves storm, so
    the game-over review survives a page reload. Empty when there's no run to review.
    """
    if not config.PUZZLES_ENABLED:
        return _disabled()
    run = puzzle_storm.get_run()
    return JSONResponse({"log": list(run.log) if run is not None else []})


@router.get("/puzzle/solution")
def puzzle_solution(id: str) -> JSONResponse:
    """A curated puzzle's solver line, so a FINISHED puzzle can be stepped through on the board.

    Reveal-on-demand: only fetched once a puzzle is resolved (a solve/Show-solution in the Solve
    trainer, or a post-run Storm review), so a live puzzle never carries its solution.
    `solution_uci`/`solution_san` start at the solver's first move (the setup move that reaches
    `solve_fen` is omitted). Unknown id (e.g. a "from your games" mistake puzzle) -> 404.
    """
    if not config.PUZZLES_ENABLED:
        return _disabled()
    puzzle = puzzles_mod.get_puzzle(id)
    if not puzzle:
        return JSONResponse({"error": "Unknown puzzle."}, status_code=404)
    moves = puzzle.get("moves", []) or []
    return JSONResponse({
        "solve_fen": puzzle.get("solve_fen") or puzzles_mod.position_fen(puzzle, 1),
        "solution_uci": moves[1:],
        "solution_san": puzzles_mod.solution_san(puzzle)[1:],
    })


@router.post("/puzzle/storm/summary")
def storm_summary() -> JSONResponse:
    """One AI-written recap of the just-finished run: the recurring weak themes across misses."""
    if not config.PUZZLES_ENABLED:
        return _disabled()
    if not ai.available():
        return JSONResponse(
            {"error": "The AI coach is unavailable (no `claude` CLI or local model)."},
            status_code=503,
        )
    run = puzzle_storm.get_run()
    if run is None or not run.log:
        return JSONResponse({"error": "No finished run to summarize."}, status_code=404)
    try:
        answer = ai_coach.summarize_storm_run(run.log)
    except ai.ChatError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)
    return JSONResponse({"answer": answer})


@router.post("/puzzle/storm/end")
def storm_end() -> JSONResponse:
    """Abandon the current run (leaving storm mode). Persists the highscore reached so far."""
    if not config.PUZZLES_ENABLED:
        return _disabled()
    run = puzzle_storm.get_run()
    if run is not None and not run.ended:
        state = puzzle_rating.load_state()
        # Fold the reached score into the highscore before dropping the run.
        if run.score > int(state.get("storm_high", 0) or 0):
            state["storm_high"] = run.score
        state["storm_best_combo"] = max(int(state.get("storm_best_combo", 0) or 0), run.best_combo)
        puzzle_rating.save_state(state)
    puzzle_storm.clear()
    return JSONResponse({"ended": True})
