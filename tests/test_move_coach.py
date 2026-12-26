"""Explanations are grounded in the legal position, not text from PGN comments."""
import chess
import pytest

from server.core import brilliance, move_coach
from server.core.session import ReviewSession


def explanation(board, san, kind="best", best=None, reply=None, mate=None):
    move = board.parse_san(san)
    after = board.copy()
    after.push(move)
    return move_coach.explain(board, move, after,
                              {"classification": kind, "line": best or []},
                              {"line": reply or [], "mate_white": mate})


def test_development_attacks_the_queen():
    board = chess.Board()
    for move in ("e4", "e5", "Nf3", "Qh4"):
        board.push_san(move)
    text = explanation(board, "Nxh4")
    assert "queen on h4" in text
    board = chess.Board()
    for move in ("e4", "d5", "exd5", "Qxd5"):
        board.push_san(move)
    text = explanation(board, "Nc3")
    assert "develops the knight" in text and "queen on d5" in text


def test_castling_and_en_passant():
    b = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    assert "rook to f1" in explanation(b, "O-O", "good")
    b = chess.Board()
    for san in ("e4", "a6", "e5", "d5"):
        b.push_san(san)
    assert "d5 en passant" in explanation(b, "exd6")


def test_only_proven_mate_count_is_reported():
    b = chess.Board()
    b.push_san("f3")
    b.push_san("e5")
    text = explanation(b, "g4", "blunder", reply=["Qh4#"], mate=-1)
    assert "Black" in text and "mate in 1" in text and "Qh4#" in text
    assert "force mate" not in explanation(b, "g4", "mistake", reply=["Qh4#"])
    b.push_san("g4")
    assert "no legal escape" in explanation(b, "Qh4#")


def test_lost_queen_and_stronger_alternative():
    b = chess.Board()
    for san in ("e4", "e5", "Nf3"):
        b.push_san(san)
    text = explanation(b, "Qh4", "blunder", reply=["Nxh4"])
    assert "queen on h4" in text and "Nxh4" in text
    text = explanation(chess.Board(), "a3", "inaccuracy", best=["e4"], reply=["BAD"])
    assert "bishop on f1" in text and "BAD" not in text


def test_coach_preserves_existing_scores_and_handles_missing_engine():
    b = chess.Board()
    for san in ("e4", "e5", "Bc4", "Nc6"):
        b.push_san(san)
    n = {"fen":b.fen(), "move_uci":"c4f7", "classification":"good",
         "win_loss":0.1, "accuracy":99.2, "cp_white":34, "win_white":52.0}
    b.push_san("Bxf7+")
    session = ReviewSession(pgn="", player="white", timeline=[n, {"fen": b.fen()}],
                            accuracy_white=79.4, performance={"white":1250})
    def unavailable(*a, **k):
        raise FileNotFoundError()
    move_coach.annotate(session, verifier=unavailable)
    assert session.timeline[0]["explanation"]
    assert session.timeline[0]["classification"] == "good"
    assert session.accuracy_white == 79.4 and session.performance == {"white":1250}
    assert all(session.timeline[0][key] == value for key, value in n.items())


@pytest.mark.parametrize("line, san", [
    ("e4 e5", "Nf3"), ("e4 e5 Nf3 Nc6 Bb5 a6", "Bxc6"), ("e4 d5 exd5", "Qxd5")
])
def test_ordinary_moves_never_trigger_verification(line, san):
    board = chess.Board()
    for move in line.split():
        board.push_san(move)
    m = board.parse_san(san)
    after = board.copy()
    after.push(m)
    def unexpected(*args, **kwargs):
        pytest.fail("no verification expected")
    assert brilliance.detect(board, m, after, {"classification":"best", "win_loss":0},
                             {"move_san":line.split()[-1], "move_uci":board.peek().uci()},
                             probe=unexpected) is None


def line_event(moves_before, line):
    board = chess.Board()
    for san in moves_before.split():
        board.push_san(san)
    return move_coach._material_event(move_coach._safe_line(board, line.split()), board.turn)


def test_a_queen_trade_is_not_a_won_queen():
    # White wins one pawn on the way to trading queens.
    event = line_event("e4 d5", "exd5 Nf6 d4 Nxd5 Nf3 e5 dxe5")
    assert event is None or event[2] != "queen on d8"
    board = chess.Board("3qk3/8/8/3p4/4P3/8/8/3QK3 w - - 0 1")
    text = explanation(board, "Ke2", "mistake", best=["exd5", "Qxd5", "Qxd5"])
    assert "picks up the queen on d5" in text  # the pawn is recaptured, then the queen is lost
    board = chess.Board("3qk3/8/4p3/3p4/4P3/8/8/3QK3 w - - 0 1")
    text = explanation(board, "Ke2", "mistake", best=["exd5", "Qxd5", "Qxd5", "exd5"])
    assert "queen" not in text


def test_a_mixed_exchange_reports_only_the_overall_gain():
    board = chess.Board("3qk3/8/8/4p3/8/5N2/8/3QK3 w - - 0 1")
    text = explanation(board, "Kf1", "mistake", best=["Nxe5", "Qxd1+", "Kxd1"])
    assert "picks up the queen" not in text
    assert "pawn" in text


def test_capturing_the_same_piece_is_not_missing_it():
    board = chess.Board("4k3/8/8/3n4/4P3/2N5/8/4K3 w - - 0 1")
    text = explanation(board, "exd5", "inaccuracy", best=["Nxd5"])
    assert "misses" not in text and "Nxd5" in text


def test_sacrifice_text_claims_recovery_only_when_proven():
    board = chess.Board()
    move = board.parse_san("e4")
    after = board.copy()
    after.push(move)
    proof = {"line": ["Qh5"], "piece": "rook", "square": "a1", "accept": "Qxa1", "mate": None}
    node = {"classification": "brilliant", "sacrifice": proof}
    assert "recovers material" not in move_coach.explain(board, move, after, node, {})
    proof["recovered"] = True
    assert "recovers material" in move_coach.explain(board, move, after, node, {})


def test_a_piece_won_back_later_in_the_line_is_not_won():
    board = chess.Board("rn1k1bnr/ppp2ppp/8/4pb2/4N3/8/PP3PPP/R1BQKB1R w KQ - 0 1")
    for reply in ("Kc8 h3 Bxe4 Qg4+ Nd7 Qxe4", "Bxe4 Qa4+ Nc6 Qxe4"):
        text = explanation(board, "a3", "mistake", reply=reply.split())
        assert "picks up the knight" not in text and "lets Black take" not in text
