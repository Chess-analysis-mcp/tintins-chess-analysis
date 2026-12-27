"""Shared solve orchestration for the puzzle trainer.

The web routes (`routes_puzzles.py`) and the MCP tools (`mcp_server.py`) both drive puzzles through
this one module, so "everything the board does, a tool can do" — they mutate the *same*
`puzzle_session` singleton and apply Glicko exactly the same way. The routes wrap the returned dicts
in `JSONResponse`; the MCP tools return them straight to Claude Code. Keep the logic here HTTP-free
(plain dicts, no FastAPI) so both callers stay thin.

`next_puzzle` picks a puzzle and makes it the current one; `play` checks the solver's moves and names
the outcome; `score_attempt` is the only rule for whether an attempt moves the rating.
"""
from __future__ import annotations

import random
from typing import Optional

import chess

from .. import config
from . import lines
from . import puzzle_mistakes
from . import puzzle_rating
from . import puzzle_session
from . import puzzles as puzzles_mod


class NoPuzzle(Exception):
    """There is no puzzle to serve. The message is for the user."""


def next_puzzle(
    theme: Optional[str], difficulty: Optional[str], weakness: bool, source: str
) -> tuple[dict, dict, list[str]]:
    """Pick the next puzzle and make it the current one. Returns (puzzle, state, trained themes)."""
    state = puzzle_rating.load_state()
    # Now and then a tactic is swapped for one of the player's own mistakes (a Setting), unless they
    # are steering the difficulty of the tactics.
    swap = (
        source != "your_games"
        and config.PUZZLE_MISTAKE_INTERLEAVE
        and difficulty is None
        and random.random() < config.PUZZLE_MISTAKE_INTERLEAVE_PROB
    )
    if source == "your_games" or swap:
        has_engine = bool(config.find_stockfish())  # it checks the moves
        puzzle = puzzle_mistakes.next_mistake_puzzle(state) if has_engine else None
        if puzzle:
            puzzle_mistakes.mark_mistake_served(state, puzzle["key"])
            puzzle_rating.save_state(state)
            puzzle_session.set_current(puzzle)
            return puzzle, state, []
        if not swap:
            raise NoPuzzle(
                "No mistake puzzles yet - analyse some of your games first." if has_engine else
                "Mistake puzzles need the chess engine (Stockfish) to check your moves."
            )

    if weakness:
        themes = puzzles_mod.weakness_themes(state)
    else:
        themes = [t.strip() for t in (theme or "").split(",") if t.strip()]
    puzzle = puzzles_mod.next_puzzle(
        state["rating"],
        themes=themes,
        exclude=set(state.get("seen_ids", [])),
        seed=state.get("user_seed"),
        difficulty=difficulty,
    )
    if not puzzle:
        raise NoPuzzle("No puzzles available.")
    puzzle_rating.mark_seen(state, puzzle["id"])
    puzzle_rating.save_state(state)
    puzzle_session.set_current(puzzle)
    return puzzle, state, themes


def to_uci(fen: str, token: str) -> Optional[str]:
    """Normalise a move `token` (UCI like 'g1f3' or SAN like 'Nf3') to UCI, given the board `fen`.

    Returns the UCI string when the move is legal in that position, else None (illegal/unparseable).
    Lets the MCP tool accept either notation the way `get_engine_line` already does.
    """
    token = (token or "").strip()
    if not token:
        return None
    try:
        board = chess.Board(fen)
    except ValueError:
        return None
    # Try UCI first (the puzzle solution is stored in UCI, so this is the common path).
    try:
        mv = chess.Move.from_uci(token)
        if mv in board.legal_moves:
            return mv.uci()
    except ValueError:
        pass
    # Fall back to SAN ("Nf3", "exd5", "O-O", "e8=Q").
    try:
        return board.parse_san(token).uci()
    except ValueError:
        return None


def score_attempt(prog, *, score: float, hinted_or_given: bool) -> dict:
    """Apply one terminal outcome to the Glicko state at most once. Returns a rating summary.

    The single rule for whether an attempt is *rated*: the puzzle's RD is established
    (`< PUZZLE_MAX_RD`), no hints were used, and it wasn't a hint/give-up reveal. Marks `prog.scored`
    so a puzzle can move the rating only once.
    """
    puzzle = prog.puzzle
    state = puzzle_rating.load_state()
    rd_ok = float(puzzle.get("rd", 999)) < config.PUZZLE_MAX_RD
    rated = rd_ok and prog.hints_used == 0 and not hinted_or_given
    summary = puzzle_rating.record_result(
        state,
        puzzle_id=puzzle.get("id", ""),
        puzzle_rating=float(puzzle.get("rating", 1500)),
        puzzle_rd=float(puzzle.get("rd", 60)),
        themes=puzzle.get("themes", []),
        score=score,
        rated=rated,
    )
    puzzle_rating.save_state(state)
    prog.scored = True
    return summary


def play(prog, tokens: list[str]) -> dict:
    """Check the solver's move(s) on the current puzzle. The board sends one, the terminal may send more.

    A wrong move or a finished puzzle also gets an `outcome`: `failed` (they can still retry),
    `solved_after_miss`, `solved_with_hints` or `solved_first_try`. A miss outranks a hint.
    """
    if prog.puzzle.get("source") == "your_games":
        out = _play_mistake(prog, tokens[0])
    else:
        out = _play_line(prog, tokens)
    if "error" in out:
        return out
    if not out["correct"]:
        out.update(outcome="failed", can_retry=True)
    elif out["is_complete"]:
        out["outcome"] = ("solved_after_miss" if prog.failed
                          else "solved_with_hints" if prog.hints_used else "solved_first_try")
    return out


def _play_line(prog, tokens: list[str]) -> dict:
    """Play moves against a curated (Lichess) puzzle, with the forced replies in between, until a
    wrong move or the end of the line. The first wrong move costs the rating.

    Returns `{steps, correct, is_complete, rating, opponent_replies}`: a verdict per move, and the
    forced replies in SAN for narration. Never the expected move.
    """
    steps: list[dict] = []
    opponent_replies: list[str] = []
    rating_summary: Optional[dict] = None
    is_complete = False
    correct = True

    for token in tokens:
        fen = puzzles_mod.position_fen(prog.puzzle, prog.ply_index)
        uci = to_uci(fen, token)
        if uci is None:
            correct = False
            steps.append({"move": token, "correct": False, "error": "Illegal or unparseable move."})
        else:
            result = puzzles_mod.validate_step(prog.puzzle, prog.ply_index, uci)
            correct = result["correct"]
            prog.tried.append(
                {"uci": uci, "fen_before": fen, "correct": correct, "ply_index": prog.ply_index})
            steps.append({"move": uci, "correct": correct})

        if not correct:
            prog.attempts += 1
            if not prog.scored:
                prog.failed = True
                rating_summary = score_attempt(prog, score=0.0, hinted_or_given=False)
            break

        if result["is_complete"]:
            prog.finished = is_complete = True
            if not prog.scored:  # so no wrong move was played
                hinted = prog.hints_used > 0
                rating_summary = score_attempt(
                    prog, score=0.0 if hinted else 1.0, hinted_or_given=hinted)
            break

        # Correct with more to come: record the forced reply and skip past it.
        reply_uci = result["opponent_reply_uci"]
        reply_san = _reply_san(prog.puzzle, prog.ply_index + 1, reply_uci)
        if reply_san:
            opponent_replies.append(reply_san)
        steps[-1].update(opponent_reply_uci=reply_uci, opponent_reply_san=reply_san)
        prog.ply_index += 2

    return {
        "steps": steps,
        "correct": correct,
        "is_complete": is_complete,
        "rating": rating_summary,
        "opponent_replies": opponent_replies,
    }


def _play_mistake(prog, token: str) -> dict:
    """Validate one move for a 'from your games' mistake puzzle (eval-threshold, multi-solution).

    Accepts any move whose win% drop is under the game's inaccuracy threshold. UNRATED — never
    touches Glicko; records a spaced-repetition success/miss instead.
    """
    puzzle = prog.puzzle
    uci = to_uci(puzzle["fen"], token)
    if uci is None:
        return {"correct": False, "is_complete": False, "can_retry": True,
                "source": "your_games", "error": "Illegal or unparseable move."}

    result = lines.engine_line(puzzle["fen"], move=uci)
    move = result.get("move")
    if not move:
        return {"correct": False, "is_complete": False, "can_retry": True,
                "source": "your_games", "error": "Illegal move."}
    swing = float(move.get("win_swing", 99.0))
    accept = float(puzzle.get("accept_swing", 5.0))
    solved = swing < accept
    prog.tried.append({"uci": uci, "fen_before": puzzle["fen"], "correct": solved, "ply_index": 1})

    if solved:
        prog.finished = True
        if not prog.scored:
            state = puzzle_rating.load_state()
            puzzle_mistakes.record_practice_result(state, puzzle["key"], solved=True)
            puzzle_rating.save_state(state)
            prog.scored = True
        return {
            "correct": True, "is_complete": True, "source": "your_games",
            "win_swing": round(swing, 1), "better_move_san": move.get("better_move_san"),
            "is_engine_best": move.get("is_engine_best"),
        }

    prog.attempts += 1
    prog.failed = True
    return {
        "correct": False, "is_complete": False, "source": "your_games",
        "win_swing": round(swing, 1),
        "refutation_san": move.get("refutation_line_san", []),
        "refutation_uci": move.get("refutation_line_uci", []),
    }


def _reply_san(puzzle: dict, ply_index: int, reply_uci: Optional[str]) -> Optional[str]:
    """SAN of the forced opponent reply at `ply_index`, for narration. Best-effort -> None."""
    if not reply_uci:
        return None
    try:
        board = chess.Board(puzzle["fen"])
        for m in puzzle.get("moves", [])[:ply_index]:
            board.push_uci(m)
        return board.san(chess.Move.from_uci(reply_uci))
    except (ValueError, KeyError):
        return None
