// Storm: as many puzzles as possible before the clock runs out, and going through them afterwards.
import { getJson, postJson } from "./api.js";
import { arrow, chess } from "./board.js";
import { showMiss } from "./puzzle-effects.js";
import { motifThemes, movePiece, newPuzzle, openPuzzle, puzzle, puzzleConfig, say, setMode,
  startSolutionPlayback, takeBack, tryMove } from "./puzzle.js";
import { $, escapeHtml, renderMarkdown, sleep } from "./util.js";

let run = null; // { score, deadline } while the clock runs. A reply for an earlier run is dropped.
let clock = null; // the timer that shows it
let played = []; // the puzzles of the finished run

export function openStorm() {
  setMode("storm");
  clearBoard();
  showIntro();
}

// Leaving Storm. The server still keeps the score of a run that was going on.
export function endStorm() {
  clearInterval(clock);
  if (run) postJson("/api/puzzle/storm/end").catch(() => {});
  run = null;
  openPuzzle(null);
}

function clearBoard() {
  chess.reset();
  openPuzzle(null);
  say("");
}

// --- a run -------------------------------------------------------------------------------------------
async function startRun() {
  const mine = run = { score: 0 };
  $("pz-storm-start").hidden = true;
  $("pz-storm-review").hidden = true;
  say("");
  const view = await postJson("/api/puzzle/storm/start").catch(() => ({ error: "Couldn't start storm." }));
  if (run !== mine) return;
  if (!view.puzzle) {
    run = null;
    say(view.error || "No puzzles available.");
    $("pz-storm-start").hidden = false;
    return;
  }
  showScore(view);
  clock = setInterval(tick, 250);
  start(view.puzzle);
}

// Storm starts at the position to solve, without the opponent's move before it.
function start(facts) {
  const p = newPuzzle(facts);
  p.state = "open";
  openPuzzle(p);
  showSide(p.side_to_move);
}

async function serveNext() {
  const mine = run;
  const view = await getJson("/api/puzzle/storm/next").catch(() => null);
  if (run !== mine) return;
  if (!view) { // keep trying until the clock runs out
    say("Couldn't load the next puzzle.");
    await sleep(1000);
    if (run === mine) serveNext();
    return;
  }
  if (view.ended || !view.puzzle) return finishRun(view);
  showScore(view);
  start(view.puzzle);
}

export async function playStormMove(from, to) {
  const p = puzzle;
  const mine = run;
  const move = tryMove(from, to);
  if (!move) return;
  const res = await postJson("/api/puzzle/storm/move", { uci: move.lan }).catch(() => null);
  if (run !== mine) return;
  if (!res) return takeBack(p, "");
  if (res.error || res.ended) return finishRun(res);
  showScore(res);
  if (!res.correct) { // no second try: straight on to the next one
    showMiss(to);
    await sleep(360);
    if (run === mine) serveNext();
  } else if (res.puzzle_done) { // no celebration either, it would land on the next puzzle
    if (res.time_bonus) floatBonus("+" + Math.round(res.time_bonus) + "s");
    serveNext();
  } else {
    await sleep(220);
    p.state = "open";
    movePiece(p, res.opponent_reply_uci);
  }
}

async function finishRun(view) {
  view = { score: run.score, ...view };
  clearInterval(clock);
  run = null;
  clearBoard();
  puzzleConfig.storm_high = Math.max(puzzleConfig.storm_high || 0, view.high || view.score);
  puzzleConfig.storm_best_combo = Math.max(puzzleConfig.storm_best_combo || 0, view.best_combo || 0);
  showGameOver(view);
  const { log = [] } = view.log ? view : await getJson("/api/puzzle/storm/review").catch(() => ({}));
  if (!run) showPlayed(log);
}

// --- the scoreboard ----------------------------------------------------------------------------------
function fmtClock(secs) {
  secs = Math.max(0, Math.ceil(secs));
  const m = Math.floor(secs / 60);
  const s = secs % 60;
  return m + ":" + String(s).padStart(2, "0");
}

function showClock(remaining) {
  $("pz-storm-clock").firstChild.data = fmtClock(remaining); // only the time: floatBonus adds a label
  $("pz-storm-clock").classList.toggle("low", remaining <= 10);
}

// The clock hit zero here. The server ends the run and has the final score.
async function tick() {
  const remaining = (run.deadline - Date.now()) / 1000;
  showClock(remaining);
  if (remaining > 0) return;
  clearInterval(clock);
  const mine = run;
  const view = await getJson("/api/puzzle/storm/next").catch(() => ({}));
  if (run === mine) finishRun(view);
}

function showScore({ remaining, score, combo, results }) {
  run.deadline = Date.now() + remaining * 1000;
  run.score = score;
  $("pz-storm-score").textContent = score;
  $("pz-storm-combo").hidden = combo < 2;
  $("pz-storm-combo").textContent = "🔥 " + combo + " combo";
  $("pz-storm-results").innerHTML = results.slice(-16)
    .map((ok) => `<span class="pz-pip ${ok ? "ok" : "bad"}"></span>`).join("");
  showClock(remaining);
}

// Which side the user plays. The board turns to it too, but a run goes fast.
function showSide(color) {
  const white = color === "white";
  $("pz-storm-side").hidden = !color;
  $("pz-storm-side").innerHTML =
    `<span class="pz-storm-side-dot ${white ? "w" : "b"}"></span>You play ${white ? "White" : "Black"}`;
}

// A brief floating "+5s" over the clock when a combo grants bonus time.
function floatBonus(text) {
  const b = document.createElement("span");
  b.className = "pz-storm-bonus";
  b.textContent = text;
  $("pz-storm-clock").appendChild(b);
  setTimeout(() => b.remove(), 900);
}

function showIntro() {
  showClock(puzzleConfig.storm_duration || 180);
  $("pz-storm-clock").classList.remove("low");
  $("pz-storm-score").textContent = "0";
  $("pz-storm-combo").hidden = true;
  $("pz-storm-results").innerHTML = "";
  $("pz-storm-msg").textContent =
    "Solve as many as you can before the clock runs out. A combo earns bonus time; a wrong move costs time.";
  $("pz-storm-review").hidden = true;
  showStart("⚡ Start storm");
}

function showGameOver({ score, misses, best_combo, new_high }) {
  showClock(0);
  $("pz-storm-clock").classList.remove("low");
  $("pz-storm-score").textContent = score;
  $("pz-storm-msg").innerHTML = `Time! You solved <b>${score}</b>` +
    (misses ? ` · ${misses} missed` : "") +
    (best_combo ? ` · best combo ${best_combo}` : "") +
    (new_high ? ` <span class="pz-storm-nh">new best!</span>` : "");
  showStart("↻ Play again");
}

function showStart(label) {
  $("pz-storm-start").textContent = label;
  $("pz-storm-start").hidden = false;
  showSide(null);
  const { storm_high: high = 0, storm_best_combo: combo = 0 } = puzzleConfig;
  $("pz-storm-bests").innerHTML = high || combo ? `Best: <b>${high}</b> solved` + (combo ? ` · combo ${combo}` : "") : "";
}

// --- going through the puzzles of a finished run -----------------------------------------------------

// The misses first: that's where the learning is.
function showPlayed(log) {
  played = log;
  $("pz-storm-review").hidden = !log.length;
  $("pz-storm-summary-out").hidden = true;
  $("pz-storm-summary-btn").hidden = !puzzleConfig.has_llm;
  $("pz-storm-summary-btn").disabled = false;
  $("pz-storm-review-list").replaceChildren(...[...log].sort((a, b) => a.solved - b.solved).map((entry) => {
    const row = document.createElement("button");
    row.type = "button";
    row.className = "pz-storm-review-row " + (entry.solved ? "ok" : "bad");
    row.innerHTML =
      `<span class="pz-rr-mark">${entry.solved ? "✓" : "✗"}</span>` +
      `<span class="pz-rr-theme">${escapeHtml(motifThemes(entry.themes).slice(0, 2).join(", ") || "tactic")}</span>` +
      `<span class="pz-rr-rating">${entry.rating || ""}</span>`;
    row.onclick = () => reviewPuzzle(entry);
    return row;
  }));
}

// Show one of them as a finished puzzle, with its solution and the AI coach.
function reviewPuzzle(entry) {
  const p = newPuzzle(entry);
  p.state = "done";
  p.outcome = entry.solved ? "solved_first_try" : "failed";
  p.verdict = entry.solved ? { tone: "ok", text: "✓ You solved this" } : { tone: "bad", text: "✗ You missed this" };
  p.status = "Reviewing a storm puzzle — step through the solution below the board, or press Explain.";
  if (!entry.solved && entry.your_move) p.arrows = [arrow(entry.your_move, "red")];
  setMode("storm-review");
  openPuzzle(p);
  startSolutionPlayback(p, { animate: true });
}

export function closeStormReview() {
  setMode("storm");
  clearBoard();
}

async function summarizeRun() {
  const about = played;
  const out = $("pz-storm-summary-out");
  $("pz-storm-summary-btn").disabled = true;
  out.hidden = false;
  out.innerHTML = '<p class="muted">Reviewing your run…</p>';
  const res = await postJson("/api/puzzle/storm/summary").catch(() => null);
  if (about !== played) return; // there has been another run
  out.innerHTML = res ? renderMarkdown(res.error || res.answer || "") : '<p class="muted">Summary failed — try again.</p>';
  $("pz-storm-summary-btn").disabled = false;
}

export function initStorm() {
  $("pz-storm-start").onclick = startRun;
  $("pz-storm-summary-btn").onclick = summarizeRun;
}
