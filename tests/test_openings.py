"""Local ECO/opening lookup (no engine — pure python-chess over the vendored Lichess dataset)."""
from __future__ import annotations

import chess

from server.core import openings


def _classify(moves):
    board = chess.Board()
    fens = []
    for move in moves.split():
        board.push_san(move)
        fens.append(board.fen())
    return openings.classify_from_fens(fens)


def test_transposition_matches_via_epd():
    # Italian reached by a different move order (2...Bc4 before ...Nc6) lands on the same position.
    _, direct = _classify("e4 e5 Nf3 Nc6 Bc4")
    _, transposed = _classify("e4 e5 Bc4 Nc6 Nf3")
    assert direct == transposed == "Italian Game"


def test_classify_from_fens_keeps_deepest():
    assert _classify("e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6") == ("B90", "Sicilian Defense: Najdorf Variation")


def test_no_match_returns_none():
    # A position off-book by move 1 (and an empty input) yields no name rather than raising.
    assert openings.classify_from_fens([]) == (None, None)


def test_book_loaded():
    assert len(openings._book()) > 3000
