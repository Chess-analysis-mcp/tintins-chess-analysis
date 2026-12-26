"""In-memory, per-game chat transcripts for the in-browser "why?" coach.

Unlike the AI coach *summary* (which is persisted to the analysis cache so it survives restarts),
the chat Q&A is deliberately **process-local and ephemeral**: it lives only as long as the running
app. Keying by ``(game_id, reviewed_side)`` means switching to another game and back restores that
game's prior conversation within the session, but closing the app wipes everything — no disk writes.

The Claude ``--resume`` session id is stored alongside the messages so a restored conversation keeps
threading into the same headless ``claude -p`` session.
"""
from __future__ import annotations

import threading
from typing import Optional

from server.core import game_info, identity, multipgn

# {(game_id, side): {"messages": [{"role": "user"|"bot", "text": str}], "session_id": str|None}}
_STORE: dict[tuple[str, str], dict] = {}
_LOCK = threading.Lock()


def game_key(pgn: str, player: str) -> tuple[str, str]:
    """The (game_id, side) key of a game, whether it has been reviewed yet or not."""
    return (game_info.key(pgn), identity.resolve_player(multipgn.headers_of(pgn), player))


def get(key: tuple[str, str]) -> dict:
    """Return ``{"messages": [...], "session_id": ...}`` for this game (empty if none yet)."""
    with _LOCK:
        entry = _STORE.get(key)
        if entry is None:
            return {"messages": [], "session_id": None}
        # Copy so callers can't mutate the stored list.
        return {"messages": list(entry["messages"]), "session_id": entry.get("session_id")}


def record(key: tuple[str, str], question: str, answer: str, session_id: Optional[str]) -> None:
    """Append one Q/A exchange for this game and remember the latest Claude session id."""
    with _LOCK:
        entry = _STORE.setdefault(key, {"messages": [], "session_id": None})
        entry["messages"].append({"role": "user", "text": question})
        entry["messages"].append({"role": "bot", "text": answer})
        if session_id:
            entry["session_id"] = session_id


def clear() -> None:
    """Drop all stored transcripts (used by tests)."""
    with _LOCK:
        _STORE.clear()
