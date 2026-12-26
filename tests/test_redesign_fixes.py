"""What a player sees through the board's API when things are unusual: variants, draws, damaged
files, failed syncs and reviews saved by an older version. Engine and network are scripted."""
import json
import time
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from server import config
from server.core import analysis_cache, brilliance, evaluation, game_analysis, history, library
from server.core import session as session_mod
from server.core.game_analysis import analyze_game
from server.web import jobs, routes_history
from server.web.app import create_app

LICHESS = "https://lichess.org/AbCd567{}"
CASTLE_960 = ('[Variant "Chess960"]\n[SetUp "1"]\n[Site "https://lichess.org/Nine6000"]\n'
              '[FEN "bnrbqkr1/pppppppp/8/8/8/8/PPPPPPPP/BNRBQKR1 w KQkq - 0 1"]\n\n1. O-O O-O 2. e4 e5 *')
REPETITION = ('[SetUp "1"]\n[FEN "6k1/5ppp/8/8/8/8/5PPP/3Q2K1 w - - 0 1"]\n[Result "{}"]\n\n'
              '1. Qd2 Kf8 2. Qd1 Kg8 3. Qd2 Kf8 4. Qd1 Kg8 {}')


def pgn_of(n=1, white="tester", moves="1. e4 e5 2. Nf3 Nc6", extra=""):
    return (f'[White "{white}"]\n[Black "Rival"]\n[UTCDate "2025.10.13"]\n[UTCTime "09:00:00"]\n'
            f'[Site "{LICHESS.format(n)}"]\n{extra}\n{moves} *')


def remote(pgn, url=""):
    return SimpleNamespace(url=url, pgn=pgn, to_dict=lambda: {"pgn": pgn, "url": url})


@pytest.fixture
def scores(monkeypatch):
    """Scripted win% for the side to move, by ply (default: level)."""
    table: dict[int, float] = {}
    seen = []

    def position(board, *, depth):
        seen.append(board.fen())
        moves = [m.uci() for m in board.legal_moves]
        return game_analysis._PosEval(table.get(board.ply(), 50.0), 0.0, moves[:1], not moves)

    monkeypatch.setattr(game_analysis, "_evaluate_position", position)

    def no_engine(*a, **k):
        raise OSError("no engine in tests")

    monkeypatch.setattr(brilliance.Verifier, "__call__", no_engine)
    table_and_log = SimpleNamespace(win=table, seen=seen)
    return table_and_log


@pytest.fixture
def board(monkeypatch, tmp_path, scores):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    config_before = (config.LICHESS_USERNAME, config.CHESSCOM_USERNAME, config.USERNAME_ALIASES_RAW)
    config._compose_identity("tester", "", "")
    monkeypatch.setattr(config, "HISTORY_ENABLED", True)
    monkeypatch.setattr(config, "ANALYSIS_CACHE_ENABLED", True)
    previous = session_mod.get_session()
    yield TestClient(create_app(), raise_server_exceptions=False)
    jobs._sync_queue.join()
    session_mod.set_session(previous)
    config._compose_identity(*config_before)


def review(board, pgn, player="white"):
    response = board.post("/api/analyze", json={"pgn": pgn, "player": player})
    assert response.status_code == 200
    return finish(board)


def finish(board):
    deadline = time.monotonic() + 10
    while (status := board.get("/api/analysis-status").json())["status"] == "pending":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    return status


# --- reviews ---------------------------------------------------------------------------
def test_chess960_castling_is_reviewed_and_explained(board):
    assert review(board, CASTLE_960)["status"] == "ready"
    first = board.get("/api/timeline").json()["nodes"][0]
    assert first["move_san"] == "O-O" and first["explanation"]


def test_other_variants_are_refused_before_the_engine_starts(board, scores):
    status = review(board, '[Variant "Crazyhouse"]\n\n1. e4 e5 *')
    assert status["status"] == "error" and "Crazyhouse" in status["error"]
    assert status["retryable"] is False
    assert not scores.seen
    assert board.get("/api/history").json()["games"] == []


def test_a_failing_explanation_does_not_cost_the_review(board, monkeypatch):
    from server.core import move_coach
    monkeypatch.setattr(move_coach, "explain", lambda *a: 1 / 0)
    assert review(board, pgn_of())["status"] == "ready"


def test_a_game_drawn_by_repetition_ends_level(board, scores):
    scores.win.update({p: 95.0 if p % 2 == 0 else 5.0 for p in range(12)})
    assert review(board, REPETITION.format("1/2-1/2", "1/2-1/2"))["status"] == "ready"
    nodes = board.get("/api/timeline").json()["nodes"]
    assert nodes[-1]["win_white"] == 50.0
    assert nodes[-2]["win_white"] == 95.0
    # The same moves in a game that went on (or was won) are still the engine's call.
    review(board, REPETITION.format("1-0", "1-0"))
    assert board.get("/api/timeline").json()["nodes"][-1]["win_white"] == 95.0


def test_completing_a_repetition_when_winning_is_flagged_even_if_the_engine_likes_it():
    import chess
    grade = game_analysis._grade(chess.Board(), chess.Move.from_uci("e2e4"), "e2e4", 95.0, 50.0,
                                 book=False, thresholds=None, ends_in_draw=True)
    assert grade["classification"] == "blunder"


def test_engine_facts_and_explanation_are_separate(board, scores):
    scores.win.update({0: 60.0, 1: 80.0})
    review(board, pgn_of())
    mistake = board.get("/api/session").json()["mistakes"][0]
    assert "Win chance 60.0% → 20.0%" in mistake["comment"] and "Better was" in mistake["comment"]
    assert mistake["explanation"] and "Win chance" not in mistake["explanation"]


def test_estimated_rating_is_opt_in(board):
    review(board, pgn_of(moves="1. h4 h5 2. a4 a5"))
    assert board.get("/api/session").json()["performance"] == {}
    assert board.post("/api/settings", json={"show_game_rating": True}).status_code == 200
    try:
        assert board.get("/api/session").json()["performance"]["white"]
    finally:
        config.SHOW_GAME_RATING = False


def test_only_the_users_own_side_is_theirs(board):
    review(board, pgn_of(), "black")
    session = board.get("/api/session").json()
    assert (session["player"], session["user_side"]) == ("black", "white")
    review(board, pgn_of(2, white="stranger"))
    assert board.get("/api/session").json()["user_side"] is None


# --- damaged or unwritable files ---------------------------------------------------------
def test_games_open_when_history_cannot_be_written(board, monkeypatch):
    def full(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(history, "record_game", full)
    assert review(board, pgn_of())["status"] == "ready"


def test_games_open_when_the_library_file_is_damaged(board, monkeypatch, tmp_path):
    (tmp_path / "library.sqlite3").write_bytes(b"not a database" * 200)
    assert review(board, pgn_of())["status"] == "ready"
    assert len(board.get("/api/history").json()["games"]) == 1
    monkeypatch.setattr(routes_history.lichess, "fetch_user_games", lambda *a, **k: [remote(pgn_of(3))])
    response = board.post("/api/sync/lichess")
    assert response.status_code == 503 and "library" in response.json()["error"]


# --- sync ----------------------------------------------------------------------------------
def test_sync_skips_variants_and_uses_the_shared_game_count(board, monkeypatch):
    asked = []
    def fetch(name, max):
        asked.append(max)
        return [remote(CASTLE_960), remote(pgn_of(4))]
    monkeypatch.setattr(routes_history.lichess, "fetch_user_games", fetch)
    monkeypatch.setattr(config, "CHESSCOM_SYNC_MAX", 7)
    assert board.post("/api/sync/lichess").json()["new_games"] == 1
    jobs._sync_queue.join()
    assert asked == [7]
    assert [g["game_url"] for g in board.get("/api/history").json()["games"]] == [LICHESS.format(4)]


def test_a_failing_synced_game_is_retried_once_then_waits_for_the_user(board, monkeypatch):
    attempts = []
    def fail(*a, **k):
        attempts.append(1)
        raise RuntimeError("engine crashed")
    monkeypatch.setattr(game_analysis, "analyze_game", fail)
    monkeypatch.setattr(routes_history.lichess, "fetch_user_games", lambda *a, **k: [remote(pgn_of(5))])
    for _ in range(4):
        board.post("/api/sync/lichess")
        jobs._sync_queue.join()
    assert len(attempts) == 2
    assert board.get("/api/history").json()["games"][0]["state"] == "failed"
    monkeypatch.setattr(game_analysis, "analyze_game", analyze_game)
    assert review(board, pgn_of(5))["status"] == "ready"
    assert board.get("/api/history").json()["games"][0]["state"] == "reviewed"


def test_opening_a_game_sync_is_reviewing_shows_its_progress(board, monkeypatch):
    halfway, finish_it = Event(), Event()
    def slow(pgn, player="auto", on_progress=None, **k):
        on_progress(3, 9)
        halfway.set()
        assert finish_it.wait(10)
        return analyze_game(pgn, player)
    monkeypatch.setattr(game_analysis, "analyze_game", slow)
    monkeypatch.setattr(routes_history.lichess, "fetch_user_games", lambda *a, **k: [remote(pgn_of(6))])
    try:
        board.post("/api/sync/lichess")
        assert halfway.wait(10)
        board.post("/api/analyze", json={"pgn": pgn_of(6), "player": "white"})
        deadline = time.monotonic() + 5
        while (status := board.get("/api/analysis-status").json())["done"] != 3:
            assert time.monotonic() < deadline
            time.sleep(0.02)
        assert (status["status"], status["total"]) == ("pending", 9)
    finally:
        finish_it.set()
    assert finish(board)["status"] == "ready"


# --- My games -------------------------------------------------------------------------------
@pytest.mark.parametrize("handle", ["tester", ""])
def test_one_row_per_game_from_the_users_side(board, handle):
    config._compose_identity(handle, "", "")
    review(board, pgn_of(), "white")
    review(board, pgn_of(), "black")
    rows = board.get("/api/history").json()["games"]
    assert [r["reviewed_side"] for r in rows] == ["white"]
    assert rows[0]["played_at"] == "2025-10-13T09:00:00Z"


@pytest.mark.parametrize("url, key", [
    ("https://lichess.org/analysis", ""), ("https://lichess.org/training", ""),
    ("https://lichess.org/AbCd5678/black", "lichess:AbCd5678"),
    ("https://www.chess.com/analysis/game/live/123", "chesscom:live:123"),
    ("https://www.chess.com/game/123", "chesscom:live:123"), ("https://www.chess.com/game/live", ""),
])
def test_only_game_links_identify_a_game(url, key):
    assert library.link_key(url) == key


# --- reviews saved by an older version ---------------------------------------------------------
def as_saved_by_v2_2(tmp_path):
    """Rewrite the one saved review the way version 2.2 stored it."""
    file = next((tmp_path / "analysis-cache").glob("*.json"))
    payload = json.loads(file.read_text(encoding="utf-8"))
    payload.pop("signature")
    payload["version"] = 1
    saved = payload["session"]
    saved.update(accuracy_white=99.0, coach_ai_text="Keep this", performance={}, annotation_version=0)
    for node in saved["timeline"]:
        for key in ("cp_white", "line", "accuracy", "explanation", "phase", "win_loss", "forced"):
            node.pop(key, None)
    file.write_text(json.dumps(payload), encoding="utf-8")
    return file


def test_old_reviews_open_with_new_scores_without_the_engine(board, scores, tmp_path):
    scores.win.update({0: 60.0, 1: 80.0, 2: 30.0, 3: 65.0})
    review(board, pgn_of())
    expected = board.get("/api/session").json()
    file = as_saved_by_v2_2(tmp_path)
    (tmp_path / "history" / "games.jsonl").unlink()
    scores.seen.clear()
    assert review(board, pgn_of())["status"] == "ready"
    assert not scores.seen
    upgraded = board.get("/api/session").json()
    for field in ("accuracy_white", "accuracy_black", "phase_accuracy", "num_mistakes"):
        assert upgraded[field] == expected[field], field
    assert session_mod.get_session().coach_ai_text == "Keep this"
    assert json.loads(file.read_text(encoding="utf-8"))["version"] == analysis_cache.CACHE_VERSION
    assert board.get("/api/history").json()["games"][0]["accuracy"] == expected["accuracy_white"]


def test_analysing_again_keeps_the_ai_summary(board, scores, tmp_path, monkeypatch):
    review(board, pgn_of())
    as_saved_by_v2_2(tmp_path)
    monkeypatch.setattr(config, "SWEEP_DEPTH", 20)
    scores.seen.clear()
    review(board, pgn_of())
    assert scores.seen
    assert session_mod.get_session().coach_ai_text == "Keep this"


def test_the_update_does_not_look_like_a_change_in_form(tmp_path):
    def record(day, accuracy, **extra):
        return {"game_id": str(day), "reviewed_side": "white", "player_id": "me", "analyzed_at": str(day),
                "date": f"2026-01-{day:02}", "accuracy": accuracy, **extra}
    for day in range(1, 11):
        history.append_record(record(day, 90.0), str(tmp_path))
    for day in range(11, 14):
        history.append_record(record(day, 80.0, scoring_version=evaluation.SCORING_VERSION), str(tmp_path))
    records = history.load_records(data_dir=str(tmp_path))
    assert history._aggregate(records)["avg_accuracy"] == 80.0
    assert history._aggregate(records)["games"] == 13
    assert history._aggregate(records[:10])["avg_accuracy"] == 90.0


# --- edge cases ------------------------------------------------------------------------------
def test_an_upload_where_every_game_is_a_variant_ends_with_a_final_error(board):
    review(board, pgn_of())
    two = '[Variant "Crazyhouse"]\n[White "a"]\n\n1. e4 e5 *\n\n[Variant "Crazyhouse"]\n[White "b"]\n\n1. d4 d5 *\n'
    assert board.post("/api/analyze-batch", json={"pgn": two}).json()["total_games"] == 2
    status = finish(board)
    assert status["status"] == "error" and status["retryable"] is False
    # The game that was open before must not answer for the failed one.
    assert board.get("/api/session").json() == {"empty": True}


def test_an_unknown_variant_is_not_worth_retrying(board):
    status = review(board, '[Variant "Bughouse"]\n\n1. e4 e5 *')
    assert "Bughouse" in status["error"] and status["retryable"] is False


def test_games_open_with_damaged_history_and_identity_files(board, tmp_path):
    (tmp_path / "history").mkdir()
    (tmp_path / "history" / "games.jsonl").write_bytes(b'\xff\xfe broken\n[1, 2]\n"text"\n')
    (tmp_path / "identities.json").write_bytes(b"\xff\xfe\x00")
    assert review(board, pgn_of())["status"] == "ready"
    assert len(board.get("/api/history").json()["games"]) == 1


def test_a_library_from_the_first_redesign_build_still_works(board, tmp_path):
    import sqlite3
    db = sqlite3.connect(tmp_path / "library.sqlite3")
    db.execute("CREATE TABLE imports (id TEXT PRIMARY KEY, source TEXT NOT NULL, pgn TEXT NOT NULL,"
               " side TEXT NOT NULL, feed_key TEXT, imported_at TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'saved')")
    db.execute("INSERT INTO imports VALUES ('lichess:AbCd5677','lichess',?,'white','','2025','saved')", (pgn_of(7),))
    db.commit()
    db.close()
    assert board.get("/api/history").json()["games"][0]["state"] == "saved"


def test_the_same_name_on_another_site_is_not_the_user(board):
    config._compose_identity("someone", "tester", "")
    review(board, pgn_of())
    assert board.get("/api/session").json()["user_side"] is None


def test_opening_a_failed_game_gives_sync_another_chance(board, monkeypatch):
    def fail(*a, **k):
        raise RuntimeError("engine crashed")
    monkeypatch.setattr(game_analysis, "analyze_game", fail)
    monkeypatch.setattr(routes_history.lichess, "fetch_user_games", lambda *a, **k: [remote(pgn_of(8))])
    for _ in range(3):
        board.post("/api/sync/lichess")
        jobs._sync_queue.join()
    assert review(board, pgn_of(8))["status"] == "error"
    monkeypatch.setattr(game_analysis, "analyze_game", analyze_game)
    board.post("/api/sync/lichess")
    jobs._sync_queue.join()
    assert board.get("/api/history").json()["games"][0]["state"] == "reviewed"


def test_an_old_review_ending_in_checkmate_shows_the_mate(board, monkeypatch, tmp_path):
    fools_mate = pgn_of(9, moves="1. f3 e5 2. g4 Qh4#")
    scripted = game_analysis._evaluate_position
    def position(b, *, depth):
        if b.is_checkmate():
            return game_analysis._PosEval(0.0, -10000.0, [], True)
        return scripted(b, depth=depth)
    monkeypatch.setattr(game_analysis, "_evaluate_position", position)
    review(board, fools_mate)
    as_saved_by_v2_2(tmp_path)
    review(board, fools_mate)
    assert board.get("/api/timeline").json()["nodes"][-1]["cp_white"] <= -10000
