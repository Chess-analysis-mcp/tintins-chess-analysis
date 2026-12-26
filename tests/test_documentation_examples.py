"""Keep the walkthrough replayable without a network or an engine."""
from pathlib import Path

import chess.pgn


EXAMPLES = Path(__file__).resolve().parents[1] / "docs" / "examples"


def test_walkthrough_game():
    with (EXAMPLES / "opera-game.pgn").open(encoding="utf-8") as stream:
        game = chess.pgn.read_game(stream)
    assert game and not game.errors
    board = game.board()
    moves = list(game.mainline_moves())
    assert len(moves) == 33
    for ply, move in enumerate(moves, start=1):
        if ply == 19:
            assert board.san(move) == "Nxb5"
        board.push(move)
    assert board.is_checkmate() and board.result() == "1-0"


def test_sacrifice_studies_have_legal_start_positions_and_acceptances():
    pairs = []
    with (EXAMPLES / "brilliant-positions.pgn").open(encoding="utf-8") as stream:
        while game := chess.pgn.read_game(stream):
            board = game.board()
            assert board.is_valid() and not game.errors
            sequence = []
            for move in game.mainline_moves():
                sequence.append(board.san(move))
                board.push(move)
            pairs.append(sequence)
    assert pairs == [["Be6", "Bxb6"], ["Rxd4", "cxd4"], ["Nxb5", "cxb5"], ["Qxd7+", "Kxd7"]]
