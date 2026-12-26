"""Background full-game analysis for the web board.

The board lets a user reopen a past game (local history) or a fetched Lichess game. Analysis is
the slow part (~20-45s engine sweep), so we run it in a daemon thread and expose a tiny status
machine the frontend polls — meanwhile the board navigates the moves from a client-side PGN replay
(see frontend `openGame`). When the job finishes it populates the SAME singleton `ReviewSession`
the MCP tools use, so `/api/session` and `/api/timeline` then serve the real analysis.

Single-user, single-engine-pool tool ⇒ at most one analysis at a time. A monotonically increasing
`token` gives superseding semantics: if a newer open arrives, the older thread's result is dropped
rather than clobbering the session. Mirrors `mcp_server.analyze_game` (set_session + record_game),
minus the browser-open (the board is already open).
"""
from __future__ import annotations

import threading
import time
import logging
import queue

from server import config
from server.core import analysis_cache
from server.core import history, library
from server.core import session as session_mod
from server.core.game_analysis import UnsupportedGame
from server.core.game_analysis import analyze_game as _analyze_game

_lock = threading.Lock()
_sync_queue = queue.Queue()
_scheduled = set()
_worker = None
_game_locks = [threading.Lock() for _ in range(64)]
_sweeps: dict = {}  # library key -> progress of a background review, for a board waiting on it


def _game_lock(pgn):
    return _game_locks[hash(library.key(pgn)) % len(_game_locks)]


def _eta(started: float, done: int, total: int) -> float | None:
    """Projected seconds left. None until two positions are done: the engine warms up on the first."""
    if done < 2 or total <= done:
        return None
    return (time.monotonic() - started) / done * (total - done)


def _record(sess) -> None:
    """Add a finished review to history. Best-effort: a full disk must not hide the review."""
    if not config.HISTORY_ENABLED:
        return
    try:
        history.record_game(sess)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("Couldn't record a review in history")


def _mark_failed(pgn) -> None:
    try:
        library.mark(library.key(pgn), "failed")
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("Unable to record import status")


def scheduled() -> set:
    with _lock:
        return _scheduled.copy()


def _sync_worker():
    """Do not touch the live board or depend on its navigation token."""
    while True:
        row = _sync_queue.get()
        identity = row["library_id"]
        try:
            pgn, side = row["pgn"], row["reviewed_side"]
            with _game_lock(pgn):
                if any(r["library_id"] == identity and r["state"] == "reviewed" for r in library.rows()):
                    continue
                session = analysis_cache.load(pgn, side, saved=True)
                if session is None:
                    started = time.monotonic()

                    def progress(done, total):
                        _sweeps[identity] = dict(
                            done=done, total=total, eta_seconds=_eta(started, done, total))

                    session = _analyze_game(pgn, player=side, on_progress=progress)
                    analysis_cache.store(session)
                _record(session)
        except Exception:
            logging.getLogger(__name__).exception("Game saved but background analysis failed")
            _mark_failed(row["pgn"])
        finally:
            _sweeps.pop(identity, None)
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


def _set(**kw) -> None:
    with _lock:
        _state.update(kw)


def status() -> dict:
    """Current job status: one of idle | pending | ready | error (+ error/game_id)."""
    with _lock:
        return dict(_state)


def _run(pgn: str, player: str, token: int, saved: bool = False) -> None:
    started = time.monotonic()

    def _progress(done: int, total: int) -> None:
        with _lock:
            if token == _state["token"]:  # ignore reports from a superseded job
                _state.update(done=done, total=total, eta_seconds=_eta(started, done, total))

    try:
        lock = _game_lock(pgn)
        # Sync may be reviewing this very game. Show its progress instead of a stalled bar.
        while not lock.acquire(timeout=0.25):
            with _lock:
                if token != _state["token"]:
                    return  # superseded while waiting
                _state.update(_sweeps.get(library.key(pgn), {}))
        try:
            started = time.monotonic()
            # A background import may have just finished this very game.
            sess = analysis_cache.load(pgn, player, saved=saved)
            if sess is None:
                sess = _analyze_game(pgn, player=player, on_progress=_progress)
                analysis_cache.store(sess)
                _record(sess)
            else:
                _record_if_missing(sess)
        finally:
            lock.release()
    except Exception as exc:  # analysis failed — surface a friendly message, never crash the server
        _mark_failed(pgn)
        with _lock:
            if token == _state["token"]:  # ignore if a newer job superseded us
                _state.update(
                    status="error", error=str(exc), retryable=not isinstance(exc, UnsupportedGame))
                # The board shows the failed game now, so the previous one must not answer for it
                # (its report, AI summary or chat).
                session_mod.clear_session()
        return
    with _lock:
        if token != _state["token"]:
            return  # superseded; drop this result
        session_mod.set_session(sess)
    with _lock:
        if token == _state["token"]:
            _state.update(status="ready", error=None)


def start(pgn: str, player: str = "auto", *, saved: bool = False) -> dict:
    """Kick off a background analysis, superseding any in-flight one. Returns the new status.

    If this exact game+side was analysed before (disk cache hit), the stored session is loaded
    synchronously and the job lands on ``ready`` immediately — no engine sweep, no polling wait.
    """
    cached = analysis_cache.load(pgn, player, saved=saved)
    with _lock:
        _state["token"] += 1
        token = _state["token"]
        _state.update(
            status="pending", error=None, retryable=True, game_id=None, done=0, total=0, eta_seconds=None,
            total_games=1, done_games=0, current_game=1,
        )
        if cached is not None:
            # Already analysed — show it right away.
            session_mod.set_session(cached)
            _state.update(status="ready", done_games=1)
            result = dict(_state)
    if cached is not None:
        _record_if_missing(cached)
        return result
    threading.Thread(
        target=_run, args=(pgn, player, token, saved), name="chess-analyze", daemon=True
    ).start()
    return status()


def _record_if_missing(sess) -> None:
    """Record a cache-hit game that history lacks (history wiped or disabled when it was analysed,
    so the cache outlived it). Otherwise it never reappears in "My games", and Chess.com sync, which
    dedupes against history, re-finds it as "new" and re-opens it on every launch."""
    if not config.HISTORY_ENABLED:
        return
    try:
        if not history.has_record(sess):
            history.record_game(sess)
    except Exception:  # pragma: no cover - history is best-effort
        pass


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
        started = time.monotonic()

        def _progress(done: int, total: int, _started=started) -> None:
            with _lock:
                if token == _state["token"]:
                    _state.update(done=done, total=total, eta_seconds=_eta(_started, done, total))

        sess = analysis_cache.load(pgn, side, saved=True)  # a reimport retains the original depth
        was_cached = sess is not None
        if sess is None:
            try:
                sess = _analyze_game(pgn, player=side, on_progress=_progress)
            except Exception as exc:  # skip a bad game, keep going, remember the last error
                _mark_failed(pgn)
                retryable = retryable or not isinstance(exc, UnsupportedGame)
                with _lock:
                    if token == _state["token"]:
                        _state.update(error=str(exc))
                continue
            analysis_cache.store(sess)  # cache the fresh sweep for next time
        with _lock:
            if token != _state["token"]:
                return
            if not first_set:
                session_mod.set_session(sess)  # show the first analysed game on the board
                first_set = True
        # A cache hit is normally already in history (recorded on its first analysis); re-recording
        # it would append a duplicate line to games.jsonl on every re-sync/re-upload, so only record
        # it if history lacks it. Matches the single-game `start()` path.
        if was_cached:
            _record_if_missing(sess)
        else:
            _record(sess)
        with _lock:
            if token == _state["token"]:
                _state.update(done_games=i + 1)

    with _lock:
        if token == _state["token"]:
            if first_set:
                _state.update(status="ready")
            else:  # every game failed: "ready" would show whatever game was open before
                _state.update(status="error", retryable=retryable,
                              error=_state.get("error") or "No game could be analysed.")
                session_mod.clear_session()


def start_batch(
    games: list[str], sides: list[str], *, self_handle: str | None = None,
    platform: str | None = None,
) -> dict:
    """Kick off a sequential background analysis of several games, superseding any in-flight job."""
    with _lock:
        _state["token"] += 1
        token = _state["token"]
        _state.update(
            status="pending", error=None, retryable=True, game_id=None, done=0, total=0, eta_seconds=None,
            total_games=len(games), done_games=0, current_game=1,
        )
    threading.Thread(
        target=_run_batch, args=(games, sides, self_handle, platform, token),
        name="chess-analyze-batch", daemon=True,
    ).start()
    return status()
