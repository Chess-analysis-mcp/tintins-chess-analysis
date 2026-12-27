"""Stockfish engine pool with reproducible, cached, fixed-depth analysis.

Design notes:
- Engine processes are *reused*, never spawned per call (a bounded pool guarded by a
  lock). Spawning Stockfish per request is the main performance trap.
- Analysis is at fixed depth so results are reproducible, and cached by
  (fen, depth, multipv) so repeat calls are free and deterministic.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from queue import Queue

import chess
import chess.engine

from server import config
from server.core.evaluation import win_percent_from_score


# The eval cache lives for the whole (up to 24h) server session and gains an entry per position,
# depth and multipv the board explores, so bound it. Oldest entries go first (dicts keep order).
_CACHE_MAX = 50_000


@dataclass
class EngineLine:
    """One principal variation from the engine, side-to-move relative."""

    cp: int | None  # centipawns (None if mate)
    mate: int | None  # mate-in-N (None if cp)
    pv_uci: list[str] = field(default_factory=list)

    @property
    def win_percent(self) -> float:
        return win_percent_from_score(self.cp, self.mate)


@dataclass
class AnalysisResult:
    """Result of analysing one FEN. lines[0] is the best line."""

    fen: str
    depth: int
    lines: list[EngineLine]

    @property
    def best(self) -> EngineLine:
        return self.lines[0]


class _EnginePool:
    """A tiny bounded pool of reusable SimpleEngine processes."""

    def __init__(self) -> None:
        self._pool: Queue[chess.engine.SimpleEngine] = Queue()
        self._lock = threading.Lock()
        self._started = False
        self.name: str | None = None
        self._cache: dict[tuple[str, int, int, bool], AnalysisResult] = {}

    def _spawn_one(self) -> chess.engine.SimpleEngine:
        """Start and configure one Stockfish process."""
        try:
            eng = chess.engine.SimpleEngine.popen_uci(config.STOCKFISH_PATH)
        except FileNotFoundError as exc:
            raise RuntimeError(config.stockfish_install_hint()) from exc
        eng.configure({"Threads": config.ENGINE_THREADS, "Hash": config.ENGINE_HASH_MB})
        self.name = eng.id.get("name")
        return eng

    def _ensure_started(self) -> None:
        if self._started:
            return
        with self._lock:
            if self._started:
                return
            for _ in range(max(1, config.ENGINE_POOL_SIZE)):
                self._pool.put(self._spawn_one())
            self._started = True

    def analyse(
        self,
        fen: str,
        *,
        depth: int = config.DEFAULT_DEPTH,
        multipv: int = 1,
        chess960: bool = False,
    ) -> AnalysisResult:
        multipv = max(1, multipv)
        # Normalise FEN for stable cache keys (en passant / move counters matter to
        # the engine, so keep the full FEN as-is).
        key = (fen, depth, multipv, chess960)
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        self._ensure_started()
        board = chess.Board(fen, chess960=chess960)
        # A pooled engine whose process has died (crash, OOM, a stray `pkill stockfish`)
        # raises EngineTerminatedError on use. If we just put it back, it poisons every
        # later call. So on an engine-level failure we discard the broken process, spawn a
        # fresh one, and retry once — the pool self-heals instead of getting stuck.
        # Retry enough times to cycle past every engine in the pool, in case more than one
        # process died at once (e.g. the whole pool was killed).
        last_exc: chess.engine.EngineError | None = None
        for attempt in range(max(1, config.ENGINE_POOL_SIZE) + 1):
            eng = self._pool.get()
            try:
                infos = eng.analyse(
                    board, chess.engine.Limit(depth=depth), multipv=multipv,
                    game=getattr(_REVIEW, "game", None),
                )
            except chess.engine.EngineError as exc:
                last_exc = exc
                try:
                    eng.quit()  # best-effort; the process is likely already gone
                except chess.engine.EngineError:
                    pass
                self._pool.put(self._spawn_one())  # replace, keep the pool size constant
                continue
            try:
                if isinstance(infos, dict):  # multipv=1 may return a single dict
                    infos = [infos]
                lines: list[EngineLine] = []
                for info in infos:
                    score = info["score"].pov(board.turn)  # side-to-move relative
                    lines.append(
                        EngineLine(
                            cp=score.score(),  # None if mate
                            mate=score.mate(),  # None if cp
                            pv_uci=[m.uci() for m in info.get("pv", [])],
                        )
                    )
                result = AnalysisResult(fen=fen, depth=depth, lines=lines)
            finally:
                self._pool.put(eng)
            self._cache[key] = result
            if len(self._cache) > _CACHE_MAX:
                for old_key in list(self._cache)[: _CACHE_MAX // 10]:
                    self._cache.pop(old_key, None)
            return result

        raise RuntimeError(f"Stockfish engine failed: {last_exc}") from last_exc

    def shutdown(self) -> None:
        with self._lock:
            while not self._pool.empty():
                eng = self._pool.get()
                try:
                    eng.quit()
                except chess.engine.EngineError:
                    pass
            self._started = False


# Process-wide singleton pool.
_POOL = _EnginePool()
_REVIEW = threading.local()


def new_game() -> None:
    """Tell UCI to start a new game instead of inheriting the last game's search."""
    _REVIEW.game = object()


def engine_name() -> str | None:
    return _POOL.name


def analyse(
    fen: str, *, depth: int = config.DEFAULT_DEPTH, multipv: int = 1, chess960: bool = False
) -> AnalysisResult:
    """Analyse a FEN at fixed depth. Cached and reproducible."""
    return _POOL.analyse(fen, depth=depth, multipv=multipv, chess960=chess960)


def shutdown() -> None:
    """Quit all engine processes. Call on server shutdown."""
    _POOL.shutdown()


def forget() -> None:
    """Drop cached evals, so the next review really runs the engine."""
    with _POOL._lock:
        _POOL._cache.clear()


def restart() -> None:
    """Quit engines and drop cached evals so the next analyse() respawns with the current
    config.STOCKFISH_PATH. Used when the engine path is changed at runtime via Settings."""
    forget()
    _POOL.shutdown()
