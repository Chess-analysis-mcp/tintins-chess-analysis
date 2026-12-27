// The one chessboard on the page. The review and the puzzles take turns using it: whoever has it puts
// a position in `chess`, calls drawBoard and draws arrows. Neither keeps anything here for the other.
import { initBoardSize } from "./board-size.js";
import { $ } from "./util.js";
import { Chess } from "./vendor/chess.min.js";
import { Chessground } from "./vendor/chessground.min.js";

export const chess = new Chess(); // the position on the board
let ground = null;
let drawnFen;
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

// `onMove(from, to)` hears of every move the user makes. The piece has moved on screen, not in `chess`.
export function initBoard(onMove) {
  ground = Chessground($("board"), {
    events: { move: (from, to) => onMove(from, to) },
    drawable: { enabled: true },
  });
  // A neutral grey for the move that was played: it marks what happened, not a judgement.
  ground.state.drawable.brushes.grey = { key: "grey", color: "#7c7c7c", opacity: 0.9, lineWidth: 10 };
  drawBoard();
  initBoardSize(ground);
}

export const turnColor = () => (chess.turn() === "w" ? "white" : "black");

export const isPromotion = (from, to) =>
  chess.moves({ verbose: true }).some((m) => m.from === from && m.to === to && m.flags.includes("p"));

function destinations() {
  const dests = new Map();
  for (const m of chess.moves({ verbose: true })) {
    if (!dests.has(m.from)) dests.set(m.from, []);
    dests.get(m.from).push(m.to);
  }
  return dests;
}

// Show the position in `chess`. `orientation` is the side at the bottom (left out: as it was),
// `lastMove` the [from, to] squares to highlight, `movable` whether the user may move.
export function drawBoard({ orientation, lastMove, movable = true, animate = true } = {}) {
  const color = turnColor();
  const fen = chess.fen();
  const sameAsBefore = fen === drawnFen;
  drawnFen = fen;
  ground.set({
    fen,
    // Setting a position erases the arrows the user drew. Keep them until the position changes.
    drawable: { shapes: sameAsBefore ? ground.state.drawable.shapes : [] },
    orientation: orientation || ground.state.orientation,
    turnColor: color,
    check: chess.inCheck(),
    lastMove,
    movable: {
      color: movable ? color : undefined,
      dests: movable ? destinations() : new Map(),
      free: false,
      showDests: true,
    },
    animation: { enabled: animate && !reduceMotion.matches, duration: 210 },
  });
}

export const arrow = (uci, brush, modifiers) => ({ orig: uci.slice(0, 2), dest: uci.slice(2, 4), brush, modifiers });

// Replaces the arrows. They survive the user picking up a piece.
export const drawArrows = (shapes) => ground.setAutoShapes(shapes);

// Where a square is on the board as shown, for anything laid over it: 'e4' -> {left, top} in percent.
export function squareXY(square) {
  let file = square.charCodeAt(0) - 97;
  let row = 8 - parseInt(square[1], 10); // from the top
  if (ground.state.orientation === "black") {
    file = 7 - file;
    row = 7 - row;
  }
  return { left: file * 12.5 + "%", top: row * 12.5 + "%" };
}
