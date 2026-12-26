"""The themes behind a mistake (hung piece, missed fork, time trouble) and the phase of the game.

Cheap static rules over positions and moves we already have: no engine, at most two plies.
"""
from __future__ import annotations

from typing import Optional

import chess

from server import config

# Static piece values for the "is this piece hanging" heuristic (king effectively infinite).
_PIECE_VALUE = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 100,
}

# Human-readable labels for the coaching profile / chat injection.
LABELS = {
    "hung_piece": "hanging pieces (leaving a piece en prise)",
    "pawn_grab": "greedy pawn-grabbing",
    "missed_capture": "missing free material",
    "missed_fork": "missing forks",
    "allowed_fork": "walking into forks",
    "allowed_mate": "allowing forced mate",
    "back_rank": "back-rank weaknesses",
    "missed_mate": "missing forced mates",
    "time_trouble": "blundering in time pressure (low clock)",
}


def time_control_base(time_control: str) -> Optional[float]:
    """Base seconds from a PGN TimeControl ("600+0", "300+5", "600"); None if unknown/correspondence."""
    tc = (time_control or "").strip()
    if not tc or tc in ("-", "?"):
        return None
    head = tc.split("+", 1)[0]
    if "/" in head:  # correspondence ("1/259200" = days), not a sudden-death clock
        return None
    try:
        base = float(head)
    except ValueError:
        return None
    return base if base > 0 else None


def time_motifs(
    clock_after: Optional[float], opp_clock: Optional[float], base: Optional[float]
) -> list[str]:
    """`time_trouble` when the move was made on a low clock, or far behind the opponent.

    Needs PGN [%clk] data; returns [] when clocks are absent (graceful on PGNs without timing).
    """
    if clock_after is None:
        return []
    low_absolute = clock_after <= 30 or (base is not None and clock_after <= 0.10 * base)
    much_less_than_opp = (
        opp_clock is not None
        and opp_clock > 0
        and clock_after <= 0.5 * opp_clock
        and clock_after <= (0.20 * base if base else 60)
    )
    return ["time_trouble"] if (low_absolute or much_less_than_opp) else []


def piece_value(piece: Optional[chess.Piece]) -> int:
    return _PIECE_VALUE.get(piece.piece_type, 0) if piece else 0


def is_hanging(board: chess.Board, square: int) -> bool:
    """Static SEE-lite: is the piece on `square` left en prise (undefended, or won by a
    cheaper attacker)? `board` is the position with that piece already on the board."""
    piece = board.piece_at(square)
    if piece is None:
        return False
    attackers = board.attackers(not piece.color, square)
    if not attackers:
        return False
    defenders = board.attackers(piece.color, square)
    cheapest = min(piece_value(board.piece_at(sq)) for sq in attackers)
    return (not defenders) or cheapest < piece_value(piece)


def _is_fork(board: chess.Board, move: chess.Move) -> bool:
    """Does `move` (by board.turn) land a piece that forks >= 2 valuable enemy targets?

    A "valuable" target is the enemy king (check) or a piece worth at least as much as the
    forking piece. We require either a check or an undefended target (so it actually wins),
    and that the forking piece isn't itself simply hanging to a cheaper piece.
    """
    forker = board.turn
    b = board.copy(stack=False)
    b.push(move)
    pf = b.piece_at(move.to_square)
    if pf is None or pf.color != forker:
        return False
    a_val = piece_value(pf)
    targets = [
        (sq, b.piece_at(sq))
        for sq in b.attacks(move.to_square)
        if b.piece_at(sq)
        and b.piece_at(sq).color != forker
        and (b.piece_at(sq).piece_type == chess.KING or piece_value(b.piece_at(sq)) >= a_val)
    ]
    if len(targets) < 2:
        return False
    gives_check = any(p.piece_type == chess.KING for _, p in targets)
    undefended = any(
        p.piece_type != chess.KING and not b.attackers(not forker, sq)
        for sq, p in targets
    )
    if not (gives_check or undefended):
        return False
    # The forking piece must not just hang for free (then the opponent escapes by taking it).
    enemy = b.attackers(not forker, move.to_square)
    if enemy:
        own = b.attackers(forker, move.to_square)
        if not own and min(piece_value(b.piece_at(s)) for s in enemy) < a_val:
            return False
    return True


def _allowed_opponent_fork(board: chess.Board) -> bool:
    """In the position after our move (board.turn = opponent), can the opponent fork us?"""
    return any(_is_fork(board, mv) for mv in board.legal_moves)


def _allowed_mate_in_1(board: chess.Board) -> Optional[chess.Move]:
    """The opponent's mate-in-1 in this position, if any (board.turn = opponent)."""
    for mv in board.legal_moves:
        board.push(mv)
        mate = board.is_checkmate()
        board.pop()
        if mate:
            return mv
    return None


def _is_back_rank_mate(board: chess.Board, mate_move: chess.Move, victim: chess.Color) -> bool:
    """Is `mate_move` a rook/queen mate delivered on `victim`'s back rank?"""
    piece = board.piece_at(mate_move.from_square)
    if piece is None or piece.piece_type not in (chess.ROOK, chess.QUEEN):
        return False
    back = 0 if victim == chess.WHITE else 7
    return chess.square_rank(mate_move.to_square) == back


def _back_rank_weak(board: chess.Board, color: chess.Color) -> bool:
    """Structural back-rank weakness for `color`: king boxed on its back rank (no luft) while
    the opponent has a rook/queen on a file with no friendly pawn (i.e. it can reach the rank)."""
    king_sq = board.king(color)
    if king_sq is None:
        return False
    back = 0 if color == chess.WHITE else 7
    if chess.square_rank(king_sq) != back:
        return False
    forward = back + (1 if color == chess.WHITE else -1)
    king_file = chess.square_file(king_sq)
    # No luft: every square in front of the king is occupied by one of the king's own pieces.
    for df in (-1, 0, 1):
        f = king_file + df
        if 0 <= f <= 7:
            occ = board.piece_at(chess.square(f, forward))
            if occ is None or occ.color != color:
                return False  # an escape square exists
    opp = not color
    for sq, piece in board.piece_map().items():
        if piece.color == opp and piece.piece_type in (chess.ROOK, chess.QUEEN):
            f = chess.square_file(sq)
            file_pawns = any(
                board.piece_at(chess.square(f, r)) == chess.Piece(chess.PAWN, color)
                for r in range(8)
            )
            if not file_pawns:
                return True
    return False


def tag_motifs(
    fen_before: str,
    move_uci: str,
    best_uci: Optional[str],
    win_swing: float,
    eval_before: float,
) -> list[str]:
    """Best-effort motif tags for one flagged move, from data we already have (no engine).

    Tags fall into three buckets: what we did wrong with our move (`pawn_grab`, `hung_piece`),
    what we missed (`missed_capture`, `missed_fork`, `missed_mate`), and what we let the
    opponent do (`allowed_fork`, `allowed_mate`, `back_rank`). All are static (<= 2 ply of
    pure python-chess) and deterministic. Conservative on purpose — they run only on
    already-flagged mistakes, so a true-positive bias is fine. The schema reserves `motifs`
    for exactly this, so records can be re-tagged offline with no re-analysis.
    """
    motifs: list[str] = []
    try:
        board = chess.Board(fen_before)
        move = chess.Move.from_uci(move_uci)
    except (ValueError, AssertionError):
        return motifs
    if move not in board.legal_moves:
        return motifs

    mover = board.turn

    # --- what we did with our move ---
    if board.is_capture(move):
        if board.is_en_passant(move) or piece_value(board.piece_at(move.to_square)) == 1:
            motifs.append("pawn_grab")

    # --- what we missed (the engine's best move) ---
    if best_uci:
        try:
            best = chess.Move.from_uci(best_uci)
        except (ValueError, AssertionError):
            best = None
        if best is not None and best != move and best in board.legal_moves:
            if board.is_capture(best) and not board.is_en_passant(best):
                if piece_value(board.piece_at(best.to_square)) >= 3:
                    motifs.append("missed_capture")
            if _is_fork(board, best):
                motifs.append("missed_fork")

    # --- the position after our move (opponent to move) ---
    after = board.copy(stack=False)
    after.push(move)

    if is_hanging(after, move.to_square):
        motifs.append("hung_piece")

    if not after.is_game_over():
        if _allowed_opponent_fork(after):
            motifs.append("allowed_fork")
        mate_move = _allowed_mate_in_1(after)
        if mate_move is not None:
            motifs.append("allowed_mate")
            if _is_back_rank_mate(after, mate_move, mover):
                motifs.append("back_rank")
        if "back_rank" not in motifs and _back_rank_weak(after, mover):
            motifs.append("back_rank")

    # missed_mate: a forced mate was available for the mover and we didn't play it.
    if eval_before >= config.MATE_SCORE_CP - 1000:
        motifs.append("missed_mate")

    return motifs


def game_phase(fen: str, move_number: int) -> str:
    """opening / middlegame / endgame from material + move number (heuristic)."""
    try:
        board = chess.Board(fen)
    except (ValueError, AssertionError):
        return "middlegame"
    pieces = [p for p in board.piece_map().values() if p.piece_type not in (chess.KING, chess.PAWN)]
    queens = sum(1 for p in pieces if p.piece_type == chess.QUEEN)
    if len(pieces) <= 6 or (queens == 0 and len(pieces) <= 8):
        return "endgame"
    if move_number <= 12:
        return "opening"
    return "middlegame"
