"""Settings routes: read/update the user-editable config so the app is standalone.

`GET /api/settings` returns the current effective values for the Settings panel; `POST /api/settings`
persists a patch to `<DATA_DIR>/settings.json`, applies it to the live `config`, and handles the one
change with a side effect — a new Stockfish path, which is validated then triggers an engine restart.
"""
from __future__ import annotations

import shutil
from typing import Literal

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from server import config
from server.core import ai
from server.core import codex_cli
from server.core import engine
from server.core import settings as settings_mod
from server.web import pairing
from server.web.local_client import is_local_client

router = APIRouter()

# Where Ollama serves by default; used when the Settings field is still blank so "Detect" works
# with one click on a stock install.
_OLLAMA_DEFAULT_URL = "http://localhost:11434"

# Detection tries several paths on the ONE host, so the per-probe budget is what the user waits.
# A short connect timeout keeps a wrong host/port cheap; the read budget stays longer because a
# server that accepted the connection is alive and merely thinking.
_PROBE_TIMEOUT = httpx.Timeout(3.0, connect=1.5)
# A connect-level failure is a fact about the host:port, not the path, so the remaining paths
# cannot do better and the whole search stops (see the loop below).
_CONNECT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)


class SettingsPatch(BaseModel):
    username: str | None = None
    chesscom_username: str | None = None
    chesscom_sync: bool | None = None
    chesscom_sync_max: str | None = None
    aliases: str | None = None
    lichess_token: str | None = None
    profile_recent: str | None = None
    profile_lifetime: str | None = None
    player_elo: str | None = None
    stockfish_path: str | None = None
    sweep_depth: Literal[14, 16, 18, 20] | None = None
    coach_ai_auto: bool | None = None
    coach_ai_persist: bool | None = None
    show_game_rating: bool | None = None
    personalize_history: bool | None = None
    puzzle_animations: bool | None = None
    puzzle_auto_advance: bool | None = None
    puzzle_mistake_interleave: bool | None = None
    local_llm_base_url: str | None = None
    local_llm_model: str | None = None
    local_llm_api_key: str | None = None
    local_llm_api_key_header: str | None = None
    anthropic_api_key: str | None = None
    anthropic_model: str | None = None
    codex_enabled: bool | None = None
    codex_model: str | None = None
    web_host: str | None = None


@router.get("/settings")
def get_settings(request: Request) -> dict:
    """Current effective settings + a couple of read-only status flags for the panel."""
    eff = settings_mod.effective()
    # With network access on, other devices can open Settings too; don't hand them saved secrets.
    hidden = [] if is_local_client(request) else settings_mod.redact(eff)
    return {
        "settings": eff,
        "stockfish_ok": bool(config.find_stockfish(eff["stockfish_path"])),
        "data_dir": config.DATA_DIR,
        "web_port": config.WEB_PORT,
        "current_version": config.APP_VERSION,  # shown on the Settings -> About tab
        "lan_ip": config.lan_ip(),  # for the network-access hint ("on your phone, open http://...")
        "secrets_hidden": hidden,  # which credential fields were withheld from this client
        # Kept as individual flags too: the frontend reads these to label the blank fields
        # ("saved (hidden on other devices)") rather than looking like the value was lost.
        "lichess_token_hidden": "lichess_token" in hidden,
        "local_llm_api_key_hidden": "local_llm_api_key" in hidden,
        "anthropic_api_key_hidden": "anthropic_api_key" in hidden,
        # {installed, logged_in} for the ChatGPT (Codex CLI) field's status line.
        "codex": codex_cli.login_status(),
        "ai_options": ai.options(),  # in order of precedence, for the "Now using" line
    }


@router.get("/phone-access")
def get_phone_access(request: Request) -> dict:
    """For the 📱 Phone popover: can a phone on this Wi-Fi open the board right now, and where.

    `address` is the bare board address. `url` is the pairing link (address + key) the QR code
    encodes; the key is only ever handed to this computer, never to another device."""
    st = config.phone_access()
    st["address"] = st["url"]
    if st["active"] and st["url"] and is_local_client(request):
        st["url"] = pairing.with_token(st["url"])
    return st


def _probe_models(resp: httpx.Response) -> list[str] | None:
    """Parse one model-listing response, or None when this isn't a usable model endpoint.

    Covers the two shapes a local model server uses: Ollama's native `{"models": [{"name": ...}]}`
    and the OpenAI-compatible `{"data": [{"id": ...}]}` (LM Studio, llama.cpp, LiteLLM). An empty
    Ollama list is a genuine answer ("running, nothing pulled yet"), so it's accepted; a
    `data`-shaped list that yields no usable names (a different API's listing) is a miss, so the
    next endpoint is still probed.
    """
    try:
        body = resp.json()
    except ValueError:
        return None
    models = body.get("models")
    if isinstance(models, list):
        return [m["name"] for m in models if isinstance(m, dict) and m.get("name")]
    data = body.get("data")
    if isinstance(data, list):
        names = [
            m.get("name") or m.get("id")
            for m in data
            if isinstance(m, dict) and (m.get("name") or m.get("id"))
        ]
        return names or None
    return None


@router.get("/ollama/models", response_model=None)
def ollama_models(request: Request, url: str = "") -> dict | JSONResponse:
    """List the models a local model server offers, so the Settings panel can offer a picker.

    Works with any local server the local-LLM field accepts, not just Ollama: it probes the
    Ollama-native `GET /api/tags` first, then the OpenAI-compatible `GET /models` (and `/v1/models`
    for a bare host). `url` is the optional base URL the user typed; blank falls back to the saved
    local-LLM URL, then Ollama's default port. Never raises — a server that's down or unknown just
    returns `{ok: false}` with a friendly hint, and a host that refuses the connection is reported
    after the first probe rather than after one timeout per path.

    Local-only: the server fetches a caller-chosen URL, so a device on the network could otherwise
    use it to probe hosts that only this computer can reach (SSRF).
    """
    if not is_local_client(request):
        return JSONResponse(
            {"ok": False, "error": "Model detection can only be run on the computer running the app."},
            status_code=403,
        )
    base = (url or config.LOCAL_LLM_BASE_URL or _OLLAMA_DEFAULT_URL).strip().rstrip("/")
    # Bare host (Ollama's default) gets all three probes; a base that already ends in /v1
    # (LM Studio, LiteLLM) is probed at /models, which is its /v1/models.
    paths = ["/api/tags", "/models"] if base.endswith("/v1") else ["/api/tags", "/models", "/v1/models"]
    last_error = ""
    for path in paths:
        try:
            resp = httpx.get(f"{base}{path}", timeout=_PROBE_TIMEOUT)
            last_error = f"HTTP {resp.status_code}"
            if resp.status_code < 200 or resp.status_code >= 300:
                continue
        except _CONNECT_ERRORS as exc:
            # Nothing is listening here, so the other paths would fail identically. Stop now
            # rather than spending a fresh timeout per path on a host that is plainly down.
            last_error = f"{type(exc).__name__}: {exc}"
            break
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            continue
        models = _probe_models(resp)
        if models is not None:
            return {"ok": True, "base_url": base, "models": models}
        last_error = "a page with no model list"
    return {
        "ok": False,
        "base_url": base,
        "models": [],
        "error": (
            f"No model server found at {base} (last probe: {last_error}). Is it running? "
            "(Ollama: `ollama serve`; LM Studio / LiteLLM: their web UI / proxy)"
        ),
    }


def _norm_local_only(key: str, value) -> str:
    """Comparable form of a LOCAL_ONLY_KEYS value, so a resent unchanged field isn't a "change"."""
    if key == "stockfish_path":
        path = config.clean_path(value)
        return (shutil.which(path) or path) if path else ""
    if key == "web_host":
        return config.normalize_web_host(value) or str(value or "").strip()
    return str(value or "").strip()


@router.post("/settings")
def post_settings(patch: SettingsPatch, request: Request) -> JSONResponse:
    """Persist + apply a settings patch. Returns the new effective settings (or a 400 on bad input)."""
    data = {k: v for k, v in patch.model_dump().items() if v is not None}
    local_client = is_local_client(request)

    # Another device never saw the real secrets (GET hides them), so its blank fields must not
    # wipe them. Clearing a key stays possible from the machine running the app.
    if not local_client:
        for secret in settings_mod.SECRET_KEYS:
            if data.get(secret) == "":
                del data[secret]

    # Settings that route data/credentials or choose what runs here can only change from this
    # computer. Resending the current value (the form posts every field) is fine.
    if not local_client:
        current = settings_mod.effective()
        changed = [
            k for k in settings_mod.LOCAL_ONLY_KEYS
            if k in data and _norm_local_only(k, data[k]) != _norm_local_only(k, current.get(k))
        ]
        if changed:
            return JSONResponse(
                {"error": "These settings can only be changed on the computer running the app: "
                 + ", ".join(changed)},
                status_code=403,
            )

    # A host the server can't bind would stop the app from starting next launch: reject it now.
    if "web_host" in data:
        host = config.normalize_web_host(data["web_host"])
        if host is None:
            return JSONResponse(
                {"error": f"Invalid network address '{data['web_host']}'. Use 127.0.0.1 or 0.0.0.0."},
                status_code=400,
            )
        data["web_host"] = host

    # A new Stockfish path is the only setting with a side effect: validate it, then restart the
    # engine pool so the next analysis uses it. An unusable path is rejected before anything changes.
    # Validate only a CHANGED path: the form resends the current one with every save, and on a
    # machine with no Stockfish yet that would block saving any other setting.
    new_path = config.clean_path(data.get("stockfish_path"))
    path_changed = bool(new_path) and (shutil.which(new_path) or new_path) != config.STOCKFISH_PATH
    if path_changed and not config.find_stockfish(new_path):
        return JSONResponse(
            {"error": f"Stockfish not found or not executable at '{new_path}'."}, status_code=400
        )

    old_engine = config.STOCKFISH_PATH
    eff = settings_mod.update(data)
    if config.STOCKFISH_PATH != old_engine:  # a new path, or cleared back to auto-detect
        try:
            engine.restart()
        except Exception:  # pragma: no cover - defensive; next analysis would surface a real error
            pass
    stockfish_ok = bool(config.find_stockfish(eff["stockfish_path"]))
    # The response echoes the new effective settings, so it needs the same redaction as GET: saving
    # any unrelated field from a phone must not hand that phone the stored API keys.
    hidden = [] if local_client else settings_mod.redact(eff)
    return JSONResponse(
        {"settings": eff, "stockfish_ok": stockfish_ok, "secrets_hidden": hidden}
    )


@router.post("/fix-stockfish-arch")
def post_fix_stockfish_arch(request: Request) -> JSONResponse:
    """Swap an Intel-under-Rosetta Stockfish for the native arm64 build (Apple Silicon only).

    Downloads the official arm64 static engine to the managed path (forcing the arch + a fresh
    download even if a wrong-arch binary is already on PATH), pins that path in Settings so it wins,
    and restarts the engine pool. No-op-with-error when there's nothing to fix.
    """
    import os
    import subprocess
    import sys

    if not is_local_client(request):  # downloads + runs a new engine binary on this machine
        return JSONResponse(
            {"ok": False, "error": "Only the computer running the app can replace the engine."},
            status_code=403,
        )
    report = config.stockfish_arch_report()
    if not report.get("can_fix"):
        return JSONResponse(
            {"ok": False, "error": "No architecture mismatch to fix on this machine."},
            status_code=409,
        )

    script = os.path.join(config.PROJECT_ROOT, "scripts", "download_stockfish.py")
    env = {
        **os.environ,
        "CHESS_FORCE_STOCKFISH_ARCH": "arm64",
        "CHESS_FORCE_STOCKFISH_DOWNLOAD": "1",
    }
    try:
        proc = subprocess.run(
            [sys.executable, script], capture_output=True, text=True, timeout=300, env=env
        )
    except Exception as exc:  # noqa: BLE001 - surface any launch/timeout failure to the banner
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)

    new_path = (proc.stdout or "").strip().splitlines()[-1].strip() if proc.stdout.strip() else ""
    if proc.returncode != 0 or not new_path or config.macho_arch(new_path) != "arm64":
        detail = (proc.stderr or "").strip() or "Could not download the arm64 Stockfish build."
        return JSONResponse({"ok": False, "error": detail}, status_code=500)

    # Pin the native engine so it wins over the Intel one on PATH, then restart the pool.
    eff = settings_mod.update({"stockfish_path": new_path})
    try:
        engine.restart()
    except Exception:  # pragma: no cover - defensive; next analysis would surface a real error
        pass
    return JSONResponse({"ok": True, "path": new_path, "settings": eff})
