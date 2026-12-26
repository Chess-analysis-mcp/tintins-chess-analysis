"""What the board is showing, and the reviews that run in the background.

The board polls `status()` while a review runs and meanwhile steps through the moves from a
client-side PGN replay (see frontend `openGame`). `server.core.reviews` does the reviewing and saving.

`token` orders every request for the screen, from the board or the terminal: the latest one wins. An
older review still finishes and is saved, but never changes the screen. Synced games and the rest of an
upload wait in one queue, which never asks for the screen.
"""
from __future__ import annotations

import logging
import queue
import threading
from functools import partial

from server.core import library, reviews
from server.core import session as session_mod
from server.core.game_analysis import UnsupportedGame

_lock = threading.Lock()
_queue = queue.Queue()
_scheduled = set()
_worker = None


def scheduled() -> set:
    with _lock:
        return _scheduled.copy()


def _work():
    """Do not touch the live board or depend on its navigation token."""
    while True:
        row = _queue.get()
        identity, side = row["library_id"], row["reviewed_side"]
        try:
            if not any(r["library_id"] == identity and r["state"] == "reviewed" and r["reviewed_side"] == side
                       for r in library.rows()):
                reviews.review(row["pgn"], side, saved=True)
        except Exception:
            logging.getLogger(__name__).exception("Game saved but background analysis failed")
        finally:
            with _lock:
                _scheduled.discard(identity)
            _queue.task_done()


def queue_reviews(rows):
    global _worker
    with _lock:
        for row in rows:
            identity = row["library_id"]
            if (row["state"] == "reviewed" or identity in _scheduled
                    or row.get("attempts", 0) >= library.MAX_ATTEMPTS):
                continue
            _scheduled.add(identity)
            _queue.put(row)
        if _scheduled and (_worker is None or not _worker.is_alive()):
            _worker = threading.Thread(target=_work, name="review-queue", daemon=True)
            _worker.start()
        return len(_scheduled)


_opening = ("", 0)  # the latest request for the screen: which page made it, and its number there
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
}


def status() -> dict:
    """Current job status: one of idle | pending | ready | error (+ error/game_id)."""
    with _lock:
        return dict(_state)


def _claim(opening: tuple[str, int] | None) -> int | None:
    """Take the screen for a game the board just opened; anything older loses it. None if the same
    page already asked for a later game: requests can arrive in the wrong order."""
    global _opening
    with _lock:
        if opening:
            if opening[0] == _opening[0] and opening[1] < _opening[1]:
                return None
            _opening = opening
        _state["token"] += 1
        _state.update(status="pending", error=None, retryable=True, game_id=None, done=0, total=0, eta_seconds=None)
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


def _fail(token: int, exc: Exception) -> None:
    """If the board is waiting, it shows the failed game now, so the previous one must not answer
    for it (its report, AI summary or chat). Otherwise a failed terminal review changes nothing."""
    with _lock:
        if token == _state["token"] and _state["status"] == "pending":
            _state.update(status="error", error=str(exc), retryable=not isinstance(exc, UnsupportedGame))
            session_mod.clear_session()


def review_now(pgn: str, player: str = "auto", **options):
    """Review a game for the terminal, wait for it and show it. `options` are those of
    `reviews.review`. The board keeps showing its own game until this one is ready."""
    with _lock:
        _state["token"] += 1
        token = _state["token"]
    try:
        sess = reviews.review(pgn, player, on_progress=partial(_progress, token), **options)
    except Exception as exc:
        _fail(token, exc)
        raise
    _show(token, sess)
    return sess


def _run(token: int, games: list[tuple[str, str]], saved: bool) -> None:
    """Show the first of these games that can be reviewed."""
    failure = None
    for pgn, player in games:
        try:
            sess = reviews.review(pgn, player, saved=saved, on_progress=partial(_progress, token))
        except Exception as exc:  # noqa: BLE001
            failure = failure or exc  # the board shows the first game
        else:
            return _show(token, sess)
    _fail(token, failure)


def start(pgn: str, player: str = "auto", *, saved: bool = False, rest: list[tuple[str, str]] = (),
          opening: tuple[str, int] | None = None) -> dict:
    """Open a game on the board. Returns the new status.

    A saved review is shown before this returns; otherwise it is reviewed in the background.
    `rest` is the rest of an upload, as (pgn, side): queued, and shown if the games before fail.
    `opening` is which page asks and the number of its request. If that is too late for the screen, all
    the games are queued.
    """
    token = _claim(opening)
    queue_reviews([{"library_id": library.key(p), "pgn": p, "reviewed_side": side, "state": "saved"}
                   for p, side in (rest if token else [(pgn, player), *rest])])
    if token is None:
        return status()
    sess = reviews.find(pgn, player, saved=saved)
    if sess is not None:
        _show(token, sess)
    else:
        threading.Thread(
            target=_run, args=(token, [(pgn, player), *rest], saved), name="chess-analyze", daemon=True
        ).start()
    return status()
