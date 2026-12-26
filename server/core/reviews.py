"""The one way to review a game, for the terminal, the board, sync and the scripts.

`review` returns the saved review or runs the engine, then saves the result and records it in
history. Showing it on the board is the caller's business (`server.web.jobs`).
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from typing import Callable, Optional

from server import config
from server.core import analysis_cache, engine, game_analysis, history, library
from server.core.session import ReviewSession

_log = logging.getLogger(__name__)
_locks: dict = {}  # library key -> lock
_sweeps: dict = {}  # library key -> latest progress of the engine run, for others waiting on it

Progress = Callable[[int, int, Optional[float]], None]  # positions done, total, seconds left


def review(
    pgn: str,
    player: str = "auto",
    *,
    elo: Optional[int] = None,
    sensitivity: Optional[str] = None,
    saved: bool = False,
    fresh: bool = False,
    on_progress: Optional[Progress] = None,
) -> ReviewSession:
    """Review a game, one caller at a time per game. Raises if it can't be reviewed.

    With `elo` or `sensitivity` it is a trial review: never saved, but a game with no review yet
    also gets a normal one. `saved` accepts a saved review made with older settings, `fresh` runs
    the engine again. While someone else reviews this game, `on_progress` gets their progress.
    """
    trial = elo is not None or bool(sensitivity)
    with _turn(pgn, on_progress):
        if fresh:
            engine.forget()
        # The engine remembers every position, so a trial straight after the normal review is quick.
        sess = None if fresh and not trial else find(pgn, player, saved=saved or trial)
        if sess is None:
            try:
                sess = _sweep(pgn, player, on_progress)
            except Exception:
                with _best_effort():
                    library.mark(library.key(pgn), "failed")
                raise
            analysis_cache.store(sess)
            _record(sess)
        if trial:
            sess = _sweep(pgn, player, on_progress, elo=elo, sensitivity=sensitivity)
        return sess


def find(pgn: str, player: str = "auto", *, saved: bool = False) -> Optional[ReviewSession]:
    """The saved review, or None. Never waits or runs the engine.

    History can lack a saved review (wiped, or off at the time). Without its record the game would
    be missing from My games and sync would find it as new again and again, so add it.
    """
    sess = analysis_cache.load(pgn, player, saved=saved)
    if sess is not None:
        _record(sess, only_if_missing=True)
    return sess


@contextmanager
def _turn(pgn: str, on_progress: Optional[Progress]):
    key = library.key(pgn)
    lock = _locks.setdefault(key, threading.Lock())
    while not lock.acquire(timeout=0.25):
        progress = _sweeps.get(key)
        if on_progress and progress:
            on_progress(*progress)
    try:
        yield
    finally:
        lock.release()


def _sweep(pgn: str, player: str, on_progress: Optional[Progress], **level) -> ReviewSession:
    key, started = library.key(pgn), time.monotonic()

    def report(done: int, total: int) -> None:
        # No estimate until two positions are done: the engine warms up on the first.
        eta = (time.monotonic() - started) / done * (total - done) if 2 <= done < total else None
        _sweeps[key] = (done, total, eta)
        if on_progress:
            on_progress(done, total, eta)

    try:
        return game_analysis.analyze_game(pgn, player, on_progress=report, **level)
    finally:
        _sweeps.pop(key, None)


def _record(sess: ReviewSession, *, only_if_missing: bool = False) -> None:
    if config.HISTORY_ENABLED:
        with _best_effort():
            if not (only_if_missing and history.has_record(sess)):
                history.record_game(sess)


@contextmanager
def _best_effort():
    """A full disk or a damaged file must not hide the review."""
    try:
        yield
    except Exception:  # noqa: BLE001
        _log.exception("Couldn't save to history or the game library")
