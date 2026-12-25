"""Durable imports are separate from completed analyses and the active board.

One row per game. Its PGN is written before analysis is scheduled. History still
owns the scores, so a failed import or an interrupted review cannot erase one.
"""
from __future__ import annotations

import hashlib
import functools
import io
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from urllib.parse import urlsplit

import chess.pgn

from server import config
from . import history, multipgn
from .evaluation import classify_speed


def link_key(value: str | None) -> str:
    """Map numeric or UUID Chess.com links and Lichess player links to game IDs."""
    try:
        url = urlsplit((value or "").strip())
        host = (url.hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""
    if host == "chess.com":
        match = re.fullmatch(r"/(?:game/(live|daily)|live/game|daily/game)/([a-zA-Z0-9-]+)/?", url.path)
        if match:
            mode = "daily" if "daily" in url.path else "live"
            return "chesscom:" + mode + ":" + match[2].lower()
    if host == "lichess.org":
        match = re.fullmatch(r"/([a-zA-Z0-9]{8})(?:[a-zA-Z0-9]{4})?(?:/(?:white|black))?/?", url.path)
        if match:
            return "lichess:" + match[1]
    return ""


@functools.lru_cache(maxsize=2048)
def key(pgn: str) -> str:
    headers = multipgn.headers_of(pgn)
    for name in ("Link", "Site"):
        direct = link_key(headers.get(name))
        if direct:
            return direct
    # PGNs without permanent links may vary in comments or whitespace.
    game = chess.pgn.read_game(io.StringIO(pgn))
    fields = [headers.get(k, "").strip().casefold() for k in ("White", "Black", "FEN")]
    fields.append(history._played_at(headers))
    if game is not None and game.next():
        fields.extend(m.uci() for m in game.mainline_moves())
    else:
        fields.append(pgn.strip())
    return "pgn:" + hashlib.sha256("\n".join(fields).encode()).hexdigest()


def _connection():
    os.makedirs(config.DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(os.path.join(config.DATA_DIR, "library.sqlite3"), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS imports (
        id TEXT PRIMARY KEY, source TEXT NOT NULL, pgn TEXT NOT NULL, side TEXT NOT NULL,
        feed_key TEXT, imported_at TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'saved'
    )""")
    return conn


def _side(headers, handle, preference):
    if preference in ("white", "black"):
        return preference
    if handle:
        for color in ("White", "Black"):
            if headers.get(color, "").casefold() == handle.casefold():
                return color.lower()
    from .game_analysis import resolve_player
    return resolve_player(headers, "auto")


def ingest(items, source, handle=""):
    """Save (pgn, feed URL, side) triples. Never overwrite the original PGN."""
    if not config.HISTORY_ENABLED:
        return []
    added = []
    with closing(_connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        seen = set()
        for row in history.load_records():
            if row.get("pgn"):
                seen.add(key(row["pgn"]))
            if link_key(row.get("game_url")):
                seen.add(link_key(row["game_url"]))
        for row in db.execute("SELECT id, feed_key FROM imports"):
            seen.add(row["id"])
            if row["feed_key"]:
                seen.add(row["feed_key"])
        for pgn, url, side in items:
            if not pgn or not pgn.strip():
                continue
            identity, feed = key(pgn), link_key(url)
            if identity in seen or feed in seen:
                continue
            parsed = chess.pgn.read_game(io.StringIO(pgn))
            if not parsed or not parsed.next() or parsed.errors:
                continue
            who = _side(parsed.headers, handle, side)
            now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            db.execute("INSERT INTO imports(id,source,pgn,side,feed_key,imported_at) VALUES(?,?,?,?,?,?)",
                       (identity, source, pgn, who, feed, now))
            seen.add(identity)
            if feed:
                seen.add(feed)
            added.append(identity)
    return added


def mark(identity, state):
    if config.HISTORY_ENABLED:
        with closing(_connection()) as db, db:
            db.execute("UPDATE imports SET state=? WHERE id=?", (state, identity))


def _pending(row):
    headers = multipgn.headers_of(row["pgn"])
    side = row["side"]
    other = "Black" if side == "white" else "White"
    return {
        "game_id": row["id"], "source": row["source"], "state": row["state"],
        "pgn": row["pgn"], "has_pgn": True, "reviewed_side": side,
        "white": headers.get("White", "?"), "black": headers.get("Black", "?"),
        "game_url": history.game_url_from_headers(headers),
        "speed": classify_speed(headers.get("TimeControl"), headers.get("Event")),
        "date": history._clean_date(headers), "played_at": history._played_at(headers),
        "time_control": headers.get("TimeControl"), "opening": headers.get("Opening"),
        "opponent_elo": headers.get(other + "Elo"),
        "player_result": history._player_result(headers.get("Result", "*"), side),
        "accuracy": None, "counts": {}, "imported_at": row["imported_at"],
    }


def rows():
    """Merge completed scores and pending games. Prefer the user's side, once per game."""
    merged = {}
    for row in history.history_rows():
        identity = (key(row["pgn"]) if row.get("pgn") else
                    link_key(row.get("game_url")) or "legacy:" + str(row["game_id"]))
        if identity in merged and (merged[identity]["is_me"] or not row["is_me"]):
            continue
        origin = identity.partition(":")[0]
        if origin not in ("chesscom", "lichess"):
            platform = history._platform_from_headers(multipgn.headers_of(row.get("pgn") or ""))
            origin = platform if platform in ("chesscom", "lichess") else "pgn"
        row.update(state="reviewed", source=origin, library_id=identity)
        merged[identity] = row
    if config.HISTORY_ENABLED:
        with closing(_connection()) as db:
            for receipt in db.execute("SELECT * FROM imports"):
                identity = receipt["id"]
                if identity in merged:
                    merged[identity]["source"] = receipt["source"]
                else:
                    merged[identity] = dict(_pending(receipt), library_id=identity)
    return sorted(merged.values(), key=lambda r: (r.get("played_at") or r.get("date") or "",
                                                  r.get("imported_at") or ""), reverse=True)
