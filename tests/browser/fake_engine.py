"""A tiny stand-in for Stockfish, so the browser tests need no engine and always get the same review.

It speaks enough UCI for python-chess and judges a move by the material it wins or loses once the
captures on one square are played out, plus mate in one for either side. That is weak chess, but it
does call a hung piece a blunder.

While the file named by FAKE_ENGINE_HOLD exists it doesn't answer, which lets a test look at the
board in the middle of a review.
"""
import os
import sys
import time

import chess

VALUE = {chess.PAWN: 100, chess.KNIGHT: 300, chess.BISHOP: 310, chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}
MATE = 100_000


def gain(board, move):
    """Material won by `move`, letting both sides recapture on the same square with their cheapest piece."""
    captured = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
    won = VALUE[captured] if captured else 0
    if move.promotion:
        won += VALUE[move.promotion] - VALUE[chess.PAWN]
    board.push(move)
    recaptures = [m for m in board.legal_moves if m.to_square == move.to_square]
    if recaptures and board.piece_at(move.to_square):
        cheapest = min(recaptures, key=lambda m: VALUE[board.piece_type_at(m.from_square)])
        won -= max(0, gain(board, cheapest))
    board.pop()
    return won


def mates(board, move):
    if not board.gives_check(move):
        return False
    board.push(move)
    mate = board.is_checkmate()
    board.pop()
    return mate


def judge(board, move):
    """(score for the side to move, the best reply) after `move`."""
    if mates(board, move):
        return MATE, None
    captured = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
    won = VALUE[captured] if captured else 0
    if move.promotion:
        won += VALUE[move.promotion] - VALUE[chess.PAWN]
    centre = 3 - max(abs(chess.square_file(move.to_square) - 3.5), abs(chess.square_rank(move.to_square) - 3.5))
    board.push(move)
    reply, loss = None, 0
    for answer in sorted(board.legal_moves, key=chess.Move.uci):
        if mates(board, answer):
            board.pop()
            return -MATE, answer
        if board.is_capture(answer) or answer.promotion:
            threat = gain(board, answer)
            if threat > loss:
                reply, loss = answer, threat
    if reply is None:
        reply = min(board.legal_moves, key=chess.Move.uci, default=None)
    board.pop()
    return won - loss + int(centre * 4), reply


def search(board, count, depth):
    material = sum(VALUE[p.piece_type] * (1 if p.color == board.turn else -1) for p in board.piece_map().values())
    judged = [(move, *judge(board, move)) for move in sorted(board.legal_moves, key=chess.Move.uci)]
    judged.sort(key=lambda item: -item[1])
    for number, (move, score, reply) in enumerate(judged[:count], 1):
        value = f"mate {1 if score > 0 else -1}" if abs(score) == MATE else f"cp {material + score}"
        line = " ".join(m.uci() for m in (move, reply) if m)
        print(f"info depth {depth} multipv {number} score {value} nodes 1000 nps 1000 time 1 pv {line}")
    print("bestmove", judged[0][0].uci() if judged else "(none)", flush=True)


def main():
    board, count, hold = chess.Board(), 1, os.environ.get("FAKE_ENGINE_HOLD", "")
    for raw in sys.stdin:
        words = raw.split()
        if not words:
            continue
        if words[0] == "uci":
            print("id name Test Engine\nid author tests")
            print("option name Threads type spin default 1 min 1 max 64")
            print("option name Hash type spin default 16 min 1 max 4096")
            print("option name MultiPV type spin default 1 min 1 max 256")
            print("option name UCI_Chess960 type check default false")
            print("uciok", flush=True)
        elif words[0] == "isready":
            print("readyok", flush=True)
        elif words[:3] == ["setoption", "name", "MultiPV"]:
            count = int(words[-1])
        elif words[0] == "position":
            moves = words[words.index("moves") + 1:] if "moves" in words else []
            if words[1] == "startpos":
                board = chess.Board()
            else:
                board = chess.Board(" ".join(words[2:8]))
            for move in moves:
                board.push_uci(move)
        elif words[0] == "go":
            while hold and os.path.exists(hold):
                time.sleep(0.02)
            search(board, count, words[words.index("depth") + 1] if "depth" in words else 10)
        elif words[0] == "quit":
            return


if __name__ == "__main__":
    main()
