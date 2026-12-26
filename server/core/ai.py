"""Choose the AI and call it. Everything that uses an AI goes through here.

Each backend module has the same interface: `is_enabled`, `status`, `complete`, `chat`,
`DEFAULT_TIMEOUT` (its own limit, used for every call), and `NAME` / `NOTE` for Settings. All of them
answer from the engine facts already in the prompt; only Claude Code can also call the chess tools.
"""
from __future__ import annotations

from types import ModuleType

from server.core import anthropic_api, claude_cli, codex_cli, local_llm

# In order of precedence: the first one enabled in Settings is used, and Claude Code always is. A
# custom URL is the most deliberate choice, and both it and the ChatGPT plan cost nothing extra,
# while the key bills per token.
_BACKENDS = {
    "local": local_llm,
    "codex": codex_cli,
    "anthropic": anthropic_api,
    "claude": claude_cli,
}
_ERRORS = (
    local_llm.LocalLLMError, codex_cli.CodexError, anthropic_api.AnthropicError, claude_cli.ClaudeError,
)

# Which backend issued each chat session id. The board keeps one id per game, so after the user
# switches AI in Settings the next question would otherwise hand, say, a Codex thread id to
# `claude --resume` ("No conversation found"). An id another backend issued is dropped, so that
# question starts a fresh conversation; an id we've never seen (e.g. from before a restart) is still
# passed through, so `claude -p` keeps resuming across restarts.
_SESSION_OWNERS: dict[str, ModuleType] = {}


class ChatError(Exception):
    """Raised with a user-facing message when the AI can't answer."""


def current() -> ModuleType:
    """The backend module in use."""
    return next(b for b in _BACKENDS.values() if b.is_enabled())


def available() -> bool:
    """False when no AI is set up: none chosen in Settings, and no `claude` CLI."""
    return current() is not claude_cli or bool(claude_cli.find_binary())


def options() -> list[dict]:
    """Every backend in order of precedence, for the Settings panel."""
    return [{"id": id_, "name": b.NAME, "note": b.NOTE} for id_, b in _BACKENDS.items()]


def complete(prompt: str) -> str:
    """One-off answer that nothing will follow up. Raises ChatError."""
    try:
        return current().complete(prompt)
    except _ERRORS as exc:
        raise ChatError(str(exc))


def chat(prompt: str, *, session_id: str | None = None, chess_tools: bool = False) -> dict:
    """An answer that can be followed up. Returns ``{answer, session_id}``. Raises ChatError.

    Pass the returned ``session_id`` with the next question to continue the conversation.
    """
    backend = current()
    if _SESSION_OWNERS.get(session_id, backend) is not backend:
        session_id = None
    tools = {"chess_tools": True} if chess_tools and backend is claude_cli else {}
    try:
        res = backend.chat(prompt, session_id=session_id, **tools)
    except _ERRORS as exc:
        raise ChatError(str(exc))
    if res["session_id"]:
        _SESSION_OWNERS[res["session_id"]] = backend
    return res
