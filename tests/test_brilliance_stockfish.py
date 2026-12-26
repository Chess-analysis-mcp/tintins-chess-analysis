"""Opt-in real Stockfish checks. CHESS_TEST_ENGINE should point to Stockfish 19.

Positions are move facts from the historical games cited in docs/move-coach.md.
Both the performed move and the acceptance are played through the normal reviewer.
"""
import os

import chess
import chess.pgn
import pytest

from server import config
from server.core import brilliance, engine, game_analysis

pytestmark = pytest.mark.skipif(not os.getenv("CHESS_TEST_ENGINE"), reason="requires Stockfish 19")


@pytest.fixture(scope="module", autouse=True)
def stockfish():
    engine.restart()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "STOCKFISH_PATH", os.environ["CHESS_TEST_ENGINE"])
        patch.setattr(config, "ENGINE_THREADS", 1)
        yield
        engine.restart()


@pytest.mark.parametrize("fen,san,reply,expected", [
    ("r3r1k1/pp3pbp/1qp3p1/2B5/2BP2b1/Q1n2N2/P4PPP/3R1K1R b - - 3 17", "Be6", "Bxb6", True),
    ("b2r3r/k4p1p/p2q1np1/NppP4/3p1Q2/P4PPB/1PP4P/1K1RR3 w - - 1 24", "Rxd4", "cxd4", True),
    ("rn2kb1r/p3qppp/2p2n2/1p2p1B1/2B1P3/1QN5/PPP2PPP/R3K2R w KQkq - 0 10", "Nxb5", "cxb5", True),
    ("1r2k1r1/pbppnp1p/1b3P2/8/Q7/B1PB1q2/P4PPP/3R2K1 w - - 0 21", "Qxd7+", "Kxd7", True),
    ("4kb1r/p2n1ppp/4q3/4p1B1/4P3/1Q6/PPP2PPP/2KR4 w k - 0 16", "Qb8+", "Nxb8", False),
    ("3rkb1r/p2nqppp/5n2/1B2p1B1/4P3/1Q6/PPP2PPP/2KR3R w k - 3 13", "Rxd7", "Rxd7", False),
])
def test_historical_review(fen, san, reply, expected):
    board = chess.Board(fen)
    side = "white" if board.turn else "black"
    game = chess.pgn.Game()
    game.setup(board)
    game.add_variation(board.push_san(san)).add_variation(board.push_san(reply))
    session = game_analysis.analyze_game(str(game), side, depth=20)
    n = session.timeline[0]
    assert (n["classification"] == "brilliant") is expected
    assert n["classification"] == session.all_moves[0].classification
    assert n["accuracy"] == 100
    if expected:
        assert n["sacrifice"]["accept"] == reply
        assert n["base_classification"] == "best"
        assert reply in n["explanation"]
    assert session.timeline[1]["classification"] != "brilliant"


@pytest.mark.parametrize("line,san", [
    ("e4 e5 Bc4 Nc6", "Bxf7+"), ("e4 e5 Qh5 Nc6", "Qxe5+"),
    ("e4 e5 Nf3 Nc6 Bb5 a6", "Bxc6"), ("e4 d5 exd5", "Qxd5"),
    ("e4 e5", "Nf3"), ("e4 c5", "Nf3"),
])
def test_negative_controls_even_with_perfect_input_label(line, san):
    board = chess.Board()
    for move in line.split():
        board.push_san(move)
    move = board.parse_san(san)
    after = board.copy()
    after.push(move)
    probe = brilliance.Verifier()
    try:
        # Even if the initial sweep called an unsound offer Best, reject it.
        assert not brilliance.detect(board, move, after, {"classification":"best", "win_loss":0},
                                     {"move_san":line.split()[-1], "move_uci":board.peek().uci()}, probe=probe)
    finally:
        probe.close()
