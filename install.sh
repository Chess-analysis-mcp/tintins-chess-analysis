#!/usr/bin/env bash
#
# One-command setup for Chess Review MCP (macOS / Linux).
#
#   ./install.sh
#
# Installs uv (which manages Python for you), installs Stockfish, builds the project
# environment, optionally records your chess username, and runs a self-check. Safe to
# re-run: every step is skipped if it's already done.
set -euo pipefail

cd "$(dirname "$0")"

# Running under Rosetta 2 on Apple Silicon (e.g. an Intel-mode Terminal)? Re-exec natively, or the
# an Intel uv build (older or already installed) picks an x86_64 Python, and deps without an
# Intel-Mac wheel get compiled from source, which needs Xcode command line tools.
if [ "$(sysctl -n sysctl.proc_translated 2>/dev/null)" = "1" ] && [ -z "${CHESS_NATIVE_REEXEC:-}" ] \
   && arch -arm64 /usr/bin/true 2>/dev/null; then
  echo "Running under Rosetta 2; re-launching natively (arm64)."
  export CHESS_NATIVE_REEXEC=1
  exec arch -arm64 /bin/bash "$0" "$@"
fi

bold() { printf '\033[1m%s\033[0m\n' "$1"; }
ok()   { printf '\033[32m✓\033[0m %s\n' "$1"; }
info() { printf '\033[34m›\033[0m %s\n' "$1"; }
warn() { printf '\033[33m!\033[0m %s\n' "$1"; }

# progress, ensure_uv, use_native_python and ensure_stockfish, shared with the .app launcher.
. scripts/setup_steps.sh

bold "Chess Review MCP — installer"
echo
progress 5 "Preparing setup…"

# 1) uv — self-contained, no pre-existing Python needed. -------------------------------
ensure_uv || exit 1
ok "uv ready ($(uv --version))"

# 2) Build the project environment (downloads a compatible Python if needed). ----------
# Built before Stockfish so the engine step below can run `uv run python`.
progress 25 "Downloading Python & dependencies (largest step)…"
info "Setting up the Python environment with uv (first run downloads Python + deps)…"
use_native_python .venv
FIRST_SETUP=""; [ -d .venv ] || FIRST_SETUP=1
if ! uv sync; then
  # The launcher skips this installer once .venv exists, so don't leave a half-built one behind.
  if [ -n "$FIRST_SETUP" ]; then rm -rf .venv; fi
  warn "Couldn't set up the Python environment. See the uv error above."
  warn "Check your internet connection, then try again."
  exit 1
fi
ok "Environment ready"
progress 70 "Environment ready"

# 3) Stockfish — reuse one, else the OS package manager, else the official static build. --
if ensure_stockfish uv run python; then
  ok "Stockfish ready"
else
  warn "Couldn't install or download Stockfish automatically."
  warn "Install it from https://stockfishchess.org/download/ and re-run this script,"
  warn "or set the Stockfish path in the app's ⚙ Settings panel."
fi

# 4) Record your chess username (optional). --------------------------------------------
# Saved to the user-level settings.json (shared by the app + MCP), NOT a tracked file — so the
# working tree stays clean and the launcher's one-click update can fast-forward without conflicts.
#
# Skipped entirely when non-interactive: the double-click launcher runs this installer with
# CHESS_NONINTERACTIVE=1 (and the user is watching the BROWSER splash, not this terminal), so a
# blocking `read` here would hang first-run forever — the server never starts, the splash never
# redirects, and the app looks frozen. The browser's own first-run prompt (#firstrun) collects the
# username instead. Also skip if stdin isn't a TTY (piped install), as a belt-and-suspenders guard.
progress 94 "Finishing setup…"
echo
if [ -n "${CHESS_NONINTERACTIVE:-}" ] || [ ! -t 0 ]; then
  info "Set your Lichess/Chess.com username on the app's first-run screen (or in ⚙ Settings)."
else
  info "Your Lichess/Chess.com username lets the tool tell which side is 'you' in a game."
  read -r -p "Username (press Enter to skip): " CHESS_USER || CHESS_USER=""
  if [[ -n "${CHESS_USER}" ]]; then
    uv run python - "$CHESS_USER" <<'PY'
import sys
from server.core import settings
settings.update({"username": sys.argv[1]})
PY
    ok "Saved username"
  else
    warn "Skipped — set it later in the app's ⚙ Settings panel if you want auto side-detection."
  fi
fi

# 5) Self-check. -----------------------------------------------------------------------
progress 97 "Almost ready…"
echo
uv run python -m server.doctor || true

progress 98 "Starting the board…"
echo
bold "Done."
echo "Easiest: double-click \"Tintin's AI Chess Analysis.command\" to open the board with your latest Lichess game."
echo "Or try a review from the terminal:"
echo "    uv run python scripts/run_web.py docs/examples/opera-game.pgn white"
echo "Or open Claude Code in this folder and ask it to analyze a game (the 'chess' MCP server is registered)."
