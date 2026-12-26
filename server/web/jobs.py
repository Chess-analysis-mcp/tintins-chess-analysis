"""What the board is showing, and the reviews that run in the background.

The board polls `status()` while a review runs and meanwhile steps through the moves from a
client-side PGN replay (see frontend `openGame`). `server.core.reviews` does the reviewing and saving.

`token` orders every request for the screen, from the board or the terminal: the latest one wins. An
older review still finishes and is saved, but never changes the screen. Sync never asks for the screen.
"""
from __future__ import annotations

import logging
import queue
import threading
from functools import partial

from server import config
from server.core import history, library, reviews
from server.core import session as session_mod
from server.core.game_analysis import UnsupportedGame

_lock = threading.Lock()
_sync_queue = queue.Queue()
_scheduled = set()
_worker = None


def scheduled() -> set:
    with _lock:
        return _scheduled.copy()


def _sync_worker():
    """Do not touch the live board or depend on its navigation token."""
    while True:
        row = _sync_queue.get()
        identity = row["library_id"]
        try:
            if not any(r["library_id"] == identity and r["state"] == "reviewed" for r in library.rows()):
                reviews.review(row["pgn"], row["reviewed_side"], saved=True)
        except Exception:
            logging.getLogger(__name__).exception("Game saved but background analysis failed")
        finally:
            with _lock:
                _scheduled.discard(identity)
            _sync_queue.task_done()


def queue_reviews(rows):
    global _worker
    with _lock:
        for row in rows:
            identity = row["library_id"]
            if (row["state"] == "reviewed" or identity in _scheduled
                    or row.get("attempts", 0) >= library.MAX_ATTEMPTS):
                continue
            _scheduled.add(identity)
            _sync_queue.put(row)
        if _scheduled and (_worker is None or not _worker.is_alive()):
            _worker = threading.Thread(target=_sync_worker, name="library-sync", daemon=True)
            _worker.start()
        return len(_scheduled)


_state: dict = {
    "status": "idle",
    "error": None,
    "retryable": True,  # False when this game can never be reviewed
    "game_id": None,
    "token": 0,
    # Progress of the in-flight sweep (one fixed-depth engine call per ply ⇒ roughly linear):
    "done": 0,  # positions evaluated so far
    "total": 0,  # positions to evaluate (plies + 1); 0 until the first report
    "eta_seconds": None,  # projected time remaining, once we have a stable per-ply rate
    # Batch (multi-game upload) progress; total_games == 1 for a normal single-game open.
    "total_games": 1,  # games in the current job
    "done_games": 0,  # games fully analysed + recorded so far
    "current_game": 1,  # 1-based index of the game being analysed now
}


def status() -> dict:
    """Current job status: one of idle | pending | ready | error (+ error/game_id)."""
    with _lock:
        return dict(_state)


def _claim(total_games: int = 1) -> int:
    """Take the screen for a game the board just opened; anything older loses it."""
    with _lock:
        _state["token"] += 1
        _state.update(
            status="pending", error=None, retryable=True, game_id=None, done=0, total=0, eta_seconds=None,
            total_games=total_games, done_games=0, current_game=1,
        )
        return _state["token"]


def _progress(token: int, done: int, total: int, eta: float | None) -> None:
    with _lock:
        if token == _state["token"]:
            _state.update(done=done, total=total, eta_seconds=eta)


def _show(token: int, sess) -> None:
    with _lock:
        if token == _state["token"]:
            session_mod.set_session(sess)
            _state.update(status="ready", error=None)


def _fail(token: int, message: str, retryable: bool) -> None:
    """If the board is waiting, it shows the failed game now, so the previous one must not answer
    for it (its report, AI summary or chat). Otherwise a failed terminal review changes nothing."""
    with _lock:
        if token == _state["token"] and _state["status"] == "pending":
            _state.update(status="error", error=message, retryable=retryable)
            session_mod.clear_session()


def review_now(pgn: str, player: str = "auto", **options):
    """Review a game for the terminal, wait for it and show it. `options` are those of
    `reviews.review`. The board keeps showing its own game until this one is ready."""
    with _lock:
        _state["token"] += 1
        token = _state["token"]
    return _review(token, pgn, player, **options)


def _review(token: int, pgn: str, player: str, **options):
    try:
        sess = reviews.review(pgn, player, on_progress=partial(_progress, token), **options)
    except Exception as exc:
        _fail(token, str(exc), not isinstance(exc, UnsupportedGame))
        raise
    _show(token, sess)
    return sess


def _run(token: int, pgn: str, player: str, saved: bool) -> None:
    try:
        _review(token, pgn, player, saved=saved)
    except Exception:  # noqa: BLE001 - `_fail` has told the board
        pass


def start(pgn: str, player: str = "auto", *, saved: bool = False) -> dict:
    """Open a game on the board. Returns the new status.

    A saved review is shown before this returns; otherwise it is reviewed in the background.
    """
    token = _claim()
    sess = reviews.find(pgn, player, saved=saved)
    if sess is not None:
        _show(token, sess)
    else:
        threading.Thread(
            target=_run, args=(token, pgn, player, saved), name="chess-analyze", daemon=True
        ).start()
    return status()


def _run_batch(
    games: list[str], sides: list[str], self_handle: str | None,
    platform: str | None, token: int,
) -> None:
    """Analyse a list of games sequentially (one engine pool), recording each to history so the
    whole upload lands in "My games". The board is switched to the first game that analyses, so the
    user has something live to step through while the rest run."""
    if self_handle and config.HISTORY_ENABLED:
        try:
            history.ensure_self_alias(self_handle, platform)  # fold the uploader's handle into "me"
        except Exception:  # pragma: no cover - identity write must never break the batch
            pass

    first_set = False
    retryable = False
    for i, (pgn, side) in enumerate(zip(games, sides)):
        with _lock:
            if token != _state["token"]:
                return  # superseded by a newer open
            _state.update(current_game=i + 1, done=0, total=0, eta_seconds=None)
        try:  # a reimport keeps the review it has, whatever its depth
            sess = reviews.review(pgn, side, saved=True, on_progress=partial(_progress, token))
        except Exception as exc:  # skip a bad game, keep going, remember the last error
            retryable = retryable or not isinstance(exc, UnsupportedGame)
            with _lock:
                if token == _state["token"]:
                    _state.update(error=str(exc))
            continue
        with _lock:
            if token != _state["token"]:
                return
            if not first_set:
                session_mod.set_session(sess)  # show the first analysed game on the board
                first_set = True
            _state.update(done_games=i + 1)

    if first_set:
        with _lock:
            if token == _state["token"]:
                _state.update(status="ready")
    else:  # every game failed: "ready" would show whatever game was open before
        _fail(token, status()["error"] or "No game could be analysed.", retryable)


def start_batch(
    games: list[str], sides: list[str], *, self_handle: str | None = None,
    platform: str | None = None,
) -> dict:
    """Kick off a sequential background analysis of several games, superseding any in-flight job."""
    token = _claim(len(games))
    threading.Thread(
        target=_run_batch, args=(games, sides, self_handle, platform, token),
        name="chess-analyze-batch", daemon=True,
    ).start()
    return status()
