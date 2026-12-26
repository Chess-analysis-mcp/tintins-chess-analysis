"""Game imports are durable, idempotent and independent of the current review."""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest

from server import config
from server.core import analysis_cache, game_analysis, history, library, session
from server.web import jobs, routes_history as api


@pytest.fixture(autouse=True)
def isolated_library(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "CHESSCOM_USERNAME", "Tester")
    monkeypatch.setattr(config, "LICHESS_USERNAME", "different")
    monkeypatch.setattr(config, "HISTORY_ENABLED", True)
    monkeypatch.setattr(config, "ANALYSIS_CACHE_ENABLED", True)
    previous = session.get_session()
    yield
    jobs._sync_queue.join()
    session.set_session(previous)


def game(link, time="09:00:00", white="tester"):
    pgn = (f'[White "{white}"]\n[Black "Rival"]\n[UTCDate "2025.10.13"]\n'
           f'[UTCTime "{time}"]\n[Site "{link}"]\n\n1. e4 e5 *')
    return SimpleNamespace(url=link, pgn=pgn, to_dict=lambda: {"pgn": pgn, "url": link})


def review(pgn, player="white", **kwargs):
    return session.ReviewSession(
        pgn=pgn, player=player, headers=library.multipgn.headers_of(pgn),
        sweep_depth=16, accuracy_white=84.6, coach_ai_text="Keep this",
        timeline=[{"move_uci": "e2e4"}, {"move_uci": "e7e5"}, {}],
    )


def test_durable_before_analysis_and_no_duplicate_on_race():
    row = game("https://lichess.org/AbCd5678/white")
    def add(_):
        return library.ingest([(row.pgn, row.url, "auto")], "lichess", "tester")
    with ThreadPoolExecutor(4) as pool:
        assert sum(len(items) for items in pool.map(add, range(4))) == 1
    assert library.link_key(row.url) == library.link_key("https://lichess.org/AbCd5678#5")
    assert library.rows()[0]["state"] == "saved"
    assert not history.load_records()


def test_imports_keep_distinct_games_with_identical_moves_and_both_cached():
    older = game("https://www.chess.com/game/live/1")
    newer = game("https://www.chess.com/game/live/2", "13:45:00")
    for item in (newer, older):
        result = review(item.pgn)
        analysis_cache.store(result)
        history.record_game(result)
    history.record_game(review(newer.pgn, "black"))
    rows = library.rows()
    assert [r["game_url"] for r in rows] == [newer.url, older.url]
    assert all(analysis_cache.load(item.pgn, "white", saved=True) for item in (older, newer))
    assert all(r["source"] == "chesscom" for r in rows)


def test_navigation_does_not_cancel_sync_or_replace_the_board(monkeypatch):
    first = game("https://www.chess.com/game/live/555")
    second = game("https://www.chess.com/game/live/666", "10:00:00")
    entered, finish = Event(), Event()
    def analyze(pgn, player="white", **kw):
        entered.set()
        assert finish.wait(5)
        return review(pgn, player)
    monkeypatch.setattr(game_analysis, "analyze_game", analyze)
    monkeypatch.setattr(api.chesscom, "fetch_user_games", lambda *a, **k: [first, second])
    try:
        assert json.loads(api.post_sync_chesscom().body)["new_games"] == 2
        assert entered.wait(5)
        assert [row["state"] for row in api.get_history()["games"]] == ["queued", "queued"]
        other = review(game("https://lichess.org/another1", white="different").pgn)
        analysis_cache.store(other)
        assert jobs.start(other.pgn, "white", saved=True)["status"] == "ready"
        assert json.loads(api.post_sync_chesscom().body)["new_games"] == 0
    finally:
        finish.set()
        jobs._sync_queue.join()
    assert session.get_session().pgn == other.pgn
    assert len(library.rows()) == 3
    assert all(row["state"] == "reviewed" for row in library.rows())


def test_retry_failure_does_not_destroy_cached_scores(monkeypatch):
    old = game("https://lichess.org/aaaa2222", white="different")
    fresh = game("https://lichess.org/aaaa3333", white="different")
    previous = review(old.pgn)
    history.record_game(previous)
    analysis_cache.store(previous)
    monkeypatch.setattr(config, "SWEEP_DEPTH", 20)
    monkeypatch.setattr(api.lichess, "fetch_user_games", lambda *a, **k: [fresh, old])
    def fail(*a, **kw):
        raise RuntimeError("no engine")
    monkeypatch.setattr(game_analysis, "analyze_game", fail)
    api.post_sync_lichess()
    jobs._sync_queue.join()
    assert {r["state"] for r in library.rows()} == {"failed", "reviewed"}
    assert analysis_cache.load(old.pgn, "white", saved=True).coach_ai_text == "Keep this"
    monkeypatch.setattr(game_analysis, "analyze_game", review)
    api.post_sync_lichess()
    jobs._sync_queue.join()
    assert len(history.load_records()) == 2
    assert all(row["state"] == "reviewed" for row in library.rows())


def test_browsing_unlinked_handles_and_disabled_history(monkeypatch):
    entry = game("https://www.chess.com/game/live/321")
    monkeypatch.setattr(api.chesscom, "fetch_user_games", lambda *a, **k: [entry])
    assert api.get_chesscom_games("other").status_code == 200
    assert api.post_sync_chesscom(api.SyncBody(username="other")).status_code == 400
    assert library.rows() == []
    monkeypatch.setattr(config, "HISTORY_ENABLED", False)
    assert api.post_sync_chesscom().status_code == 409
    assert not library.ingest([(entry.pgn, "", "white")], "pgn")


def test_manual_pgn_comments_and_spacing_do_not_duplicate():
    pgn = game("Local").pgn
    assert library.ingest([(pgn, "", "white")], "pgn")
    assert not library.ingest([(pgn.replace("e4", "e4 {note} "), "", "white")], "pgn")
    history.record_game(review(pgn))
    assert len(library.rows()) == 1
    assert library.rows()[0]["source"] == "pgn"
