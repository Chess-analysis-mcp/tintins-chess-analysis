"""User-editable settings, so the app is standalone (no hand-editing of .mcp.json).

A small JSON file at `<DATA_DIR>/settings.json` holds the knobs a user would otherwise set as env
vars in `.mcp.json` (username, alt accounts, Lichess token, profile windows, Stockfish path).
`apply_saved()` is called at startup by both entry points (the MCP server and the standalone web
app) to override the env-derived `config` values — so **settings.json wins over the environment**,
which wins over the built-in defaults. Because the rest of the code reads `config.*` at call-time,
writing settings live (via the Settings panel) takes effect immediately without a restart, and
persists across runs and across the MCP server / app processes (both read the same file).
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from typing import Any, Callable, NamedTuple, Optional

from server import config


def _text(raw: Any) -> str:
    return (raw or "").strip()


def _positive(raw: Any) -> int:
    n = int(raw)
    if n <= 0:
        raise ValueError(raw)
    return n


def _stockfish(raw: Any) -> str:
    path = config.clean_path(raw)
    # Blank = "find it for me": back to auto-detection, same as a launch with no setting.
    return (shutil.which(path) or path) if path else config._resolve_stockfish()


def _web_host(raw: Any) -> str:
    # The server is already bound by the time a live save happens, so this only takes effect on the
    # next launch. An unusable value (only possible by hand-editing settings.json; the API rejects
    # it) falls back to loopback so the app starts.
    host = config.normalize_web_host(raw)
    if host is None:
        print(
            f"[chess-settings] ignoring invalid web_host {raw!r}; using 127.0.0.1",
            file=sys.stderr,
            flush=True,
        )
        return "127.0.0.1"
    return host


class Setting(NamedTuple):
    attr: str  # the config value it overrides
    # Turns the saved value into the config one. `bool` makes an on/off setting. A ValueError or
    # TypeError keeps the current value. None: apply() sets it by hand.
    parse: Optional[Callable[[Any], Any]] = _text
    # A credential: hidden from other devices, whose blank field never overwrites the saved value.
    secret: bool = False
    # Only this computer may change it, because it decides where data or credentials go or what runs
    # here: a new AI-server URL would receive the saved API key with the next chat, and the Stockfish
    # path picks a binary to execute. Another device may still save it unchanged (the Settings form
    # sends every field), but a different value is refused. See `server/web/routes_settings.py`.
    local_only: bool = False


# Every setting the user can edit. To add one: its default in config.py, a line here, and a form
# control in index.html with data-setting="<key>".
SETTINGS: dict[str, Setting] = {
    "username": Setting("LICHESS_USERNAME", None),
    "chesscom_username": Setting("CHESSCOM_USERNAME", None),
    "chesscom_sync": Setting("CHESSCOM_SYNC_ENABLED", bool),
    "chesscom_sync_max": Setting("CHESSCOM_SYNC_MAX", _positive),
    "aliases": Setting("USERNAME_ALIASES_RAW", None),
    "lichess_token": Setting("LICHESS_TOKEN", secret=True),
    "profile_recent": Setting("PROFILE_RECENT_WINDOW", int),
    "profile_lifetime": Setting("PROFILE_LIFETIME", lambda raw: config._parse_lifetime(str(raw))),
    "player_elo": Setting("PLAYER_ELO", lambda raw: config._parse_elo(str(raw))),
    "stockfish_path": Setting("STOCKFISH_PATH", _stockfish, local_only=True),
    "sweep_depth": Setting("SWEEP_DEPTH", None, local_only=True),
    "coach_ai_auto": Setting("COACH_AI_AUTO", bool),
    "coach_ai_persist": Setting("COACH_AI_PERSIST", bool),
    "show_game_rating": Setting("SHOW_GAME_RATING", bool),
    "personalize_history": Setting("PERSONALIZE_HISTORY", bool),
    "puzzle_animations": Setting("PUZZLE_ANIMATIONS", bool),
    "puzzle_auto_advance": Setting("PUZZLE_AUTO_ADVANCE", bool),
    "puzzle_mistake_interleave": Setting("PUZZLE_MISTAKE_INTERLEAVE", bool),
    "local_llm_base_url": Setting("LOCAL_LLM_BASE_URL", local_only=True),
    "local_llm_model": Setting("LOCAL_LLM_MODEL"),
    "local_llm_api_key": Setting("LOCAL_LLM_API_KEY", secret=True),
    "local_llm_api_key_header": Setting("LOCAL_LLM_API_KEY_HEADER", local_only=True),
    "anthropic_api_key": Setting("ANTHROPIC_API_KEY", secret=True),
    "anthropic_model": Setting("ANTHROPIC_MODEL"),
    # Starts the Codex CLI on this machine, on the owner's ChatGPT plan.
    "codex_enabled": Setting("CODEX_ENABLED", bool, local_only=True),
    "codex_model": Setting("CODEX_MODEL"),
    "web_host": Setting("WEB_HOST", _web_host, local_only=True),
}
KEYS = tuple(SETTINGS)
SECRET_KEYS = tuple(k for k, s in SETTINGS.items() if s.secret)
LOCAL_ONLY_KEYS = tuple(k for k, s in SETTINGS.items() if s.local_only)
SWEEP_DEPTHS = (14, 16, 18, 20)


# Owner read+write. The write bit matters on Windows: os.chmod there maps a mode without S_IWRITE
# onto the read-only attribute, which would make the *next* save fail.
FILE_MODE = 0o600


def redact(values: dict) -> list[str]:
    """Blank every non-empty secret in `values` (in place). Returns the keys that were hidden."""
    hidden = []
    for key in SECRET_KEYS:
        if values.get(key):
            values[key] = ""
            hidden.append(key)
    return hidden


def _path(data_dir: Optional[str] = None) -> str:
    return os.path.join(data_dir if data_dir is not None else config.DATA_DIR, "settings.json")


def load(data_dir: Optional[str] = None) -> dict:
    """Read settings.json (missing/garbled -> {}, so the app still runs on env defaults)."""
    try:
        with open(_path(data_dir), "r", encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save(settings: dict, data_dir: Optional[str] = None) -> None:
    path = _path(data_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(settings, fh, ensure_ascii=False, indent=2)
    # This file can hold API keys (SECRET_KEYS), so make it owner-only rather than leaving it at
    # whatever the umask gives. Best-effort: on Windows os.chmod only toggles the read-only
    # attribute (FILE_MODE keeps the owner-write bit, so the file stays writable there), and some
    # filesystems refuse chmod outright. Neither may break saving settings.
    try:
        os.chmod(path, FILE_MODE)
    except OSError:
        pass


def apply(settings: dict) -> None:
    """Override live `config` values from a settings dict (only the keys that are present)."""
    if str(settings.get("sweep_depth")) in map(str, SWEEP_DEPTHS):
        config.SWEEP_DEPTH = int(settings["sweep_depth"])
    # Identity is composed from three fields together (Lichess handle, chess.com handle, other
    # accounts) so the canonical player_id + aliases stay coherent. Any field absent from the patch
    # keeps its current live value.
    if any(k in settings for k in ("username", "chesscom_username", "aliases")):
        config._compose_identity(
            settings.get("username", config.LICHESS_USERNAME),
            settings.get("chesscom_username", config.CHESSCOM_USERNAME),
            settings.get("aliases", config.USERNAME_ALIASES_RAW),
        )
    for key, setting in SETTINGS.items():
        if key in settings and setting.parse:
            try:
                setattr(config, setting.attr, setting.parse(settings[key]))
            except (ValueError, TypeError):
                pass


def apply_saved(data_dir: Optional[str] = None) -> dict:
    """Load + apply settings.json at startup. Returns the loaded settings (possibly empty)."""
    settings = load(data_dir)
    apply(settings)
    return settings


def effective() -> dict:
    """The current effective values for the Settings form: on/off as booleans, the rest as text."""
    values = {}
    for key, setting in SETTINGS.items():
        value = getattr(config, setting.attr)
        if setting.parse is not bool:
            value = "" if value is None else str(value)
        values[key] = value
    if config.PROFILE_LIFETIME is None:
        values["profile_lifetime"] = "all"
    values["sweep_depth"] = config.SWEEP_DEPTH  # a number, unlike the others
    values["web_host"] = values["web_host"] or "127.0.0.1"
    return values


def update(patch: dict, data_dir: Optional[str] = None) -> dict:
    """Merge a partial settings patch into the store, persist it, apply it live, return effective."""
    settings = load(data_dir)
    for key in KEYS:
        if key in patch:
            settings[key] = patch[key]
    # Normalise the Stockfish path before persisting so a quoted "Copy as path" paste
    # (common on Windows) is stored clean, not just applied clean.
    if "stockfish_path" in settings and settings["stockfish_path"]:
        settings["stockfish_path"] = config.clean_path(settings["stockfish_path"])
    save(settings, data_dir)
    apply(settings)
    return effective()
