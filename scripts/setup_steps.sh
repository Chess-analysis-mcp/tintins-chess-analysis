# Setup steps shared by install.sh and the .app launcher (scripts/build_app.sh), which source this
# file. The .app is read-only, so nothing here may write next to it. Works in macOS's bash 3.2.

# Report install progress to the browser loading splash. The launcher points CHESS_INSTALL_PROGRESS
# at a `progress.js` sitting next to the splash's loading.html; the splash re-loads it as a <script>
# and moves its bar. Unset (a plain terminal `./install.sh`) → a no-op. Written atomically (tmp+mv)
# so the splash never reads a half-written file. See frontend/loading.html for the reader side.
progress() {
  [ -n "${CHESS_INSTALL_PROGRESS:-}" ] || return 0
  local pct="$1" step="${2:-}"
  step="${step//\\/\\\\}"; step="${step//\"/\\\"}"   # JS-string-safe
  { printf 'window.__setInstallProgress && window.__setInstallProgress({ pct: %s, step: "%s" });\n' \
      "$pct" "$step" > "$CHESS_INSTALL_PROGRESS.tmp" \
    && mv -f "$CHESS_INSTALL_PROGRESS.tmp" "$CHESS_INSTALL_PROGRESS"; } 2>/dev/null || true
}

# Install uv (manages Python + dependencies; needs no Python itself) unless it's already here.
ensure_uv() {
  # Pinned installer, verified before it runs. It then fetches that uv release and checks the
  # binary's own checksum. To bump: change both values here (hash = sha256 of
  # https://astral.sh/uv/<ver>/install.sh) and the two in install.ps1.
  local version="0.12.20"
  local sha256="9d229407e2263bde4dcab27eca4aa0886fda54dbcd3da81c8e54d17bbe3fd7bc"
  local tmp got
  command -v uv >/dev/null 2>&1 && return 0
  command -v curl >/dev/null 2>&1 \
    || { echo "'curl' is needed to download uv. Install curl, then try again." >&2; return 1; }
  progress 8 "Installing the package manager (uv)…"
  echo "Installing uv (manages Python + dependencies for this project)…"
  tmp="$(mktemp)" || return 1
  curl -LsSf -o "$tmp" "https://astral.sh/uv/$version/install.sh" \
    || { rm -f "$tmp"; echo "Couldn't download uv. Check your internet connection, then try again." >&2; return 1; }
  if command -v sha256sum >/dev/null 2>&1; then got="$(sha256sum "$tmp")"; else got="$(shasum -a 256 "$tmp")"; fi
  [ "${got%% *}" = "$sha256" ] \
    || { rm -f "$tmp"; echo "uv installer checksum mismatch; refusing to run it." >&2; return 1; }
  sh "$tmp"; rm -f "$tmp"
  # uv installs to ~/.local/bin (or ~/.cargo/bin); make it visible for the rest of this run.
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
  command -v uv >/dev/null 2>&1 \
    || { echo "uv didn't install, or isn't on PATH. Open a new terminal and try again." >&2; return 1; }
}

# On Apple Silicon, pin a native arm64 Python even if uv itself is an Intel build (installed under
# Rosetta), and drop the Python environment $1 if an earlier Rosetta run built it with an Intel one.
use_native_python() {
  [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ] || return 0
  export UV_PYTHON="${UV_PYTHON:-cpython-3.13-macos-aarch64}"
  if [ -e "$1/bin/python" ] && ! file -bL "$1/bin/python" | grep -q arm64; then
    echo "Removing an Intel (x86_64) Python environment left by a Rosetta run: $1"
    rm -rf "$1"
  fi
}

# Reuse a Stockfish the app can find, else install one: the OS package manager if there is one,
# else (or if that fails) the official build. Prints its path. The arguments are the command that
# runs the project's Python, which must be set up by now.
ensure_stockfish() {
  local native=""
  progress 72 "Setting up the chess engine (Stockfish)…"
  "$@" scripts/download_stockfish.py --find && return 0
  echo "Installing the Stockfish engine…"
  if [ "$(uname)" = "Darwin" ] && command -v brew >/dev/null 2>&1; then
    # Under Rosetta 2 on Apple Silicon the native /opt/homebrew brew refuses to run ("Cannot install
    # under Rosetta 2 in ARM default prefix"), so start it natively. An Intel brew in /usr/local
    # can't run as arm64.
    if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ] \
       && [ "$(brew --prefix 2>/dev/null)" = "/opt/homebrew" ]; then
      native="arch -arm64"
    fi
    $native brew install stockfish
  elif command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update && sudo apt-get install -y stockfish
  elif command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y stockfish
  elif command -v pacman >/dev/null 2>&1; then
    sudo pacman -S --noconfirm stockfish
  fi
  # Finds what was just installed, or downloads into the app's data folder. It reports real
  # byte-percent into this band, so the splash bar actually moves.
  CHESS_INSTALL_PROGRESS_BAND=72,92 "$@" scripts/download_stockfish.py
}
