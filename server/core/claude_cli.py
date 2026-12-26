"""Claude-subscription backend for the in-browser chat + AI coach, via headless Claude Code.

The default AI: `claude -p` answers on the user's Claude subscription, not the per-token API. Every
engine fact is already in the prompt; for chat we also pass the chess MCP config and pre-approve its
tools, so Claude can look up deeper lines with `get_engine_line`. That starts a separate chess MCP
server with an empty session, which is fine because `get_engine_line` is stateless.

On Windows an npm install is a `claude.cmd` wrapper, and `cmd.exe` re-parses its arguments. The
prompt holds text from strangers (player names, events), so it goes on stdin, and every argument is
a fixed word or a checked session id.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

from server import config

NAME = "your Claude subscription"
NOTE = "no extra cost"

DEFAULT_TIMEOUT = 120

# Relative to the project folder we run in, whose own path could hold characters cmd.exe acts on.
_MCP_CONFIG = ".mcp.json"
_ALLOWED_TOOLS = "mcp__chess__get_engine_line,mcp__chess__analyze_game"

# Leaves a call with no tools of its own, so a prompt injection has nothing to act with. `--tools ""`
# removes every built-in tool (an allowlist, so tools added to the CLI later stay off, unlike a
# hand-kept deny list). `--strict-mcp-config` ignores every MCP server the user configured elsewhere
# (claude.ai connectors such as Gmail or Drive, plugins, other projects) and loads only servers
# passed with `--mcp-config`, which only chat does, for the chess tools.
_LOCKDOWN = ("--tools", "", "--strict-mcp-config")

# The board sends session ids back to us, so make sure one can't be read as another option
# or as cmd.exe syntax.
_SESSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")

# Heuristic markers that Claude's Agent SDK credit / usage allowance is exhausted.
_LIMIT_MARKERS = ("usage limit", "rate limit", "credit", "quota", "billing", "limit reached")

# Heuristic markers that the `claude` CLI couldn't authenticate (not logged in, or a bad/stale
# ANTHROPIC_API_KEY). Distinct from the limit case: here the fix is to log in, not wait.
_AUTH_MARKERS = (
    "401",
    "invalid authentication",
    "failed to authenticate",
    "authentication_error",
    "unauthorized",
    "invalid x-api-key",
    "invalid api key",
)

# When headless `claude -p` runs without being signed in, it can't pop an interactive login
# prompt, so it just emits the literal `/login` slash command as its `result` and stops — with
# NO `is_error`, `subtype == "success"`, zero tokens and zero cost. That sails past the normal
# error checks, so without this the user sees the raw `/login` JSON instead of a real message.
_LOGIN_HINT = (
    "The `claude` CLI on this machine isn't signed in, so the AI features can't run yet "
    "(it answered with `/login` and never called the model — 0 tokens, $0). To fix it, open a "
    "terminal and run `claude` once: choose “Claude account with subscription”, approve in the "
    "browser, and paste the full code back in a SINGLE clean attempt — don't refresh the auth "
    "tab or run `claude` twice, or the code's state won't match and you'll get “Invalid code”. "
    "Then run `claude -p \"hi\"` to confirm it answers, and restart this app."
)


class ClaudeError(Exception):
    """Raised with a user-facing message when the `claude` call can't complete."""


def is_enabled() -> bool:
    """Always True: this is the default when nothing else is chosen in Settings."""
    return True


def find_binary() -> str | None:
    return shutil.which("claude")


def status() -> dict:
    """The setup check's line for this backend."""
    return {"ok": bool(find_binary()), "detail": "Claude Code",
            "hint": "Install Claude Code or choose a provider in Settings → Engine & AI."}


def _is_login_response(data: dict, answer: str) -> bool:
    """True when this is the not-signed-in `/login` sentinel rather than a real answer.

    Keyed on the `result` being exactly the `/login` slash command (optionally corroborated by
    the zero-token/zero-cost signature) so a legitimate answer that merely *mentions* `/login`
    isn't misclassified.
    """
    if answer != "/login":
        return False
    usage = data.get("usage") or {}
    zero_tokens = (usage.get("input_tokens") in (0, None)) and (
        usage.get("output_tokens") in (0, None)
    )
    return bool(zero_tokens or data.get("total_cost_usd") in (0, 0.0, None))


def _child_env() -> dict:
    """Environment for the spawned `claude`.

    Sets `CHESS_WEB_AUTOSTART=0` so its chess MCP server doesn't rebind the board port, and strips a
    stray/empty/stale `ANTHROPIC_API_KEY`, which headless `claude -p` would otherwise silently use
    and 401 on ("Invalid authentication credentials"), forcing the subscription login this feature
    is designed around.
    """
    env = {**os.environ, "CHESS_WEB_AUTOSTART": "0"}
    env.pop("ANTHROPIC_API_KEY", None)
    return env


def _friendly_error(text: str) -> str:
    low = (text or "").lower()
    if any(marker in low for marker in _AUTH_MARKERS):
        return (
            "Claude couldn't authenticate (HTTP 401). The in-browser AI chat signs in with YOUR "
            "Claude CLI login, which isn't valid on this machine yet. To fix it, open a terminal "
            "and run `claude login`, then sign in with your Claude subscription. (If you've set an "
            "ANTHROPIC_API_KEY environment variable, make sure it's a valid key or unset it so the "
            "subscription login is used instead.)"
        )
    if any(marker in low for marker in _LIMIT_MARKERS):
        return (
            "Claude's Agent SDK credit / usage limit looks exhausted. Ask your 'why?' in the "
            "Claude Code terminal instead — that path uses your normal interactive limits."
        )
    snippet = (text or "").strip().splitlines()[0] if text else "unknown error"
    return f"Chat failed: {snippet[:300]}"


def _run(prompt: str, *extra: str, timeout: int) -> dict:
    """Run one locked-down `claude -p` turn. Returns ``{answer, session_id}``. Raises ClaudeError."""
    claude = find_binary()
    if not claude:
        raise ClaudeError(
            "The `claude` CLI isn't on PATH, so the AI coach is unavailable. Install the Claude CLI, "
            "or set up your own model, ChatGPT or a Claude API key in Settings."
        )
    try:
        proc = subprocess.run(
            [claude, "-p", "--output-format", "json", *_LOCKDOWN, *extra],
            input=prompt, capture_output=True, encoding="utf-8", errors="replace",
            timeout=timeout, cwd=config.PROJECT_ROOT, env=_child_env(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # exists only on Windows
        )
    except subprocess.TimeoutExpired:
        raise ClaudeError("Claude took too long to respond (timed out). Try asking again.")
    if proc.returncode != 0:
        raise ClaudeError(_friendly_error(proc.stderr or proc.stdout))
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise ClaudeError(_friendly_error(proc.stdout))
    answer = (data.get("result") or "").strip()
    if _is_login_response(data, answer):
        raise ClaudeError(_LOGIN_HINT)
    if data.get("is_error") or data.get("subtype") not in (None, "success"):
        raise ClaudeError(_friendly_error(answer or proc.stdout))
    if not answer:
        raise ClaudeError("Claude returned an empty reply. Try again.")
    return {"answer": answer, "session_id": data.get("session_id")}


def complete(prompt: str, *, timeout: int = DEFAULT_TIMEOUT) -> str:
    """Single-shot completion, with no tools at all."""
    return _run(prompt, timeout=timeout)["answer"]


def chat(prompt: str, *, session_id: str | None = None, chess_tools: bool = False,
         timeout: int = DEFAULT_TIMEOUT) -> dict:
    """Threaded chat turn, resuming ``session_id`` if given. Returns ``{answer, session_id}``.

    ``chess_tools`` lets Claude look up lines the facts in the prompt don't cover.
    """
    extra = ["--mcp-config", _MCP_CONFIG, "--allowedTools", _ALLOWED_TOOLS] if chess_tools else []
    if session_id and _SESSION_RE.fullmatch(session_id):
        extra += ["--resume", session_id]
    return _run(prompt, *extra, timeout=timeout)
