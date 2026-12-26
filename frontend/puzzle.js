// The current puzzle, of the trainer and of Storm: what is known about it, showing it, moving its
// pieces and stepping through its solution. puzzles.js and storm.js decide what happens in it.
//
// Every reply and every animation belongs to a puzzle. Hold on to that object, change it, then call
// showPuzzle(it): nothing is drawn when another puzzle or the review has the screen by then.
import { getJson } from "./api.js";
import { arrow, chess, drawArrows, drawBoard, isPromotion } from "./board.js";
import { puzzleAnimations } from "./preferences.js";
import { clearEffects } from "./puzzle-effects.js";
import { $, addMessage, clamp, escapeHtml, renderMarkdown, sleep } from "./util.js";
import { Chess } from "./vendor/chess.min.js";

// "off" (the review has the screen), "solve", "storm", or "storm-review" (one puzzle of a finished run).
export let mode = "off";
export let puzzle = null; // none while the first one loads and between Storm runs
export let puzzleConfig = {}; // from /api/puzzle/config

export async function loadPuzzleConfig() {
  puzzleConfig = await getJson("/api/puzzle/config").catch(() => ({}));
}

// `facts` is what the server says about it: at least id, side_to_move, themes and, as the first
// position to show, fen.
export const newPuzzle = (facts) => ({
  ...facts,
  own: facts.source === "your_games", // from the user's own games: any good move solves it, unrated
  state: "busy", // "open": the user's turn. "busy": a move is played or checked. "done": nothing left to solve
  position: facts.fen,
  lastMove: null,
  arrows: facts.played_uci ? [arrow(facts.played_uci, "grey")] : [], // the move to improve on
  status: "", // the line under everything
  verdict: { tone: "", text: "" }, // once done, with the tone "ok", "part" or "bad"
  outcome: null, // how it ended, as the server names it
  hint: null, // the request for one that may still be used
  steps: null, // the solution: a { position, lastMove, arrows, label } per move, and which one is shown
  step: 0,
  explanation: null, // { text, muted, pending }
  chat: null, // { messages, session, fen, busy } once explained
});

// --- on the screen -----------------------------------------------------------------------------------

export function setMode(next) {
  mode = next;
  clearEffects();
  const on = mode !== "off";
  const solving = mode === "off" || mode === "solve";
  document.body.classList.toggle("puzzle-mode", on);
  $("puzzle-rail").hidden = $("pz-review-nav").hidden = !on;
  $("move-badge-layer").hidden = on;
  $("mode-analyze").classList.toggle("active", !on);
  $("mode-puzzles").classList.toggle("active", on);
  $("pz-mode-solve").classList.toggle("active", solving);
  $("pz-mode-storm").classList.toggle("active", !solving);
  $("pz-solve").hidden = mode === "storm"; // its result card also serves the review of a run
  $("pz-solve").classList.toggle("storm-review", mode === "storm-review");
  $("pz-storm").hidden = mode !== "storm";
  $("pz-next").textContent = mode === "storm-review" ? "‹ Back to results" : "Next puzzle →";
}

export const isShown = (p) => p === puzzle && mode !== "off";

// Make this the current puzzle.
export function openPuzzle(p) {
  puzzle = p;
  clearEffects();
  $("pz-chat-input").value = "";
  showPuzzle();
}

// A line for the user that isn't about a move, such as "Loading…".
export function say(text) {
  if (puzzle) puzzle.status = text;
  $("pz-status").textContent = text;
}

export function showPuzzle(p = puzzle) {
  if (!isShown(p)) return;
  const done = p?.state === "done";
  $("pz-prompt").hidden = $("pz-ghosts").hidden = done;
  $("pz-result").hidden = !done;
  showPosition(p);
  if (!p) {
    $("pz-prompt-line").textContent = "Loading puzzle…";
    $("pz-prompt-sub").textContent = "Find the best move";
    $("pz-source-badge").hidden = true;
    return;
  }
  $("pz-prompt-line").textContent = (p.side_to_move === "white" ? "White" : "Black") + " to move";
  $("pz-prompt-sub").textContent = p.own ? "Find a better move than you played" : "Find the best move";
  $("pz-source-badge").hidden = !p.own;
  $("pz-source-badge").textContent = p.own ? ownGame(p) : "";
  $("pz-status").textContent = p.status;
  showResult(p);
}

// The board and the ‹ › row under it.
function showPosition(p) {
  if (!isShown(p)) return;
  if (p) {
    chess.load(p.position);
    drawBoard({ orientation: p.side_to_move, lastMove: p.lastMove, movable: p.state === "open", animate: puzzleAnimations });
  } else {
    drawBoard({ movable: false, animate: false });
  }
  drawArrows(p?.arrows || []);
  const steps = p?.steps;
  $("pz-review-prev").disabled = !steps || p.step === 0;
  $("pz-review-next").disabled = !steps || p.step === steps.length - 1;
  $("pz-review-label").textContent = steps ? steps[p.step].label : "No solution yet";
}

function showResult(p) {
  $("pz-verdict").className = "pz-verdict " + p.verdict.tone;
  $("pz-verdict").textContent = p.verdict.text;
  const themes = p.own ? [] : motifThemes(p.themes);
  $("pz-theme").innerHTML = themes.length ? `Theme: <b>${escapeHtml(themes.slice(0, 3).join(", "))}</b>` : "";
  $("pz-replay").hidden = !p.own;
  $("pz-explain").hidden = !puzzleConfig.has_llm;
  $("pz-explain").disabled = !!p.explanation?.pending;
  $("pz-explain-out").hidden = !p.explanation;
  $("pz-explain-out").innerHTML = !p.explanation ? ""
    : p.explanation.muted ? `<p class="muted">${p.explanation.text}</p>` : renderMarkdown(p.explanation.text);
  $("pz-chat").hidden = !p.chat;
  $("pz-chat-messages").replaceChildren();
  for (const { from, text } of p.chat?.messages || []) addMessage($("pz-chat-messages"), from, text);
  $("pz-chat-send").disabled = !!p.chat?.busy;
}

// Where one of the user's own mistakes comes from, and what it cost.
function ownGame(p) {
  const { white, black, speed, date } = p.badge || {};
  const opponent = p.reviewed_side === "white" ? black : white;
  return ["From your game", opponent && "vs " + opponent, speed !== "unknown" && speed, date,
    p.win_drop >= 1 && `cost −${Math.round(p.win_drop)}% win chance`].filter(Boolean).join(" · ");
}

// The tactics among a puzzle's themes (fork, pin...), or all of them when it has none.
export function motifThemes(themes = []) {
  const named = themes.filter((theme) => !/^mateIn\d/.test(theme));
  const motifs = named.filter((theme) => !puzzleConfig.non_motif_themes?.includes(theme));
  return motifs.length ? motifs : named;
}

// --- moves -------------------------------------------------------------------------------------------

// The user moved a piece. Plays the move and holds the board until the caller has checked it and sets
// the state. Returns the move, or nothing (and puts the piece back) when it wasn't the user's turn.
export function tryMove(from, to) {
  if (puzzle?.state !== "open") return void showPuzzle();
  const uci = from + to + (isPromotion(from, to) ? "q" : "");
  puzzle.state = "busy";
  return movePiece(puzzle, uci);
}

// Any other move: the opponent's, or one of the solution. Returns it, as chess.js describes it.
export function movePiece(p, uci) {
  const move = new Chess(p.position).move(uci);
  Object.assign(p, { before: p.position, position: move.after, lastMove: [move.from, move.to] });
  showPosition(p);
  return move;
}

// Take the last move back and let the user try again.
export function takeBack(p, status) {
  p.position = p.before;
  p.lastMove = null;
  p.state = "open";
  p.status = status;
  showPuzzle(p);
}

// --- the solution of a finished puzzle ---------------------------------------------------------------

// Let the user step through the solution. `line` ({ from, ucis, sans }) is needed for a puzzle from the
// user's own games; the server has the others. `animate` plays it from the start.
export async function startSolutionPlayback(p, { line, animate = false } = {}) {
  if (!line) {
    const reply = await getJson("/api/puzzle/solution?id=" + encodeURIComponent(p.id)).catch(() => ({}));
    line = { from: reply.solve_fen, ucis: reply.solution_uci, sans: reply.solution_san };
  }
  if (!line.ucis?.length) return;
  const board = new Chess(line.from);
  // A puzzle missed in Storm starts with the arrow of the move that was tried.
  p.steps = [{ position: line.from, lastMove: null, arrows: animate ? p.arrows : [], label: "Start position" }];
  line.ucis.forEach((uci, i) => {
    const { after, from, to } = board.move(uci);
    p.steps.push({ position: after, lastMove: [from, to], arrows: [arrow(uci, "green")],
      label: `Move ${i + 1} / ${line.ucis.length}: ${line.sans[i] || ""}` });
  });
  if (!animate) return goToStep(p, line.ucis.length);
  p.playing = true;
  goToStep(p, 0);
  while (p.step < line.ucis.length) {
    await sleep(650);
    if (!p.playing) return; // the user steps through it instead
    goToStep(p, p.step + 1);
  }
}

function goToStep(p, i) {
  p.step = clamp(i, 0, p.steps.length - 1);
  const { position, lastMove, arrows } = p.steps[p.step];
  Object.assign(p, { position, lastMove, arrows });
  showPosition(p);
}

export function stepSolution(direction) {
  if (!puzzle?.steps) return;
  puzzle.playing = false;
  goToStep(puzzle, puzzle.step + direction);
}
