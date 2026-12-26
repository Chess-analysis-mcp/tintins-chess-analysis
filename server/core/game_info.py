"""What a game's PGN says about it: its date, its link, and the key that tells it from other games."""
from __future__ import annotations

import functools
import hashlib
import io
import re
from datetime import datetime
from typing import Optional
from urllib.parse import urlsplit

import chess.pgn

from . import multipgn


def clean_date(headers: dict) -> Optional[str]:
    raw = (headers.get("UTCDate") or headers.get("Date") or "").strip()
    if not raw or "?" in raw:
        return None
    return raw.replace(".", "-")


def played_at(headers: dict) -> str:
    """Sortable PGN time. Prefer UTC start over local clocks or the import date."""
    for day, clock in (("UTCDate", "UTCTime"), ("EndDate", "EndTime"),
                       ("Date", "StartTime"), ("Date", "Time")):
        try:
            stamp = headers[day].replace(".", "-") + "T" + headers[clock]
            when = datetime.fromisoformat(stamp).isoformat(timespec="seconds")
            return when + "Z" if day == "UTCDate" else when  # Z: the board shows it in local time
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return clean_date(headers) or ""


def player_result(result: str, side: str) -> Optional[str]:
    if result == "1-0":
        return "win" if side == "white" else "loss"
    if result == "0-1":
        return "win" if side == "black" else "loss"
    if result == "1/2-1/2":
        return "draw"
    return None


def game_url_from_headers(headers: dict) -> Optional[str]:
    """The original game's URL (Lichess/Chess.com) from the PGN's Site/Link header, if any."""
    for key in ("Site", "Link"):
        val = headers.get(key, "").strip()
        if val.startswith("http"):
            return val
    return None


def game_id(ucis: list[str]) -> str:
    """The id of a move list. History, the analysis cache and own-game puzzles all save it, so it
    can't change. Two games with the same moves share it; `key` tells those apart."""
    return hashlib.sha1("".join(ucis).encode("utf-8")).hexdigest()[:16]


def link_key(value: str | None) -> str:
    """Map numeric or UUID Chess.com links and Lichess player links to game IDs."""
    try:
        url = urlsplit((value or "").strip())
        host = (url.hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""
    if host == "chess.com":
        match = re.fullmatch(
            r"/(?:analysis/)?(?:game/(?:live|daily)|live/game|daily/game|game)/([a-zA-Z0-9-]+)/?", url.path)
        if match and match[1] not in ("live", "daily"):
            mode = "daily" if "daily" in url.path else "live"
            return "chesscom:" + mode + ":" + match[1].lower()
    if host == "lichess.org":
        match = re.fullmatch(r"/([a-zA-Z0-9]{8})(?:[a-zA-Z0-9]{4})?(?:/(?:white|black))?/?", url.path)
        # /training and /analysis are eight letters too. Real ids practically always mix in a digit
        # or a capital; the rare one that doesn't is matched by its moves instead.
        if match and not re.fullmatch("[a-z]+", match[1]):
            return "lichess:" + match[1]
    return ""


@functools.lru_cache(maxsize=20000)
def key(pgn: str) -> str:
    headers = multipgn.headers_of(pgn)
    for name in ("Link", "Site"):
        direct = link_key(headers.get(name))
        if direct:
            return direct
    # PGNs without permanent links may vary in comments or whitespace.
    game = chess.pgn.read_game(io.StringIO(pgn))
    fields = [headers.get(k, "").strip().casefold() for k in ("White", "Black", "FEN")]
    fields.append(played_at(headers))
    if game is not None and game.next():
        fields.extend(m.uci() for m in game.mainline_moves())
    else:
        fields.append(pgn.strip())
    return "pgn:" + hashlib.sha256("\n".join(fields).encode()).hexdigest()
