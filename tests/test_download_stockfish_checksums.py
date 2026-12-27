"""Checksum pinning and engine reuse in the Stockfish downloader (scripts/download_stockfish.py)."""
from __future__ import annotations

import hashlib

import pytest

import scripts.download_stockfish as dl


def _archive(tmp_path, data=b"engine-bytes"):
    p = tmp_path / "sf.tar"
    p.write_bytes(data)
    return str(p), hashlib.sha256(data).hexdigest()


def test_matching_checksum_passes(tmp_path):
    path, digest = _archive(tmp_path)
    dl._verify_checksum(path, "asset.tar", {"asset.tar": digest})  # no exception


def test_mismatch_fails_closed(tmp_path):
    path, _ = _archive(tmp_path)
    with pytest.raises(ValueError, match="checksum mismatch"):
        dl._verify_checksum(path, "asset.tar", {"asset.tar": "0" * 64})


def test_unpinned_asset_fails_closed(tmp_path):
    path, digest = _archive(tmp_path)
    with pytest.raises(ValueError, match="no pinned checksum"):
        dl._verify_checksum(path, "other.tar", {"asset.tar": digest})


def test_every_candidate_asset_is_pinned(monkeypatch):
    """Each build the installer can pick, on every platform, must have a pin."""
    pins = dl._load_checksums()
    assert all(len(d) == 64 for d in pins.values())
    for plat, name, machines in [
        ("darwin", "posix", ["arm64", "x86_64"]),
        ("linux", "posix", ["x86_64"]),
        ("win32", "nt", ["AMD64", "ARM64"]),
    ]:
        monkeypatch.setattr(dl.sys, "platform", plat)
        monkeypatch.setattr(dl.os, "name", name)
        ext = ".zip" if name == "nt" else ".tar"
        for m in machines:
            for asset in dl._candidates(force_arch=m):
                assert asset + ext in pins, asset + ext


def test_load_checksums_parses_sha256sum_format(tmp_path):
    f = tmp_path / "sums.txt"
    f.write_text("# comment\n\n" + "a" * 64 + "  one.tar\n" + "B" * 64 + "  *two.zip\n")
    assert dl._load_checksums(str(f)) == {"one.tar": "a" * 64, "two.zip": "b" * 64}


@pytest.mark.parametrize("where", ["common folder", "earlier download"])
def test_an_engine_the_app_would_find_is_reused(tmp_path, monkeypatch, capsys, where):
    managed, common = str(tmp_path / "managed"), str(tmp_path / "common")
    engine = common if where == "common folder" else managed
    monkeypatch.delenv("STOCKFISH_PATH", raising=False)
    monkeypatch.setattr(dl.shutil, "which", lambda name: None)
    monkeypatch.setattr(dl.config, "_COMMON_STOCKFISH_PATHS", [common])
    monkeypatch.setattr(dl.config, "_managed_stockfish_path", lambda: managed)
    monkeypatch.setattr(dl, "_runs_uci", lambda path: True)
    monkeypatch.setattr(dl.sys, "argv", ["download_stockfish.py", "--find"])

    monkeypatch.setattr(dl.config, "STOCKFISH_PATH", dl.config._resolve_stockfish())
    assert dl.main() == 1 and capsys.readouterr().out == ""

    with open(engine, "w"):
        pass
    dl.os.chmod(engine, 0o755)
    monkeypatch.setattr(dl.config, "STOCKFISH_PATH", dl.config._resolve_stockfish())
    assert dl.main() == 0 and capsys.readouterr().out == engine + "\n"


def test_a_cut_short_download_is_not_reused(tmp_path, monkeypatch):
    partial = tmp_path / "stockfish"
    partial.write_text("")
    partial.chmod(0o755)
    monkeypatch.setattr(dl.config, "STOCKFISH_PATH", str(partial))
    monkeypatch.setattr(dl.config, "_managed_stockfish_path", lambda: str(partial))
    monkeypatch.setattr(dl.sys, "argv", ["download_stockfish.py", "--find"])
    assert dl.main() == 1
