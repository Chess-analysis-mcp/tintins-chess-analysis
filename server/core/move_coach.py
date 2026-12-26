"""Short explanations derived from legal board changes and the saved principal variations."""
from __future__ import annotations

import logging
import chess
import chess.engine
import chess.pgn

from . import brilliance
from .brilliance import VALUES, captured, exchange

VERSION = 1
_ERRORS = {"inaccuracy", "mistake", "blunder"}
_CENTER = {chess.D4, chess.D5, chess.E4, chess.E5}
_sq = chess.square_name
_log = logging.getLogger(__name__)


def _piece(board, square):
    return f"{chess.piece_name(board.piece_type_at(square))} on {_sq(square)}"


def _side(color):
    return "White" if color else "Black"


def _targets(board, square, color):
    # A pinned piece cannot carry out a capture off the pin ray.
    return sorted((s for s in board.attacks(square) & board.pin(color, square)
                   if board.color_at(s) == (not color) and board.piece_type_at(s) != chess.KING),
                  key=lambda s: (-VALUES[board.piece_type_at(s)], s))


def _position_after(board, move):
    result = board.copy(stack=False)
    result.push(move)
    return result


def _safe_line(board, san_moves):
    """Truncate a stale or malformed line before making any claim based on it."""
    line = []
    pos = board.copy(stack=False)
    for san in san_moves[:8]:
        try:
            move = pos.parse_san(san)
        except (ValueError, TypeError):
            break
        if not move:
            break
        line.append((pos, move, pos.san(move)))
        pos = _position_after(pos, move)
    return line


def _material_event(line, color, initial=0):
    """Find a net gain still present after the next recapture: (index, san, victim, gain).

    `victim` names the captured piece only when the gain really is about that piece. After a
    trade or a longer exchange it is None, and only the overall gain (in pawns) is known.
    """
    net = initial
    unnamed = None
    for i, (pos, move, san) in enumerate(line[:6]):
        value = captured(pos, move)
        net += value if pos.turn == color else -value
        if (pos.turn != color or not value or net < 1 or pos.is_en_passant(move)
                or move.promotion):
            continue
        after = _position_after(pos, move)
        lost = exchange(after, move.to_square)
        if i + 1 < len(line):
            lost = max(lost, captured(after, line[i + 1][1]))
        gain = min(net - lost, _kept(line, i + 1, color, net))
        if gain < 1:
            continue
        # Taking back a piece of similar worth is a trade, whatever the running total says.
        previous = captured(*line[i - 1][:2]) if i else -initial
        if abs(gain - value) <= 1 and previous < max(1, value - 1):
            return i, san, _piece(pos, move.to_square), gain
        unnamed = unnamed or (i, san, None, gain)
    return unnamed


def _kept(line, start, color, net):
    """The least of `net` that `color` still has at any settled point later in the line."""
    kept = net
    for pos, move, _ in line[start:]:
        value = captured(pos, move)
        net += value if pos.turn == color else -value
        if pos.turn == color:
            kept = min(kept, net)
    if start < len(line) and line[-1][0].turn != color:
        pos, move, _ = line[-1]
        # The line stops after the opponent's move; allow for taking back on that square.
        kept = min(kept, net + exchange(_position_after(pos, move), move.to_square))
    return kept


def _pawns(gain):
    return "a pawn's worth" if gain == 1 else f"about {gain} pawns' worth"


def _purpose(before, move, after):
    """A verifiable verb phrase about the move, ordered from forcing to quiet."""
    color = before.turn
    src, dst = move.from_square, move.to_square
    kind = before.piece_type_at(src)
    name = chess.piece_name(kind)
    target = _sq(dst)
    if after.is_checkmate():
        return f"checkmates the king on {_sq(after.king(not color))}"
    if after.is_stalemate():
        return "leaves the other side without a legal move, so the game is drawn by stalemate"
    if after.is_insufficient_material():
        return "leaves insufficient material to deliver checkmate"
    if after.is_seventyfive_moves():
        return "reaches the automatic 75-move draw"
    if before.is_castling(move):
        rook = ("f" if before.is_kingside_castling(move) else "d") + target[-1]
        return f"castles the king to {target} and brings the rook to {rook}"
    if move.promotion:
        return f"promotes the pawn to a {chess.piece_name(move.promotion)} on {target}" + (
            " with check" if after.is_check() else "")
    if before.is_en_passant(move):
        return f"captures the pawn on {_sq(chess.square(chess.square_file(dst), chess.square_rank(src)))} en passant"
    attacks = _targets(after, dst, color)
    valuable = [s for s in attacks if VALUES[after.piece_type_at(s)] >= 3]
    capture = before.is_capture(move)
    take = f"takes the {_piece(before, dst)}" if capture else ""
    if after.is_check():
        checkers = list(after.checkers())
        if len(checkers) >= 2:
            return f"gives double check from {_sq(checkers[0])} and {_sq(checkers[1])}, forcing the king to move"
        if checkers and checkers[0] != dst:
            return f"uncovers a check from the {_piece(after, checkers[0])}"
        if valuable:
            return f"checks the king while attacking the {_piece(after, valuable[0])}"
        if take:
            return take + " with check"
        if after.legal_moves.count() == 1:
            return f"checks the king and forces {after.san(next(iter(after.legal_moves)))}"
        return f"checks the king on {_sq(after.king(not color))} from {target}"
    if before.is_check():
        if take:
            return take + " to escape check"
        if kind == chess.KING:
            return f"moves the king out of check to {target}"
        return f"blocks the check on {target} with the {name}"
    if len(valuable) >= 2:
        return f"forks the {_piece(after, valuable[0])} and the {_piece(after, valuable[1])}"
    for victim in attacks:
        if after.is_pinned(not color, victim) and not before.is_pinned(not color, victim):
            return f"pins the {_piece(after, victim)} to the king on {_sq(after.king(not color))}"
    develops = (kind in (chess.KNIGHT, chess.BISHOP)
                and chess.square_rank(src) == (0 if color else 7)
                and chess.square_rank(dst) != chess.square_rank(src)
                and before.fullmove_number <= 12)
    if valuable and (not capture or captured(before, move) < 3):
        victim = _piece(after, valuable[0])
        if develops:
            return f"develops the {name} and attacks the {victim}"
        if take:
            return f"{take} and attacks the {victim}"
        return f"attacks the {victim} with the {name} from {target}"
    if take:
        if not any(r.to_square == dst for r in after.generate_legal_captures()):
            return take + f" without an immediate recapture on {target}"
        if captured(before, move) == VALUES[kind]:
            return f"{take} and offers an even exchange"
        return take
    for sq in sorted(after.attacks(dst), key=lambda s: -VALUES[after.piece_type_at(s)]):
        if after.color_at(sq) != color or after.piece_type_at(sq) == chess.KING:
            continue
        if (after.is_attacked_by(not color, sq) and not before.is_attacked_by(color, sq)
                and sq in after.pin(color, dst)):
            return f"defends the attacked {_piece(after, sq)} from {target}"
    if (kind not in (chess.KING, chess.PAWN) and before.is_attacked_by(not color, src)
            and not after.is_attacked_by(not color, dst)):
        return f"moves the {name} out of attack on {_sq(src)} to {target}"
    if kind == chess.PAWN:
        enemy = after.pieces(chess.PAWN, not color)
        ahead = lambda s: (chess.square_rank(s) - chess.square_rank(dst)) * (1 if color else -1) > 0
        if (chess.square_rank(dst) if color else 7 - chess.square_rank(dst)) >= 4 and not any(
                ahead(s) and abs(chess.square_file(dst) - chess.square_file(s)) <= 1 for s in enemy):
            return f"advances a passed pawn to {target}, toward promotion on {target[0]}{'8' if color else '1'}"
        for slider in (chess.BISHOP, chess.ROOK, chess.QUEEN):
            for sq in before.pieces(slider, color):
                new = after.attacks(sq) - before.attacks(sq)
                if len(new) >= 2 and src in before.attacks(sq):
                    return f"opens a line for the {_piece(before, sq)} by advancing the {target[0]}-pawn"
    if kind == chess.ROOK and not (after.pawns & chess.BB_FILES[chess.square_file(dst)]):
        return f"puts the rook on the open {target[0]}-file"
    if attacks:
        return f"puts pressure on the {_piece(after, attacks[0])} from {target}"
    center = sorted(_CENTER.intersection(after.attacks(dst)) - set(before.attacks(src)))
    if center:
        action = f"develops the {name} and " if develops else ""
        return action + "covers " + " and ".join(_sq(s) for s in center) + f" from {target}"
    if develops:
        return f"brings the {name} off the back rank to {target}"
    # A ray opened for another piece is more informative than counting squares.
    for sq in sorted(after.pieces(chess.ROOK, color) | after.pieces(chess.BISHOP, color) |
                     after.pieces(chess.QUEEN, color)):
        if sq == dst or src not in before.attacks(sq):
            continue
        extra = after.attacks(sq) - before.attacks(sq)
        if extra:
            end = max(extra, key=lambda s: chess.square_distance(sq, s))
            return f"opens a line from the {_piece(after, sq)} to {_sq(end)}"
    squares = list(after.attacks(dst) & after.pin(color, dst))
    if squares:
        goal = min(squares, key=lambda s: (s in before.attacks(src),
                                           chess.square_distance(s, after.king(not color)), s))
        if after.color_at(goal) == color and after.piece_type_at(goal) != chess.KING:
            return f"supports the {_piece(after, goal)} from {target}"
        return f"covers {_sq(goal)} with the {name} from {target}"
    if after.is_pinned(color, dst):
        return f"keeps the {name} between the attacking piece and the king on {_sq(after.king(color))}"
    return f"moves the {name} off {_sq(src)} to {target}, where it has no free attacking squares"

def explain(before, move, after, node, following):
    """Describe the played move or contrast its consequences with the engine choice."""
    color = before.turn
    opponent = _side(not color)
    label = node["classification"]
    proof = node.get("sacrifice")
    if proof:
        start = proof["line"][0]
        if proof.get("mate"):
            reason = f"{start} begins a forced mate in {proof['mate']}"
        elif sum("+" in s for s in proof["line"][::2]) >= 2:
            reason = f"{start} starts a series of checks against the exposed king"
        elif proof.get("recovered"):
            reason = f"{start} begins a sequence that recovers material"
        else:
            reason = f"{start} keeps enough play for the material"
        return (f"This offers the {proof['piece']} on {proof['square']}. "
                f"If {opponent} accepts with {proof['accept']}, {reason}.")
    if after.is_checkmate():
        return f"The king on {_sq(after.king(not color))} is in check with no legal escape."
    if after.is_stalemate():
        return f"{opponent} has no legal move and is not in check. Stalemate ends the game in a draw."
    if node.get("forced"):
        return f"Only {before.san(move)} is legal. It {_purpose(before, move, after)}."
    mate = (following.get("mate_white") or 0) * (1 if color else -1)
    prior = (node.get("mate_white") or 0) * (1 if color else -1)
    reply = _safe_line(after, following.get("line", []))
    best = _safe_line(before, node.get("line", []))
    best_san = best[0][2] if best else node.get("best_san")
    if label in _ERRORS:
        if prior > 0 and mate <= 0 and best_san:
            return f"{best_san} forced mate in {prior}. Stockfish no longer finds that mate here."
        if mate < 0 and prior >= 0:
            start = f" starting with {reply[0][2]}" if reply else ""
            return f"This allows {opponent} to force mate in {-mate}{start}."
        if reply:
            pos, response, san = reply[0]
            answer = _position_after(pos, response)
            direct = _material_event(reply, not color, -captured(before, move))
            if direct:
                i, capture, target, gain = direct
                moves = " ".join(p[2] for p in reply[:i+1])
                if target is None:
                    if i <= 4:
                        return f"In the line {moves}, {opponent} wins {_pawns(gain)} of material."
                elif i == 0:
                    loose = "undefended " if not after.is_attacked_by(color, response.to_square) else ""
                    return f"This lets {opponent} take the {loose}{target} with {capture}."
                elif i <= 4:
                    return f"In the line {moves}, {opponent} picks up the {target}."
            if answer.is_check() or len(_targets(answer, response.to_square, not color)) >= 2:
                return f"This allows {san}, which {_purpose(pos, response, answer)}."
        if best and best[0][1] != move:
            alternative = best[0][1]
            if before.is_capture(move) and move.to_square == alternative.to_square:
                return f"{best_san} is the better way to capture on {_sq(move.to_square)}."
            event = _material_event(best, color)
            if event:
                i, capture, target, gain = event
                if i == 0 and target:
                    return f"This misses {capture}, which takes the {target}."
                result = f"picks up the {target}" if target else f"wins {_pawns(gain)} of material"
                return f"The stronger line {' '.join(p[2] for p in best[:i+1])} {result}."
            aim = _purpose(before, alternative, _position_after(before, alternative))
            if reply:
                reply_aim = _purpose(pos, response, answer)
                if len(aim + reply_aim) < 121:
                    return f"{best_san} {aim}. Now {san} {reply_aim}."
                return f"{opponent} can reply with {san}, which {reply_aim}."
            return f"The missed alternative {best_san} {aim}."
    if mate > 0 and label not in _ERRORS:
        start = " ".join(p[2] for p in reply[:4])
        return f"This sets up forced mate in {mate}." + (f" One line is {start}." if start else "")
    purpose = _purpose(before, move, after)
    if (label == "best" and captured(before, move) and not before.is_en_passant(move)
            and before.piece_type_at(move.from_square) != chess.KING and not move.promotion):
        if captured(before, move) > VALUES[before.piece_type_at(move.from_square)]:
            return (f"The {chess.piece_name(before.piece_type_at(move.from_square))} takes the more "
                    f"valuable {_piece(before, move.to_square)}, even if it is recaptured.")
        if reply and reply[0][1].to_square == move.to_square and captured(after, reply[0][1]):
            if captured(before, move) == captured(after, reply[0][1]) and not after.is_check():
                return (f"This removes the {_piece(before, move.to_square)}. "
                        f"After {reply[0][2]} the exchange is even.")
    if label == "good" and best and best[0][1] != move:
        alt = best[0][1]
        better = _purpose(before, alt, _position_after(before, alt))
        if purpose != better and len(purpose) + len(better) < 112:
            return f"This {purpose}. {best_san} {better}."
    return f"This {purpose}."


def annotate(session, *, verifier=None, verify=True):
    """Add explanations for both sides, including existing saved sessions. Scores stay as they are.

    Explanations are an extra: a move that can't be explained is skipped, never fatal.
    `verify=False` skips the "brilliant" searches, so no engine is started.
    """
    if session.annotation_version == VERSION or len(session.timeline) < 2:
        return
    probe = verifier or brilliance.Verifier()
    chess960 = chess.pgn.Headers(session.headers).is_chess960()
    by_ply = {m.ply: m for m in session.all_moves}
    mistakes = {m.ply: m for m in session.mistakes}
    complete = True
    try:
        for i, node in enumerate(session.timeline[:-1]):
            following = session.timeline[i+1]
            if not node.get("fen") or not node.get("move_uci"):
                continue
            try:
                before = chess.Board(node["fen"], chess960=chess960)
                move = before.parse_uci(node["move_uci"])
                after = _position_after(before, move)
            except ValueError:
                _log.warning("No explanation at ply %d", i+1, exc_info=True)
                continue
            if verify and node.get("classification") in ("best", "good"):
                try:
                    proof = brilliance.detect(before, move, after, node,
                                              session.timeline[i-1] if i else None, probe=probe)
                except (OSError, ValueError, TimeoutError, chess.engine.EngineError):
                    # An optional verification search must never block ordinary game review.
                    _log.warning("Sacrifice check unavailable at ply %d", i+1)
                    complete = False
                    proof = None
                if proof:
                    node["base_classification"] = node["classification"]
                    node["classification"] = "brilliant"
                    node["sacrifice"] = proof
            try:
                node["explanation"] = explain(before, move, after, node, following)
            except Exception:  # noqa: BLE001 - one odd position must not cost the whole review
                _log.warning("No explanation at ply %d", i+1, exc_info=True)
                node["explanation"] = ""
            for review in (by_ply.get(i+1), mistakes.get(i+1)):
                if review:
                    review.explanation = node["explanation"]
                    review.classification = node["classification"]
        if complete:
            session.annotation_version = VERSION
    finally:
        if verifier is None:
            probe.close()
