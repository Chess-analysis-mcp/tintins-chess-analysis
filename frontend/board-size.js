// Resizing the board (the drag handle, #col-resizer).
import { $ } from "./util.js";

let ground = null; // the chessground board, which has to be told when its size changes

export function initBoardSize(board) {
  ground = board;
  restoreBoardSize();
  initBoardResizer();
  observeBoardLayout();
  positionResizer();
}

// Switching between the review and puzzles hides and shows things around the board, so it has other
// size limits and another place on the page.
export function refitBoard() {
  if (boardSizeUser != null) applyBoardSize();
  requestAnimationFrame(() => { // once the layout has settled
    ground.redrawAll(); // or pieces would be grabbed off-centre
    positionResizer();
  });
}

// Everything board-sized derives from the CSS var --board-size, which falls back to the
// responsive --board-default unless we set an explicit --board-user (a px override). We keep the
// user's chosen px in localStorage and re-clamp it on every apply, so it never overflows the row.
const BOARD_SIZE_KEY = "chessBoardSize";
let boardSizeUser = null; // px override, or null = use the responsive default

const BOARD_MIN = 240;

let boardRedrawPending = false;
function scheduleBoardRedraw() {
  // Chessground caches its bounds, so it needs a redraw to re-place pieces after the board's
  // rendered size changes (a resize, an override, or the panel scrollbar appearing/disappearing).
  // Debounced to one redraw per frame — a ResizeObserver can fire many times in a burst.
  if (boardRedrawPending) return;
  boardRedrawPending = true;
  requestAnimationFrame(() => {
    boardRedrawPending = false;
    ground.redrawAll();
  });
}

// Anchor the fixed drag handle to the board panel's *measured* right edge (+ a small gap) instead
// of a CSS var that can't see the panel's scrollbar gutter. This keeps the separator and the board
// reading the same width, so the handle clears the scrollbar in every browser (Chrome overlay,
// Firefox reserved-gutter) and in puzzle mode (no eval bar) alike. See issue #5.
const RESIZER_GAP = 6;
function positionResizer() {
  const rez = $("col-resizer");
  const col = document.querySelector(".board-col");
  if (!rez || !col) return;
  // Hidden on narrow/stacked layouts (CSS display:none) — nothing to place.
  if (getComputedStyle(rez).display === "none") return;
  const right = col.getBoundingClientRect().right; // viewport coords == fixed-position origin
  rez.style.left = Math.round(right + RESIZER_GAP) + "px";
}

function applyBoardSize() {
  const root = document.documentElement;
  if (boardSizeUser == null) {
    root.style.removeProperty("--board-user");
  } else {
    boardSizeUser = Math.max(BOARD_MIN, Math.round(boardSizeUser));
    root.style.setProperty("--board-user", boardSizeUser + "px");
    // The stylesheet caps the size (--limit-board). Keep what is really shown, so a size past the
    // cap is never saved and the next nudge back takes effect at once.
    const stacked = getComputedStyle($("col-resizer")).display === "none";
    const shown = Math.round($("board").getBoundingClientRect().width);
    if (!stacked && shown >= BOARD_MIN && shown < boardSizeUser - 8) boardSizeUser = shown;
  }
  scheduleBoardRedraw();
  positionResizer();
}

// Watch the board's rendered size (changes on window resize even with no user override, on an
// override drag, and when the panel scrollbar toggles) and keep chessground's bounds + the
// separator in sync. Without this, a responsive resize with no --board-user left the pieces
// mis-centered against stale bounds (the old window-resize handler only redrew when an override
// was set). See issue #5.
function observeBoardLayout() {
  const board = $("board");
  const col = document.querySelector(".board-col");
  if (typeof ResizeObserver === "undefined") return;
  if (board) {
    new ResizeObserver(() => {
      scheduleBoardRedraw();
      positionResizer();
    }).observe(board);
  }
  // The panel's own width changes independently of the board when its scrollbar gutter appears or
  // the eval bar is hidden (puzzle mode) — reposition the handle for those too.
  if (col) new ResizeObserver(() => positionResizer()).observe(col);
}

function restoreBoardSize() {
  try {
    const v = parseInt(localStorage.getItem(BOARD_SIZE_KEY) || "", 10);
    if (Number.isFinite(v) && v > 0) boardSizeUser = v;
  } catch (_) {}
  applyBoardSize();
}

function resetBoardSize() {
  boardSizeUser = null;
  try {
    localStorage.removeItem(BOARD_SIZE_KEY);
  } catch (_) {}
  applyBoardSize();
}

function persistBoardSize() {
  if (boardSizeUser == null) return;
  try {
    localStorage.setItem(BOARD_SIZE_KEY, String(boardSizeUser));
  } catch (_) {}
}

function initBoardResizer() {
  const rez = $("col-resizer");
  if (!rez) return;
  let startX = 0;
  let startSize = 0;
  let dragging = false;
  const onMove = (e) => {
    if (!dragging) return;
    // Board is on the left, so dragging right (positive delta) grows it.
    boardSizeUser = startSize + (e.clientX - startX);
    applyBoardSize();
  };
  const onUp = () => {
    if (!dragging) return;
    dragging = false;
    rez.classList.remove("dragging");
    document.body.style.userSelect = "";
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", onUp);
    persistBoardSize();
  };
  rez.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    dragging = true;
    startX = e.clientX;
    // Start from whatever the board is actually rendered at (works whether or not an override is set).
    startSize = Math.round($("board").getBoundingClientRect().width);
    rez.classList.add("dragging");
    document.body.style.userSelect = "none";
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  });
  // Double-click resets to the responsive default.
  rez.addEventListener("dblclick", resetBoardSize);
  // Keyboard nudge for accessibility (handle is focusable).
  rez.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    const base = boardSizeUser == null ? Math.round($("board").getBoundingClientRect().width) : boardSizeUser;
    boardSizeUser = base + (e.key === "ArrowRight" ? 24 : -24);
    applyBoardSize();
    persistBoardSize();
  });
  // Re-clamp a fixed board size when the window changes (so it can't overflow a now-smaller window).
  // With no override the responsive board still changes size, so always re-place the handle (and the
  // ResizeObserver redraws the pieces); with an override, re-clamp too.
  window.addEventListener("resize", () => {
    if (boardSizeUser != null) applyBoardSize();
    else positionResizer();
  });
}
