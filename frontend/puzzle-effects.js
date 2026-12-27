// What the board does for a good or a bad puzzle move. It is drawn on a layer over the board, so
// redrawing the board leaves it alone.
import { squareXY } from "./board.js";
import { puzzleAnimations } from "./preferences.js";
import { $ } from "./util.js";

// A wrong move: a red square and a short shake.
export function showMiss(square) {
  if (!puzzleAnimations) return; // the text says it too
  blinkSquare(square, "bad");
  shakeBoard();
}

// A solved puzzle: green, or a calmer amber after a miss, like the verdict beside the board.
export function celebrate(square, kind) {
  if (!puzzleAnimations) return;
  blinkSquare(square, kind);
  spawnConfetti(square, kind);
}

// The board shows something else now.
export function clearEffects() {
  $("board-overlay").replaceChildren();
  $("board").classList.remove("shake");
}

// Pulse a square in the decoupled overlay (survives chessground redraws). kind: ok|part|bad.
// A solve (ok/part) also gets a soft expanding ripple ring, which reads cleaner than a scaling fill.
function blinkSquare(square, kind) {
  const overlay = $("board-overlay");
  const xy = squareXY(square);
  const cell = document.createElement("div");
  cell.className = "sq-blink " + kind;
  cell.style.left = xy.left;
  cell.style.top = xy.top;
  overlay.appendChild(cell);
  setTimeout(() => cell.remove(), kind === "bad" ? 520 : 900);
  if (kind === "ok" || kind === "part") {
    const ring = document.createElement("div");
    ring.className = "sq-ring " + kind;
    ring.style.left = xy.left;
    ring.style.top = xy.top;
    overlay.appendChild(ring);
    setTimeout(() => ring.remove(), 720);
  }
}

// A little confetti burst from the solved square. Multicoloured green/gold for a clean solve,
// a smaller warmer amber puff when the solve came after a miss (still a win, but calmer).
function spawnConfetti(square, kind) {
  const overlay = $("board-overlay");
  const xy = squareXY(square);
  const cx = parseFloat(xy.left) + 6.25 + "%"; // square centre
  const cy = parseFloat(xy.top) + 6.25 + "%";
  const colors =
    kind === "part"
      ? ["#e08000", "#f0a640", "#f5c451", "#ffffff"]
      : ["#7bb434", "#a3d160", "#f5c451", "#ffffff", "#5a9216"];
  const n = kind === "part" ? 10 : 18;
  for (let i = 0; i < n; i++) {
    const p = document.createElement("div");
    p.className = "confetti";
    const angle = Math.random() * Math.PI * 2;
    const dist = 26 + Math.random() * 48;
    const dx = Math.cos(angle) * dist;
    const dy = Math.sin(angle) * dist + 22; // gravity bias so pieces drift down as they fly
    p.style.left = cx;
    p.style.top = cy;
    p.style.background = colors[i % colors.length];
    p.style.setProperty("--dx", dx.toFixed(1) + "px");
    p.style.setProperty("--dy", dy.toFixed(1) + "px");
    p.style.setProperty("--rot", (Math.random() * 540 - 270).toFixed(0) + "deg");
    p.style.animationDelay = Math.floor(Math.random() * 70) + "ms";
    const s = 4 + Math.random() * 4;
    p.style.width = s.toFixed(1) + "px";
    p.style.height = (s * (0.55 + Math.random() * 0.7)).toFixed(1) + "px";
    overlay.appendChild(p);
    setTimeout(() => p.remove(), 1050);
  }
}

function shakeBoard() {
  const b = $("board");
  b.classList.remove("shake");
  void b.offsetWidth; // restart the animation
  b.classList.add("shake");
  setTimeout(() => b.classList.remove("shake"), 400);
}

