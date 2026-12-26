"""One review path for the terminal and the board: trial reviews, reuse, and who gets the screen.
Everything goes through the MCP tool and the HTTP API, with a scripted engine."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from server import ai_coach, config, mcp_server
from server.core import brilliance, chat_store, engine, identity, reviews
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
    monkeypatch.setattr(ai_coach, "coach_summary_ai", lambda sess: "About the trial")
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
    monkeypatch.setattr(ai_coach, "coach_summary_ai", lambda sess: "Well played")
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


def test_a_failed_terminal_review_leaves_a_game_still_being_reviewed_alone(board, stockfish):
    stockfish.hold = True
    open_game(board, A, wait=False)
    assert stockfish.reached.wait(10)
    with pytest.raises(Exception, match="Crazyhouse"):
        mcp_server.analyze_game('[Variant "Crazyhouse"]\n\n1. e4 e5 *')
    assert board.get("/api/analysis-status").json()["status"] == "pending"
    stockfish.release.set()
    until(lambda: board.get("/api/analysis-status").json()["status"] == "ready")
    assert on_screen(board)["pgn"] == A


# --- one at a time -------------------------------------------------------------------------
def test_the_same_game_is_never_analysed_twice_at_once(board, stockfish, monkeypatch):
    remote = SimpleNamespace(url="", pgn=A, to_dict=lambda: {"pgn": A})
    monkeypatch.setattr(routes_history.lichess, "fetch_user_games", lambda *a, **k: [remote])
    stockfish.hold = True
    with ThreadPoolExecutor(1) as terminal:
        board.post("/api/sync/lichess")
        assert stockfish.reached.wait(10)
        asked = threading.Event()
        review = reviews.review
        monkeypatch.setattr(reviews, "review", lambda *a, **k: (asked.set(), review(*a, **k))[1])
        answer = terminal.submit(mcp_server.analyze_game, A, "white")
        assert asked.wait(10)
        board.post("/api/analyze-batch", json={"pgn": A + "\n\n" + B, "player": "white"})
        until(lambda: board.get("/api/analysis-status").json()["done"] == 1)
        assert not answer.done()
        stockfish.release.set()
        answer.result(10)
    until(lambda: board.get("/api/analysis-status").json()["status"] == "ready")
    until(lambda: board.get("/api/history").json()["pending"] == 0)
    assert stockfish.most_active == 1
    assert stockfish.runs == 2  # A once, B once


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


# --- uploads of many games -----------------------------------------------------------------
C, D, E = pgn_of(3, "1. c4 c5 2. g3 g6"), pgn_of(4, "1. Nf3 d5 2. g3 c6"), pgn_of(5, "1. b3 e5 2. Bb2 Nc6")
ODD = '[Variant "Crazyhouse"]\n[White "tester"]\n[Black "Rival"]\n\n1. e4 e5 *'


def upload(board, *games, **body):
    response = board.post("/api/analyze-batch", json={"pgn": "\n\n".join(games), "player": "white", **body})
    assert response.status_code == 200
    return response.json()


def all_done(board):
    until(lambda: board.get("/api/analysis-status").json()["status"] != "pending"
          and board.get("/api/history").json()["pending"] == 0)


def saved_states(board):
    """Game number -> state (an upload may save a game with other white space than the test has)."""
    return {g["game_url"][-1]: g["state"] for g in board.get("/api/history").json()["games"]}


def test_an_upload_goes_on_whatever_is_opened_meanwhile(board, stockfish):
    stockfish.hold = True
    upload(board, B, A, C)
    assert stockfish.reached.wait(10)  # the queue is at A
    until(lambda: board.get("/api/analysis-status").json()["status"] == "ready")
    assert on_screen(board)["pgn"].strip() == B
    assert board.get("/api/history").json()["pending"] == 2
    assert saved_states(board) == {"1": "queued", "2": "reviewed", "3": "queued"}
    open_game(board, D)  # doesn't wait for the queue
    assert on_screen(board)["pgn"] == D
    mcp_server.analyze_game(E, "white")
    stockfish.release.set()
    all_done(board)
    assert saved_states(board) == dict.fromkeys("12345", "reviewed")
    assert on_screen(board)["pgn"] == E


def test_opening_another_game_before_the_first_is_ready_stops_nothing(board, stockfish):
    stockfish.hold = True
    upload(board, A, B, C)
    assert stockfish.reached.wait(10)
    open_game(board, D)
    until(lambda: board.get("/api/history").json()["pending"] == 0)  # the rest don't wait for the first
    stockfish.release.set()
    until(lambda: saved_states(board) == dict.fromkeys("1234", "reviewed"))
    assert on_screen(board)["pgn"] == D


def test_a_bad_first_game_makes_way_for_the_next_good_one(board, stockfish):
    upload(board, ODD, ODD.replace("Rival", "Other"), B, ODD.replace("Rival", "Third"), C)
    all_done(board)
    assert board.get("/api/analysis-status").json()["status"] == "ready"
    assert on_screen(board)["pgn"].strip() == B
    assert saved_states(board) == {"2": "reviewed", "3": "reviewed"}
    assert stockfish.runs == 2


def test_uploading_the_same_games_again_changes_nothing(board, stockfish, tmp_path):
    upload(board, A, B, B, C)
    all_done(board)
    records = tmp_path / "history" / "games.jsonl"
    before, runs = records.read_bytes(), stockfish.runs
    assert before.count(b"\n") == runs == 3
    assert not (tmp_path / "profiles").exists()  # built from the records whenever it is needed
    assert upload(board, A, B, C)["status"] == "ready"
    all_done(board)
    for file in (tmp_path / "analysis-cache").glob("*.json"):  # as when it was dropped to save space
        file.unlink()
    upload(board, D, B, C)
    all_done(board)
    assert records.read_bytes().startswith(before) and records.read_bytes().count(b"\n") == 4
    assert stockfish.runs == 4
    assert saved_states(board) == dict.fromkeys("1234", "reviewed")


def test_an_upload_retries_games_sync_has_given_up_on(board, stockfish, monkeypatch):
    remote = SimpleNamespace(url="", pgn=A, to_dict=lambda: {"pgn": A})
    monkeypatch.setattr(routes_history.lichess, "fetch_user_games", lambda *a, **k: [remote])
    stockfish.broken = True
    for _ in range(2):
        board.post("/api/sync/lichess")
        all_done(board)
    stockfish.broken = False
    assert board.post("/api/sync/lichess").json()["pending"] == 0
    assert states(board) == {A: "failed"}
    upload(board, B, A)
    all_done(board)
    assert saved_states(board) == {"1": "reviewed", "2": "reviewed"}


@pytest.mark.parametrize("named", ["", "Me2"])
def test_the_uploader_is_me_in_every_game_of_the_upload(board, tmp_path, named):
    mine = [g.replace('"tester"', '"Someone"').replace('"Rival"', '"Me2"') for g in (A, B, C)]
    mine[1] = mine[1].replace('"Someone"', '"Else"')
    open_game(board, mine[2])  # looked at from the other side first: not known to be mine yet
    upload(board, *mine, player="auto", username=named)
    all_done(board)
    games = board.get("/api/history").json()["games"]
    assert [(g["is_me"], g["reviewed_side"], g["state"]) for g in games] == [(True, "black", "reviewed")] * 3
    records = [json.loads(line) for line in (tmp_path / "history" / "games.jsonl").read_text().splitlines()]
    assert [r["player_id"] for r in records[1:]] == ["tester"] * 3


@pytest.mark.parametrize("filed", [None, "unknown", "club night"])  # what older versions wrote
def test_an_upload_from_several_events_is_mine(board, tmp_path, filed):
    if filed:
        (tmp_path / "identities.json").write_text(json.dumps(
            {"tester": {"aliases": [{"name": "Me2", "platform": filed}]}}))
    events = ["Club night", "City open", "?"]
    upload(board, *[f'[Event "{event}"]\n[Site "Town {event}"]\n[White "Me2"]\n[Black "{event} X"]\n\n1. e4 e5 *'
                    for event in events], player="auto")
    all_done(board)
    assert [g["is_me"] for g in board.get("/api/history").json()["games"]] == [True] * 3
    records = (tmp_path / "history" / "games.jsonl").read_text().splitlines()
    assert [json.loads(line)["player_id"] for line in records] == ["tester"] * 3
    # Someone else, on a site we know.
    assert identity.resolve_identity({"White": "Me2", "Site": "https://lichess.org/abcd1234"}, "white")[0] == "me2"


@pytest.mark.parametrize("tags", ["", '[Event "Casual game"]\n', '[Site "?"]\n[Event "?"]\n'])
def test_an_upload_that_names_no_site_is_still_mine(board, tmp_path, tags):
    games = [f'{tags}[White "Me2"]\n[Black "{other}"]\n[Date "2025.10.13"]\n\n1. e4 e5 *' for other in ("X", "Y")]
    upload(board, *games, player="auto")
    all_done(board)
    assert [g["is_me"] for g in board.get("/api/history").json()["games"]] == [True, True]
    assert on_screen(board)["user_side"] == "white"
    records = tmp_path / "history" / "games.jsonl"
    saved = [json.loads(line) for line in records.read_text().splitlines()]
    assert [r["player_id"] for r in saved] == ["tester"] * 2
    # Older versions saved such games under the raw handle, with python-chess's "?" for a missing tag.
    records.write_text("".join(json.dumps({**r, "player_id": "me2", "platform": "?  " + (
        "casual game" if "Casual" in tags else "?")}) + "\n" for r in saved))
    assert [g["is_me"] for g in board.get("/api/history").json()["games"]] == [True, True]


def test_an_upload_is_reviewed_with_history_off(board, stockfish, monkeypatch):
    monkeypatch.setattr(config, "HISTORY_ENABLED", False)
    upload(board, A, B)
    all_done(board)
    assert stockfish.runs == 2 and saved_states(board) == {}


def test_requests_that_arrive_in_the_wrong_order(board, stockfish):
    """The last thing the user opened stays on the screen; the others are still reviewed."""
    open_game(board, D, opening=["page", 3])
    assert upload(board, A, B, opening=["page", 1])["first_side"] == "white"
    open_game(board, C, opening=["page", 2], saved=False)
    all_done(board)
    assert on_screen(board)["pgn"] == D
    assert saved_states(board) == dict.fromkeys("1234", "reviewed")
    open_game(board, B, opening=["page", 4])
    assert on_screen(board)["pgn"].strip() == B
    open_game(board, C, opening=["the page after a reload", 1])
    assert on_screen(board)["pgn"] == C
    open_game(board, A)
    assert on_screen(board)["pgn"].strip() == A


# --- questions to the coach ----------------------------------------------------------------
def test_a_question_during_a_review_belongs_to_that_game(board, stockfish, monkeypatch):
    prompts, sessions = [], []

    def answer(prompt, session_id=None, **_):
        prompts.append(prompt)
        sessions.append(session_id)
        return {"answer": "ANSWER", "session_id": f"conversation {len(prompts)}"}
    monkeypatch.setattr(ai_coach.ai, "chat", answer)
    chat_store.clear()

    def ask(question, pgn, player="auto"):
        body = {"question": question, "pgn": pgn, "player": player}
        assert board.post("/api/chat", json=body).json()["answer"] == "ANSWER"

    def conversation():
        return [m["text"] for m in board.get("/api/chat-history").json()["messages"][::2]]

    blitz = B.replace("[Site", '[TimeControl "180+0"]\n[Site')
    open_game(board, blitz)
    ask("About B", blitz, "white")
    assert "This is a blitz game" in prompts[-1]
    stockfish.hold = True
    open_game(board, A, wait=False)
    assert stockfish.reached.wait(10)
    ask("About A", A)
    assert sessions == [None, None] and "blitz" not in prompts[-1]
    ask("More about A", A)
    assert sessions[-1] == "conversation 2"
    assert conversation() == ["About B"]
    stockfish.release.set()
    all_done(board)
    assert conversation() == ["About A", "More about A"]
    open_game(board, blitz)
    assert conversation() == ["About B"]
    board.post("/api/chat", json={"question": "About a puzzle"})
    assert conversation() == ["About B"] and "blitz" not in prompts[-1]
