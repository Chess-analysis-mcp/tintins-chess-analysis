"""Conservative, post-review sacrifice recognition. Never changes the sweep or scores."""
from __future__ import annotations

import chess
import chess.engine

from .. import config
from . import engine

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9,
          chess.KING: 0, None: 0}
DEPTH = 18
# Some sharp positions take half a minute to reach DEPTH. A node budget (unlike a time limit) stops
# them at the same point on every computer, so a game always gets the same labels.
NODES = 3_000_000
MIN_DEPTH = 14


class Verifier:
    """Lazy single-threaded checks, independent of the scoring engine's hash and cache."""

    def __init__(self):
        self.worker = None

    def close(self):
        if self.worker:
            try:
                self.worker.quit()
            except chess.engine.EngineError:
                pass
            self.worker = None

    def __call__(self, fen, *, depth, multipv):
        if self.worker is None:
            self.worker = chess.engine.SimpleEngine.popen_uci(config.STOCKFISH_PATH, timeout=15)
            self.worker.configure({"Threads": 1, "Hash": 64})
        board = chess.Board(fen)
        infos = self.worker.analyse(board, chess.engine.Limit(depth=depth, nodes=NODES),
                                    multipv=multipv, game=object())
        if any(info.get("depth", 0) < MIN_DEPTH and not info["score"].is_mate() for info in infos):
            return engine.AnalysisResult(fen, depth, [])  # too shallow to prove anything
        lines = []
        for info in infos:
            score = info["score"].pov(board.turn)
            lines.append(engine.EngineLine(score.score(), score.mate(),
                                           [m.uci() for m in info.get("pv", [])]))
        return engine.AnalysisResult(fen, depth, lines)


def captured(board: chess.Board, move: chess.Move) -> int:
    if board.is_en_passant(move):
        return 1
    return VALUES[board.piece_type_at(move.to_square)]


def exchange(board: chess.Board, square: int, limit: int = 6) -> int:
    """Material a side can take in a legal capture sequence on one square.

    Either side can decline. Pins, checks, x-rays and king safety matter.
    This static screen is not a verdict on compensation elsewhere.
    """
    if limit <= 0 or not board.piece_at(square):
        return 0
    best = 0
    for move in list(board.generate_legal_captures(to_mask=chess.BB_SQUARES[square])):
        gain = captured(board, move) + max(0, VALUES[move.promotion] - 1)
        if gain <= best:
            continue
        board.push(move)
        try:
            best = max(best, gain - exchange(board, square, limit - 1))
        finally:
            board.pop()
    return best


def _offers(before, move, after):
    """Find a specific legal acceptance, not just a piece under attack."""
    credit = captured(before, move)
    for reply in after.generate_legal_captures():
        square = reply.to_square
        piece = after.piece_type_at(square)
        cost = VALUES[piece] - credit
        if VALUES[piece] < 3 or cost < 2:
            continue
        # A piece can also be offered by ignoring an attack on it. Demand a
        # concrete forcing follow-up in that case (checked in _compensation).
        stationary = square != move.to_square
        if stationary and VALUES[piece] < 5 and before.is_attacked_by(after.turn, square):
            continue
        accepted = after.copy(stack=False)
        accepted.push(reply)
        if cost - exchange(accepted, square) < 1:
            continue
        yield accepted, reply, piece, cost, stationary


def _cp(line) -> int:
    if line.mate is not None:
        return 10000 if line.mate > 0 else -10000
    return line.cp if line.cp is not None else -10000


def _compensation(board, line, move, cost, stationary):
    """Require a legal forcing continuation or demonstrated material recovery."""
    b = board.copy(stack=False)
    attacker = b.turn
    checks = captures = net = 0
    involved = False
    moves = []
    for uci in line.pv_uci[:10]:
        m = b.parse_uci(uci)
        gain = captured(b, m)
        if b.turn == attacker:
            checks += int(b.gives_check(m))
            captures += int(gain > 0)
            net += gain
            if len(moves) < 5 and m.from_square == move.to_square:
                involved = True
        else:
            net -= gain
        moves.append(b.san(m))
        b.push(m)
    if not moves or (stationary and not involved):
        return None
    forced_mate = line.mate is not None and line.mate > 0
    if not forced_mate and not (
        checks >= 2 or (checks and captures) or (captures >= 2 and net >= cost)
    ):
        return None
    # Discount an immediately profitable deflection with no further tactical work.
    first = board.parse_uci(line.pv_uci[0])
    if captured(board, first) >= cost and not forced_mate and checks < 2:
        return None
    return moves, net >= cost


def detect(before: chess.Board, move: chess.Move, after: chess.Board, node: dict,
           previous: dict | None = None, *, probe=None) -> dict | None:
    """Annotate only sound, hard-to-replace offers. All scores are mover-relative."""
    if (node.get("classification") not in ("best", "good") or node.get("win_loss", 99) > 2.5
            or node.get("forced") or move.promotion or before.is_castling(move)
            or before.legal_moves.count() <= 1 or after.is_game_over()):
        return None
    if (previous and "x" in previous.get("move_san", "") and before.is_capture(move)
            and previous.get("move_uci", "")[2:4] == chess.square_name(move.to_square)):
        return None
    if before.is_check() and before.legal_moves.count() <= 3:
        return None
    offers = sorted(_offers(before, move, after), key=lambda o: o[3], reverse=True)
    if not offers:
        return None
    search = probe or engine.analyse
    lines = search(before.fen(), depth=DEPTH, multipv=2).lines
    if len(lines) < 2:
        return None
    chosen = next((ln for ln in lines if ln.pv_uci and ln.pv_uci[0] == move.uci()), None)
    if not chosen or _cp(lines[0]) - _cp(chosen) > 25:
        return None
    alternative = next(ln for ln in lines if ln is not chosen)
    value, other = _cp(chosen), _cp(alternative)
    if other >= 300 or value < -55:
        return None
    defense = search(after.fen(), depth=DEPTH, multipv=1)
    if not defense.lines:
        return None
    defense = defense.best
    if _cp(defense) > 55 or (defense.mate is None and defense.cp is None):
        return None
    # An equalising resource must rescue a demonstrably worse alternative.
    if value < 50 and (other > -80 or value - other < 45):
        return None
    for accepted, reply, piece, cost, stationary in offers:
        recovery = search(accepted.fen(), depth=DEPTH, multipv=1)
        if not recovery.lines or _cp(recovery.best) < 50:
            continue
        recovery = recovery.best
        compensation = _compensation(accepted, recovery, move, cost, stationary)
        if not compensation:
            continue
        continuation, recovered = compensation
        # A close runner-up qualifies only for a substantial, difficult investment.
        if value - other < 50 and (cost < 3 or sum("+" in s for s in continuation[::2]) < 2):
            continue
        return {
            "piece": chess.piece_name(piece), "square": chess.square_name(reply.to_square),
            "accept": after.san(reply), "line": continuation, "cost": cost, "recovered": recovered,
            "mate": recovery.mate, "verification_depth": DEPTH,
            "alternative": before.san(before.parse_uci(alternative.pv_uci[0])),
            "alternative_cp": alternative.cp, "alternative_mate": alternative.mate,
        }
    return None
