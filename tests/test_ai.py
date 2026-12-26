"""Choosing the AI (`core/ai.py`) and the `claude -p` backend. Subprocess and HTTP are faked: no real AI runs."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from server import ai_coach, config, doctor
from server.core import ai, anthropic_api, claude_cli, codex_cli, local_llm


@pytest.fixture(autouse=True)
def nothing_chosen(monkeypatch, tmp_path):
    for name, value in [("LOCAL_LLM_BASE_URL", ""), ("CODEX_ENABLED", False), ("ANTHROPIC_API_KEY", ""),
                        ("DATA_DIR", str(tmp_path))]:
        monkeypatch.setattr(config, name, value)
    monkeypatch.setattr(ai, "_SESSION_OWNERS", {})


class FakeCli:
    """Stands in for `subprocess.run` for both CLIs, recording every call but the login check."""

    def __init__(self):
        self.calls = []
        self.out = {"result": "ANSWER", "subtype": "success", "session_id": "s1"}  # what claude prints
        self.code, self.err = 0, ""

    def __call__(self, cmd, **kw):
        if cmd[1:3] == ["login", "status"]:
            return subprocess.CompletedProcess(cmd, 0, "Logged in using ChatGPT", "")
        self.calls.append({"cmd": cmd, **kw})
        if isinstance(self.out, Exception):
            raise self.out
        out = json.dumps(self.out) if isinstance(self.out, dict) else self.out
        if cmd[0] == "codex":
            out = "\n".join(json.dumps(e) for e in (
                {"type": "thread.started", "thread_id": "t1"},
                {"type": "item.completed", "item": {"type": "agent_message", "text": "ANSWER"}},
            ))
        return subprocess.CompletedProcess(cmd, self.code, out, self.err)

    @property
    def cmd(self):
        return self.calls[-1]["cmd"]


@pytest.fixture
def cli(monkeypatch):
    fake = FakeCli()
    monkeypatch.setattr(subprocess, "run", fake)
    monkeypatch.setattr(claude_cli, "find_binary", lambda: "claude")
    monkeypatch.setattr(codex_cli, "find_binary", lambda: "codex")
    return fake


# --- claude -p -----------------------------------------------------------------------------------


def test_claude_runs_without_the_api_key_or_a_second_board(cli, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "stale")
    for call in (lambda: ai.complete("q"), lambda: ai.chat("q"), lambda: ai.chat("q", chess_tools=True)):
        call()
        env = cli.calls[-1]["env"]
        assert "ANTHROPIC_API_KEY" not in env and env["CHESS_WEB_AUTOSTART"] == "0"
        assert cli.cmd[cli.cmd.index("--tools") + 1] == "" and "--strict-mcp-config" in cli.cmd
        assert "--bare" not in cli.cmd
        assert cli.calls[-1]["input"] == "q" and "q" not in cli.cmd
        assert cli.calls[-1]["timeout"] == claude_cli.DEFAULT_TIMEOUT


# Stands in for the real CLI: records what arrived, and answers with the prompt it read.
FAKE_CLAUDE = """
import json, os, sys
prompt = sys.stdin.buffer.read().decode("utf-8").replace("\\r\\n", "\\n")
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "seen.json"), "w") as f:
    json.dump({"argv": sys.argv[1:], "cwd": os.getcwd(), "config": os.path.isfile(".mcp.json")}, f)
sys.stdout.buffer.write(json.dumps({"result": prompt, "session_id": "s1"}, ensure_ascii=False).encode("utf-8"))
"""


def test_a_hostile_prompt_reaches_a_real_claude_process_as_plain_text(monkeypatch, tmp_path):
    """A real child process. On Windows it is a `claude.cmd`, as npm installs it, run by cmd.exe."""
    project, bin_dir = tmp_path / "my & chess", tmp_path / "bin dir"
    project.mkdir()
    bin_dir.mkdir()
    (project / ".mcp.json").write_text("{}")
    if sys.platform == "win32":
        (bin_dir / "claude.py").write_text(FAKE_CLAUDE)
        (bin_dir / "claude.cmd").write_text(f'@"{sys.executable}" "%~dp0claude.py" %*\n')
    else:
        (bin_dir / "claude").write_text(f"#!{sys.executable}\n{FAKE_CLAUDE}")
        (bin_dir / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setattr(config, "PROJECT_ROOT", str(project))
    assert os.path.dirname(claude_cli.find_binary()) == str(bin_dir)  # never the real one

    prompt = 'x" & echo pwned > pwned.txt & "\n%PATH% $(touch pwned.txt) ^| Ñakamura ♞ 中文 “?!”' + "x" * 40_000
    assert ai.chat(prompt, session_id="s1", chess_tools=True) == {"answer": prompt, "session_id": "s1"}

    seen = json.loads((bin_dir / "seen.json").read_text())
    assert seen["argv"] == [
        "-p", "--output-format", "json", "--tools", "", "--strict-mcp-config", "--mcp-config", ".mcp.json",
        "--allowedTools", "mcp__chess__get_engine_line,mcp__chess__analyze_game", "--resume", "s1",
    ]
    assert os.path.samefile(seen["cwd"], project) and seen["config"]
    assert not list(tmp_path.rglob("pwned*"))


@pytest.mark.parametrize("sent", ["--tools=default", "-c", "a b", "s1\n--x", "s1&calc", "%PATH%", 's1"'])
def test_a_session_id_cannot_become_an_option(cli, sent):
    """The browser sends the id back, so it must not be able to undo the lockdown."""
    ai.chat("q", session_id=sent)
    assert "--resume" not in cli.cmd and sent not in cli.cmd


@pytest.mark.parametrize("ask", [ai.complete, ai.chat])
@pytest.mark.parametrize(
    "out, code, err, message",
    [
        ({"result": "  "}, 0, "", "empty reply"),
        ({"result": "/login", "usage": {"input_tokens": 0, "output_tokens": 0}}, 0, "", "isn't signed in"),
        ({"result": "Usage limit reached", "is_error": True}, 0, "", "usage limit looks exhausted"),
        ({"result": "Boom", "subtype": "error_during_execution"}, 0, "", "Chat failed: Boom"),
        ("", 1, "API Error: 401 Invalid authentication credentials", "claude login"),
        ("not json", 0, "", "Chat failed: not json"),
        (subprocess.TimeoutExpired("claude", 1), 0, "", "took too long"),
    ],
)
def test_claude_failures_are_explained(cli, ask, out, code, err, message):
    cli.out, cli.code, cli.err = out, code, err
    with pytest.raises(ai.ChatError, match=message):
        ask("q")


def test_an_answer_mentioning_login_is_an_answer(cli):
    cli.out["result"] = "Type /login to sign in."
    assert ai.complete("q") == "Type /login to sign in."


def test_missing_claude_is_explained(monkeypatch):
    monkeypatch.setattr(claude_cli, "find_binary", lambda: None)
    assert not ai.available() and not doctor.status()["coach"]["ok"]
    with pytest.raises(ai.ChatError, match="isn't on PATH"):
        ai.complete("q")


# --- every backend -------------------------------------------------------------------------------

CHOICES = {
    local_llm: {"LOCAL_LLM_BASE_URL": "http://localhost:1"},
    codex_cli: {"CODEX_ENABLED": True},
    anthropic_api: {"ANTHROPIC_API_KEY": "sk-ant-x"},
    claude_cli: {},
}


@pytest.mark.parametrize("backend", CHOICES, ids=lambda b: b.__name__.rsplit(".")[-1])
def test_a_puzzle_follow_up_remembers_the_explanation(cli, monkeypatch, backend):
    for name, value in CHOICES[backend].items():
        monkeypatch.setattr(config, name, value)
    assert ai.current() is backend
    sent = []  # what the two HTTP backends post
    for http in (local_llm, anthropic_api):
        monkeypatch.setattr(http, "_post", lambda messages, timeout: sent.append(messages) or "ANSWER")

    explained = ai_coach.explain_puzzle({"themes": ["fork"]}, "failed")
    followed = ai_coach.ask("why?", session_id=explained["session_id"])

    assert followed["session_id"] == explained["session_id"]
    if backend in (local_llm, anthropic_api):
        assert "fork" in sent[1][0]["content"] and sent[1][1]["content"] == "ANSWER"
    else:
        assert explained["session_id"] in cli.cmd  # resumed
        assert "--ephemeral" not in cli.calls[0]["cmd"]


@pytest.mark.parametrize("http", [local_llm, anthropic_api])
def test_one_off_calls_store_no_conversation(monkeypatch, http):
    for name, value in CHOICES[http].items():
        monkeypatch.setattr(config, name, value)
    monkeypatch.setattr(http, "_CONVOS", {})
    monkeypatch.setattr(http, "_post", lambda messages, timeout: "ANSWER")
    assert ai_coach.summarize_storm_run([{"solved": False, "themes": ["fork"]}]) == "ANSWER"
    assert http._CONVOS == {}


def test_settings_lists_the_ais_in_the_order_they_are_chosen(monkeypatch):
    from server.web.app import create_app

    monkeypatch.setattr(codex_cli, "login_status", lambda: {"installed": False, "logged_in": False})
    options = TestClient(create_app()).get("/api/settings").json()["ai_options"]
    assert [o["id"] for o in options] == ["local", "codex", "anthropic", "claude"]
    for config_values in list(CHOICES.values())[::-1]:  # turn on one more each time, weakest first
        for name, value in config_values.items():
            monkeypatch.setattr(config, name, value)
        assert ai.current().NAME == options.pop()["name"]


def test_the_terminal_check_reads_the_saved_choice(cli, monkeypatch, tmp_path, capsys):
    """`python -m server.doctor` is its own process, so it must load the app's settings itself."""
    monkeypatch.setattr(doctor, "_check_stockfish", lambda: True)
    (tmp_path / "settings.json").write_text(json.dumps({"codex_enabled": True}))
    doctor.main()
    assert "Codex connected with ChatGPT" in capsys.readouterr().out
