// The open game: its board, moves, graph and mistakes, and trying other moves.
// open-game.js decides which game that is; this file only shows it.
import { postJson } from "./api.js";
import { arrow, chess, drawArrows, drawBoard, isPromotion, squareXY, turnColor } from "./board.js";
import { badge, describeMove, evaluation, focusStrip, renderPlayers, renderReport, renderStrip } from "./review.js";
import { $, asButton, clamp, dropFocus, escapeHtml, sleep } from "./util.js";
import { initGraph, renderGraph } from "./win-graph.js";

// The names, link and PGN of the open game, plus the server's whole summary once it is reviewed.
export let game = null;
// "none" (no game), "pending", "ready", "failed" (can be tried again) or "unsupported" (a variant).
export let reviewStatus = "none";
// False while the puzzles have the board. The game can still change; nothing is drawn on the board.
export let onScreen = true;
// What a question to the coach is about: a move and the position it was played from, or, with no
// move, just the position.
export let moveInQuestion = { fen: null, san: null };

let timeline = []; // the positions of the game, one more than its moves
let bottom = "white"; // the side at the bottom: the reviewed one, until the user flips the board
let cur = 0; // the position shown, or the one the variation started from
let currentMistake = -1;
let anchorNode = 0; // the position before that mistake

let exploring = false; // playing other moves than the game's
let variation = []; // those moves, while the puzzles have the board
let verdict = null; // on the move just tried: "pending", the engine's judgement or { error }
let refutation = []; // arrows that come with the verdict
let shownEval = {}; // what the evaluation bar shows, from White's side, like a node of the timeline

let searchGen = 0; // goes up with every position, so that late engine lines are dropped
let bestArrows = [];
let threatArrows = [];
const SEARCH_DEPTHS = [14, 18, 22]; // the lines get better while the user stays on a position...
const SEARCH_MAX_MS = 5000; // ...until it has taken this long
const SEARCH_DEBOUNCE_MS = 120; // stepping quickly through a game doesn't start searches
const THREAT_DEPTH = 16;

const PHONE = window.matchMedia("(max-width: 640px)");

const mistakes = () => game?.mistakes || [];
// Before a mistake that was opened, with the user to move. Everywhere else the board shows the
// position after the move being talked about.
const atMistake = () => currentMistake >= 0 && cur === anchorNode;
const describedMove = () => (atMistake() ? cur : cur - 1); // its index, or -1 at the start

// --- which game, and how far its review is ---------------------------------------------------------

// Show a game that isn't reviewed yet. Its `player` is the side to review, or "auto".
export function showGame(opened, nodes) {
  game = opened;
  timeline = nodes;
  bottom = game.player === "black" ? "black" : "white";
  currentMistake = -1;
  cur = anchorNode = 0;
  $("engine-depth").textContent = "Analyzing…";
  $("scoreboard").hidden = true;
  setStatus("pending");
  showProgress({});
  renderMistakeList();
  renderMoveList();
  show();
  if (nodes.length) renderGameMeta(" — analyzing… you can step through the moves now (← / →)");
  else $("game-meta").textContent = "Analyzing…";
}

// Show a finished review, by default at the position the user is looking at.
export function showReview(session, nodes, ply = cur) {
  game = { ...session, url: session.game_url };
  timeline = nodes;
  bottom = session.player;
  renderGameMeta(` · ${session.result}`);
  if (session.opening) {
    const opening = document.createElement("div");
    opening.textContent = session.opening;
    $("game-meta").appendChild(opening);
  }
  $("engine-name").textContent = session.engine_name || "Stockfish";
  $("engine-depth").textContent = session.sweep_depth ? "Depth " + session.sweep_depth : "";
  setStatus("ready");
  renderReport(game, timeline, jumpToClass);
  renderMistakeList();
  renderMoveList();
  gotoNode(ply);
}

// The review failed. The moves can still be stepped through.
export function showFailure(message, retryable) {
  setStatus(retryable ? "failed" : "unsupported", `This game couldn't be reviewed. ${message}`);
  $("engine-depth").textContent = "";
  $("game-meta").textContent = "You can still step through the moves.";
  renderMistakeList();
  renderPosition();
}

// The report again, after a change in the settings it depends on.
export function updateReport(session) {
  game = { ...game, ...session };
  renderReport(game, timeline, jumpToClass);
  renderPlayers(game, timeline, cur, bottom);
}

function setStatus(status, error = "") {
  reviewStatus = status;
  const pending = status === "pending";
  for (const id of ["best-toggle", "threat-toggle"]) {
    $(id).disabled = pending; // the engine is busy with the review
    if (pending) $(id).checked = false;
  }
  $("analysis-progress").hidden = !pending;
  $("review-error").hidden = !error;
  $("review-error-text").textContent = error;
  $("review-retry").hidden = status === "unsupported";
  $("recheck").hidden = pending || status === "unsupported";
  const other = game.player === "black" ? "white" : "black";
  const name = game[other] && game[other] !== "?" ? game[other] : other === "white" ? "White" : "Black";
  $("flip-review").textContent = `↺ Review ${name}'s side`;
  $("flip-review").hidden = !timeline.length || status === "unsupported";
}

// The progress of the review, from /api/analysis-status. Without an estimate the bar just moves.
export function showProgress({ done, total, eta_seconds: eta }) {
  const fill = $("analysis-progress-fill");
  const known = !!total && eta != null;
  fill.classList.toggle("indeterminate", !known);
  if (!known) return void ($("analysis-progress-label").textContent = "Analyzing… estimating time");
  const percent = clamp(Math.round((done / total) * 100), 0, 100);
  fill.style.width = percent + "%";
  $("analysis-progress-label").textContent = `Analyzing… ${percent}% · ~${Math.max(1, Math.round(eta))}s left`;
}

// "White vs Black", a link to the game on its site and some details. Names and link come from a file,
// so no markup is built from them.
function renderGameMeta(details) {
  const names = document.createElement("span");
  names.textContent = `${game.white || "White"} vs ${game.black || "Black"}`;
  $("game-meta").replaceChildren(names, ...gameLink(game.url), details);
}

function gameLink(url) {
  if (!url || !/^https?:\/\//i.test(url)) return [];
  let host = "the source site";
  try {
    host = new URL(url).hostname.replace(/^www\./, "");
  } catch (_) {}
  const link = document.createElement("a");
  link.className = "meta-open";
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = "↗";
  link.title = `Open this game on ${host}`;
  link.setAttribute("aria-label", link.title);
  return [link];
}

// --- the position ----------------------------------------------------------------------------------

// Give the board to the puzzles, or take it back and carry on where the user was.
export function showReviewScreen(on) {
  onScreen = on;
  if (!on) {
    searchGen++;
    variation = exploring ? chess.history() : [];
  } else if (exploring) {
    loadPosition();
    variation.forEach((san) => chess.move(san));
    renderPosition();
    refreshEngineLines();
  } else show();
}

function loadPosition() {
  if (timeline.length) chess.load(timeline[cur].fen);
  else chess.reset();
}

function gotoNode(n) {
  if (!timeline.length) return;
  if (n !== anchorNode) currentMistake = -1;
  cur = clamp(n, 0, timeline.length - 1);
  show();
}

// Put the current position of the game on the board, dropping any variation.
function show() {
  exploring = false;
  verdict = null;
  refutation = [];
  const move = timeline[describedMove()];
  moveInQuestion = { fen: (move || timeline[cur])?.fen || null, san: move?.move_san || null };
  if (!onScreen) return;
  loadPosition();
  shownEval = timeline[cur] || {};
  renderPosition();
  refreshEngineLines();
}

// What the coach is asked when the user sends nothing. It is the text in the empty question box.
function suggestQuestion() {
  const { san } = moveInQuestion;
  const kind = exploring ? verdict?.classification : timeline[describedMove()]?.classification;
  $("chat-input").placeholder = !san ? "What's the best move here?"
    : ["inaccuracy", "mistake", "blunder"].includes(kind) ? `Why is ${san} wrong here?`
    : `What's the idea behind ${san}?`;
}

// Everything that depends on the position or on how far the review is.
function renderPosition() {
  if (!onScreen) return;
  suggestQuestion();
  const tried = exploring && chess.history({ verbose: true }).at(-1);
  const uci = timeline[cur - 1]?.move_uci;
  const lastMove = tried ? [tried.from, tried.to] : uci && [uci.slice(0, 2), uci.slice(2, 4)];
  drawBoard({ orientation: bottom, lastMove });
  renderArrows();
  renderEvalBar();
  if (!game) return void renderFocusCard();
  renderPlayers(game, timeline, cur, bottom);
  renderFocusCard();
  renderMoveBadge(lastMove);
  renderGraph(timeline, cur, bottom, reviewStatus === "pending" ? "analyzing… moves are navigable now" : "");
  highlightCurrentMove();
  $("back").disabled = !exploring && !cur;
  $("fwd").disabled = exploring || cur >= timeline.length - 1;
  $("first-move").disabled = !exploring && !cur;
  $("last-move").disabled = !timeline.length || (!exploring && cur === timeline.length - 1);
}

function renderArrows() {
  // At a mistake: the move that was played, in grey, to compare with the engine's in green.
  const played = !exploring && atMistake() ? [arrow(timeline[cur].move_uci, "grey")] : [];
  drawArrows([...played, ...bestArrows, ...threatArrows, ...refutation]);
}

// Like the board, the bar has the side at the bottom at the bottom.
function renderEvalBar() {
  const [light, dark] = ["#f0f0f0", "#2b2a27"];
  const white = shownEval.win_white ?? 50;
  const fill = $("evalbar-fill");
  $("evalbar").style.background = bottom === "white" ? dark : light;
  fill.style.background = bottom === "white" ? light : dark;
  fill.style.height = `${clamp(bottom === "white" ? white : 100 - white, 0, 100)}%`;
  const lead = shownEval.mate_white || shownEval.cp_white;
  const known = lead != null;
  const score = $("evalbar-mate"); // at the winning side's end
  score.className = known ? `show ${(lead >= 0) === (bottom === "white") ? "bottom" : "top"}` : "";
  score.textContent = known ? evaluation(shownEval).replace(/^[+−-]/, "") : "";
  score.style.color = lead >= 0 ? dark : light;
  $("evalbar").title = known ? "White evaluation  " + evaluation(shownEval) : "";
}

// The described move, or the verdict on the one just tried.
function renderFocusCard() {
  $("reset").hidden = !exploring;
  $("verdict").innerHTML = exploring ? verdictDetails() : "";
  if (exploring) {
    $("status").className = "status away";
    $("status").innerHTML = "Variation" + (verdict ? ` <span>${verdictLine()}</span>` : "");
    $("explanation").textContent = "";
    $("comment").textContent = "";
    return;
  }
  if (!game) {
    $("status").className = "status";
    $("status").textContent = "";
    return;
  }
  const failed = reviewStatus === "failed" || reviewStatus === "unsupported";
  describeMove(timeline, describedMove(), (i) => {
    const best = timeline[i].best_uci;
    gotoNode(i);
    playMove(best.slice(0, 2), best.slice(2, 4), best[4]);
  }, failed);
}

// A "best" that isn't the engine's very first choice reads as "good", or it would contradict the
// better move named next to it.
const verdictClass = () =>
  verdict.classification === "best" && !verdict.is_engine_best ? "good" : verdict.classification;

const verdictMove = () => `<span class="tag ${verdictClass()}">${verdictClass()}</span>` +
  `<b>${escapeHtml(verdict.move_san)}</b> — win ${verdict.win_before}% → ${verdict.win_after}%`;

function verdictLine() {
  if (verdict === "pending") return `<span class="line">evaluating…</span>`;
  if (verdict.error) return `<span class="line">couldn't evaluate that move</span>`;
  return verdictMove() + (verdict.is_engine_best ? "" : ` · best was <b>${escapeHtml(verdict.better_move_san)}</b>`);
}

function verdictDetails() {
  if (!verdict) return "";
  if (verdict === "pending") return `<span class="line">Evaluating…</span>`;
  if (verdict.error) return `<span class="line">${escapeHtml(verdict.error)}</span>`;
  const better = verdict.is_engine_best ? "Engine's top choice." : `Best was <b>${escapeHtml(verdict.better_move_san)}</b>.`;
  const reply = verdict.refutation_line_san.slice(0, 6).join(" ");
  return `${verdictMove()} (swing ${verdict.win_swing}, eval ${verdict.eval_after}). ${better}` +
    (reply ? `<div class="line">Reply: ${escapeHtml(reply)}</div>` : "");
}

const MOVE_BADGES = { brilliant: "!!", best: "★", good: "✓", inaccuracy: "?!", mistake: "?", blunder: "??", pending: "…" };

// A badge on the square the last move went to.
function renderMoveBadge(lastMove) {
  const cls = !exploring ? (atMistake() ? null : timeline[cur - 1]?.classification)
    : verdict === "pending" ? "pending" : verdict && !verdict.error ? verdictClass() : null;
  const mark = MOVE_BADGES[cls];
  const { left, top } = mark ? squareXY(lastMove[1]) : {};
  $("move-badge-layer").innerHTML =
    mark ? `<div class="move-badge ${cls}" style="left:${left};top:${top}"><span><b>${mark}</b></span></div>` : "";
}

// --- the engine's best moves and threats, while they are switched on -------------------------------
function refreshEngineLines() {
  const search = ++searchGen;
  const fen = chess.fen();
  const best = $("best-toggle").checked;
  bestArrows = [];
  threatArrows = [];
  renderArrows();
  $("engine-pv").hidden = !best;
  $("engine-pv").textContent = best ? "Checking candidate moves…" : "";
  if (best) deepenBestMoves(fen, search);
  if ($("threat-toggle").checked) fetchThreats(fen, search);
}

async function deepenBestMoves(fen, search) {
  await sleep(SEARCH_DEBOUNCE_MS);
  const started = performance.now();
  for (const depth of SEARCH_DEPTHS) {
    if (search !== searchGen || performance.now() - started > SEARCH_MAX_MS) return;
    const res = await postJson("/api/best-moves", { fen, depth, multipv: 3 }).catch(() => null);
    if (search !== searchGen || !res) return;
    if (!res.moves?.length) {
      $("engine-pv").textContent = res.error || "No legal moves left.";
      return;
    }
    $("engine-pv").innerHTML = res.moves.map((m) =>
      `<div><b>${escapeHtml(whiteEvaluation(m.eval, res.side_to_move))}</b> ${escapeHtml((m.line || [m.san]).join("  "))}</div>`
    ).join("") + `<small>Live · depth ${depth} · ${res.side_to_move} to play</small>`;
    bestArrows = moveArrows(res.moves, "green", 13);
    renderArrows();
  }
}

// What the side that just moved would play if it could move again.
async function fetchThreats(fen, search) {
  await sleep(SEARCH_DEBOUNCE_MS);
  if (search !== searchGen) return;
  const res = await postJson("/api/threats", { fen, depth: THREAT_DEPTH, multipv: 3 }).catch(() => null);
  if (search !== searchGen || !res?.moves) return;
  threatArrows = moveArrows(res.moves, "yellow", 11);
  renderArrows();
}

// A bold arrow for the best move and thinner ones for the good alternatives, by how much worse they are.
function moveArrows(moves, brush, boldWidth) {
  const loss = (move) => moves[0].win_percent - move.win_percent;
  return moves.filter((move) => loss(move) <= 12).map((move, i) =>
    arrow(move.uci, brush, { lineWidth: i ? Math.max(4, 7 - loss(move)) : boldWidth }));
}

// The engine scores a position for the side to move; the page always shows White's side.
function whiteEvaluation(score, color) {
  const sign = color === "black" ? -1 : 1;
  const mate = String(score).startsWith("#");
  const value = Number(String(score).replace("#", "")) * sign;
  if (!Number.isFinite(value)) return "—";
  return (value >= 0 ? "+" : "−") + (mate ? "M" + Math.abs(value) : Math.abs(value).toFixed(2));
}

// --- moving pieces ---------------------------------------------------------------------------------

// The user plays a move: the game's own move steps forward, any other starts or continues a variation.
export async function playMove(from, to, promotion = "q") {
  const color = turnColor();
  const fen = chess.fen();
  const uci = from + to + (isPromotion(from, to) ? promotion : "");
  if (!exploring && timeline[cur]?.move_uci === uci) {
    cur += 1;
    return show();
  }
  exploring = true;
  const { san } = chess.move({ from, to, promotion: uci[4] });
  const asked = moveInQuestion = { fen, san };
  refutation = [];
  verdict = "pending";
  renderPosition();
  refreshEngineLines();

  const res = await postJson("/api/evaluate", { fen, move: uci }).catch(() => (
    { error: "Couldn't evaluate that move — the engine may be busy or restarting. Try again." }));
  if (asked !== moveInQuestion) return;
  verdict = res.move || { error: res.error };
  if (res.move) {
    shownEval = { win_white: color === "white" ? res.move.win_after : 100 - res.move.win_after };
    refutation = res.shapes || [];
  }
  renderPosition();
}

async function undoMove() {
  chess.undo();
  if (!chess.history().length) return show(); // back in the game
  const asked = moveInQuestion = { fen: chess.fen(), san: null };
  refutation = [];
  verdict = null;
  renderPosition();
  refreshEngineLines();
  const res = await postJson("/api/best-move", { fen: asked.fen }).catch(() => null);
  if (!res || res.error || asked !== moveInQuestion) return;
  const white = res.side_to_move === "white";
  const mate = res.eval?.startsWith("#") ? parseInt(res.eval.slice(1), 10) : null;
  shownEval = { win_white: white ? res.win_percent : 100 - res.win_percent, mate_white: white ? mate : -mate };
  renderEvalBar();
}

function stepBack() {
  if (exploring) undoMove();
  else if (cur) gotoNode(cur - 1);
}
function stepForward() {
  if (!exploring && cur < timeline.length - 1) gotoNode(cur + 1);
}

function flipBoard() {
  bottom = bottom === "white" ? "black" : "white";
  renderPosition();
}

// --- mistakes and the move list --------------------------------------------------------------------
function pieceGlyph(san) {
  if (san.startsWith("O-O")) return "♚";
  return { N: "♞", B: "♝", R: "♜", Q: "♛", K: "♚" }[san[0]] || "♟";
}

function renderMistakeList() {
  const pending = reviewStatus === "pending";
  const count = mistakes().length;
  $("errors-title").textContent = `Key moments · ${count}${!count && !pending ? " mistakes" : ""}`;
  $("prev-mistake").disabled = $("next-mistake").disabled = !count;
  $("mistakes").innerHTML = pending
    ? `<li class="ph">Analyzing… mistakes will appear here when the engine finishes.</li>` : "";
  mistakes().forEach((m, i) => {
    const row = document.createElement("li");
    row.dataset.index = i;
    row.innerHTML =
      `<span class="move"><span class="dot ${m.classification}"></span>` +
      `<span class="piece-glyph">${pieceGlyph(m.move_san)}</span>` +
      `${m.move_number}${m.color === "white" ? "." : "…"} ${m.move_san}</span>` +
      `<span class="muted">${m.classification} −${m.win_swing}</span>`;
    asButton(row, () => selectMistake(i));
    $("mistakes").appendChild(row);
  });
}

// A mistake opens at the position before it, so the user can look for the better move themselves.
function selectMistake(i) {
  currentMistake = i;
  anchorNode = mistakes()[i].node_index;
  gotoNode(anchorNode);
}

function cycleMistakes(direction) {
  const order = direction === 1 ? mistakes() : [...mistakes()].reverse();
  const next = order.find((m) => direction * (m.node_index - describedMove()) > 0) || order[0];
  if (next) selectMistake(mistakes().indexOf(next));
}

// Go to the next move of this kind, for the numbers in the report.
function jumpToClass(color, kind) {
  const matches = timeline.filter((n) => n.color === color && n.classification === kind);
  const target = matches.find((n) => n.node > describedMove()) || matches[0];
  if (target) openMove(target.node);
}

// Open a move of the game: at the position after it, unless it is one of the user's mistakes.
function openMove(i) {
  const mistake = timeline[i].mistake_index;
  if (mistake != null) return selectMistake(mistake);
  currentMistake = -1;
  gotoNode(i + 1);
}

function renderMoveList() {
  renderStrip(timeline, openMove);
  const rows = []; // [number, White's move, Black's move]
  for (const node of timeline.filter((n) => n.move_san)) {
    if (rows.at(-1)?.[0] !== node.move_number) rows.push([node.move_number, null, null]);
    rows.at(-1)[node.color === "white" ? 1 : 2] = node;
  }
  $("movelist").innerHTML = rows.map(([number, white, black]) =>
    `<li class="move-row"><span class="moveno">${number}.</span>${plyCell(white)}${plyCell(black)}</li>`).join("");
}

function plyCell(node) {
  if (!node) return `<span class="ply empty"></span>`;
  return `<button type="button" class="ply" data-node="${node.node}">${escapeHtml(node.move_san)}
    ${badge(node.classification)}<small>${evaluation(timeline[node.node + 1])}</small></button>`;
}

// Mark the described move in the lists and keep it in view.
function highlightCurrentMove() {
  const described = describedMove();
  for (const row of $("mistakes").children) {
    row.classList.toggle("active", Number(row.dataset.index) === timeline[described]?.mistake_index);
  }
  focusStrip(described);
  const list = $("movelist");
  list.querySelector(".ply.active")?.classList.remove("active");
  const active = list.querySelector(`.ply[data-node="${described}"]`);
  if (!active) return;
  active.classList.add("active");
  if (list.clientHeight) {
    list.scrollTop += active.getBoundingClientRect().top - list.getBoundingClientRect().top - list.clientHeight / 2;
  }
}

function toggleMoveList() {
  const expanded = $("movelist").classList.toggle("expanded");
  $("movelist").classList.toggle("compact", !expanded);
  $("movelist-expand").textContent = expanded ? "Collapse ▴" : "Show all ▾";
  highlightCurrentMove();
}

// --- wiring ----------------------------------------------------------------------------------------
const goToStart = () => gotoNode(0);
const goToEnd = () => gotoNode(timeline.length - 1);

const KEYS = { // as on Lichess, where it has them
  arrowleft: stepBack,
  arrowright: stepForward,
  arrowup: goToStart,
  arrowdown: goToEnd,
  " ": stepForward,
  f: flipBoard,
  l: () => $("best-toggle").click(),
  t: () => $("threat-toggle").click(),
  n: () => cycleMistakes(1),
  p: () => cycleMistakes(-1),
};

export function onReviewKey(event) {
  const action = KEYS[event.key?.toLowerCase()];
  if (!action) return;
  event.preventDefault();
  action();
}

function showPanel(tab) {
  document.querySelectorAll("[data-panel-view]").forEach((item) => {
    item.setAttribute("aria-pressed", String(item === tab));
    $("view-" + item.dataset.panelView).hidden = item !== tab;
  });
  document.querySelector(".panel-scroll").scrollTop = 0;
  if (tab.dataset.panelView === "moves") highlightCurrentMove();
  if (tab.dataset.panelView === "coach" && !PHONE.matches) $("chat-input").focus();
}

export function initReviewScreen() {
  $("first-move").onclick = goToStart;
  $("back").onclick = stepBack;
  $("fwd").onclick = stepForward;
  $("last-move").onclick = goToEnd;
  $("prev-mistake").onclick = () => cycleMistakes(-1);
  $("next-mistake").onclick = () => cycleMistakes(1);
  $("reset").onclick = show;
  $("board-flip").onclick = flipBoard;
  $("best-toggle").onchange = $("threat-toggle").onchange = refreshEngineLines;
  $("movelist-expand").onclick = toggleMoveList;
  $("movelist").onclick = (event) => {
    const move = event.target.closest(".ply[data-node]");
    if (!move) return;
    dropFocus(event);
    openMove(Number(move.dataset.node));
  };
  document.querySelectorAll("[data-panel-view]").forEach((tab) => { tab.onclick = () => showPanel(tab); });
  initGraph((moves) => (moves ? openMove(moves - 1) : gotoNode(0)));
  PHONE.addEventListener("change", highlightCurrentMove); // the lists get another size
}
