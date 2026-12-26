#!/usr/bin/env python3
"""Download the official static Stockfish from GitHub into the app's managed engine path.

Used by ``install.sh`` / ``install.ps1`` and the macOS ``.app`` launcher when there's no Stockfish
and no working package manager, and by the in-app arm64 fix. It needs **no package manager, no sudo,
and no PATH changes**: the binary lands at ``config._managed_stockfish_path()``
(``<DATA_DIR>/engine/stockfish[.exe]``), which the app auto-detects via ``config._resolve_stockfish``.
With ``--find`` it only looks for an engine, in the same places as the app, and exits 1 if none.

Needs only the stdlib (urllib / tarfile / zipfile), so it can run with any Python. Picks the build for this
OS + CPU, downloads, extracts just the engine binary, verifies it actually speaks UCI (an
over-aggressive CPU variant would crash), and falls back to a more compatible build if not. On
success it prints the resolved engine path to stdout and exits 0 (also a no-op success when an
engine already exists); on failure it prints a hint to stderr and exits 1.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

# Make `server` importable when run straight from a checkout (this file is <repo>/scripts/).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server import config  # noqa: E402

# Pin the Stockfish release this app is tested against.
TAG = "sf_18"
_BASE = f"https://github.com/official-stockfish/Stockfish/releases/download/{TAG}"

# SHA-256 pins for every asset of TAG (sha256sum format). A download whose hash isn't listed or
# doesn't match is rejected before anything is extracted or run.
# Regenerate with scripts/update_stockfish_checksums.py when TAG changes.
_CHECKSUMS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stockfish_sha256.txt")


def _load_checksums(path: str = _CHECKSUMS_FILE) -> dict[str, str]:
    """{asset filename: lowercase sha256 hex} from the pinned checksum file."""
    out: dict[str, str] = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            digest, _, name = line.partition("  ")
            if digest and name:
                out[name.strip().lstrip("*")] = digest.lower()
    return out


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _verify_checksum(archive: str, filename: str, checksums: dict[str, str] | None = None) -> None:
    """Raise ValueError unless `archive` matches the pinned SHA-256 for `filename` (fails closed)."""
    if checksums is None:
        checksums = _load_checksums()
    expected = checksums.get(filename)
    if not expected:
        raise ValueError(f"no pinned checksum for {filename}; refusing to use the download")
    actual = _sha256_file(archive)
    if actual != expected:
        raise ValueError(
            f"checksum mismatch for {filename} (expected {expected}, got {actual}); "
            "refusing to use the download"
        )


def _candidates(force_arch: str | None = None) -> list[str]:
    """Asset base-names (no extension) to try, best-performing first → most-compatible last.

    Empty when there's no prebuilt static binary for this platform/CPU (e.g. Linux on ARM), so the
    caller falls back to a manual-install hint. ``force_arch`` (or ``CHESS_FORCE_STOCKFISH_ARCH``)
    pins the CPU family — used to fetch the native arm64 build when this process is translated under
    Rosetta 2 and ``platform.machine()`` would otherwise lie ``x86_64``.
    """
    machine = (os.environ.get("PROCESSOR_ARCHITECTURE") or "").lower()
    import platform

    machine = (force_arch or os.environ.get("CHESS_FORCE_STOCKFISH_ARCH") or platform.machine()
               or machine).lower()
    # On macOS, trust the *hardware*: a Rosetta-translated process reports x86_64 from platform.machine()
    # even on Apple Silicon, which would fetch the slow Intel build. config.is_apple_silicon() reads
    # the hardware capability via sysctl, so we pick the native arm64 engine.
    if sys.platform == "darwin" and not force_arch \
            and not os.environ.get("CHESS_FORCE_STOCKFISH_ARCH") and config.is_apple_silicon():
        machine = "arm64"
    if sys.platform == "darwin":
        if machine in ("arm64", "aarch64"):
            return ["stockfish-macos-m1-apple-silicon"]
        return [
            "stockfish-macos-x86-64-avx2",
            "stockfish-macos-x86-64-sse41-popcnt",
            "stockfish-macos-x86-64",
        ]
    if os.name == "nt":
        if "arm" in machine or machine == "aarch64":
            return ["stockfish-windows-armv8"]
        return [
            "stockfish-windows-x86-64-avx2",
            "stockfish-windows-x86-64-sse41-popcnt",
            "stockfish-windows-x86-64",
        ]
    # Linux / other POSIX. The Stockfish release ships only x86-64 Linux statics (ARM Linux has no
    # generic build), so non-x86 returns empty and the installer points the user at a manual install.
    if machine in ("x86_64", "amd64", "x64", "i386", "i686"):
        return [
            "stockfish-ubuntu-x86-64-avx2",
            "stockfish-ubuntu-x86-64-sse41-popcnt",
            "stockfish-ubuntu-x86-64",
        ]
    return []


def _progress_band() -> tuple[str, int, int] | None:
    """Where to report download progress: (file, start_pct, end_pct), or None if not requested.

    The installer sets CHESS_INSTALL_PROGRESS (the splash's progress.js) and, optionally,
    CHESS_INSTALL_PROGRESS_BAND="start,end" — the percentage slice this download owns on the bar.
    """
    path = os.environ.get("CHESS_INSTALL_PROGRESS")
    if not path:
        return None
    band = os.environ.get("CHESS_INSTALL_PROGRESS_BAND", "72,92")
    try:
        start_s, end_s = band.split(",")
        return path, int(start_s), int(end_s)
    except Exception:  # noqa: BLE001 - a malformed band just disables progress reporting
        return None


def _write_progress(path: str, pct: int, step: str) -> None:
    """Atomically write the splash's progress.js (tmp+rename) so it never reads a partial file."""
    step = step.replace("\\", "\\\\").replace('"', '\\"')
    line = (
        "window.__setInstallProgress && window.__setInstallProgress("
        f'{{ pct: {pct}, step: "{step}" }});\n'
    )
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(line)
        os.replace(tmp, path)
    except OSError:
        pass


def _download(url: str, dest_file: str) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "tintins-chess-analysis"})
    band = _progress_band()
    context = ssl.create_default_context()
    try:  # a python.org Python on macOS may have no root certificates of its own
        import certifi

        context.load_verify_locations(certifi.where())
    except ImportError:
        pass
    with urllib.request.urlopen(req, timeout=180, context=context) as resp, open(dest_file, "wb") as out:
        if band is None:
            shutil.copyfileobj(resp, out)
            return
        # Stream in chunks so we can map bytes-downloaded onto the splash's progress bar. The band
        # is the slice of the overall bar this engine download owns; we only rewrite progress.js when
        # the whole-number percent changes, to avoid hammering the disk.
        path, lo, hi = band
        try:
            total = int(resp.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            total = 0
        got = 0
        last = -1
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            out.write(chunk)
            got += len(chunk)
            if total > 0:
                pct = lo + int((hi - lo) * got / total)
                if pct != last:
                    last = pct
                    _write_progress(path, pct, "Downloading the chess engine (Stockfish)…")


def _pick_member(names: list[str], asset: str, want_exe: bool) -> str | None:
    """The archive member that is the engine binary (not the bundled docs/scripts)."""
    target = asset + (".exe" if want_exe else "")
    for name in names:  # exact basename match (e.g. stockfish/stockfish-ubuntu-x86-64-avx2)
        if os.path.basename(name) == target:
            return name
    for name in names:  # heuristic fallback: a stockfish-* binary
        base = os.path.basename(name)
        if not base or name.endswith("/"):
            continue
        if not base.lower().startswith("stockfish"):
            continue
        if want_exe and base.lower().endswith(".exe"):
            return name
        if not want_exe and "." not in base:  # the POSIX binary has no extension
            return name
    return None


def _extract_binary(archive: str, asset: str, dest: str) -> bool:
    """Write just the engine binary from `archive` to `dest`. True on success."""
    want_exe = os.name == "nt"
    if archive.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            member = _pick_member(zf.namelist(), asset, want_exe)
            if not member:
                return False
            with zf.open(member) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
        return True
    with tarfile.open(archive) as tf:
        member = _pick_member(tf.getnames(), asset, want_exe)
        if not member:
            return False
        src = tf.extractfile(member)
        if src is None:
            return False
        with src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out)
    return True


def _runs_uci(path: str) -> bool:
    """Confirm the binary launches and speaks UCI (catches an unsupported-CPU build that crashes)."""
    try:
        proc = subprocess.run(
            [path], input="uci\nquit\n", capture_output=True, text=True, timeout=20
        )
    except Exception:  # noqa: BLE001 - any launch failure means this build is unusable here
        return False
    return "uciok" in (proc.stdout or "")


def main() -> int:
    # CHESS_FORCE_STOCKFISH_DOWNLOAD=1 forces a fresh managed download even when a (possibly
    # wrong-arch) engine already exists — the "swap to the native arm64 build" path.
    force = os.environ.get("CHESS_FORCE_STOCKFISH_DOWNLOAD") == "1"

    dest = config._managed_stockfish_path()
    if not force:
        existing = config.find_stockfish() or config.find_stockfish(dest)
        # Our own download may have been cut short, so make sure that one runs.
        if existing and (existing != dest or _runs_uci(dest)):
            print(existing)
            return 0
        if "--find" in sys.argv:
            return 1

    candidates = _candidates()
    if not candidates:
        sys.stderr.write(
            "No prebuilt Stockfish is published for this platform/CPU. Install it from "
            "https://stockfishchess.org/download/ and set the Stockfish path in Settings.\n"
        )
        return 1

    os.makedirs(os.path.dirname(dest), exist_ok=True)
    ext = ".zip" if os.name == "nt" else ".tar"
    for asset in candidates:
        url = f"{_BASE}/{asset}{ext}"
        tmp = tempfile.mkdtemp()
        try:
            archive = os.path.join(tmp, "sf" + ext)
            sys.stderr.write(f"Downloading {asset}{ext} ({TAG})...\n")
            _download(url, archive)
            _verify_checksum(archive, f"{asset}{ext}")
            if not _extract_binary(archive, asset, dest):
                sys.stderr.write(f"  {asset}: engine binary not found in the archive — skipping.\n")
                continue
            if os.name != "nt":
                os.chmod(dest, 0o755)
            if _runs_uci(dest):
                print(dest)
                return 0
            sys.stderr.write(f"  {asset} didn't run on this CPU — trying a more compatible build...\n")
            try:
                os.remove(dest)
            except OSError:
                pass
        except Exception as exc:  # noqa: BLE001 - try the next candidate, then report failure
            sys.stderr.write(f"  {asset}: {exc}\n")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    sys.stderr.write(
        "Could not download Stockfish (check your internet connection). Install it from "
        "https://stockfishchess.org/download/ and set the Stockfish path in Settings.\n"
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
