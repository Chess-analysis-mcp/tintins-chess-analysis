"""Check a finished install: start the board as the launchers do and review a short game.

Run it after install.sh / install.ps1, with any Python 3 (standard library only). CI does this on
Linux and Windows. To do the same in Docker, with no access to your own files:

    git archive HEAD | docker run --rm -i -e CI=1 python:3.13-slim bash -ec '
      apt-get update -qq && apt-get install -y -qq curl
      mkdir /app && cd /app && tar x
      CHESS_NONINTERACTIVE=1 ./install.sh
      python tests/check_install.py'
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = os.environ.setdefault("CHESS_WEB_PORT", "8799")
URL = f"http://127.0.0.1:{PORT}"
PGN = '[White "A"]\n[Black "B"]\n[Result "1-0"]\n\n1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7# 1-0\n'


def fetch(path: str, body: dict | None = None) -> bytes:
    data = json.dumps(body).encode() if body else None
    request = urllib.request.Request(URL + path, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def wait_for(what: str, ready, server: subprocess.Popen, seconds: int = 120) -> None:
    started = time.monotonic()
    while not ready():
        if server.poll() is not None:
            sys.exit(f"FAILED: the board stopped by itself (exit code {server.returncode})")
        if time.monotonic() - started > seconds:
            sys.exit(f"FAILED: {what} took more than {seconds}s")
        time.sleep(0.5)
    print(f"ok: {what} ({time.monotonic() - started:.1f}s)", flush=True)


def is_up() -> bool:
    try:
        return bool(fetch("/api/app-config"))
    except OSError:
        return False


def is_reviewed() -> bool:
    status = json.loads(fetch("/api/analysis-status"))
    if status["status"] == "error":
        sys.exit(f"FAILED: the review reported an error: {status}")
    return status["status"] == "ready"


def main() -> None:
    if not (os.environ.get("CI") or os.environ.get("CHESS_DATA_DIR")):
        sys.exit("Set CHESS_DATA_DIR to a scratch folder first, so your own games are left alone.")
    if is_up():
        sys.exit(f"Something is already running on port {PORT}.")

    # The launchers' own PATH, settings and command.
    os.environ["PATH"] = str(Path.home() / ".local" / "bin") + os.pathsep + os.environ["PATH"]
    os.environ.update(CHESS_APP_MODE="1", CHESS_WEB_OPEN="0")
    server = subprocess.Popen(["uv", "run", "python", "scripts/run_web.py", "--serve"], cwd=ROOT)
    try:
        wait_for("board started", is_up, server)
        assert b"main.js" in fetch("/") and fetch("/main.js"), "the page is not served"
        stockfish = json.loads(fetch("/api/doctor"))["checks"]["stockfish"]
        assert stockfish["ok"], stockfish
        print(f"ok: Stockfish found at {stockfish['path']}", flush=True)

        fetch("/api/analyze", {"pgn": PGN, "player": "black"})
        wait_for("game reviewed", is_reviewed, server)
        mistakes = [m["move_uci"] for m in json.loads(fetch("/api/session"))["mistakes"]]
        assert "g8f6" in mistakes, f"3...Nf6 allows mate but was not flagged: {mistakes}"
        print("ok: the losing move was flagged", flush=True)
    finally:
        server.terminate()
        server.wait(timeout=30)


if __name__ == "__main__":
    main()
