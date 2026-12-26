"""Regression coverage for review scores, history, caching and Chess.com imports."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from server import config
from server.core import analysis_cache, evaluation, game_analysis, history, identity
from server.core.session import ReviewSession
from server.core.summary import summarize_session
from server.web import routes_history


@pytest.mark.parametrize("value", [0.0, 6.5, 85.0, 100.0])
def test_constant_accuracy_is_preserved(value):
    assert evaluation.aggregate_accuracy([value] * 5) == pytest.approx(value)


def test_large_loss_carries_weight_without_zeroing_the_game():
    result = evaluation.aggregate_accuracy([100, 100, 100, 100, 0])
    assert 0 < result < 80
    assert evaluation.aggregate_accuracy([0, 100]) == evaluation.aggregate_accuracy([100, 0])
    assert evaluation.classify(90, 50, is_best=True) == "best"


def test_performance_is_monotone_and_shrinks_short_samples():
    rating = evaluation.performance_rating
    assert rating([]) is None
    assert 1200 < rating([92]) < rating([92] * 30)
    assert 100 <= rating([1] * 30) < rating([71] * 30) < 1200
    assert rating([100] * 100) == 3000


def test_both_players_scored_independently_of_headers(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(game_analysis.openings, "is_named_position", lambda _: False)
    depths = []

    def position(board, *, depth):
        depths.append(depth)
        # Changing the score after the recommended move is horizon noise.
        return game_analysis._PosEval(65, 165, ["e2e4" if board.fullmove_number == 1 and board.turn
                                                  else next(iter(board.legal_moves)).uci()], False)

    monkeypatch.setattr(game_analysis, "_evaluate_position", position)
    games = [
        game_analysis.analyze_game(
            f'[WhiteElo "{elo}"]\n[BlackElo "{3200 - elo}"]\n\n1. e4 e5 2. Nf3 Nc6 *', player
        )
        for elo, player in [(400, "white"), (2600, "black")]
    ]
    first, second = games
    assert set(depths) == {config.SWEEP_DEPTH}
    assert first.performance == second.performance
    assert first.accuracy_white == second.accuracy_white
    assert first.accuracy_black == second.accuracy_black
    assert first.timeline[0]["accuracy"] == 100
    assert first.timeline[0]["classification"] == "best"
    assert first.timeline[1]["classification"] == "blunder"
    assert first.timeline[1]["cp_white"] == -165
    assert first.performance["white"] > first.performance["black"]
    monkeypatch.setattr(config, "SHOW_GAME_RATING", True)
    assert summarize_session(second)["performance"] == first.performance


def test_history_played_order_ignores_import_order(monkeypatch):
    def row(played, imported, legacy=False):
        stamp = f"2026-03-01T{played}"
        return {"analyzed_at": imported, "date": "2026-03-01", "white": played,
                "pgn": f'[UTCDate "2026.03.01"]\n[UTCTime "{played}"]\n\n1. e4 *',
                "played_at": None if legacy else stamp}

    records = [row("08:00:00", "2026-05-01"), row("17:20:00", "2026-04-02", True),
               row("11:00:00", "2026-04-04"), {"date": "2026-02-28", "white": "older"}]
    monkeypatch.setattr(history, "load_records", lambda **kw: records)
    monkeypatch.setattr(identity, "me_matcher", lambda _: (None, lambda r: True))
    assert [r["white"] for r in history.history_rows()] == ["17:20:00", "11:00:00", "08:00:00", "older"]


def test_cache_misses_after_engine_depth_or_pgn_change(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "SWEEP_DEPTH", 16)
    monkeypatch.setattr(config, "ANALYSIS_CACHE_ENABLED", True)
    pgn = "1. e4 *"
    analysis_cache.store(ReviewSession(pgn=pgn, player="white", sweep_depth=16, timeline=[{"move_uci": "e2e4"}]))
    assert analysis_cache.load(pgn, "white")
    assert analysis_cache.load('[White "Other"]\n\n' + pgn, "white") is None
    monkeypatch.setattr(config, "SWEEP_DEPTH", 18)
    assert analysis_cache.load(pgn, "white") is None
    monkeypatch.setattr(config, "SWEEP_DEPTH", 16)
    monkeypatch.setattr(config, "STOCKFISH_PATH", str(tmp_path / "another-engine"))
    assert analysis_cache.load(pgn, "white") is None


def test_sync_recognises_numeric_and_pgn_urls(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "CHESSCOM_USERNAME", "MyName")
    monkeypatch.setattr(config, "HISTORY_ENABLED", True)
    base = "https://www.chess.com/game/live/"
    def game(number, link):
        pgn = f'[Link "{base}{link}"]\n[Black "MyName"]\n\n1. e4 e5 *'
        return SimpleNamespace(url=base + number, pgn=pgn, to_dict=lambda: {"pgn": pgn})
    games = [game("100", "known/"), game("101", "also-known"), game("102", "new")]
    for link in ("known", "101"):
        history.append_record({"game_url": base + link, "game_id": link, "reviewed_side": "black"})
    monkeypatch.setattr(routes_history.chesscom, "fetch_user_games", lambda *a, **k: games)
    start = Mock(return_value=1)
    monkeypatch.setattr(routes_history.jobs, "queue_reviews", start)
    body = routes_history.SyncBody(username="myname")
    assert json.loads(routes_history.post_sync_chesscom(body).body)["new_games"] == 1
    queued = [r for r in start.call_args.args[0] if r["state"] != "reviewed"]
    assert [(r["pgn"], r["reviewed_side"]) for r in queued] == [(games[2].pgn, "black")]
    assert json.loads(routes_history.post_sync_chesscom(body).body)["new_games"] == 0
    assert len(routes_history.library.rows()) == 3
