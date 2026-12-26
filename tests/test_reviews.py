"""One review path for the terminal and the board: trial reviews, reuse, and who gets the screen.
Everything goes through the MCP tool and the HTTP API, with a scripted engine."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from server import claude_bridge, config, mcp_server
from server.core import brilliance, engine
from server.core import session as session_mod
from server.web import routes_history
from server.web.app import create_app


def pgn_of(n, moves="1. e4 e5 2. Nf3 Nc6"):
    return (f'[White "tester"]\n[Black "Rival"]\n[UTCDate "2025.10.13"]\n[WhiteElo "1500"]\n'
            f'[Site "https://lichess.org/AbCd567{n}"]\n\n{moves} *')


A, B = pgn_of(1), pgn_of(2, "1. d4 d5 2. c4 e6")


class Engine:
    """Level everywhere. A review of a game whose first move is `hold`ed waits for `release`."""

    def __init__(self):
        self.runs = 0  # reviews that asked about the starting position
        self.active = self.most_active = 0
        self.broken = False
        self.hold = False
        self.reached, self.release = threading.Event(), threading.Event()

    def analyse(self, fen, *, depth=16, multipv=1, chess960=False):
        if self.broken:
            raise RuntimeError("engine crashed")
        if fen.startswith("rnbqkbnr/pppppppp/8/8/8/8"):
            self.runs += 1
        if self.hold and fen.startswith("rnbqkbnr/pppppppp/8/8/4P3"):  # after 1. e4: game A
            self.active += 1
            self.most_active = max(self.active, self.most_active)
            self.reached.set()
            assert self.release.wait(10)
            self.active -= 1
        return engine.AnalysisResult(fen, depth, [engine.EngineLine(0, None, [])])


@pytest.fixture
def stockfish(monkeypatch):
    fake = Engine()
    monkeypatch.setattr(engine, "analyse", fake.analyse)

    def no_engine(*a, **k):
        raise OSError("no engine in tests")
    monkeypatch.setattr(brilliance.Verifier, "__call__", no_engine)
    yield fake
    fake.release.set()


@pytest.fixture
def board(monkeypatch, tmp_path, stockfish):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "HISTORY_ENABLED", True)
    monkeypatch.setattr(config, "ANALYSIS_CACHE_ENABLED", True)
    monkeypatch.setattr(config, "COACH_AI_PERSIST", True)
    monkeypatch.setattr(config, "PLAYER_ELO", None)
    monkeypatch.setattr(config, "WEB_OPEN", False)
    before = (config.LICHESS_USERNAME, config.CHESSCOM_USERNAME, config.USERNAME_ALIASES_RAW)
    config._compose_identity("tester", "", "")
    previous = session_mod.get_session()
    yield TestClient(create_app())
    session_mod.set_session(previous)
    config._compose_identity(*before)


def until(ready):
    deadline = time.monotonic() + 10
    while not ready():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def open_game(board, pgn, wait=True, **body):
    assert board.post("/api/analyze", json={"pgn": pgn, "player": "white", "saved": True, **body}).status_code == 200
    if wait:
        until(lambda: board.get("/api/analysis-status").json()["status"] != "pending")


def on_screen(board):
    return board.get("/api/session").json()


def saved_files(folder):
    return {str(f): f.read_bytes() for f in folder.rglob("*") if f.is_file() and "sqlite" not in f.name}


def states(board):
    return {g["pgn"]: g["state"] for g in board.get("/api/history").json()["games"]}


# --- trial reviews -------------------------------------------------------------------------
@pytest.mark.parametrize("level", [{"elo": 2600}, {"sensitivity": "master"}])
def test_a_trial_is_shown_but_nothing_is_saved(board, tmp_path, monkeypatch, level):
    open_game(board, A)
    normal, files = on_screen(board), saved_files(tmp_path)
    stats = board.get("/api/insights").json()

    trial = mcp_server.analyze_game(A, "white", **level)
    assert trial["trial"] is True and "not saved" in trial["note"]
    assert trial["thresholds"] != normal["thresholds"]
    assert on_screen(board)["thresholds"] == trial["thresholds"]
    monkeypatch.setattr(claude_bridge, "coach_summary_ai", lambda sess: "About the trial")
    assert board.post("/api/coach").json()["summary"] == "About the trial"

    assert saved_files(tmp_path) == files
    assert board.get("/api/insights").json() == stats
    open_game(board, A)
    assert on_screen(board) == normal
    assert board.post("/api/coach", json={}).json().get("cached") is None  # not the trial's text


def test_a_trial_of_a_new_game_also_saves_a_normal_review(board, stockfish):
    trial = mcp_server.analyze_game(A, "white", elo=2600)
    assert on_screen(board)["thresholds"] == trial["thresholds"]
    assert states(board) == {A: "reviewed"}
    runs = stockfish.runs
    open_game(board, A)
    assert stockfish.runs == runs
    normal = on_screen(board)
    assert normal["trial"] is False and normal["review_elo"] == 1300


@pytest.mark.parametrize("source", ["explicit", "sensitivity:master"])
def test_a_trial_saved_by_an_older_version_is_replaced_on_open(board, stockfish, tmp_path, source):
    open_game(board, A)
    normal = on_screen(board)
    file = next((tmp_path / "analysis-cache").glob("*.json"))
    payload = json.loads(file.read_text(encoding="utf-8"))
    payload["session"].update(elo_source=source, thresholds=[2.5, 5, 7.5], coach_ai_text="About the trial")
    file.write_text(json.dumps(payload), encoding="utf-8")
    runs = stockfish.runs
    open_game(board, A)
    assert stockfish.runs == runs + 1
    assert on_screen(board) == normal
    saved = json.loads(file.read_text(encoding="utf-8"))["session"]
    assert saved["thresholds"] == normal["thresholds"] and saved["coach_ai_text"] is None


# --- reuse ---------------------------------------------------------------------------------
def test_the_terminal_reuses_a_saved_review_until_settings_change_or_asked(board, stockfish, monkeypatch, tmp_path):
    open_game(board, A)
    history_file = tmp_path / "history" / "games.jsonl"
    lines = history_file.read_text().count("\n")
    result = mcp_server.analyze_game(A, "white")
    assert stockfish.runs == 1 and history_file.read_text().count("\n") == lines
    assert result["trial"] is False and result["player_id"] == "tester"

    forgotten = []
    monkeypatch.setattr(engine, "forget", lambda: forgotten.append(1))
    mcp_server.analyze_game(A, "white", fresh=True)
    assert stockfish.runs == 2 and forgotten

    monkeypatch.setattr(config, "PLAYER_ELO", 2200)
    monkeypatch.setattr(claude_bridge, "coach_summary_ai", lambda sess: "Well played")
    open_game(board, A)  # the board shows the review it has...
    board.post("/api/coach")  # ...and saving its summary doesn't make it a 2200 review
    assert stockfish.runs == 2
    assert mcp_server.analyze_game(A, "white")["review_elo"] == 2200
    assert stockfish.runs == 3


# --- who gets the screen -------------------------------------------------------------------
def test_a_terminal_review_beats_the_board_review_it_overtook(board, stockfish):
    stockfish.hold = True
    open_game(board, A, wait=False)
    assert stockfish.reached.wait(10)
    mcp_server.analyze_game(B, "white")
    assert on_screen(board)["mistakes"] == [] and on_screen(board)["pgn"] == B
    assert board.get("/api/analysis-status").json()["status"] == "ready"
    stockfish.release.set()
    until(lambda: states(board)[A] == "reviewed")
    assert on_screen(board)["pgn"] == B
    assert board.get("/api/analysis-status").json()["status"] == "ready"


def test_a_board_review_beats_the_terminal_review_it_overtook(board, stockfish):
    stockfish.hold = True
    with ThreadPoolExecutor(1) as terminal:
        answer = terminal.submit(mcp_server.analyze_game, A, "white")
        assert stockfish.reached.wait(10)
        open_game(board, B)
        stockfish.release.set()
        assert "another game" in answer.result(10)["note"]
    assert on_screen(board)["pgn"] == B
    assert states(board) == {A: "reviewed", B: "reviewed"}


def test_a_failed_terminal_review_leaves_the_open_game_alone(board, stockfish):
    open_game(board, A)
    with pytest.raises(Exception, match="Crazyhouse"):
        mcp_server.analyze_game('[Variant "Crazyhouse"]\n\n1. e4 e5 *')
    assert on_screen(board)["pgn"] == A
    assert board.get("/api/analysis-status").json()["status"] == "ready"


# --- one at a time -------------------------------------------------------------------------
def test_the_same_game_is_never_analysed_twice_at_once(board, stockfish, monkeypatch):
    remote = SimpleNamespace(url="", pgn=A, to_dict=lambda: {"pgn": A})
    monkeypatch.setattr(routes_history.lichess, "fetch_user_games", lambda *a, **k: [remote])
    stockfish.hold = True
    with ThreadPoolExecutor(1) as terminal:
        board.post("/api/sync/lichess")
        assert stockfish.reached.wait(10)
        answer = terminal.submit(mcp_server.analyze_game, A, "white")
        until(lambda: board.get("/api/analysis-status").json()["done"] == 1)  # it waits, showing sync's progress
        board.post("/api/analyze-batch", json={"pgn": A + "\n\n" + B, "player": "white"})
        until(lambda: board.get("/api/analysis-status").json()["done"] == 1)
        assert not answer.done()
        stockfish.release.set()
        answer.result(10)
    until(lambda: board.get("/api/analysis-status").json()["status"] == "ready")
    assert stockfish.most_active == 1
    assert stockfish.runs == 2  # A once, B once
    until(lambda: board.get("/api/history").json()["pending"] == 0)


def test_a_failed_review_does_not_block_the_next_one(board, stockfish):
    stockfish.broken = True
    for _ in range(2):
        with pytest.raises(RuntimeError):
            mcp_server.analyze_game(A, "white")
    open_game(board, A)
    assert board.get("/api/analysis-status").json()["status"] == "error"
    assert states(board) == {A: "failed"}
    stockfish.broken = False
    open_game(board, A)
    assert states(board) == {A: "reviewed"}
