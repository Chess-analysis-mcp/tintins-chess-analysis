// Reading a PGN in the page, so a game can be stepped through before the server has reviewed it.
import { Chess } from "./vendor/chess.min.js";

// The names, link and positions of a game. `nodes` has the shape of the server's timeline, without
// evaluations; it is empty when chess.js can't replay the moves (the server may still be able to).
export function readPgn(pgn) {
  const chess = new Chess();
  try {
    chess.loadPgn(pgn);
  } catch (_) {
    return { nodes: [] };
  }
  const { White: white, Black: black, Site, Link } = chess.header();
  const url = [Site, Link].map((value) => (value || "").trim()).find((value) => /^https?:\/\//i.test(value)) || null;
  const moves = chess.history({ verbose: true });
  const nodes = moves.map((move, i) => ({
    node: i,
    fen: move.before,
    color: move.color === "w" ? "white" : "black",
    move_number: Math.floor(i / 2) + 1,
    move_san: move.san,
    move_uci: move.from + move.to + (move.promotion || ""),
  }));
  if (moves.length) nodes.push({ node: moves.length, fen: chess.fen(), color: chess.turn() === "w" ? "white" : "black" });
  return { white, black, url, nodes };
}

// One game per tag section that follows move text (mirrors multipgn._chunks on the server), so
// exports without an [Event] tag still count every game. A PGN without any tags is one game.
export function countGames(pgn) {
  let count = 0;
  let hasMoves = true;
  for (const line of pgn.split(/\r?\n/)) {
    const isTag = /^\s*\[[A-Za-z0-9_]+\s+"/.test(line);
    if (isTag && hasMoves) {
      count++;
      hasMoves = false;
    } else if (line.trim() && !isTag) hasMoves = true;
  }
  return Math.max(1, count);
}
