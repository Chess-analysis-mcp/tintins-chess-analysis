"""The update and engine steps inside the double-click launchers, run on their own in a temp folder."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NAME = "Tintin's AI Chess Analysis"

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="runs shell code")


def _snippet(path: str, start: str, end: str) -> str:
    text = (ROOT / path).read_text(encoding="utf-8")
    return re.search(rf"(?s){start}\n(.*?)\n\s*{end}", text)[1]


@pytest.fixture
def checkout(tmp_path):
    """A user's checkout, one release behind, with an older stash of its own. Returns (git, update)."""
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1"}
    for who in ("AUTHOR", "COMMITTER"):
        env |= {f"GIT_{who}_NAME": "Test", f"GIT_{who}_EMAIL": "test@example.com"}
    release, user = tmp_path / "release", tmp_path / "user"

    def run(folder, *command):
        done = subprocess.run(command, cwd=folder, env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout

    release.mkdir()
    run(release, "git", "init", "-q")
    (release / "app.txt").write_text("version 1\n")
    (release / "config.txt").write_text("default\n")
    run(release, "git", "add", ".")
    run(release, "git", "commit", "-qm", "one")
    run(tmp_path, "git", "clone", "-q", str(release), str(user))
    (user / "config.txt").write_text("an old experiment\n")
    run(user, "git", "stash", "-q")
    (release / "app.txt").write_text("version 2\n")
    (release / "new.txt").write_text("from the release\n")
    run(release, "git", "add", ".")
    run(release, "git", "commit", "-qm", "two")

    script = "set -euo pipefail\n" + _snippet(f"{NAME}.command", "command -v git [^\n]*; then", "uv sync")
    return user, lambda *command: run(user, *command), lambda: run(user, "bash", "-c", script)


@posix_only
def test_update_leaves_an_older_stash_alone(checkout):
    user, git, update = checkout
    update()
    assert (user / "app.txt").read_text() == "version 2\n"
    assert (user / "config.txt").read_text() == "default\n"
    assert len(git("git", "stash", "list").splitlines()) == 1


@posix_only
def test_update_keeps_local_changes(checkout):
    user, git, update = checkout
    (user / "config.txt").write_text("mine\n")
    (user / "notes.txt").write_text("also mine\n")
    update()
    assert (user / "app.txt").read_text() == "version 2\n"
    assert (user / "config.txt").read_text() == "mine\n"
    assert (user / "notes.txt").read_text() == "also mine\n"
    assert len(git("git", "stash", "list").splitlines()) == 1


@posix_only
def test_failed_pull_keeps_local_changes(checkout):
    user, git, update = checkout
    git("git", "remote", "set-url", "origin", "/no/such/repo")
    (user / "app.txt").write_text("mine\n")
    update()
    assert (user / "app.txt").read_text() == "mine\n"
    assert len(git("git", "stash", "list").splitlines()) == 1


@posix_only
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


@posix_only
@pytest.mark.parametrize("brew, downloads", [("false", True), ("stockfish() { :; }", False)])
def test_app_downloads_stockfish_when_homebrew_fails(tmp_path, brew, downloads):
    text = (ROOT / "scripts/build_app.sh").read_text(encoding="utf-8")
    step = re.search(r"(?s)\nif command -v stockfish .*?\nfi\n(?=\n)", text)[0]
    script = f"""set -uo pipefail
PATH=/nowhere; LOG=log; SF_MANAGED={tmp_path}/managed
sysctl() {{ :; }}
brew() {{ {brew}; }}
die() {{ echo "died: $1"; exit 1; }}
download_stockfish() {{ echo downloaded; }}
{step}
echo "engine=${{STOCKFISH_PATH:-from Homebrew}}"
"""
    out = subprocess.run(["/bin/bash", "-c", script], capture_output=True, text=True, env={}).stdout
    assert "died" not in out
    assert ("downloaded" in out) == downloads
    assert out.endswith(f"engine={tmp_path}/managed\n" if downloads else "engine=from Homebrew\n")


@pytest.mark.parametrize("newline, resumes_at", [(b"\n", 4396), (b"\r\n", 4490)])
def test_windows_launcher_of_an_older_version_resumes_after_the_pull(newline, resumes_at):
    """cmd reads a .bat by position while running it, and `git pull` replaces the file underneath.

    Launchers up to 2.4.0 carry on at the position just after their own pull. In the new file that
    must fall between the pull and the step that puts the user's changes back.
    """
    text = (ROOT / f"{NAME}.bat").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", newline)
    assert text.index(b"goto apply_pulled" + newline) < resumes_at <= text.index(b":apply_pulled" + newline)
