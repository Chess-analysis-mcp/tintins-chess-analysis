"""The update and engine steps inside the double-click launchers, run on their own in a temp folder."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NAME = "Tintin's AI Chess Analysis"
OLD_LF, OLD_CRLF = 4396, 4490  # where the 2.4.0 .bat resumes after its pull, for each line ending

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="runs shell code")


def _snippet(path: str, start: str, end: str) -> str:
    text = (ROOT / path).read_text(encoding="utf-8")
    return re.search(rf"(?s){start}\n(.*?)\n\s*{end}", text)[1]


def _bat() -> str:
    """The real Windows launcher with everything but its update step blanked out.

    Blanked lines keep their length, so every byte of the update step stays where users have it.
    """
    def blank(text):
        return re.sub(r"[^\n]+", lambda m: ("REM" if len(m[0]) > 2 else "").ljust(len(m[0])), text)

    text = (ROOT / f"{NAME}.bat").read_text(encoding="utf-8")
    first, relaunch, leave = "@echo off\n", '  start "" "%~f0" --updated\n', "goto :eof\n\n"
    call = text.index("if not defined RELAUNCHED if exist")
    called = text.index("\n)\n", call) + 3
    step = text.index("REM --- staged-update apply")
    assert text.startswith(first) and text[:step].endswith(leave) and relaunch in text[call:called]
    result = (first + blank(text[len(first):call])
              + text[call:called].replace(relaunch, "  echo relaunched".ljust(len(relaunch) - 1) + "\n")
              + blank(text[called:step - len(leave)]) + leave + text[step:])
    assert len(result) == len(text)
    return result


def _resized(bat: str, longer: bool) -> str:
    """The launcher of the next release: the update step sits at another position."""
    at = bat.index("\n)\n", bat.index("echo relaunched")) + 3
    return bat[:at] + ("REM " + "x" * 300 + "\n" + bat[at:] if longer else bat[at + 300:].split("\n", 1)[1])


def _bat_2_4_0() -> str:
    """Runs the 2.4.0 update step, with its pull ending at the position it had there."""
    bat = _bat()
    head = bat[:bat.index("REM --- staged-update apply")]
    step = ":apply_update\ngit stash --include-untracked -q 2>nul\ngit pull --ff-only -q 2>nul\n"
    lines = OLD_CRLF - OLD_LF - (head + step).count("\n")
    padding = "REM".ljust(OLD_LF - len(head + step) - lines) + "\n" * lines
    assert lines > 0 and len(head + padding + step) == OLD_LF
    return head + padding + step + 'git stash pop -q 2>nul\nset "RELAUNCH=1"\ngoto :eof\n'


def _checkout(tmp_path, bat="", next_bat="", autocrlf="false"):
    """A user's checkout, one release behind, with an older stash of its own. Returns (folder, git, update)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env |= {"HOME": str(tmp_path), "USERPROFILE": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.autocrlf", "GIT_CONFIG_VALUE_0": autocrlf}
    for who in ("AUTHOR", "COMMITTER"):
        env |= {f"GIT_{who}_NAME": "Test", f"GIT_{who}_EMAIL": "test@example.com"}
    if sys.platform == "win32":  # git and the system tools only: the step must not find a real uv
        env["PATH"] = os.pathsep.join([os.path.dirname(shutil.which("git")),
                                       os.path.join(os.environ["SYSTEMROOT"], "System32")])
    release, user = tmp_path / "release", tmp_path / "user"

    def run(folder, *command):
        done = subprocess.run(command, cwd=folder, env=env, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60)
        assert done.returncode == 0, done.stdout + done.stderr
        return done

    def commit(**files):
        for name, text in files.items():
            (release / name.replace("_", ".")).write_text(text, newline="\n")
        run(release, "git", "add", ".")
        run(release, "git", "commit", "-qm", "release")

    release.mkdir()
    run(release, "git", "init", "-q")
    commit(app_txt="version 1\n", config_txt="default\n", launcher_bat=bat, _gitignore=".update-requested\n")
    run(tmp_path, "git", "clone", "-q", str(release), str(user))
    (user / "config.txt").write_text("an old experiment\n")
    run(user, "git", "stash", "-q")
    commit(app_txt="version 2\n", new_txt="from the release\n", launcher_bat=next_bat)

    def update():
        if sys.platform != "win32":
            script = _snippet(f"{NAME}.command", "command -v git [^\n]*; then", "uv sync")
            return run(user, "bash", "-c", "set -euo pipefail\n" + script).stdout
        assert (b"\r\n" in (user / "launcher.bat").read_bytes()) == (autocrlf == "true")
        (user / ".update-requested").touch()
        done = run(user, "cmd", "/d", "/c", ".\\launcher.bat")
        said = done.stdout + done.stderr
        assert done.stdout.count("relaunched") == 1, said
        assert "batch label" not in said, said
        assert bat == _bat_2_4_0() or "not recognized" not in said, said  # 2.4.0 resumes inside a comment
        return done.stdout

    return user, lambda *command: run(user, *command).stdout, update


# Git for Windows checks text files out with CRLF unless told otherwise; the repository, and so a
# checkout without that conversion, has LF. (The source zip also has LF, but never takes the git path.)
@pytest.fixture(params=["crlf, longer", "lf, shorter"] if sys.platform == "win32" else ["command"])
def checkout(tmp_path, request):
    if request.param == "command":
        return _checkout(tmp_path)
    crlf = request.param.startswith("crlf")
    return _checkout(tmp_path, _bat(), _resized(_bat(), longer=crlf), "true" if crlf else "false")


def test_update_leaves_an_older_stash_alone(checkout):
    user, git, update = checkout
    update()
    assert (user / "app.txt").read_text() == "version 2\n"
    assert (user / "config.txt").read_text() == "default\n"
    assert len(git("git", "stash", "list").splitlines()) == 1


def test_update_keeps_local_changes(checkout):
    user, git, update = checkout
    (user / "config.txt").write_text("mine\n")
    (user / "notes.txt").write_text("also mine\n")
    update()
    assert (user / "app.txt").read_text() == "version 2\n"
    assert (user / "config.txt").read_text() == "mine\n"
    assert (user / "notes.txt").read_text() == "also mine\n"
    assert len(git("git", "stash", "list").splitlines()) == 1


def test_failed_pull_keeps_local_changes(checkout):
    user, git, update = checkout
    git("git", "remote", "set-url", "origin", "/no/such/repo")
    (user / "app.txt").write_text("mine\n")
    update()
    assert (user / "app.txt").read_text() == "mine\n"
    assert len(git("git", "stash", "list").splitlines()) == 1


@pytest.mark.parametrize("name", ["app.txt", "new.txt"])  # changed / added by the release
def test_conflicting_changes_stay_in_the_stash(checkout, name):
    user, git, update = checkout
    (user / name).write_text("mine\n")
    assert "git stash" in update()  # says where they are
    assert (user / "app.txt").read_text() == "version 2\n"  # no conflict markers: the app must start
    assert (user / "new.txt").read_text() == "from the release\n"
    assert git("git", "status", "--porcelain") == ""
    assert "mine" in git("git", "stash", "show", "-p", "--include-untracked", "stash@{0}")
    assert len(git("git", "stash", "list").splitlines()) == 2


@pytest.mark.skipif(sys.platform != "win32", reason="runs the .bat")
@pytest.mark.parametrize("autocrlf", ["true", "false"])
def test_updating_from_2_4_0_on_windows(tmp_path, autocrlf):
    test_update_keeps_local_changes(_checkout(tmp_path, _bat_2_4_0(), _bat(), autocrlf))


@posix_only
@pytest.mark.parametrize("found, brew, does", [
    (True, "false", ["--find"]),
    (False, "false", ["--find", "brew install stockfish", "download"]),
    (False, ":", ["--find", "brew install stockfish", "download"]),  # which finds Homebrew's engine
])
def test_engine_step(found, brew, does):
    """Shared by install.sh and the .app: reuse an engine, else Homebrew, else (or after) the downloader."""
    script = f"""set -e
uname() {{ echo Darwin; }}
sysctl() {{ :; }}
brew() {{ echo "brew $*"; {brew}; }}
python() {{ echo "${{2:-download}}"; [ "${{2:-}}" != --find ] || {str(found).lower()}; }}
. scripts/setup_steps.sh
ensure_stockfish python || exit 1"""
    done = subprocess.run(["/bin/bash", "-c", script], cwd=ROOT, env={}, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert [line for line in done.stdout.splitlines() if not line.startswith("Installing")] == does


@posix_only
@pytest.mark.parametrize("already_there", [False, True])
def test_a_failed_setup_leaves_no_half_built_environment(tmp_path, already_there):
    """The .command skips the installer once .venv exists, so a new one must go if `uv sync` fails."""
    (tmp_path / "scripts").mkdir()
    for name in ("install.sh", "scripts/setup_steps.sh"):
        shutil.copy(ROOT / name, tmp_path / name)
    uv = tmp_path / "bin/uv"
    uv.parent.mkdir()
    uv.write_text('#!/bin/sh\n[ "$1" = sync ] || exit 0\nmkdir -p .venv\nexit 1\n')
    uv.chmod(0o755)
    if already_there:
        (tmp_path / ".venv").mkdir()
    done = subprocess.run(["/bin/bash", "install.sh"], cwd=tmp_path, capture_output=True, text=True,
                          env={"PATH": f"{uv.parent}:/usr/bin:/bin:/usr/sbin", "CHESS_NONINTERACTIVE": "1"})
    assert done.returncode == 1 and "Couldn't set up the Python environment" in done.stdout
    assert (tmp_path / ".venv").exists() == already_there


@posix_only
def test_missing_curl_is_explained(tmp_path):
    script = ". scripts/setup_steps.sh; PATH=/nowhere; ensure_uv"
    done = subprocess.run(["/bin/bash", "-c", script], cwd=ROOT, env={}, capture_output=True, text=True)
    assert done.returncode == 1 and "Install curl" in done.stderr


@pytest.mark.parametrize("newline, resumes_at", [(b"\n", OLD_LF), (b"\r\n", OLD_CRLF)])
def test_windows_launcher_of_an_older_version_resumes_after_the_pull(newline, resumes_at):
    """cmd reads a .bat by position while running it, and `git pull` replaces the file underneath.

    Launchers up to 2.4.0 carry on at the position just after their own pull. In the new file that
    must fall between the pull and the step that puts the user's changes back.
    """
    text = (ROOT / f"{NAME}.bat").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", newline)
    assert text.index(b"goto apply_pulled" + newline) < resumes_at <= text.index(b":apply_pulled" + newline)


@posix_only
@pytest.mark.parametrize("path, start, end", [
    ("scripts/build_app.sh", "# The address goes into the copy too[^\n]*", "progress 5 "),
    (f"{NAME}.command", "# The address goes into the copy too[^\n]*", "# Apply a staged update"),
])
def test_the_loading_page_knows_a_custom_port(tmp_path, path, start, end):
    """macOS can drop the #host:port when it hands the page to the browser."""
    snippet = _snippet(path, start, end)
    env = {"PATH": "/usr/bin:/bin", "REPO": str(ROOT), "SUPPORT": str(tmp_path), "TMPDIR": str(tmp_path),
           "HOST": "127.0.0.1", "PORT": "8799"}
    subprocess.run(["bash", "-uc", "RELAUNCHED=; open() { :; }\n" + snippet], cwd=ROOT, env=env, check=True)
    page = next(tmp_path.glob("*/loading.html")).read_text(encoding="utf-8")
    assert 'return "http://127.0.0.1:8799";' in page
    assert page.replace("8799", "8765") == (ROOT / "frontend/loading.html").read_text(encoding="utf-8")
