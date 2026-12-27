"""The one check for "is there an engine?", used by the setup check, Settings and puzzles."""
from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient

from server import config
from server.web.app import create_app


def reported():
    """What each screen says about the configured engine."""
    client = TestClient(create_app())
    return {client.get("/api/doctor").json()["checks"]["stockfish"]["ok"],
            client.get("/api/settings").json()["stockfish_ok"],
            client.get("/api/puzzle/config").json()["has_engine"]}


@pytest.fixture
def engine(tmp_path, monkeypatch):
    path = tmp_path / "engine" / "stockfish.exe"
    path.parent.mkdir()
    path.write_text("")
    path.chmod(0o755)
    monkeypatch.setattr(config, "STOCKFISH_PATH", str(path))
    return path


def test_an_engine_that_exists(engine):
    assert reported() == {True}


def test_a_configured_path_that_is_missing(engine):
    engine.unlink()
    assert reported() == {False}


def test_a_folder_is_not_an_engine(engine, monkeypatch):
    monkeypatch.setattr(config, "STOCKFISH_PATH", str(engine.parent))
    assert reported() == {False}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no executable bit")
def test_a_file_that_cannot_be_run(engine):
    engine.chmod(0o644)
    assert reported() == {False}


def test_a_windows_path(monkeypatch):
    path = r"C:\Users\me\AppData\Roaming\Tintin\data\engine\stockfish.exe"
    monkeypatch.setattr(config, "STOCKFISH_PATH", path)
    monkeypatch.setattr(config.shutil, "which", lambda name: None)
    assert reported() == {False}
    monkeypatch.setattr(os.path, "isfile", lambda name: name == path)
    monkeypatch.setattr(os, "access", lambda name, mode: name == path)
    assert config.find_stockfish() == path
