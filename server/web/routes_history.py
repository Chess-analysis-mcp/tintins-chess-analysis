"""History + game-import + background-analysis routes for the web board.

Powers the board's third column: list previously-analysed local games (`/api/history`), browse a
Lichess user's recent games (`/api/lichess/games`), and reopen any of them by kicking off a
background analysis (`/api/analyze` + `/api/analysis-status`). Sync `def` handlers like
routes_board — they're light (history is a file read; lichess is a short HTTP call; analyze just
spawns a thread).
"""
from __future__ import annotations

import sqlite3
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from server import config
from server.core import chesscom
from server.core import history, identity, library
from server.core import lichess
from server.core import multipgn
from server.web import jobs

router = APIRouter()


class AnalyzeBody(BaseModel):
    source: Literal["chesscom", "lichess", "pgn"] = "pgn"
    saved: bool = False
    pgn: str
    player: str = "auto"
    opening: tuple[str, int] | None = None  # the page that asks, and the number of its request


class SyncBody(BaseModel):
    username: str = ""  # blank -> the configured chess.com handle
    max: int = 0  # how many recent games to check; 0 -> config.CHESSCOM_SYNC_MAX (both sites)


class AnalyzeBatchBody(BaseModel):
    pgn: str
    player: str = "auto"
    username: str = ""  # the uploader's handle; blank -> auto-detect (handle common to all games)
    opening: tuple[str, int] | None = None  # as in AnalyzeBody


def _side_for(headers: dict, self_handle: str | None, player: str) -> str:
    """Which side to review for one game: the uploader's handle if present, else the chosen
    player, else auto-detect from configured handles."""
    if self_handle:
        sh = self_handle.strip().lower()
        if (headers.get("White") or "").strip().lower() == sh:
            return "white"
        if (headers.get("Black") or "").strip().lower() == sh:
            return "black"
    if (player or "").lower() in ("white", "black"):
        return player.lower()
    return identity.resolve_player(headers, "auto")


@router.get("/history")
def get_history() -> dict:
    """Completed reviews plus saved games waiting for the engine."""
    active = jobs.scheduled()
    rows = library.rows()
    for row in rows:
        if row["state"] != "reviewed" and row["library_id"] in active:
            row["state"] = "queued"
    return {"player_id": identity.my_player_id(), "games": rows, "pending": len(active)}


@router.get("/insights")
def get_insights(days: int = 0) -> dict:
    """Cross-game insights for the configured user within a time window (days=0 -> all time)."""
    try:
        return history.insights(days if days > 0 else None)
    except Exception as exc:  # pragma: no cover - insights must never break the board
        return {"games": 0, "error": str(exc)}


@router.get("/lichess/games")
def get_lichess_games(username: str = "", max: int = config.LICHESS_DEFAULT_MAX, perf: str = "") -> JSONResponse:
    """Recent Lichess games (newest first) for `username` (blank -> configured CHESS_USERNAME)."""
    try:
        games = lichess.fetch_user_games(username, max=max, perf=perf or None)
    except lichess.LichessError as exc:
        return JSONResponse({"error": str(exc)}, status_code=502)
    return JSONResponse({"count": len(games), "games": [g.to_dict() for g in games]})


@router.get("/chesscom/games")
def get_chesscom_games(username: str = "", max: int = config.LICHESS_DEFAULT_MAX) -> JSONResponse:
    """Recent Chess.com games (newest first) for `username` (blank -> configured handle)."""
    try:
        games = chesscom.fetch_user_games(username, max=max)
    except chesscom.ChesscomError as exc:
        return JSONResponse({"error": str(exc)}, status_code=502)
    return JSONResponse({"count": len(games), "games": [g.to_dict() for g in games]})


def _sync(source: str, body: SyncBody | None) -> JSONResponse:
    """Import the linked account only. Arbitrary username searches are read-only."""
    linked = config.CHESSCOM_USERNAME if source == "chesscom" else config.LICHESS_USERNAME
    username = (linked or "").strip()
    if not username or (body and body.username and body.username.strip().casefold() != username.casefold()):
        return JSONResponse({"error": "Choose your own account in Settings before syncing."}, status_code=400)
    if not config.HISTORY_ENABLED:
        return JSONResponse({"error": "Game history is disabled."}, status_code=409)
    amount = body.max if body and body.max > 0 else config.CHESSCOM_SYNC_MAX
    remote = chesscom if source == "chesscom" else lichess
    try:
        games = remote.fetch_user_games(username, max=amount)
    except (chesscom.ChesscomError, lichess.LichessError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=502)

    games = [g for g in games if library.is_standard(g.pgn)]
    try:
        new = library.ingest([(g.pgn, g.url, "auto") for g in games], source, username)
    except (sqlite3.Error, OSError):
        return JSONResponse({"error": "New games can't be saved: the library file is damaged or in use "
                                      f"({library.path()})."}, status_code=503)
    rows = library.rows()
    # Resume unfinished work on a later sync, including after closing the app mid-batch.
    remaining = jobs.queue_reviews([r for r in rows if r["source"] == source])
    indexed = {r["library_id"]: r for r in rows}
    response = []
    for g in games:
        local = indexed.get(library.key(g.pgn)) or indexed.get(library.link_key(g.url))
        game = g.to_dict()
        if local:
            game.update(state=local["state"], accuracy=local["accuracy"], pgn=local["pgn"])
        response.append(game)
    return JSONResponse({"new_games": len(new), "total_checked": len(games),
                         "pending": remaining, "games": response})


@router.post("/sync/chesscom")
def post_sync_chesscom(body: SyncBody | None = None) -> JSONResponse:
    return _sync("chesscom", body)


@router.post("/sync/lichess")
def post_sync_lichess(body: SyncBody | None = None) -> JSONResponse:
    return _sync("lichess", body)


@router.post("/analyze")
def post_analyze(body: AnalyzeBody) -> JSONResponse:
    """Start a background analysis of `pgn` (reviewing `player`); returns immediately as pending."""
    if not (body.pgn or "").strip():
        return JSONResponse({"error": "No PGN provided."}, status_code=400)
    library.save([(body.pgn, "", body.player or "auto")], body.source)
    return JSONResponse(jobs.start(body.pgn, player=body.player or "auto", saved=body.saved, opening=body.opening))


@router.post("/analyze-batch")
def post_analyze_batch(body: AnalyzeBatchBody) -> JSONResponse:
    """Save every game of a PGN file (e.g. a Chess.com export), open the first and queue the rest.
    Returns the board's status and the first game."""
    games = multipgn.split_pgn(body.pgn or "")
    if not games:
        return JSONResponse({"error": "No valid games found in that PGN."}, status_code=400)

    prefer = [config.USERNAME] + [a for _, a in config.USERNAME_ALIASES]
    self_handle = (body.username or "").strip() or multipgn.detect_self_handle(games, prefer=prefer)
    platform = identity.platform_of(multipgn.headers_of(games[0]))
    sides = [_side_for(multipgn.headers_of(g), self_handle, body.player) for g in games]

    if self_handle and config.HISTORY_ENABLED:
        try:
            identity.ensure_self_alias(self_handle, platform)  # before any of the games is recorded
        except Exception:  # noqa: BLE001 - a full disk must not stop the upload
            pass
    library.save([(pgn, "", side) for pgn, side in zip(games, sides)], "pgn")
    # A reimport keeps the review it has, whatever its depth.
    status = jobs.start(games[0], sides[0], saved=True, rest=list(zip(games, sides))[1:],
                        opening=body.opening)
    return JSONResponse({**status, "first_pgn": games[0], "first_side": sides[0]})


@router.get("/analysis-status")
def get_analysis_status() -> dict:
    """Poll target while a background analysis runs: idle | pending | ready | error."""
    return jobs.status()
