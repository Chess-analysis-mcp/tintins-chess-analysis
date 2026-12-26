"""Who the user is: which handles, on which sites, belong to one player.

Settings (or the environment) name the user's accounts. `<DATA_DIR>/identities.json` adds handles
learned from uploads, and can map several people by hand.
"""
from __future__ import annotations

import json
import os
from typing import Optional

from server import config


def _identities_path(data_dir: Optional[str] = None) -> str:
    return os.path.join(data_dir if data_dir is not None else config.DATA_DIR, "identities.json")


def _norm_platform(raw: str) -> str:
    """Normalise any platform spelling (Site URL, 'lichess.org', 'chesscom', ...) to a token."""
    s = (raw or "").lower()
    if "lichess" in s:
        return "lichess"
    if "chess.com" in s or "chesscom" in s:
        return "chesscom"
    return s.strip() or "unknown"


def platform_of(headers: dict) -> str:
    blob = " ".join(headers.get(k, "") for k in ("Site", "Link", "Event"))
    return _norm_platform(blob)


def load_identities(data_dir: Optional[str] = None) -> dict:
    """Read the alias map; missing/garbled file -> {} (history still works, just unmapped)."""
    path = _identities_path(data_dir)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def resolve_identity(
    headers: dict, reviewed_side: str, data_dir: Optional[str] = None
) -> tuple[str, str, str]:
    """Resolve (player_id, platform, player_name) for the reviewed side.

    `player_id` is the canonical id from identities.json if an alias matches; otherwise it
    falls back to the raw handle (so unmapped accounts are still recorded, never merged by
    accident). An alias may omit `platform` to match a handle across every platform.
    """
    name = headers.get("White" if reviewed_side == "white" else "Black", "").strip()
    platform = platform_of(headers)
    name_lc = name.lower()

    # 1. Explicit identities.json (most specific; supports multiple people).
    for pid, info in load_identities(data_dir).items():
        for alias in (info or {}).get("aliases", []):
            a_name = str(alias.get("name", "")).strip().lower()
            if not a_name or a_name != name_lc:
                continue
            a_plat = alias.get("platform")
            if a_plat is None or _norm_platform(str(a_plat)) == platform:
                return pid, platform, name

    # 2. CHESS_USERNAME + CHESS_ALIASES from the env (the .mcp.json setup path): every listed
    #    handle folds into CHESS_USERNAME as the canonical player_id.
    if name_lc and config.USERNAME:
        canonical = config.USERNAME.strip().lower()  # lowercase, matching my_player_id()
        if name_lc == canonical:
            return canonical, platform, name
        for a_plat, a_name in config.USERNAME_ALIASES:
            if a_name == name_lc and (a_plat is None or _norm_platform(a_plat) == platform):
                return canonical, platform, name

    # 3. Unmapped: key by the raw handle so the game is still recorded (never merged blindly).
    fallback = name_lc or (config.USERNAME or "").lower() or "me"
    return fallback, platform, name


def display_name(player_id: str, data_dir: Optional[str] = None) -> str:
    info = load_identities(data_dir).get(player_id) or {}
    if info.get("display_name"):
        return info["display_name"]
    # Ids are stored lowercase; show the configured user's handle with its real capitalisation.
    if config.USERNAME and player_id == config.USERNAME.strip().lower():
        return config.USERNAME.strip()
    return player_id


# Key that ensure_self_alias files uploaded handles under when no username is configured yet.
# Games stored under it are always the user's, even after a username is set later.
_LEGACY_SELF_ID = "me"


def me_matcher(data_dir: Optional[str] = None):
    """Build `(handle_is_me(handle, platform), record_is_me(record))` for the CURRENT identity.

    Loads identities.json once, so filtering a whole history doesn't re-read it per record. All
    comparisons are case-insensitive: older records stored the configured handle with its original
    capitalisation while `my_player_id()` is lowercase.
    """
    me = my_player_id(data_dir)
    ids = load_identities(data_dir)
    user_lc = (config.USERNAME or "").strip().lower()
    cfg_aliases = list(config.USERNAME_ALIASES)
    id_aliases = []
    for key in {me, _LEGACY_SELF_ID}:
        for alias in (ids.get(key) or {}).get("aliases", []):
            name = str(alias.get("name", "")).strip().lower()
            if name:
                id_aliases.append((name, alias.get("platform")))
    my_ids = {me.lower(), _LEGACY_SELF_ID}

    def handle_is_me(handle: str, platform: Optional[str]) -> bool:
        handle_lc = (handle or "").strip().lower()
        if not handle_lc:
            return False
        if user_lc and handle_lc == user_lc:
            return True
        plat = _norm_platform(platform) if platform else None
        for a_plat, a_name in cfg_aliases:
            if a_name == handle_lc and (a_plat is None or _norm_platform(a_plat) == plat):
                return True
        for a_name, a_plat in id_aliases:
            if a_name == handle_lc and (
                a_plat is None or plat is None or _norm_platform(str(a_plat)) == plat
            ):
                return True
        return False

    def record_is_me(record: dict) -> bool:
        if str(record.get("player_id") or "").strip().lower() in my_ids:
            return True
        return handle_is_me(
            record.get("player_name") or record.get("player_id") or "", record.get("platform")
        )

    return handle_is_me, record_is_me


def _resolves_to_me(handle: str, platform: Optional[str], data_dir: Optional[str]) -> bool:
    """True if `handle` already resolves to the canonical "me" (env or identities.json)."""
    return me_matcher(data_dir)[0](handle, platform)


def ensure_self_alias(
    handle: str, platform: Optional[str] = None, data_dir: Optional[str] = None
) -> str:
    """Fold `handle` into the canonical "me" so uploaded games show up in "My games".

    When you upload your own (e.g. Chess.com) games, your handle there may differ from
    CHESS_USERNAME. This persists `handle` as an alias of `my_player_id()` in identities.json so
    `resolve_identity` maps those games — and any future ones from that account — to you. Idempotent
    and best-effort; returns the canonical player_id the handle now resolves to.
    """
    canonical = my_player_id(data_dir)
    handle = (handle or "").strip()
    if not handle or _resolves_to_me(handle, platform, data_dir):
        return canonical

    ids = load_identities(data_dir)
    entry = ids.get(canonical) or {}
    aliases = list(entry.get("aliases") or [])
    aliases.append({"name": handle, "platform": _norm_platform(platform) if platform else None})
    entry["aliases"] = aliases
    entry.setdefault("display_name", canonical)
    ids[canonical] = entry

    path = _identities_path(data_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(ids, fh, ensure_ascii=False, indent=2)
    return canonical


def my_player_id(data_dir: Optional[str] = None) -> str:
    """Canonical player_id for the configured user (CHESS_USERNAME, remapped via identities.json).

    The env path in `resolve_identity` folds CHESS_USERNAME + aliases onto config.USERNAME, so that
    is the join key for "my games". If identities.json maps that handle to another canonical id,
    honour it. Lowercased to match how handles are stored. Used to filter the web history list.
    """
    handle = (config.USERNAME or "").strip()
    handle_lc = handle.lower()
    for pid, info in load_identities(data_dir).items():
        for alias in (info or {}).get("aliases", []):
            if str(alias.get("name", "")).strip().lower() == handle_lc:
                return pid
    return handle_lc or "me"


def identity_configured(data_dir: Optional[str] = None) -> bool:
    """True once the app knows at least one of the user's handles (Settings/env or identities.json).

    Without one, `my_player_id()` falls back to "me" and no stored record can be recognised as the
    user's, so callers that filter to "my games" should use the whole (single-user) history instead.
    """
    if config.USERNAME or config.USERNAME_ALIASES:
        return True
    ids = load_identities(data_dir)
    return any((ids.get(k) or {}).get("aliases") for k in {my_player_id(data_dir), _LEGACY_SELF_ID})


def is_my_player_id(player_id: str, data_dir: Optional[str] = None) -> bool:
    """True if `player_id` denotes the configured user (so their profile spans all their ids)."""
    return me_matcher(data_dir)[1]({"player_id": player_id})


def my_handles(data_dir: Optional[str] = None) -> set[str]:
    """Every handle known to be the user's (lowercase): Settings/env plus identities.json aliases."""
    handles = {(config.USERNAME or "").strip().lower()} | {a for _, a in config.USERNAME_ALIASES}
    ids = load_identities(data_dir)
    for key in {my_player_id(data_dir), _LEGACY_SELF_ID}:
        for alias in (ids.get(key) or {}).get("aliases", []):
            handles.add(str(alias.get("name", "")).strip().lower())
    handles.discard("")
    return handles


def resolve_player(headers: dict[str, str], player: str) -> str:
    """Resolve player='white'|'black'|'auto' to a concrete color."""
    p = (player or "auto").lower()
    if p in ("white", "black"):
        return p
    # auto: match any of my handles (CHESS_USERNAME + CHESS_ALIASES, plus handles learned from
    # uploads in identities.json) against the PGN headers.
    mine = {config.USERNAME.lower().strip()} | {a for _, a in config.USERNAME_ALIASES}
    try:
        mine |= my_handles()
    except Exception:  # noqa: BLE001 - identity lookup must never break side detection
        pass
    mine.discard("")
    if headers.get("White", "").lower().strip() in mine:
        return "white"
    if headers.get("Black", "").lower().strip() in mine:
        return "black"
    return "white"
