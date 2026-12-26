// Vendored locally (frontend/vendor) so the board works fully offline — no CDN dependency.
import { getJson, postJson } from "./api.js";
import { initBoardSize, refitBoard } from "./board-size.js";
import { initInsights, loadInsights, showInsights } from "./insights.js";
import { checkNotices } from "./notices.js";
import { initPhone } from "./phone.js";
import { appMode, autoSync, coachAiAuto, historyEnabled, personalizeHistory, puzzleAnimations,
  puzzleAutoAdvance, syncMax, useAppConfig } from "./preferences.js";
import { badge, describeMove, evaluation, focusStrip, historyCard, renderPlayers,
  renderReport, renderStrip } from "./review.js";
import { initSettings } from "./settings.js";
import { $, clamp, escapeHtml, renderMarkdown } from "./util.js";
import { Chessground } from "./vendor/chessground.min.js";
import { Chess } from "./vendor/chess.min.js";

// --- state ---------------------------------------------------------------
const chess = new Chess();
let ground = null;

let timeline = []; // nodes 0..N for the whole game
let mistakes = [];
let player = "white"; // the reviewed side (drives the header label)
let orient = "white"; // board orientation; starts at `player` but the `f` hotkey flips it
// Current game's PGN + player names, so "Review other side" can re-open the same game reviewing
// the opponent without a refetch. Set when a game is opened (provisional) and on /session.
let currentPgn = null;
let gameReport = null;
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
function movement() {
  return { enabled: !reduceMotion.matches, duration: 210 };
}
let gameWhite = "";
let gameBlack = "";
// URL of the current game on Lichess/Chess.com (from the PGN's Site/Link header), for the ↗ link
// in the board header. Null when the PGN carried no such URL (e.g. an offline/local PGN).
let currentGameUrl = null;

let cur = 0; // current timeline node (valid when !exploring)
let reviewFailed = false; // the open game's review ended in an error
let reviewable = true; // false for a variant, which can never be reviewed
let anchorNode = 0; // the review (mistake) node we started from
let currentMistake = -1;

let exploring = false; // off the game line, free-playing variations
let exploreBaseNode = 0; // node we left the timeline from
// Verdict for the move just tried in explore mode, surfaced in the (always-visible) status
// banner under the board — the full #verdict panel lives far down the scrolling side column,
// so without this you'd never see "good / mistake / blunder" for a variation you played.
// null = none, "pending" = evaluating, move dict = result, {error:true} = failed.
let exploreVerdict = null;

let bestArrowOn = false;
// Live best-move arrows: progressively deepen and refine while you sit on a position,
// cancelled the moment the position changes, with a hard time cap so it never runs forever.
let bestArrows = [];
// Threat arrows (yellow): what the side that just moved is threatening to play next
// (a null-move engine search server-side). Toggled like the best-move arrows.
let threatArrowOn = false;
let threatArrows = [];
const THREAT_DEPTH = 16; // one fixed-depth probe is enough for "what's the threat?"
let searchGen = 0; // bumped on every position change to invalidate in-flight searches
const SEARCH_DEPTHS = [14, 18, 22]; // escalating precision; arrows update after each
const SEARCH_MAX_MS = 5000; // stop deepening after this, even if more depth is available
const SEARCH_DEBOUNCE_MS = 120; // coalesce rapid navigation before hitting the engine
let evalShapes = []; // extra board shapes from the last /api/evaluate (e.g. red refutation arrow)
// Chat context: always the position BEFORE the move in question + that move's SAN, so Claude
// can ground "why is this bad?" on the exact move regardless of timeline vs. explore mode.
let chatFen = null;
let chatMove = null;
let chatSession = null; // AI conversation id, threaded across questions
let chatGen = 0; // bumped on each game open; invalidates an in-flight restoreChat for the old game

// History panel + progressive (navigate-while-analyzing) open.
let analyzing = false; // true during phase 1: provisional PGN timeline, no engine evals yet
let historyMode = "normal"; // "normal" (local games) | "lichess" | "chesscom" | "paste"
let myPlayerId = ""; // configured user's id, for inferring side on lichess lookups
let pollTimer = null; // analysis-status poller
let lichessCount = 5; // how many recent lichess games to show ("Load more" grows it)
let lichessUser = ""; // the handle currently shown in lichess mode (for "Load more")
const LICHESS_PAGE = 5; // initial count + how many more each "Load more"
let chesscomCount = 5; // paging for the Chess.com tab, same scheme as lichess
// "My games": /api/history returns every analysed game; we render them in pages (inside the
// fixed-height scroll box) so the list starts short and grows on "Show more", not the page.
let historyGames = []; // all rows from the last /api/history fetch
let historyCount = 10; // how many to show now ("Show more" grows it)
const HISTORY_PAGE = 10; // initial count + how many more each "Show more"

// `appUsername` is the Lichess handle (config.LICHESS_USERNAME); it drives "open my latest game"
// and the Lichess panel placeholder. `chesscomUsername` is the configured chess.com handle — it
// drives the automatic chess.com sync on launch (new games are fetched + analyzed into My games)
// and the chess.com autoload for users without a Lichess handle.
let appUsername = "";
let chesscomUsername = "";
// Rapid-refresh detection: if the user hammers Load/Sync on the Chess.com tab (a fresh game not
// showing yet), surface a small "chess.com is slow to publish — upload the PGN instead" hint.
let chesscomRefreshTimes = [];
const CHESSCOM_REFRESH_WINDOW_MS = 20000;
const CHESSCOM_REFRESH_TRIGGER = 3;
// On-demand Claude-written end-of-game summary: generated when the user presses the button, or
// automatically per game when `coachAiAuto` is on (a Settings option). `coachAiToken` invalidates
// an in-flight request when a new game is opened so a stale summary never lands on the wrong game.
let coachAiToken = 0;

// --- puzzle mode ---------------------------------------------------------
// A focused tactical trainer that reuses the same chessground board + chess.js instance. When
// `puzzleMode` is on the analysis layout is hidden (body.puzzle-mode) and onUserMove routes to the
// puzzle handler. `puzzleData` is the active puzzle from /api/puzzle/next; `puzzleSolveColor` is the
// side the user plays; `puzzleShapes` are the post-solve solution/refutation arrows.
let puzzleMode = false;
let puzzleConfigCache = null; // /api/puzzle/config result (rating, has_engine, has_llm)
let puzzleData = null; // current puzzle {id, fen, moves(not sent), side_to_move, ...}
let puzzleSolveColor = "white";
let puzzleDone = false; // true once solved/failed/given-up (board locked, result shown)
let puzzleAdvanceTimer = null; // pending auto-advance timeout handle (cancelled on any nav/interaction)
// The rating summary from the FIRST wrong move (which already applied the Glicko loss). Kept so the
// final "Solved after a miss" card can surface that the rating already moved, rather than looking
// like nothing happened. Reset on each new puzzle.
let puzzleMissRating = null;
let puzzleBusy = false; // true while animating a forced reply (ignore input)
let puzzleShapes = []; // solution/refutation arrows shown after the fact
let puzzleLastMove = null; // [from, to] of the last move, for the square-blink
let puzzleStreak = 0; // server streak number (clean solves in a row)
let puzzleDailyStreak = 0; // consecutive days practiced (from the server)
let puzzleBestDaily = 0;
// Last few puzzle outcomes THIS session (true = solved clean/green, false = missed/red), shown as
// colour-coded pips beside the streak. Mirrored to sessionStorage so a reload keeps them.
let puzzleResults = [];
// Bumped every time a new puzzle is loaded/resumed. An in-flight move/solution handler captures it
// and bails after each await if it changed, so a stale callback from the PREVIOUS puzzle can never
// leak its result (or a forced reply) onto the puzzle now on the board.
let puzzleGen = 0;
// Snapshot of the last FINISHED puzzle (solved or solution-shown), so a "‹ Previous" button can
// restore it in review mode. This exists because auto-advance yanks you onto the next puzzle a beat
// after a solve, which otherwise strands you: the finished puzzle (and any "why?" you'd want to ask
// about it) is gone. Single-level: restoring clears it; skipping an UNSOLVED puzzle clears it too.
let prevPuzzleSnapshot = null;
// P3/P3.5 selection prefs. `puzzleSource` + the puzzle/analyze mode are persisted in localStorage
// (keyed to this host:port origin), so closing the app and reopening it via ANY launcher
// (.app/.command/.bat) returns to where you left off — the mode AND the sub-tab.
const PZ_MODE_KEY = "pzLastMode"; // "1" = was in puzzle mode
const PZ_SOURCE_KEY = "pzSource"; // "lichess" | "your_games"
function lsGet(k) { try { return localStorage.getItem(k); } catch (_) { return null; } }
function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (_) {} }
let puzzleSource = lsGet(PZ_SOURCE_KEY) || "lichess"; // "lichess" curated tactics | "your_games" own-game mistakes
let puzzleDifficulty = null; // null | "easier" | "harder"
let puzzleWeakness = false; // bias curated tactics toward the player's weak themes
// Follow-up chat after "Explain why": only exists once explain has run. Threads onto the
// explanation's claude session so questions have its context.
let puzzleChatSession = null; // claude -p session id from the explanation, for --resume
let puzzleChatFen = null; // the position the follow-up chat grounds on (the puzzle solve position)
let puzzleChatBusy = false;
// When set, the next analysis to become ready jumps to this timeline node (a "replay in full game"
// from a mistake puzzle). Consumed once in onAnalysisReady.
let pendingGotoPly = null;

// --- puzzle storm (timed rush) ---
// A sub-mode of puzzle mode: `stormShown` = the storm scoreboard is on screen (vs the Solve
// trainer); `stormRunning` = a run is live (routes board moves to onStormMove + ticks the clock).
let stormShown = false;
let stormRunning = false;
let stormBusy = false; // true while validating a move / animating a reply
let stormGen = 0; // bumped per storm puzzle, so a stale async handler bails
let stormTimerId = null;
let stormDeadline = 0; // client-side ms wall-clock the run ends at (server remaining is authoritative)
let stormScore = 0, stormCombo = 0;
let stormReviewEntries = []; // per-puzzle log of the just-finished run (for the post-run AI review)
let inStormReview = false; // true while reviewing one finished storm puzzle on the board
// Shared solution step-through (Storm review AND the normal Solve trainer, once a puzzle is finished).
let solutionPlay = null; // {fens, ucis, sans, lastMoves, idx, yourMove, solved}
let solutionGen = 0; // bumped to cancel an in-flight fetch/animation (leaving, new puzzle, manual scrub)

// Phone layout (the "Phone layout" block at the end of styles.css). Only for behaviour CSS can't
// express; it's false at desktop widths, so every desktop code path stays exactly as it was.
const PHONE_MQ = window.matchMedia("(max-width: 640px)");
const isPhone = () => PHONE_MQ.matches;

// --- chess helpers -------------------------------------------------------
function computeDests() {
  const dests = new Map();
  for (const m of chess.moves({ verbose: true })) {
    if (!dests.has(m.from)) dests.set(m.from, []);
    dests.get(m.from).push(m.to);
  }
  return dests;
}
function turnColor() {
  return chess.turn() === "w" ? "white" : "black";
}
function isPromotion(from, to) {
  return chess
    .moves({ verbose: true })
    .some((m) => m.from === from && m.to === to && m.flags.includes("p"));
}
function samePosition(fenA, fenB) {
  // compare board + side-to-move + castling + ep, ignore clocks
  return fenA.split(" ").slice(0, 4).join(" ") === fenB.split(" ").slice(0, 4).join(" ");
}
function pieceGlyph(san) {
  if (san.startsWith("O-O")) return "♚";
  return { N: "♞", B: "♝", R: "♜", Q: "♛", K: "♚" }[san[0]] || "♟";
}

// --- board rendering -----------------------------------------------------
function renderBoard() {
  const color = turnColor();
  const last = exploring ? chess.history({verbose:true}).at(-1) : null;
  const played = cur > 0 && timeline[cur-1]?.move_uci;
  ground.set({
    fen: chess.fen(),
    orientation: orient,
    animation: movement(),
    lastMove: last ? [last.from, last.to] : played ? [played.slice(0,2), played.slice(2,4)] : undefined,
    turnColor: color,
    check: chess.inCheck(),
    movable: { color, dests: computeDests(), free: false, showDests: true },
  });
  drawArrows();
}

function arrowShape(uci, brush) {
  return { orig: uci.slice(0, 2), dest: uci.slice(2, 4), brush };
}
// True when we're parked on a selected mistake's anchor: the position BEFORE your move, with you
// to move. Free browsing (no mistake selected, or scrubbed away) sits AFTER the last move instead.
function atMistakeAnchor() {
  return currentMistake >= 0 && cur === anchorNode;
}

// The timeline node whose move is "under review" at the cursor: at a mistake anchor it's this
// node's own OUTGOING move (you're before it, playing it back); while browsing it's the move that
// just landed us here (cur - 1). Returns -1 at the very start (no move to show).
function reviewedMoveNode() {
  return atMistakeAnchor() ? cur : cur - 1;
}

function drawArrows() {
  if (puzzleMode) {
    ground.setAutoShapes(puzzleShapes);
    return;
  }
  const shapes = [];
  // The move you actually played, drawn only at a mistake anchor. There the board sits on the
  // position BEFORE your move (you're to move, so the green best-move arrow is for YOUR side), so
  // the played move is this node's OUTGOING move. Grey = neutral "here's what you did", shown
  // alongside the green best move so you can compare what you did vs. what was best.
  if (!exploring && !analyzing && atMistakeAnchor() && timeline[cur] && timeline[cur].move_uci) {
    shapes.push(arrowShape(timeline[cur].move_uci, "grey"));
  }
  if (bestArrowOn) for (const a of bestArrows) shapes.push(a);
  if (threatArrowOn) for (const a of threatArrows) shapes.push(a);
  for (const s of evalShapes) shapes.push(s);
  // autoShapes (not setShapes): app-managed annotations that survive piece press/drag and
  // only change when we redraw — so the played-move arrow stays until you actually move.
  ground.setAutoShapes(shapes);
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Map top engine moves → arrows. The best move is a bold arrow; alternatives are
// clearly thinner (with proportionally smaller heads, since chessground scales the arrowhead
// with stroke width) so the recommendation stands out at a glance.
function movesToArrows(moves, brush = "green", boldWidth = 13) {
  if (!moves.length) return [];
  const best = moves[0].win_percent;
  const out = [];
  for (let i = 0; i < moves.length; i++) {
    const delta = best - moves[i].win_percent;
    if (i > 0 && delta > 12) break; // only surface genuinely good alternatives
    // best = bold; alternatives start much thinner (≤7) and taper with how much worse.
    const lineWidth = i === 0 ? boldWidth : Math.max(4, 7 - delta);
    out.push({
      orig: moves[i].uci.slice(0, 2),
      dest: moves[i].uci.slice(2, 4),
      brush,
      modifiers: { lineWidth },
    });
  }
  return out;
}

// Refresh the engine-driven arrows (best moves + threats) for the current position. Bumps
// searchGen so any in-flight search for a previous position cancels itself; each enabled
// arrow kind then fetches independently.
function refreshBestMoves() {
  searchGen += 1; // cancel any in-flight search
  bestArrows = [];
  threatArrows = [];
  drawArrows();
  const myGen = searchGen;
  const fen = chess.fen();
  $("engine-pv").hidden = !bestArrowOn;
  $("engine-pv").textContent = bestArrowOn ? "Checking candidate moves…" : "";
  if (bestArrowOn) deepenBestMoves(fen, myGen);
  if (threatArrowOn) fetchThreats(fen, myGen);
}

// The engine returns side-to-move scores. Match the fixed White perspective of the move card.
function whiteEvaluation(score, color) {
  const sign = color === "black" ? -1 : 1;
  const mate = String(score).startsWith("#");
  const value = Number(String(score).replace("#", "")) * sign;
  if (!Number.isFinite(value)) return "—";
  return (value >= 0 ? "+" : "−") + (mate ? "M" + Math.abs(value) : Math.abs(value).toFixed(2));
}

async function deepenBestMoves(fen, myGen) {
  await sleep(SEARCH_DEBOUNCE_MS); // coalesce rapid arrow-key scrubbing
  if (myGen !== searchGen) return;
  const t0 = performance.now();
  for (const depth of SEARCH_DEPTHS) {
    if (myGen !== searchGen) return;
    let res;
    try {
      res = await postJson("/api/best-moves", { fen, depth, multipv: 3 });
    } catch (_) {
      return;
    }
    if (myGen !== searchGen) return; // superseded while the engine was thinking
    if (!res?.moves?.length) {
      $("engine-pv").textContent = res?.error || "No legal moves left.";
      return;
    }
    if (res.moves.length) {
      $("engine-pv").innerHTML = res.moves.map((m) =>
        `<div><b>${escapeHtml(whiteEvaluation(m.eval, res.side_to_move))}</b> ${escapeHtml((m.line || [m.san]).join("  "))}</div>`
      ).join("") + `<small>Live · depth ${depth} · ${res.side_to_move} to play</small>`;
      bestArrows = movesToArrows(res.moves);
      drawArrows();
    }
    if (performance.now() - t0 > SEARCH_MAX_MS) break; // time cap
  }
}

// One fixed-depth null-move probe: what does the side that just moved threaten to play next?
// Drawn as yellow arrows, slightly thinner than the green best-move arrows.
async function fetchThreats(fen, myGen) {
  await sleep(SEARCH_DEBOUNCE_MS);
  if (myGen !== searchGen) return;
  let res;
  try {
    res = await postJson("/api/threats", { fen, depth: THREAT_DEPTH, multipv: 3 });
  } catch (_) {
    return;
  }
  if (myGen !== searchGen) return;
  if (res && res.moves) {
    threatArrows = movesToArrows(res.moves, "yellow", 11);
    drawArrows();
  }
}

// The eval bar matches board orientation: the side at the BOTTOM of the board fills from
// the bottom. White-at-bottom (reviewing white) → white fills up; black-at-bottom → black.
function applyEvalBarTheme() {
  const light = "#f0f0f0";
  const dark = "#2b2a27";
  const fill = $("evalbar-fill");
  const bar = $("evalbar");
  if (orient === "white") {
    fill.style.background = light;
    bar.style.background = dark;
  } else {
    fill.style.background = dark;
    bar.style.background = light;
  }
}
function setEvalBar(winWhite, mateWhite = null) {
  const w = winWhite == null ? 50 : winWhite; // phase-1 (no eval yet) -> neutral
  const bottomShare = orient === "white" ? w : 100 - w;
  $("evalbar-fill").style.height = `${clamp(bottomShare, 0, 100)}%`;
  setEvalBarMate(mateWhite);
}

// Show a Lichess-style "M5" at the winning side's end of the eval bar (or clear it).
// `mateWhite`: signed mate distance from White's view (+ = White mates, - = White gets mated).
function setEvalBarMate(mateWhite) {
  const el = $("evalbar-mate");
  if (!el) return;
  const cp = exploring ? null : timeline[cur]?.cp_white;
  if (!mateWhite && cp == null) {
    $("evalbar").removeAttribute("title");
    el.className = "";
    el.textContent = "";
    return;
  }
  const winnerIsWhite = (mateWhite || cp) >= 0;
  const winnerIsBottom = winnerIsWhite === (orient === "white"); // bottom = the oriented player
  // Contrast with the winner's fill colour: White's fill is light (dark text), Black's is dark.
  el.style.color = winnerIsWhite ? "#2b2a27" : "#f0f0f0";
  el.textContent = mateWhite ? `M${Math.abs(mateWhite)}` : evaluation(timeline[cur]).replace(/^[+−-]/, "");
  $("evalbar").title = "White evaluation  " + (mateWhite ? (mateWhite > 0 ? "+" : "−") + el.textContent : evaluation(timeline[cur]));
  el.className = `show ${winnerIsBottom ? "bottom" : "top"}`;
}

// Parse a mate distance out of an eval string like "#5" / "#-3" (from /best-move, side-to-move
// perspective) into White's perspective. Returns null when there's no forced mate.
function mateWhiteFromEval(evalStr, sideToMove) {
  if (!evalStr || evalStr[0] !== "#") return null;
  const n = parseInt(evalStr.slice(1), 10);
  if (!Number.isFinite(n) || n === 0) return null;
  return sideToMove === "white" ? n : -n;
}

// --- verdict / status ----------------------------------------------------
function renderVerdict(payload) {
  delete $("verdict").dataset.cls; // colour key for the phone verdict card (unused by desktop CSS)
  if (!payload) return void ($("verdict").innerHTML = "");
  if (payload.error) return void ($("verdict").innerHTML = `<span class="line">${payload.error}</span>`);
  const m = payload.move;
  const refute = m.refutation_line_san.slice(0, 6).join(" ");
  const better = m.is_engine_best ? "Engine's top choice." : `Best was <b>${m.better_move_san}</b>.`;
  // "best" classification = within BEST_EPS of the top move. If it's NOT literally the engine's
  // top choice, show it as "good" so the badge doesn't contradict the "Best was …" text.
  const label = m.classification === "best" && !m.is_engine_best ? "good" : m.classification;
  $("verdict").dataset.cls = label;
  $("verdict").innerHTML =
    `<span class="tag ${label}">${label}</span>` +
    `<b>${m.move_san}</b> — win ${m.win_before}% → ${m.win_after}% ` +
    `(swing ${m.win_swing}, eval ${m.eval_after}). ${better}` +
    (refute ? `<div class="line">Reply: ${refute}</div>` : "");
}

function nodeLabel(i) {
  const n = timeline[i];
  if (!n || i === 0) return "the start";
  const prev = timeline[i - 1];
  return `${prev.move_number}${prev.color === "white" ? "." : "…"} ${prev.move_san}`;
}

// Compact verdict for the move just tried in explore mode, shown inline in the status banner.
// Wrapped in .ev so the phone layout can hide it there (its verdict card shows the same thing).
function exploreVerdictHtml() {
  if (exploreVerdict === "pending") return `<span class="ev"> <span class="line">evaluating…</span></span>`;
  if (!exploreVerdict) return "";
  if (exploreVerdict.error) return `<span class="ev"> <span class="line">couldn't evaluate that move</span></span>`;
  const m = exploreVerdict;
  // Mirror renderVerdict: a "best" that isn't literally the engine's #1 reads as "good".
  const label = m.classification === "best" && !m.is_engine_best ? "good" : m.classification;
  return (
    `<span class="ev"> <span class="tag ${label}">${label}</span>` +
    `<b>${escapeHtml(m.move_san)}</b> — win ${m.win_before}% → ${m.win_after}%` +
    (m.is_engine_best ? "" : ` · best was <b>${escapeHtml(m.better_move_san || "")}</b>`) +
    `</span>`
  );
}

function updateStatus() {
  const el = $("status");
  renderPlayers(gameReport, timeline, cur, orient);
  $("reset").hidden = !exploring;
  if (exploring) {
    el.className = "status away";
    el.innerHTML = `Variation ${exploreVerdictHtml()}`;
    $("explanation").textContent = "";
    $("comment").textContent = "";
  } else {
    describeMove(timeline, reviewedMoveNode(), (i) => {
      const best = timeline[i]?.best_uci;
      if (!best) return;
      gotoNode(i);
      onUserMove(best.slice(0, 2), best.slice(2, 4), best[4]);
    }, reviewFailed);
  }
  renderMoveBadge();
}

const MOVE_BADGES = { brilliant: "!!", best: "★", good: "✓", inaccuracy: "?!", mistake: "?", blunder: "??", pending: "…" };
function renderMoveBadge() {
  const layer = $("move-badge-layer");
  if (!layer) return;
  layer.innerHTML = "";
  if (puzzleMode || !timeline.length) return;
  let square = null;
  let cls = null;
  if (exploring) {
    const last = chess.history({ verbose: true }).pop();
    if (!last) return;
    square = last.to;
    if (exploreVerdict === "pending") cls = "pending";
    else if (exploreVerdict && !exploreVerdict.error) {
      const m = exploreVerdict;
      cls = m.classification === "best" && !m.is_engine_best ? "good" : m.classification;
    }
  } else if (!atMistakeAnchor() && cur > 0 && timeline[cur - 1] && timeline[cur - 1].move_uci) {
    square = timeline[cur - 1].move_uci.slice(2, 4);
    cls = timeline[cur - 1].classification;
  }
  if (!square || !MOVE_BADGES[cls]) return;
  const xy = squareXY(square, orient);
  const badge = document.createElement("div");
  badge.className = `move-badge ${cls}`;
  badge.style.left = xy.left;
  badge.style.top = xy.top;
  badge.innerHTML = `<span><b>${MOVE_BADGES[cls]}</b></span>`;
  layer.appendChild(badge);
}

// --- navigation ----------------------------------------------------------
function gotoNode(n) {
  if (!timeline.length) return;
  if (n !== anchorNode) currentMistake = -1;
  exploring = false;
  cur = clamp(n, 0, timeline.length - 1);
  evalShapes = [];
  // chat context: the "move in question" is the reviewed move for this cursor (the mistake's own
  // move at an anchor, else the move that just landed us here). chatFen is where it was played from.
  const mv = reviewedMoveNode();
  [...$("mistakes").children].forEach((li) => {
    li.classList.toggle("active", Number(li.dataset.index) === timeline[mv]?.mistake_index);
  });
  if (mv >= 0 && timeline[mv] && timeline[mv].move_san) {
    chatFen = timeline[mv].fen;
    chatMove = timeline[mv].move_san;
  } else {
    chatFen = timeline[cur] ? timeline[cur].fen : null;
    chatMove = null;
  }
  chess.load(timeline[cur].fen);
  renderBoard();
  setEvalBar(timeline[cur].win_white, timeline[cur].mate_white);
  renderVerdict(null);
  updateStatus();
  updateNav();
  renderGraph();
  highlightCurrentMove();
  refreshBestMoves();
}

function returnToReview() {
  gotoNode(exploring ? exploreBaseNode : anchorNode);
}

// Flip the board (hotkey `f`). The eval bar + win graph follow `orient`, so flip them too.
function flipBoard() {
  orient = orient === "white" ? "black" : "white";
  applyEvalBarTheme();
  renderBoard();
  setEvalBar(
    timeline[cur] ? timeline[cur].win_white : 50,
    timeline[cur] ? timeline[cur].mate_white : null,
  );
  renderGraph();
  updateStatus();
}

// Toggle the "Show best move" arrows from the keyboard (hotkey `l`), keeping the checkbox in sync.
function toggleBestArrows() {
  const box = $("best-toggle");
  box.checked = !box.checked;
  bestArrowOn = box.checked;
  refreshBestMoves();
}

// Toggle the yellow "Show threats" arrows from the keyboard (hotkey `t`), keeping the checkbox in sync.
function toggleThreatArrows() {
  const box = $("threat-toggle");
  box.checked = !box.checked;
  threatArrowOn = box.checked;
  refreshBestMoves();
}

function stepBack() {
  if (exploring) undoOne();
  else if (cur > 0) gotoNode(cur - 1);
}
function stepForward() {
  if (!exploring && cur < timeline.length - 1) gotoNode(cur + 1);
}

function undoOne() {
  chess.undo();
  if (samePosition(chess.fen(), timeline[exploreBaseNode].fen)) {
    gotoNode(exploreBaseNode); // rejoined the game line
    return;
  }
  chatFen = chess.fen(); // backed up mid-line: ask about the position, no single move
  chatMove = null;
  exploreVerdict = null; // no specific move under judgement at the backed-up position
  renderBoard();
  renderVerdict(null);
  updateStatus();
  renderGraph();
  syncExplore(); // refresh the eval bar for the new explored position
  refreshBestMoves(); // and the best-move arrows
}

async function syncExplore() {
  try {
    const info = await postJson("/api/best-move", { fen: chess.fen() });
    setEvalBar(
      info.side_to_move === "white" ? info.win_percent : 100 - info.win_percent,
      mateWhiteFromEval(info.eval, info.side_to_move),
    );
  } catch (_) {}
}

// --- user moves ----------------------------------------------------------
async function onUserMove(orig, dest, promotion) {
  if (stormRunning) return onStormMove(orig, dest);
  if (puzzleMode) return onPuzzleMove(orig, dest);
  const moverColor = turnColor();
  const fenBefore = chess.fen();
  const promo = isPromotion(orig, dest) ? (typeof promotion === "string" ? promotion : "q") : undefined;
  const uci = orig + dest + (promo ?? "");

  // Following the actual game move while on the timeline → just advance.
  if (!exploring && timeline[cur] && timeline[cur].move_uci === uci) {
    const fm = chess.move({ from: orig, to: dest, promotion: promo });
    chatFen = fenBefore;
    chatMove = (fm && fm.san) || null;
    cur += 1;
    renderBoard();
    setEvalBar(timeline[cur].win_white, timeline[cur].mate_white);
    renderVerdict(null);
    updateStatus();
    updateNav();
    renderGraph();
    highlightCurrentMove();
    refreshBestMoves();
    return;
  }

  // Otherwise we're exploring a variation.
  if (!exploring) {
    exploring = true;
    exploreBaseNode = cur;
  }
  const moveObj = chess.move({ from: orig, to: dest, promotion: promo });
  chatFen = fenBefore; // position before the move in question (consistent in explore mode)
  chatMove = (moveObj && moveObj.san) || null;
  evalShapes = [];
  exploreVerdict = "pending"; // banner shows "evaluating…" until the engine replies
  renderBoard();
  updateStatus();
  renderGraph();
  refreshBestMoves(); // live best-move arrows for the new position

  $("verdict").innerHTML = `<span class="line">Evaluating…</span>`;
  $("verdict").dataset.cls = "pending";
  let res;
  try {
    res = await postJson("/api/evaluate", { fen: fenBefore, move: uci });
  } catch (_) {
    // Never leave the verdict stuck on "Evaluating…": surface the failure so the user
    // can retry instead of thinking the board froze.
    exploreVerdict = { error: true };
    updateStatus();
    renderVerdict({ error: "Couldn't evaluate that move — the engine may be busy or restarting. Try again." });
    return;
  }
  if (!exploring || chess.history({verbose:true}).at(-1)?.before !== fenBefore) return;
  exploreVerdict = res.move || (res.error ? { error: true } : null);
  updateStatus(); // surface good/mistake/blunder in the always-visible banner under the board
  renderVerdict(res);
  if (res.move) {
    setEvalBar(moverColor === "white" ? res.move.win_after : 100 - res.move.win_after);
    evalShapes = res.shapes || []; // red refutation arrow drawn on the resulting position
    drawArrows();
  }
}

// --- win graph -----------------------------------------------------------
const GW = 1000;
const GH = 100;

function renderGraph() {
  const svg = $("graph");
  const n = timeline.length;
  if (n < 2) {
    svg.innerHTML = "";
    return;
  }
  svg.setAttribute("viewBox", `0 0 ${GW} ${GH}`);
  const x = (i) => (i / (n - 1)) * GW;
  const y = (w) => GH - (w / 100) * GH;
  // Plot from the reviewed player's perspective, matching the eval bar: the filled area
  // grows from the bottom as YOUR side does better, so for black it reads black-on-bottom.
  // During phase-1 (analysing) nodes have no win_white yet -> treat as 50 (flat baseline).
  const hasEval = timeline.some((nd) => nd.win_white != null);
  const val = (nd) => {
    const w = nd.win_white == null ? 50 : nd.win_white;
    return orient === "white" ? w : 100 - w;
  };

  // Two-tone fill split at the eval curve, mirroring the eval bar: each side keeps its own
  // colour (light = White, dark = Black) and the reviewed player's side sits on the bottom.
  const pts = timeline.map((nd, i) => `${x(i).toFixed(1)},${y(val(nd)).toFixed(1)}`).join(" L");
  const belowArea = `M0,${GH} L${pts} L${GW},${GH} Z`; // bottom = the player's side
  const aboveArea = `M0,0 L${pts} L${GW},0 Z`; // top = the opponent's side
  const LIGHT = "rgba(236,234,228,0.22)"; // White
  const DARK = "rgba(0,0,0,0.45)"; // Black
  const bottomFill = orient === "white" ? LIGHT : DARK;
  const topFill = orient === "white" ? DARK : LIGHT;

  const line = timeline
    .map((nd, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(val(nd)).toFixed(1)}`)
    .join(" ");

  const flagged = timeline.filter((nd) => ["brilliant", "blunder", "mistake", "inaccuracy"].includes(nd.classification));
  const mistakeDots = flagged
    .map(
      (nd) =>
        `<circle cx="${x(nd.node + 1).toFixed(1)}" cy="${y(val(timeline[nd.node + 1])).toFixed(1)}" r="3.5" ` +
        `fill="${classColor(nd.classification)}" vector-effect="non-scaling-stroke"/>`
    )
    .join("");

  // A dot and the graph beneath it both open that move (see onMoveClick).
  const cx = x(cur).toFixed(1);
  const cy = y(val(timeline[cur])).toFixed(1);
  const marker =
    `<line x1="${cx}" y1="0" x2="${cx}" y2="${GH}" stroke="#3194ff" stroke-width="1" vector-effect="non-scaling-stroke"/>` +
    `<circle cx="${cx}" cy="${cy}" r="4" fill="#3194ff" vector-effect="non-scaling-stroke"/>`;

  const analyzingNote = hasEval
    ? ""
    : `<text x="${GW / 2}" y="${GH / 2 - 4}" fill="#9c9890" font-size="9" text-anchor="middle" ` +
      `vector-effect="non-scaling-stroke">${reviewFailed ? "" : "analyzing… moves are navigable now"}</text>`;

  svg.innerHTML =
    `<rect x="0" y="0" width="${GW}" height="${GH}" fill="#121418"/>` +
    `<path d="${aboveArea}" fill="${topFill}"/>` +
    `<path d="${belowArea}" fill="${bottomFill}"/>` +
    `<line x1="0" y1="${GH / 2}" x2="${GW}" y2="${GH / 2}" stroke="#4a4843" stroke-width="1" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/>` +
    (hasEval
      ? `<path d="${line}" fill="none" stroke="#e8e6e3" stroke-width="1.5" vector-effect="non-scaling-stroke"/>`
      : "") +
    mistakeDots +
    marker +
    analyzingNote;
}

function classColor(cls) {
  return (
    { brilliant: "#20d8c6", inaccuracy: "#e0a800", mistake: "#e08000", blunder: "#dd3333" }[cls] || "#3194ff"
  );
}

// A small graded badge for a move's classification (only the reviewed player's moves carry one).
// `good` and opponent moves (null) get no glyph so the notation stays readable.

// Clicking a flagged-mistake dot opens that mistake (same as the mistakes tab, via selectMistake) —
// detected by real SVG hit-testing of the transparent bands drawn in renderGraph (robust to the
// stretched viewBox). Clicking anywhere else on the graph scrubs to that ply (plain gotoNode jump).
function onGraphClick(ev) {
  const n = timeline.length;
  if (n < 2) return;
  const rect = $("graph").getBoundingClientRect();
  const frac = (ev.clientX - rect.left) / rect.width;
  const node = Math.round(frac * (n - 1));
  if (node > 0) onMoveClick(node - 1);
  else gotoNode(0);
}

// --- mistakes list -------------------------------------------------------
function renderMistakeList() {
  const ol = $("mistakes");
  ol.innerHTML = "";
  if (analyzing && !mistakes.length) {
    const li = document.createElement("li");
    li.className = "ph";
    li.textContent = "Analyzing… mistakes will appear here when the engine finishes.";
    ol.appendChild(li);
    return;
  }
  mistakes.forEach((m, i) => {
    const li = document.createElement("li");
    li.dataset.index = i;
    const num = `${m.move_number}${m.color === "white" ? "." : "…"}`;
    li.innerHTML =
      `<span class="move"><span class="dot ${m.classification}"></span>` +
      `<span class="piece-glyph">${pieceGlyph(m.move_san)}</span>${num} ${m.move_san}</span>` +
      `<span class="muted">${m.classification} −${m.win_swing}</span>`;
    li.tabIndex = 0;
    li.setAttribute("role", "button");
    li.onkeydown = (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        event.stopPropagation();
        selectMistake(i);
      }
    };
    li.addEventListener("click", () => selectMistake(i));
    ol.appendChild(li);
  });
}

async function selectMistake(i) {
  const myGen = chatGen;
  const pos = await getJson(`/api/position/${i}`);
  if (myGen !== chatGen) return; // a different game opened while we were fetching
  if (pos.error) return;
  currentMistake = i;
  // Land on the position BEFORE the mistake (you're on the move) so the engine's best-move arrow
  // and any move you try are for YOUR side; the grey arrow still shows the move you actually played.
  anchorNode = mistakes[i].node_index;
  [...$("mistakes").children].forEach((li) =>
    li.classList.toggle("active", Number(li.dataset.index) === i)
  );
  gotoNode(anchorNode);
  updateNav();
}

// The report is for both players. Cycle through matching moves in play order.
function jumpToClass(color, kind) {
  const matches = timeline.filter((n) => n.color === color && n.classification === kind);
  const target = matches.find((n) => n.node > reviewedMoveNode()) || matches[0];
  if (target) onMoveClick(target.node);
}

function renderMoveList() {
  renderStrip(timeline, onMoveClick);
  const ol = $("movelist");
  if (!ol) return;
  ol.innerHTML = "";
  const plies = timeline.filter((nd) => nd.move_san); // skip the final (terminal) node
  if (!plies.length) return;
  const rows = new Map(); // move_number -> {w, b}
  for (const nd of plies) {
    if (!rows.has(nd.move_number)) rows.set(nd.move_number, { w: null, b: null });
    rows.get(nd.move_number)[nd.color === "white" ? "w" : "b"] = nd;
  }
  for (const [num, pair] of rows) {
    const li = document.createElement("li");
    li.className = "move-row";
    li.innerHTML = `<span class="moveno">${num}.</span>${plyCell(pair.w)}${plyCell(pair.b)}`;
    ol.appendChild(li);
  }
  ol.querySelectorAll(".ply[data-node]").forEach((el) =>
    el.addEventListener("click", () => onMoveClick(Number(el.dataset.node)))
  );
  highlightCurrentMove();
}

function plyCell(nd) {
  if (!nd) return `<span class="ply empty"></span>`;
  return `<button type="button" class="ply" data-node="${nd.node}">${escapeHtml(nd.move_san)}
    ${badge(nd.classification)}<small>${evaluation(timeline[nd.node + 1])}</small></button>`;
}

function onMoveClick(i) {
  const nd = timeline[i];
  if (!nd) return;
  // Your own mistakes open before the move, so you can look for the better one yourself.
  if (nd.mistake_index != null) { selectMistake(nd.mistake_index); return; }
  currentMistake = -1;
  anchorNode = i;
  gotoNode(i + 1); // show the position with the clicked move just completed
}

// Highlight the move at the current node and keep it scrolled into view (works in compact mode).
function highlightCurrentMove() {
  const ol = $("movelist");
  if (!ol) return;
  let active = null;
  ol.querySelectorAll(".ply[data-node]").forEach((el) => {
    // Highlight the move under review: the mistake's own move at an anchor, else the last move.
    const on = Number(el.dataset.node) === reviewedMoveNode();
    el.classList.toggle("active", on);
    if (on) active = el;
  });
  focusStrip(reviewedMoveNode());
  if (active && ol.clientHeight) {
    ol.scrollTop += active.getBoundingClientRect().top - ol.getBoundingClientRect().top - ol.clientHeight / 2;
  }
}

function toggleMoveList() {
  const ol = $("movelist");
  if (!ol) return;
  const expanded = ol.classList.toggle("expanded");
  ol.classList.toggle("compact", !expanded);
  $("movelist-expand").textContent = expanded ? "Collapse ▴" : "Show all ▾";
  highlightCurrentMove();
}

function updateNav() {
  $("back").disabled = !exploring && cur <= 0;
  $("fwd").disabled = exploring || cur >= timeline.length - 1;
  $("first-move").disabled = !cur && !exploring;
  $("last-move").disabled = !timeline.length || (!exploring && cur === timeline.length - 1);
  $("prev-mistake").disabled = !mistakes.length;
  $("next-mistake").disabled = !mistakes.length;
  $("errors-title").textContent = `Key moments · ${mistakes.length}${!mistakes.length && !analyzing ? " mistakes" : ""}`;
}

// --- chat ("why?") -------------------------------------------------------
// The tactical motifs among a puzzle's themes (fork, pin...), without tags like "middlegame". Falls back
// to the raw themes when nothing tactical is tagged.
function motifThemes(themes) {
  const t = (themes || []).filter((x) => x && !puzzleConfigCache?.non_motif_themes?.includes(x) && !/^mateIn\d/.test(x));
  return t.length ? t : (themes || []).filter((x) => x && !/^mateIn\d/.test(x));
}

function addChatMsg(cls, text) {
  const d = document.createElement("div");
  d.className = `chat-msg ${cls}`;
  if (cls === "bot") d.innerHTML = renderMarkdown(text); // only the final answer is markdown
  else d.textContent = text;
  const box = $("chat-messages");
  box.appendChild(d);
  box.scrollTop = box.scrollHeight;
  return d;
}

// Repopulate the chat panel from the server's in-memory transcript for the current game, so
// switching to another game and back shows the conversation you'd had. Best-effort: a failure
// just leaves the (already-cleared) panel empty.
async function restoreChat() {
  const myGen = chatGen;
  let hist;
  try {
    hist = await getJson("/api/chat-history");
  } catch (_) {
    return;
  }
  if (myGen !== chatGen) return; // a newer game opened while we were fetching — don't clobber it
  const msgs = (hist && hist.messages) || [];
  $("chat-messages").innerHTML = "";
  for (const m of msgs) addChatMsg(m.role === "bot" ? "bot" : "user", m.text);
  chatSession = (hist && hist.session_id) || null;
}

async function sendChat(ev) {
  ev.preventDefault();
  const input = $("chat-input");
  // Empty box → context-aware default (the placeholder becomes a one-click question).
  const typed = input.value.trim();
  const q =
    typed ||
    (chatMove
      ? `Why is ${chatMove} bad here?`
      : "What's the best move in this position, and why?");
  input.value = "";
  addChatMsg("user", q);
  $("chat-send").disabled = true;
  const sentFor = chatGen;
  const pending = addChatMsg("bot pending", "Checking the position…");
  try {
    const res = await postJson("/api/chat", {
      question: q,
      fen: chess.fen(), // the exact board on screen → "what should I do here?"
      last_move: chatMove, // the move in question → "why is this bad?"
      move_fen: chatFen, // the position that move was played from
      session_id: chatSession,
      use_profile: personalizeHistory, // personalize with cross-game history (Settings toggle)
    });
    pending.remove();
    if (chatGen !== sentFor) return;
    if (res.error) {
      addChatMsg("bot err", res.error);
    } else {
      addChatMsg("bot", res.answer || "(no answer)");
      if (res.session_id) chatSession = res.session_id;
    }
  } catch (e) {
    pending.remove();
    if (chatGen === sentFor) addChatMsg("bot err", "Request failed: " + e);
  } finally {
    $("chat-send").disabled = false;
    if (chatGen === sentFor && document.activeElement === document.body) input.focus();
  }
}

// --- init ----------------------------------------------------------------
function applySession(session) {
  currentGameUrl = session.game_url || null;
  setGameMeta(session.white, session.black, currentGameUrl, ` · ${session.result}`);
  if (session.opening) {
    const opening = document.createElement("div");
    opening.textContent = session.opening;
    $("game-meta").appendChild(opening);
  }
  mistakes = session.mistakes;
  // Remember the game (PGN + names) so "Review other side" can re-open it for the opponent.
  if (session.pgn) currentPgn = session.pgn;
  gameWhite = session.white || gameWhite;
  gameBlack = session.black || gameBlack;
  updateFlipReviewButton();
  renderMistakeList();
  gameReport = session;
  renderCoach(session);
  // NB: prepareCoachAI() is intentionally NOT called here — it's run by the caller AFTER
  // applyTimeline(), so it sees the new game's timeline (applySession runs before applyTimeline).
}

// Free, engine-grounded templated blurb (rides on /api/session) — always shown when present.
// The templated quick summary + whether the user has manually expanded it while an AI summary is up.
let quickSummaryHasText = false;
let quickSummaryUserExpanded = false;
let coachAiReady = false;

function renderCoach(session) {
  const el = $("coach");
  if (!el) return;
  const text = (session && session.coach_summary) || "";
  el.textContent = text;
  quickSummaryHasText = !!text;
  quickSummaryUserExpanded = false;
  syncQuickSummary();
}

// Collapse the templated quick summary behind a toggle once the fuller AI (Snowie) summary is on
// screen — the AI one is the richer version, so the quick summary is redundant but kept one click
// away. With no AI summary the quick summary shows outright (no toggle).
function syncQuickSummary() {
  const el = $("coach");
  const toggle = $("coach-toggle");
  if (!el || !toggle) return;
  if (!quickSummaryHasText) {
    el.hidden = true;
    toggle.hidden = true;
    return;
  }
  if (!coachAiReady) {
    el.hidden = false;
    toggle.hidden = true;
    return;
  }
  // AI summary present: default to collapsed, expandable on demand.
  toggle.hidden = false;
  el.hidden = !quickSummaryUserExpanded;
  toggle.textContent = quickSummaryUserExpanded ? "▾ Hide quick summary" : "▸ Show quick summary";
}

// Claude-written summary (board column, bottom). The card shows its state; the button offers
// on-demand generation. Server caches per game, so re-requests don't spend Claude again.
function showCoachButton(show) {
  const btn = $("coach-ai-btn");
  if (btn) btn.hidden = !show;
}

function setCoachAI(state, text) {
  const el = $("coach-ai");
  if (!el) return;
  if (state === "hidden") {
    el.hidden = true;
    el.className = "coach-ai";
    el.textContent = "";
  } else if (state === "pending") {
    el.hidden = false;
    el.className = "coach-ai pending";
    el.textContent = "Reviewing your game…";
  } else if (state === "error") {
    el.hidden = false;
    el.className = "coach-ai err";
    el.textContent = text || "Couldn't generate the summary.";
  } else {
    el.hidden = false;
    el.className = "coach-ai";
    // Render bold / italics / lists / paragraphs (same safe markdown as the chat answers). The ⟳
    // button re-runs the summary on demand (spends Claude) — handy if it's a stale saved one.
    el.innerHTML =
      `<span class="coach-ai-tag">AI coach` +
      `<button id="coach-ai-refresh" class="coach-ai-refresh" type="button" ` +
      `title="Regenerate this summary with your current coach" aria-label="Regenerate summary">⟳</button>` +
      `</span>${renderMarkdown(text)}`;
    const rb = $("coach-ai-refresh");
    if (rb) rb.addEventListener("click", () => fetchCoachAI(true));
  }
  // Only a finished AI summary supersedes the templated quick one; while it's pending/errored the
  // quick summary stays visible so there's never a gap with no overview.
  coachAiReady = state === "ready";
  syncQuickSummary();
}

// Set up the AI-summary UI for the freshly-loaded game: show an already-saved summary outright,
// else auto-generate (if enabled), else just offer the button.
function prepareCoachAI(session) {
  coachAiToken++; // any earlier in-flight request is now stale
  setCoachAI("hidden");
  if (!timeline.length) { showCoachButton(false); return; }
  // Already generated for this game (this session, or restored from the cache on reopen) → show it
  // immediately, no button press and no second Claude call.
  if (session && session.coach_ai_text) {
    setCoachAI("ready", session.coach_ai_text);
    showCoachButton(false);
    return;
  }
  if (coachAiAuto) fetchCoachAI();
  else showCoachButton(true);
}

// Actually request the summary (button press, or the auto path). Always allowed — it only ever
// runs from an explicit user choice, so it spends Claude only when asked.
async function fetchCoachAI(force = false) {
  const tok = ++coachAiToken;
  showCoachButton(false);
  setCoachAI("pending");
  let res;
  try {
    res = await postJson("/api/coach", { force: !!force });
  } catch (_) {
    if (tok === coachAiToken) { setCoachAI("error", "Couldn't reach the summary service."); showCoachButton(true); }
    return;
  }
  if (tok !== coachAiToken) return; // a newer game superseded this request
  if (res && res.summary) {
    setCoachAI("ready", res.summary);
  } else {
    setCoachAI(res && res.error ? "error" : "hidden", res && res.error);
    showCoachButton(true); // let the user retry
  }
}

function applyTimeline(tl) {
  timeline = tl.nodes || [];
  $("engine-name").textContent = gameReport?.engine_name || "Stockfish";
  $("engine-depth").textContent = gameReport?.sweep_depth ? "Depth " + gameReport.sweep_depth : "";
  if (gameReport) renderReport(gameReport, timeline, jumpToClass);
  player = tl.player || "white";
  orient = player; // orientation follows the reviewed side until the user flips (f)
  applyEvalBarTheme();
  renderMoveList();
  // Re-check "Review other side" now that the timeline exists: applySession() runs first and checks
  // it too early (with an empty timeline), which used to leave the button hidden for every game.
  updateFlipReviewButton();
}

async function loadAll() {
  // A fresh app session starts the Snowie chat clean. The transcript lives server-side in memory,
  // so a server that actually restarts is already empty — but if the same long-lived board is reused
  // across app launches (e.g. an MCP-hosted board that didn't exit on tab-close), the old conversation
  // would linger. A brand-new browser session (new launch / new tab) has no sessionStorage flag → wipe;
  // a refresh keeps the flag → preserves the chat (so refresh never loses state).
  try {
    if (!sessionStorage.getItem("chessAppSession")) {
      sessionStorage.setItem("chessAppSession", "1");
      await postJson("/api/chat-reset").catch(() => {});
    }
  } catch (_) {}
  // Identity + app-mode come from the server (settings-backed), so one source of truth.
  try {
    const cfg = await getJson("/api/app-config");
    useAppConfig(cfg);
    appUsername = (cfg.lichess_username || "").trim();
    chesscomUsername = (cfg.chesscom_username || "").trim();
    $("library-sync").disabled = !historyEnabled;
  } catch (_) {}
  if (appUsername) $("lichess-user").placeholder = appUsername;
  if (chesscomUsername) $("chesscom-user").placeholder = chesscomUsername;
  if (appMode) startHeartbeat(); // so closing this tab quits the standalone app
  // Reveal the Analyze/Puzzles switch only when puzzle data is available. Awaited (not fire-and-
  // forget) so we know before touching the board whether to resume puzzle mode after a reload.
  let wantPuzzle = false;
  try {
    const cfg = await getJson("/api/puzzle/config");
    if (cfg && cfg.enabled) {
      puzzleConfigCache = cfg;
      $("mode-switch").hidden = false;
      wantPuzzle = lsGet(PZ_MODE_KEY) === "1"; // persisted across full app restarts
    }
  } catch (_) {}
  checkNotices();

  // If the user opens a game while this startup load is still in flight (beginProvisional bumps
  // chatGen), abandon it — otherwise the stale session/timeline would clobber the new game's state.
  const myGen = chatGen;
  const session = await getJson("/api/session");
  if (myGen !== chatGen) return;
  if (session.empty) {
    if (wantPuzzle) {
      if (appMode) refreshLibrary();
      await setPuzzleMode(true, { resume: true });
      return;
    }
    // App mode: try to auto-load the user's most recent Lichess game instead of an empty board.
    if (appMode && (await maybeAutoload())) return;
    $("game-meta").textContent =
      "Waiting to open a game — pick one from the Games panel, or run analyze_game.";
    return;
  }
  applySession(session);
  if (appMode) refreshLibrary();
  const tl = await getJson("/api/timeline");
  if (myGen !== chatGen) return;
  applyTimeline(tl);
  // Skip the analysis board navigation when we're about to resume puzzle mode (it would clobber the
  // puzzle position); the game data is still loaded for when the user switches back to Analyze.
  if (!wantPuzzle) {
    gotoNode(0);
  }
  restoreChat(); // restore any in-memory Q&A for the game already on the board (e.g. after a refresh)
  prepareCoachAI(session); // show a saved AI summary outright, else offer the button
  if (wantPuzzle) await setPuzzleMode(true, { resume: true });
}

// --- app mode: auto-open the latest Lichess game -------------------------
// App mode: let the server know when this tab is really gone, so it (and its terminal window) can
// quit. The reliable signal is `pagehide` → a close beacon; a slow heartbeat is just a backstop for
// the rare case pagehide never fires. We deliberately do NOT treat "lost focus / backgrounded" as
// closed — background tabs throttle timers, so a short heartbeat would false-quit during use.
let heartbeatTimer = null;
function startHeartbeat() {
  if (heartbeatTimer) return;
  const ping = () => fetch("/api/ping", { method: "POST", keepalive: true }).catch(() => {});
  ping();
  heartbeatTimer = setInterval(ping, 15000); // backstop only; server tolerates minutes of silence
  // Fires on tab close, navigation, and refresh. sendBeacon delivers even as the page unloads.
  window.addEventListener("pagehide", () => {
    try {
      navigator.sendBeacon("/api/closing");
    } catch (_) {}
  });
}

// A library refresh never replaces the board. The linked source and the library
// read the exact same response, with the PGN already on disk.
let libraryPoll = null;
let historyGeneration = 0;
let sourceGeneration = 0;
let lastSync = 0;
let refreshInFlight = null;
const sourceNames = { chesscom: "Chess.com", lichess: "Lichess", pgn: "PGN" };

async function syncSource(source, count) {
  const result = await postJson("/api/sync/" + source, { max: count });
  if (result.error) throw new Error(result.error);
  if (source === "chesscom" && result.new_games) clearChesscomHint();
  return result;
}

async function refreshLibrary(manual = false) {
  if (refreshInFlight) return refreshInFlight;
  if (!historyEnabled) return;
  if (!manual && Date.now() - lastSync < 30000) return;
  const feeds = [];
  if (autoSync || manual) { // one setting for both sites; the Sync button always works
    if (chesscomUsername) feeds.push(["chesscom", syncMax]);
    if (appUsername) feeds.push(["lichess", syncMax]);
  }
  if (!feeds.length) {
    if (manual) $("history-status").textContent = "Link an account in Settings to use Sync.";
    return;
  }
  lastSync = Date.now();
  $("library-sync").disabled = true;
  refreshInFlight = (async () => {
    const results = await Promise.allSettled(feeds.map(([source, count]) => syncSource(source, count)));
    const failed = results.filter(r => r.status === "rejected");
    const count = results.reduce((sum, r) => sum + (r.value?.new_games || 0), 0);
    const msg = count ? `Saved ${count} new game${count === 1 ? "" : "s"}.` : manual ? "Up to date." : "";
    await loadHistory(failed.length ? failed.map(r => r.reason.message).join(" ") : msg);
  })();
  try { await refreshInFlight; }
  finally { refreshInFlight = null; $("library-sync").disabled = false; }
}

async function maybeAutoload() {
  const generation = chatGen;
  if (chesscomUsername || appUsername) {
    await refreshLibrary();
    if (generation !== chatGen || puzzleMode) return true;
    const latest = historyGames.find(row => row.pgn &&
      [row.white, row.black].some(name => name && [appUsername, chesscomUsername]
        .some(account => account && name.toLowerCase() === account.toLowerCase())));
    if (latest) await openGame(latest.pgn, latest.reviewed_side, latest.source, true);
    else if (autoSync && appUsername) await autoOpenLatest(appUsername);
    else if (autoSync) await autoOpenLatestChesscom(chesscomUsername);
    else $("game-meta").textContent = "Open Games to choose a review or sync your account.";
  } else showFirstRun("");
  return true;
}

function noteChesscomRefresh() {
  const now = Date.now();
  chesscomRefreshTimes.push(now);
  chesscomRefreshTimes = chesscomRefreshTimes.filter((t) => now - t <= CHESSCOM_REFRESH_WINDOW_MS);
  if (chesscomRefreshTimes.length >= CHESSCOM_REFRESH_TRIGGER) {
    const hint = $("chesscom-hint");
    if (hint) hint.hidden = false;
  }
}

// Hide the rapid-refresh hint and reset its counter (on tab switch, or once new games arrive).
function clearChesscomHint() {
  chesscomRefreshTimes = [];
  const hint = $("chesscom-hint");
  if (hint) hint.hidden = true;
}

// Open the configured chess.com user's most recent game (autoload for chess.com-only users).
async function autoOpenLatestChesscom(username) {
  $("game-meta").textContent = `Loading ${username}'s most recent chess.com game…`;
  const q = new URLSearchParams({ username, max: "1" });
  let data;
  try {
    data = await getJson("/api/chesscom/games?" + q.toString());
  } catch (_) {
    $("game-meta").textContent = "Could not reach Chess.com — pick a game from the Games panel.";
    return;
  }
  if (data.error || !(data.games || []).length) {
    $("game-meta").textContent = data.error
      ? data.error
      : `No chess.com games found for ${username} — pick one from the Games panel.`;
    return;
  }
  const g = data.games[0];
  openGame(g.pgn, sideForUser(g, username), g.url?.includes("lichess.org") ? "lichess" : "chesscom", true);
}

// Persist both handles server-side (Lichess + chess.com) in one write and reflect them locally.
// Used by the first-run prompt, which offers both fields at once.
async function saveIdentity(lichess, chesscom) {
  appUsername = (lichess || "").trim();
  chesscomUsername = (chesscom || "").trim();
  if (appUsername) $("lichess-user").placeholder = appUsername;
  try {
    await postJson("/api/settings", { username: appUsername, chesscom_username: chesscomUsername });
  } catch (_) {}
}

// Persist the configured username server-side (unified identity) and reflect it locally.
async function saveUsername(username) {
  appUsername = (username || "").trim();
  if (appUsername) $("lichess-user").placeholder = appUsername;
  try {
    await postJson("/api/settings", { username: appUsername });
  } catch (_) {}
}

// Infer which side `who` played in a Lichess game (same rule as renderHistory's lichess branch).
function sideForUser(game, who) {
  const w = (game.white || "").toLowerCase();
  const b = (game.black || "").toLowerCase();
  const me = (who || "").toLowerCase();
  return me && w === me ? "white" : me && b === me ? "black" : "auto";
}

async function autoOpenLatest(username) {
  $("game-meta").textContent = `Loading ${username}'s most recent Lichess game…`;
  const q = new URLSearchParams({ username, max: "1" });
  let data;
  try {
    data = await getJson("/api/lichess/games?" + q.toString());
  } catch (_) {
    $("game-meta").textContent = "Could not reach Lichess — pick a game from the Games panel.";
    return;
  }
  if (data.error || !(data.games || []).length) {
    $("game-meta").textContent = data.error
      ? data.error
      : `No Lichess games found for ${username} — pick one from the Games panel.`;
    return;
  }
  const g = data.games[0];
  openGame(g.pgn, sideForUser(g, username), g.url?.includes("lichess.org") ? "lichess" : "chesscom", true);
}

function showFirstRun(defaultUsername) {
  const overlay = $("firstrun");
  if (!overlay) return;
  $("firstrun-user").value = defaultUsername || "";
  $("firstrun-chesscom-user").value = chesscomUsername || "";
  overlay.hidden = false;
  $("firstrun-user").focus();
}

// --- progressive open: navigate the PGN immediately, swap in engine analysis when ready ----
// Build a provisional timeline from a PGN entirely client-side (chess.js), so the board is
// steppable the instant a game is opened — no engine, no win%/classifications yet (those arrive
// in phase 2). Shape matches the server timeline's navigation fields. Throws on an unparseable PGN.
function buildProvisionalTimeline(pgn) {
  const c = new Chess();
  c.loadPgn(pgn);
  const moves = c.history({ verbose: true });
  if (!moves.length) throw new Error("no moves");
  const nodes = moves.map((mv, i) => ({
    node: i,
    fen: mv.before,
    win_white: null,
    color: mv.color === "w" ? "white" : "black",
    move_number: Math.floor(i / 2) + 1,
    ply: i + 1,
    move_san: mv.san,
    move_uci: mv.from + mv.to + (mv.promotion || ""),
    best_uci: null,
    best_san: null,
    classification: null,
    mistake_index: null,
  }));
  const last = moves[moves.length - 1];
  nodes.push({
    node: moves.length,
    fen: last.after,
    win_white: null,
    color: c.turn() === "w" ? "white" : "black",
    move_number: Math.floor(moves.length / 2) + 1,
  });
  return nodes;
}

function setAnalyzingUI(on) {
  $("best-toggle").disabled = on; // engine pool is busy with the sweep
  $("threat-toggle").disabled = on;
  if (on) {
    bestArrowOn = false;
    $("best-toggle").checked = false;
    threatArrowOn = false;
    $("threat-toggle").checked = false;
  }
  const box = $("analysis-progress");
  if (box) box.hidden = !on;
  if (on) renderProgress(null); // start indeterminate until the first status arrives
}

// Render the sweep progress bar over the win graph. `st` is the /analysis-status payload (or null
// for the initial indeterminate state). We show a measured fill + ETA once the job reports a stable
// per-ply rate (eta_seconds), and an indeterminate shimmer before that (engine pool warming up).
function renderProgress(st) {
  const fill = $("analysis-progress-fill");
  const label = $("analysis-progress-label");
  if (!fill || !label) return;
  const done = st && st.total ? st.done : 0;
  const total = st && st.total ? st.total : 0;
  const eta = st ? st.eta_seconds : null;
  if (!total || eta == null) {
    fill.classList.add("indeterminate");
    label.textContent = "Analyzing… estimating time";
    return;
  }
  fill.classList.remove("indeterminate");
  const pct = Math.max(0, Math.min(100, Math.round((done / total) * 100)));
  fill.style.width = pct + "%";
  const secs = Math.max(1, Math.round(eta));
  label.textContent = `Analyzing… ${pct}% · ~${secs}s left`;
}

// Set up the board to navigate a PGN immediately (provisional timeline, no engine yet) and reset
// per-game UI state. Shared by single-game opens and the first game of a batch upload.
function beginProvisional(pgn, side) {
  stopPolling(); // the previous game's status must not answer for this one
  analyzing = true;
  showReviewError("");
  currentMistake = -1;
  anchorNode = 0;
  mistakes = [];
  gameReport = null;
  $("engine-depth").textContent = "Analyzing…";
  currentPgn = pgn; // enable "Review other side" immediately; names fill in at phase-2
  gameWhite = "";
  gameBlack = "";
  $("explanation").textContent = "";
  $("comment").textContent = "";
  $("verdict").innerHTML = "";
  setAnalyzingUI(true);
  renderMistakeList();
  $("scoreboard").hidden = true; // stale until the new game's stats land in phase-2
  quickSummaryHasText = false;
  quickSummaryUserExpanded = false;
  coachAiReady = false;
  $("coach").hidden = true;
  $("coach-toggle").hidden = true;
  coachAiToken++; // invalidate any in-flight AI summary from the previous game
  setCoachAI("hidden");
  showCoachButton(false);
  // Clear the chat panel for the new game; its prior in-memory transcript (if any) is restored
  // in onAnalysisReady once the session is loaded. chatSession is reset so we don't thread the
  // previous game's conversation into this one. Bumping chatGen invalidates any in-flight
  // restoreChat from the game we're leaving, so a late response can't repopulate this panel.
  chatGen++;
  $("chat-messages").innerHTML = "";
  chatSession = null;

  let prov = null;
  try {
    prov = buildProvisionalTimeline(pgn);
  } catch (_) {
    prov = null; // unparseable PGN -> fall back to a blocking spinner (phase-2 still works)
  }
  // Pull names + the source-site URL straight from the PGN headers so the header line (names + ↗
  // link) is populated during analysis too, not only once phase-2 lands.
  const hdr = pgnHeaders(pgn);
  gameReport = {white: hdr.white, black: hdr.black, player: side};
  currentGameUrl = hdr.url || null;
  if (prov && prov.length >= 2) {
    timeline = prov;
    player = side === "white" || side === "black" ? side : "white";
    orient = player;
    applyEvalBarTheme();
    renderMoveList(); // provisional notation: navigable immediately, glyphs fill in later
    gotoNode(0);
    setGameMeta(hdr.white, hdr.black, currentGameUrl, " — analyzing… you can step through the moves now (← / →)");
  } else {
    timeline = [];
    renderMoveList();
    $("game-meta").textContent = "Analyzing…";
  }
  updateFlipReviewButton(); // side is known now; names fill in at phase-2
}

// Show/label the "Review other side" button for the loaded game (hidden until a game is open).
// It re-analyses the SAME game from the opponent's perspective — a separate history record
// (keyed by reviewed_side, so it never collides with the side already analysed).
function updateFlipReviewButton() {
  const btn = $("flip-review");
  $("recheck").hidden = !currentPgn || analyzing || !reviewable;
  if (!btn) return;
  if (!currentPgn || !timeline.length || !reviewable) {
    btn.hidden = true;
    return;
  }
  const otherColor = player === "white" ? "black" : "white";
  const name = otherColor === "white" ? gameWhite : gameBlack;
  const label = name && name !== "?" ? name : otherColor === "white" ? "White" : "Black";
  btn.textContent = `↺ Review ${label}'s side`;
  btn.hidden = false;
}

// Re-open the current game reviewing the opponent (the wrong side may have been auto-picked).
function reviewOtherSide() {
  if (!currentPgn) return;
  openGame(currentPgn, player === "white" ? "black" : "white");
}

async function openGame(pgn, side, source = "pgn", saved = true) {
  closeHistoryDrawer(); // on small screens the drawer covers the board — get out of the way
  beginProvisional(pgn, side);
  // AWAIT the POST: jobs.start switches the server's session/job synchronously, so by the time it
  // returns the status reflects THIS game. Polling before that could observe the *previous* game's
  // lingering "ready" and load the wrong session (showing its chat/board). On a cache hit the server
  // is already "ready", so we skip polling and render immediately.
  let st = null;
  try {
    st = await postJson("/api/analyze", { pgn, player: side || "auto", source, saved });
  } catch (_) {}
  if (!st || (st.error && st.status !== "error")) { onAnalysisError(st?.error || "Could not open game."); return; }
  followReview(st);
}

function followReview(st) {
  if (st.status === "ready") onAnalysisReady();
  else if (st.status === "error") onAnalysisError(st.error, st.retryable);
  else startPolling();
}

// Open the first game of a multi-game PGN (e.g. a Chess.com export). The server reviews the rest in
// the background, and My games follows them.
async function openBatch(pgnText, side, username) {
  let res;
  try {
    res = await postJson("/api/analyze-batch", { pgn: pgnText, player: side || "auto", username: username || "" });
  } catch (_) {
    $("history-status").textContent = "Could not start analysis.";
    return;
  }
  if (!res.first_pgn) {
    $("history-status").textContent = res.error || "No valid games found in that PGN.";
    return;
  }
  closeHistoryDrawer(); // on small screens the drawer covers the board — get out of the way
  beginProvisional(res.first_pgn, res.first_side);
  activateTab("normal");
  loadHistory();
  followReview(res);
}

function startPolling() {
  stopPolling();
  const timer = pollTimer = setInterval(async () => {
    let st;
    try {
      st = await getJson("/api/analysis-status");
    } catch (_) {
      return;
    }
    if (timer !== pollTimer) return; // another game was opened meanwhile
    if (st.status === "ready") {
      stopPolling();
      onAnalysisReady();
    } else if (st.status === "error") {
      stopPolling();
      onAnalysisError(st.error, st.retryable);
    } else {
      renderProgress(st); // pending: advance the bar / ETA
    }
  }, 800);
}
function stopPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = null;
}

async function onAnalysisReady() {
  const session = await getJson("/api/session");
  const tl = await getJson("/api/timeline");
  // Where the user navigated during phase 1, or while the above loaded — only meaningful if a
  // provisional timeline existed for THIS game (when the PGN couldn't be replayed client-side,
  // `cur` is a stale index from the previous game and would land on an arbitrary move).
  const prevCur = timeline.length ? cur : 0;
  if (session.empty) return; // superseded/cleared
  analyzing = false;
  setAnalyzingUI(false); // hides the progress bar
  applySession(session);
  applyTimeline(tl);
  // "Replay in full game" from a mistake puzzle wins: land on the exact position of the mistake.
  if (pendingGotoPly != null) {
    gotoNode(clamp(pendingGotoPly, 0, timeline.length - 1));
    pendingGotoPly = null;
  }
  // Keep the user where they were navigating; if they hadn't moved, jump to the first mistake.
  else gotoNode(clamp(prevCur, 0, timeline.length - 1));
  restoreChat(); // repopulate this game's in-memory Q&A (if we've chatted about it this session)
  prepareCoachAI(session); // timeline is set now → show saved summary, auto-generate, or offer button
  if (historyMode === "normal") loadHistory(); // the just-analyzed game now appears in the list
}

function showReviewError(msg, retryable = true) {
  reviewFailed = !!msg;
  reviewable = retryable;
  $("review-retry").hidden = !retryable;
  $("review-error").hidden = !msg;
  $("review-error-text").textContent = msg ? `This game couldn't be reviewed. ${msg}` : "";
}

function onAnalysisError(msg, retryable = true) {
  analyzing = false;
  setAnalyzingUI(false);
  showReviewError(msg || "Something went wrong.", retryable);
  $("engine-depth").textContent = "";
  $("game-meta").textContent = "You can still step through the moves.";
  renderGraph();
  renderMistakeList();
  updateStatus();
  updateNav();
  updateFlipReviewButton();
  if (historyMode === "normal") loadHistory(); // the row now offers a retry
}

// --- history / lichess panel ---------------------------------------------
// `resetPaging` collapses back to the first page + scrolls to top; callers pass it only on a
// genuine identity change. The default preserves how far the user paged/scrolled, so refreshing
// the list after opening/analyzing a game doesn't force them to press "Show more" and re-scroll
// to find an older game they were looking at.
let historyShown = ""; // what the list was last built from, to skip pointless rebuilds
async function loadHistory(doneMsg, { resetPaging = false, polling = false } = {}) {
  const generation = ++historyGeneration;
  let data;
  try {
    data = await getJson("/api/history");
  } catch (_) {
    if (generation !== historyGeneration) return;
    if (historyMode === "normal") $("history-status").textContent = "Could not load history.";
    historyShown = ""; // redraw, and clear this message, once it works again
    if (polling) libraryPoll = setTimeout(() => loadHistory("", { polling }), 3000);
    return;
  }
  if (generation !== historyGeneration) return;
  clearTimeout(libraryPoll);
  if (data.pending) libraryPoll = setTimeout(() => loadHistory("", { polling: true }), 3000);
  const snapshot = JSON.stringify(data);
  if (polling && snapshot === historyShown) return;
  historyShown = snapshot;
  myPlayerId = data.player_id || myPlayerId;
  $("lichess-user").placeholder = appUsername || "lichess username";
  historyGames = data.games || [];
  if (resetPaging) {
    historyCount = HISTORY_PAGE;
    $("history-list").scrollTop = 0;
  } else {
    // Keep the current page count (clamped to the list) so an expanded list stays expanded.
    historyCount = Math.min(Math.max(historyCount, HISTORY_PAGE), Math.max(historyGames.length, HISTORY_PAGE));
  }
  if (historyMode === "normal") {
    $("history-status").textContent = doneMsg || (data.pending ? `${data.pending} awaiting analysis` : historyGames.length ? "" : "No saved games yet.");
    renderMyGames();
  }
  loadInsights(); // the aggregate reflects whatever just landed in history
}

// Render the current page of "My games" into the (fixed-height, scrollable) list, with a
// "Show more" row when there are extra games beyond what's shown. No refetch — pages a cached list.
function renderMyGames() {
  const box = $("history-list");
  const prevScroll = box.scrollTop; // rebuilding the list resets scroll and focus; restore both
  const focused = box.contains(document.activeElement) ? document.activeElement.dataset.game : null;
  const query = $("game-search").value.trim().toLowerCase();
  const games = historyGames.filter((g) =>
    [g.white, g.black, g.opening, g.speed, g.date, sourceNames[g.source]].join(" ").toLowerCase().includes(query));
  $("history-count").textContent = games.length;
  if (query) $("history-status").textContent = games.length ? "" : "No matching games.";
  else if ($("history-status").textContent === "No matching games.") $("history-status").textContent = "";
  renderHistory(games.slice(0, historyCount), "normal");
  const remaining = games.length - historyCount;
  if (remaining > 0) {
    const li = document.createElement("li");
    li.className = "load-more";
    li.textContent = `Show more (${remaining})`;
    li.tabIndex = 0;
    li.setAttribute("role", "button");
    li.onkeydown = (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        event.stopPropagation();
        li.click();
      }
    };
    li.addEventListener("click", () => {
      historyCount += HISTORY_PAGE;
      renderMyGames();
    });
    box.appendChild(li);
  }
  if (focused) [...box.children].find((li) => li.dataset.game === focused)?.focus({ preventScroll: true });
  box.scrollTop = prevScroll;
}

async function loadSource(source, username, force = false) {
  const request = ++sourceGeneration;
  const isChess = source === "chesscom";
  const linked = isChess ? chesscomUsername : appUsername;
  const who = (username || linked || "").trim();
  const count = isChess ? chesscomCount : lichessCount;
  if (!isChess) lichessUser = username;
  const mine = linked && who.toLowerCase() === linked.toLowerCase();
  const ownSync = historyEnabled && mine && force; // browsing only lists games
  const name = sourceNames[source];
  const status = $("history-status");
  const list = $("history-list");
  list.replaceChildren();
  if (!who) {
    status.textContent = `Enter a ${name} username to browse games.`;
    if (!isChess) reflectSetAsMe("");
    return;
  }
  status.textContent = `Fetching from ${name}…`;
  let data;
  try {
    if (ownSync) {
      data = await syncSource(source, Math.max(count, syncMax));
      await loadHistory();
    } else {
      const query = new URLSearchParams({username: who, max: String(count)});
      data = await getJson(`/api/${source}/games?${query}`);
    }
  } catch (e) {
    data = {error: e.message || `Could not reach ${name}.`};
  }
  if (request !== sourceGeneration || historyMode !== source) return;
  if (data.error) { status.textContent = data.error; return; }
  const games = data.games || [];
  if (!isChess) reflectSetAsMe(who.toLowerCase());
  renderHistory(games.slice(0, count), source, who.toLowerCase());
  status.textContent = !games.length ? "No games found." : !ownSync ? "Open a game to review it." :
    data.new_games ? `Saved ${data.new_games} new game${data.new_games === 1 ? "" : "s"} in My games.` : "Saved in My games.";
  if (games.length >= count) {
    const more = document.createElement("li");
    more.className = "load-more";
    more.textContent = "Load more";
    more.onclick = () => {
      if (isChess) chesscomCount += LICHESS_PAGE;
      else lichessCount += LICHESS_PAGE;
      loadSource(source, username);
    };
    list.appendChild(more);
  }
}
function loadLichess(username) { return loadSource("lichess", username); }
function loadChesscom(username) { return loadSource("chesscom", username); }

const resultClass = (r) => (r === "win" ? "win" : r === "loss" ? "loss" : r === "draw" ? "draw" : "");
const resultWord = (r) => ({ win: "Won", loss: "Lost", draw: "Drew" }[r] || "");

function renderHistory(games, mode, who) {
  const ol = $("history-list");
  ol.innerHTML = "";
  for (const g of games) {
    const li = document.createElement("li");
    let side, title, sub, blunders, disabled, cls;
    if (mode === "normal") {
      side = g.reviewed_side;
      const opp = side === "white" ? g.black : g.white;
      cls = resultClass(g.player_result);
      const acc = g.accuracy != null ? `${g.accuracy}%` : "?";
      title = `${resultWord(g.player_result) || "vs"} ${opp || "?"}`;
      sub = `${g.date || ""} · ${g.opening || "—"} · ${acc} · ${g.speed}`;
      blunders = (g.counts && g.counts.blunder) || 0;
      disabled = !g.has_pgn;
      // Tint games recorded under the configured user ("you") so they stand out from games
      // analysed for someone else (e.g. an opponent-side review, or another account's PGN).
      // The backend computes `is_me` against the CURRENT identity (so a chess.com game recorded
      // before that handle was added to "me" still tints); fall back to the frozen id match.
      if (g.is_me || (myPlayerId && g.player_id && g.player_id === myPlayerId)) cls += " mine";
    } else {
      const w = (g.white || "").toLowerCase();
      const b = (g.black || "").toLowerCase();
      side = who && w === who ? "white" : who && b === who ? "black" : "auto";
      cls = "";
      title = `${g.white || "?"} vs ${g.black || "?"}`;
      sub = `${g.date || ""} · ${g.opening || "—"} · ${g.speed} · ${g.result || ""}`;
      blunders = null;
      disabled = !g.pgn;
    }
    li.className = cls + (disabled ? " disabled" : "");
    li.innerHTML =
      `<div class="h-title"><span>${escapeHtml(title)}</span>` +
      (blunders ? `<span class="h-blunders">●${blunders}</span>` : "") +
      `</div><div class="h-sub">${escapeHtml(sub)}</div>`;
    if (mode !== "normal") {
      const label = document.createElement("small");
      label.className = "source-badge " + mode;
      label.textContent = sourceNames[mode] + (g.state ? " · Saved" : "");
      li.append(label);
    }
    if (mode === "normal") {
      li.innerHTML = historyCard(g);
      li.dataset.game = g.library_id || g.game_id;
      li.classList.toggle("selected", g.pgn === currentPgn);
      li.title = [title, g.played_at, g.opening].filter(Boolean).join(" · ");
    }
    if (disabled) {
      li.title =
        mode === "normal"
          ? "Can't reopen — this game was analyzed before PGNs were stored. Re-analyze it from Lichess."
          : "No PGN available for this game.";
    } else {
      li.tabIndex = 0;
      li.setAttribute("role", "button");
      li.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          event.stopPropagation();
          li.click();
        }
      });
      li.addEventListener("click", (event) => {
        if (event.detail) li.blur(); // a real click, not the keyboard: Space now means next move
        openGame(g.pgn, side, mode === "normal" ? g.source : mode, true);
      });
    }
    ol.appendChild(li);
  }
}

// Build a small "open this game on the source site" ↗ anchor (Lichess / Chess.com), or null if
// there's no usable URL. Opens in a new tab; stops click-propagation so it never triggers a
// surrounding row/handler.
function gameLink(url, className) {
  if (!url || !/^https?:\/\//i.test(url)) return null;
  let host = "the source site";
  try {
    host = new URL(url).hostname.replace(/^www\./, "");
  } catch (_) {}
  const a = document.createElement("a");
  a.className = className || "game-open";
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  a.textContent = "↗";
  a.title = `Open this game on ${host}`;
  a.setAttribute("aria-label", `Open this game on ${host}`);
  a.addEventListener("click", (e) => e.stopPropagation());
  return a;
}

// Render the board-header line: "White vs Black" + an optional ↗ source-site link + a details tail.
// Built via DOM (not innerHTML) so the URL/names can't break out of an attribute or inject markup.
function setGameMeta(white, black, url, tail) {
  const gm = $("game-meta");
  if (!gm) return;
  gm.textContent = "";
  const names = document.createElement("span");
  names.textContent = `${white || "White"} vs ${black || "Black"}`;
  gm.appendChild(names);
  const link = gameLink(url, "meta-open");
  if (link) gm.appendChild(link);
  if (tail) gm.appendChild(document.createTextNode(tail));
}

// The original game's URL from PGN Site/Link headers (mirrors game_info.game_url_from_headers).
function gameUrlFromHeaders(h) {
  for (const k of ["Site", "Link"]) {
    const v = (h && h[k] != null ? String(h[k]) : "").trim();
    if (/^https?:\/\//i.test(v)) return v;
  }
  return null;
}

// Parse just the White/Black/URL out of a PGN's headers (chess.js), best-effort.
function pgnHeaders(pgn) {
  try {
    const c = new Chess();
    c.loadPgn(pgn);
    const h = c.header();
    return { white: h.White, black: h.Black, url: gameUrlFromHeaders(h) };
  } catch (_) {
    return {};
  }
}

// Just the tab chrome (active button + which form/list is shown), no data fetch.
function activateTab(mode) {
  historyMode = mode;
  sourceGeneration++;
  $("library-sync").hidden = mode !== "normal";
  $("game-search").hidden = mode !== "normal";
  showInsights(false);
  clearChesscomHint(); // leaving/returning to a tab resets the rapid-refresh detector
  $("mode-normal").classList.toggle("active", mode === "normal");
  $("mode-lichess").classList.toggle("active", mode === "lichess");
  $("mode-chesscom").classList.toggle("active", mode === "chesscom");
  $("mode-paste").classList.toggle("active", mode === "paste");
  $("lichess-form").style.display = mode === "lichess" ? "flex" : "none";
  $("chesscom-form").style.display = mode === "chesscom" ? "flex" : "none";
  $("paste-form").style.display = mode === "paste" ? "flex" : "none";
  $("history-list").style.display = mode === "paste" ? "none" : "";
  $("history-count").hidden = mode !== "normal";
}

// Update the "Set as my account" button to reflect whether `who` (lowercased) is already you.
function reflectSetAsMe(who) {
  const btn = $("set-as-me");
  if (!btn) return;
  const isMe = !!appUsername && appUsername.toLowerCase() === who && !!who;
  btn.disabled = isMe;
  btn.textContent = isMe ? "✓ This is your account" : "Set as my account";
}

function onSettingsSaved(settings) {
  appUsername = settings.username || "";
  chesscomUsername = settings.chesscom_username || "";
  if (appUsername) $("lichess-user").placeholder = appUsername;
  // Apply the auto-summary preference without clobbering a summary that's already shown/pending:
  // only act when nothing's there yet (turn-on -> generate now; turn-off -> offer the button).
  const card = $("coach-ai");
  const busy = card && !card.hidden && !card.classList.contains("err");
  if (timeline.length && !busy && !reviewFailed) {
    if (coachAiAuto) fetchCoachAI();
    else { setCoachAI("hidden"); showCoachButton(true); }
  } else if (!timeline.length) {
    setCoachAI("hidden");
    showCoachButton(false);
  }
  if (historyMode === "normal") loadHistory(); // identity may have changed -> refresh My games
  refreshReport(); // the badges and the estimated rating depend on settings
}

async function refreshReport() {
  if (analyzing || reviewFailed || !timeline.length || !gameReport) return;
  const generation = chatGen;
  const session = await getJson("/api/session").catch(() => null);
  if (!session || session.empty || generation !== chatGen) return;
  gameReport = session;
  renderReport(gameReport, timeline, jumpToClass);
  renderPlayers(gameReport, timeline, cur, orient);
}

function setMode(mode) {
  activateTab(mode);
  if (mode === "normal") {
    loadHistory();
    refreshLibrary();
  } else if (mode === "lichess") {
    lichessCount = LICHESS_PAGE; // fresh search starts at the first page
    loadLichess($("lichess-user").value.trim());
  } else if (mode === "chesscom") {
    chesscomCount = LICHESS_PAGE;
    loadChesscom($("chesscom-user").value.trim());
  } else {
    // paste: nothing to fetch; just a hint until they submit.
    updatePasteHint();
  }
}

// Count games in a PGN by its [Event headers (>=1: a header-less PGN is still one game).
// One game per tag-pair section that follows move text (mirrors multipgn._chunks on the server), so
// exports without an [Event] tag still count every game.
const countGames = (pgn) => {
  let n = 0, hasMoves = true;
  for (const line of pgn.split(/\r?\n/)) {
    const isTag = /^\s*\[[A-Za-z0-9_]+\s+"/.test(line);
    if (isTag && hasMoves) { n++; hasMoves = false; }
    else if (line.trim() && !isTag) hasMoves = true;
  }
  return Math.max(1, n);
};

function updatePasteHint() {
  if (historyMode !== "paste") return;
  const pgn = $("paste-pgn").value.trim();
  if (!pgn) {
    $("history-status").textContent = "Paste or upload a PGN (one or many games), then Analyze.";
    return;
  }
  const n = countGames(pgn);
  $("history-status").textContent =
    n > 1 ? `${n} games detected — all will be analyzed into My games.` : "1 game ready to analyze.";
}

// Kick off analysis of a PGN typed/uploaded/dropped into the Paste panel. Shared by the Analyze
// button, the file picker, and the drag-and-drop drop zone. Routes multi-game PGNs to openBatch.
function startPasteAnalysis(pgn, side, username) {
  $("firstrun").hidden = true; // in case the first-run prompt was still up
  $("history-status").textContent = "";
  if (countGames(pgn) > 1) openBatch(pgn, side, username);
  else openGame(pgn, side);
}

// Read a dropped/picked .pgn file, mirror it into the Paste textarea (so the user sees what loaded
// and can still pick a side), and — when `analyze` — start the sweep straight away. Dropping a file
// anywhere on the Games panel uses analyze=true so people don't have to click Upload then Analyze.
function loadPgnFile(file, analyze) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    setMode("paste"); // reveal the Paste panel so the loaded PGN is visible/editable
    $("paste-pgn").value = reader.result || "";
    updatePasteHint();
    if (!analyze) return;
    const pgn = ($("paste-pgn").value || "").trim();
    if (!pgn) {
      $("history-status").textContent = "That file had no PGN text.";
      return;
    }
    startPasteAnalysis(pgn, $("paste-side").value || "auto", ($("paste-username").value || "").trim());
  };
  reader.onerror = () => {
    $("history-status").textContent = "Could not read that file.";
  };
  reader.readAsText(file);
}

// True when a drag carries files (vs. selected text), so we only hijack file drags.
function dragHasFiles(e) {
  return !!e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files");
}

// First dropped file that looks like a PGN (by extension — many sources set no MIME type).
function firstPgnFile(dataTransfer) {
  const files = dataTransfer && dataTransfer.files ? Array.from(dataTransfer.files) : [];
  return files.find((f) => /\.(pgn|txt)$/i.test(f.name || "")) || null;
}

// Drag-and-drop a .pgn onto the Games panel (any tab) to load + analyze it. dragenter/leave use a
// depth counter so the highlight doesn't flicker as the cursor crosses child elements.
function initPgnDrop() {
  const col = $("history-col");
  if (!col) return;
  let depth = 0;
  const clear = () => {
    depth = 0;
    col.classList.remove("drag-over");
  };
  col.addEventListener("dragenter", (e) => {
    if (!dragHasFiles(e)) return;
    e.preventDefault();
    depth++;
    col.classList.add("drag-over");
  });
  col.addEventListener("dragover", (e) => {
    if (!dragHasFiles(e)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
  });
  col.addEventListener("dragleave", (e) => {
    if (!dragHasFiles(e)) return;
    if (--depth <= 0) clear();
  });
  col.addEventListener("drop", (e) => {
    if (!dragHasFiles(e)) return;
    e.preventDefault();
    clear();
    const file = firstPgnFile(e.dataTransfer);
    if (!file) {
      setMode("paste");
      $("history-status").textContent = "Drop a .pgn file to analyze it.";
      return;
    }
    loadPgnFile(file, true);
  });
  // Stop the browser from navigating away if a file is dropped outside the panel (only intercept
  // file drags, so dragging selected text into inputs/textarea still works normally).
  ["dragover", "drop"].forEach((ev) =>
    document.addEventListener(ev, (e) => {
      if (dragHasFiles(e)) e.preventDefault();
    })
  );
}

// Below this width the Games panel is an off-canvas drawer (see styles.css) rather than a third
// column, so it must start closed and auto-close when a game is opened to reveal the board.
const HISTORY_DRAWER_MAX = 1400;
function historyIsDrawer() {
  return window.innerWidth <= HISTORY_DRAWER_MAX;
}
function closeHistoryDrawer() {
  if (historyIsDrawer()) document.body.classList.add("history-hidden");
}

function toggleHistory() {
  document.body.classList.toggle("history-hidden");
  if (!document.body.classList.contains("history-hidden") && historyMode === "normal") refreshLibrary();
}

// Keep the drawer state sane when the window crosses the 1400px breakpoint. Without this, the
// `history-hidden` class is whatever it was last set to (e.g. never set, if the page loaded wide),
// so shrinking below 1400 can leave the panel stuck open as a fixed drawer overlaying the board —
// and the open drawer covers the ☰ Games button, so toggling it looks like nothing happens.
// Entering drawer mode → start closed (☰ Games opens it); back to wide → show the column.
let wasDrawer = historyIsDrawer();
window.addEventListener("resize", () => {
  const now = historyIsDrawer();
  if (now === wasDrawer) return;
  wasDrawer = now;
  document.body.classList.toggle("history-hidden", now);
});

// --- puzzle mode ---------------------------------------------------------

// 'e4' -> {left,top} as board-percent, respecting orientation (the board flips for Black).
function squareXY(square, orientation) {
  let f = square.charCodeAt(0) - 97; // file a..h -> 0..7
  let r = 8 - parseInt(square[1], 10); // rank 8..1 -> 0..7 (row from top)
  if (orientation === "black") {
    f = 7 - f;
    r = 7 - r;
  }
  return { left: f * 12.5 + "%", top: r * 12.5 + "%" };
}

// Pulse a square in the decoupled overlay (survives chessground redraws). kind: ok|part|bad.
// A solve (ok/part) also gets a soft expanding ripple ring, which reads cleaner than a scaling fill.
function blinkSquare(square, kind) {
  if (!puzzleAnimations) return; // animations off -> result shown by verdict text colour only
  const overlay = $("board-overlay");
  if (!overlay || !square) return;
  const xy = squareXY(square, orient);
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
  if (!puzzleAnimations) return;
  const overlay = $("board-overlay");
  if (!overlay || !square) return;
  const xy = squareXY(square, orient);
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
  if (!puzzleAnimations) return;
  const b = $("board");
  if (!b) return;
  b.classList.remove("shake");
  void b.offsetWidth; // restart the animation
  b.classList.add("shake");
  setTimeout(() => b.classList.remove("shake"), 400);
}

// Set the board to the current `chess` position for puzzle solving. `movable` gates whether the
// solver can move (locked while a forced reply animates or after the puzzle is done).
function renderPuzzleBoard(movable) {
  const color = turnColor();
  ground.set({
    fen: chess.fen(),
    orientation: orient,
    turnColor: color,
    check: chess.inCheck(),
    // Explicitly drive the yellow last-move highlight: because we set the FEN directly (rather than
    // via ground.move), chessground doesn't infer it, so without this it flickered on and off.
    lastMove: puzzleLastMove || undefined,
    movable: {
      color: movable ? color : undefined,
      dests: movable ? computeDests() : new Map(),
      free: false,
      showDests: true,
    },
    animation: { ...movement(), enabled: puzzleAnimations && !reduceMotion.matches },
  });
  drawArrows(); // draws puzzleShapes in puzzle mode
}

function pzStatus(msg) {
  $("pz-status").textContent = msg || "";
}

function updatePuzzleStats(rating, streak) {
  if (rating != null) $("pz-rating").textContent = "Puzzle · " + rating;
  if (streak != null) puzzleStreak = streak;
  renderPuzzlePips();
}

// Colour-coded pips for the last 5 outcomes THIS session (green = solved clean, red = missed),
// plus the running streak number.
function renderPuzzlePips() {
  const el = $("pz-streak");
  if (!el) return;
  const last = puzzleResults.slice(-5);
  let html = last.map((ok) => `<span class="pz-pip ${ok ? "ok" : "bad"}"></span>`).join("");
  if (puzzleStreak) html += `<span class="pz-streak-n">streak ${puzzleStreak}</span>`;
  el.innerHTML = html;
}

// Day-over-day practice streak, shown as a quiet flame chip (brightens past a day).
function renderDailyStreak(streak, best) {
  if (streak != null) puzzleDailyStreak = streak;
  if (best != null) puzzleBestDaily = best;
  const el = $("pz-daily");
  if (!el) return;
  const n = puzzleDailyStreak || 0;
  if (n < 1) { el.hidden = true; el.textContent = ""; return; }
  el.classList.toggle("hot", n >= 2);
  el.innerHTML = `🔥 <b>${n}</b> day${n === 1 ? "" : "s"}`;
  el.title = `Practised ${n} day${n === 1 ? "" : "s"} in a row` +
    (puzzleBestDaily > n ? ` · best ${puzzleBestDaily}` : "");
  el.hidden = false;
}

// The rating progress is COLLAPSED by default: the rail shows only "Rating" + your current number.
// Pressing the header expands a quiet white line curve (styled like the analysis win% plot) of your
// recent rated attempts — no colour-coding, just the trend line at the top of where the bars were.
let ratingCurveExpanded = false;

function renderRatingCurve(history) {
  const el = $("pz-progress");
  if (!el) return;
  const pts = (history || [])
    .filter((h) => h && h.rated && typeof h.rating_after === "number")
    .map((h) => h.rating_after);
  if (pts.length < 2) { el.hidden = true; el.innerHTML = ""; return; }
  const win = pts.slice(-24); // keep it compact
  const current = Math.round(win[win.length - 1]);
  const min = Math.min(...win), max = Math.max(...win);
  const span = Math.max(1, max - min);
  const net = Math.round(win[win.length - 1] - win[0]);
  const netCls = net > 0 ? "up" : net < 0 ? "down" : "flat";
  const netStr = (net > 0 ? "+" : "") + net;

  // White trend line (+ faint fill under it) over a dark panel — same visual language as renderGraph.
  const W = 260, H = 48, PAD = 4;
  const xAt = (i) => (i / (win.length - 1)) * W;
  const yAt = (r) => H - PAD - ((r - min) / span) * (H - 2 * PAD);
  const seq = win.map((r, i) => `${xAt(i).toFixed(1)},${yAt(r).toFixed(1)}`);
  const line = seq.map((p, i) => `${i === 0 ? "M" : "L"}${p}`).join(" ");
  const area = `M0,${H} L${seq.join(" L")} L${W},${H} Z`;
  const svg =
    `<svg class="pz-curve" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">` +
    `<rect x="0" y="0" width="${W}" height="${H}" fill="#121418"/>` +
    `<path d="${area}" fill="rgba(236,234,228,0.12)"/>` +
    `<path d="${line}" fill="none" stroke="#e8e6e3" stroke-width="1.5" vector-effect="non-scaling-stroke"/>` +
    `</svg>`;

  el.classList.toggle("open", ratingCurveExpanded);
  el.innerHTML =
    `<button type="button" class="pz-progress-head" aria-expanded="${ratingCurveExpanded}">` +
    `<span class="pz-progress-title">Rating <b>${current}</b></span>` +
    `<span class="pz-progress-caret">▸</span></button>` +
    `<div class="pz-progress-body">` +
    `<div class="pz-progress-sub"><span class="pz-progress-net ${netCls}">${netStr} · last ${win.length}</span></div>` +
    svg +
    `</div>`;
  el.hidden = false;
  const head = el.querySelector(".pz-progress-head");
  if (head) head.onclick = () => {
    ratingCurveExpanded = !ratingCurveExpanded;
    el.classList.toggle("open", ratingCurveExpanded);
    head.setAttribute("aria-expanded", String(ratingCurveExpanded));
  };
}

function loadPuzzleResults() {
  try {
    puzzleResults = JSON.parse(sessionStorage.getItem("pzResults") || "[]");
  } catch (_) {
    puzzleResults = [];
  }
}

function recordPuzzleResult(ok) {
  puzzleResults.push(!!ok);
  if (puzzleResults.length > 20) puzzleResults = puzzleResults.slice(-20);
  try {
    sessionStorage.setItem("pzResults", JSON.stringify(puzzleResults));
  } catch (_) {}
  renderPuzzlePips();
}

async function setPuzzleMode(on, opts = {}) {
  if (on === puzzleMode) return;
  cancelAutoAdvance(); // don't let a queued advance fire after switching activities
  puzzleMode = on;
  $("puzzle-rail").hidden = !on;
  $("move-badge-layer").hidden = on;
  document.body.classList.toggle("puzzle-mode", on);
  $("mode-analyze").classList.toggle("active", !on);
  $("mode-puzzles").classList.toggle("active", on);
  refitBoard();
  if (on) {
    lsSet(PZ_MODE_KEY, "1"); // remember across reloads AND full app restarts (any launcher)
    closeHistoryDrawer();
    evalShapes = [];
    bestArrows = [];
    loadPuzzleResults();
    if (!puzzleConfigCache) {
      puzzleConfigCache = await getJson("/api/puzzle/config").catch(() => null);
    }
    // "From your games" needs the engine (it validates moves live); disable the segment otherwise.
    const hasEngine = !!(puzzleConfigCache && puzzleConfigCache.has_engine);
    const mineBtn = $("pz-src-mine");
    mineBtn.disabled = !hasEngine;
    mineBtn.title = hasEngine
      ? "Practice positions from your own analysed games"
      : "Needs the chess engine (Stockfish) — unavailable";
    if (!hasEngine && puzzleSource === "your_games") puzzleSource = "lichess";
    syncSourceUI();
    if (puzzleConfigCache) {
      updatePuzzleStats(puzzleConfigCache.your_rating, puzzleConfigCache.streak);
      renderDailyStreak(puzzleConfigCache.daily_streak, puzzleConfigCache.best_daily_streak);
    }
    loadPuzzleStatCard(); // daily streak + discrete rating curve (quiet, under the rail)
    // On a reload, resume the in-progress puzzle at the same spot; otherwise start a fresh one.
    if (opts.resume && (await resumeCurrentPuzzle())) return;
    await loadNextPuzzle();
  } else {
    lsSet(PZ_MODE_KEY, "0"); // back in analyze mode -> next open lands on analyze
    // Supersede every in-flight puzzle handler (a setup move still animating in, a pending "Next
    // puzzle" fetch, a solution playback). They all check puzzleGen; without this bump, leaving right
    // after "Next puzzle" let the delayed setup move land on the analysis board ("Invalid move").
    puzzleGen++;
    clearSolutionPlayback(); // drop any solution step-through + hide its nav
    // Leaving puzzles entirely: bank + drop any storm run and reset the sub-mode to Solve.
    if (stormShown) {
      endStormRun({ abandon: true });
      stormShown = false;
      inStormReview = false;
      $("pz-next").textContent = "Next puzzle →";
      $("pz-solve").hidden = false;
      $("pz-storm").hidden = true;
      $("pz-mode-solve").classList.add("active");
      $("pz-mode-storm").classList.remove("active");
    }
    // Restore the analysis board to wherever the game cursor was.
    puzzleChatReset();
    puzzleData = null;
    puzzleShapes = [];
    if (timeline.length) gotoNode(cur);
    else {
      chess.reset(); // the puzzle's position must not pass for a game
      renderBoard();
      if (appMode && (appUsername || chesscomUsername)) await maybeAutoload();
    }
  }
}

// Resume the puzzle the server still has in progress (after a browser reload). Returns false if
// there's nothing to resume (e.g. the server restarted), so the caller loads a fresh puzzle.
async function resumeCurrentPuzzle() {
  const myGen = ++puzzleGen;
  let cur;
  try {
    cur = await getJson("/api/puzzle/current");
  } catch (_) {
    return false;
  }
  if (myGen !== puzzleGen) return true; // superseded; caller should not load another
  if (!cur || !cur.active || cur.finished) return false;
  const isMine = cur.source === "your_games";
  puzzleData = {
    id: cur.id,
    source: cur.source || "lichess",
    side_to_move: cur.side_to_move,
    themes: cur.themes || [],
    rating: cur.rating,
    your_rating: cur.your_rating,
    game_id: cur.game_id,
    reviewed_side: cur.reviewed_side,
    ply: cur.ply,
    win_drop: cur.win_drop,
    badge: cur.badge,
    game_url: cur.game_url,
    fen: cur.fen,
    solve_fen: cur.fen,
    played_uci: cur.played_uci,
    played_san: cur.played_san,
  };
  puzzleSource = puzzleData.source;
  puzzleDone = false;
  puzzleMissRating = null;
  puzzleBusy = false;
  puzzleChatReset();
  clearSolutionPlayback(); // as applyPuzzle does: settle the step-nav on its inert "No solution yet"
  puzzleShapes = mistakePlayedShape(puzzleData); // grey "you played" arrow for mistake puzzles
  puzzleSolveColor = cur.side_to_move || "white";
  orient = puzzleSolveColor;
  $("pz-result").hidden = true;
  $("pz-explain-out").hidden = true;
  $("pz-prompt").hidden = false;
  $("pz-ghosts").hidden = false;
  $("pz-prompt-line").textContent = (puzzleSolveColor === "white" ? "White" : "Black") + " to move";
  $("pz-prompt-sub").textContent = isMine ? "Find a better move than you played" : "Find the best move";
  renderPuzzleBadge(isMine ? puzzleData : null);
  syncSourceUI();
  updatePuzzleStats(cur.your_rating, puzzleStreak);
  chess.load(cur.fen);
  renderPuzzleBoard(true);
  pzStatus(cur.failed ? "Resumed — keep trying, or press Show solution." : "Resumed your puzzle.");
  return true;
}

async function loadNextPuzzle(opts = {}) {
  // Remember the puzzle we're leaving so "‹ Previous" can bring it back — but only if it was
  // finished (a solve or a shown solution is worth revisiting; a skipped, unsolved one isn't, and
  // can't be re-rendered in review mode anyway, so leaving it just drops any stale snapshot).
  if (puzzleDone) capturePrevPuzzle();
  else clearPrevPuzzle();
  cancelAutoAdvance(); // supersede any pending auto-advance (also covers manual Next/Skip)
  const myGen = ++puzzleGen; // cancel any in-flight handler from the puzzle we're leaving
  puzzleBusy = true; // lock the board until the new puzzle is in place
  pzStatus("Loading…");
  const q = new URLSearchParams();
  const src = opts.source !== undefined ? opts.source : puzzleSource;
  if (src && src !== "lichess") q.set("source", src);
  const diff = opts.difficulty !== undefined ? opts.difficulty : puzzleDifficulty;
  if (diff) q.set("difficulty", diff);
  if (puzzleWeakness && src === "lichess") q.set("weakness", "1");
  let p;
  try {
    p = await getJson("/api/puzzle/next?" + q.toString());
  } catch (_) {
    if (myGen === puzzleGen) puzzleBusy = false;
    pzStatus("Couldn't load a puzzle.");
    return;
  }
  if (myGen !== puzzleGen) return; // superseded by another load
  if (!p || p.error || !p.fen) {
    puzzleBusy = false;
    pzStatus((p && p.error) || "No puzzles available.");
    return;
  }
  applyPuzzle(p);
}

function applyPuzzle(p) {
  const myGen = ++puzzleGen; // this is now the current puzzle; older handlers are superseded
  puzzleData = p;
  puzzleDone = false;
  puzzleMissRating = null;
  puzzleBusy = true;
  // Mistake puzzles: seed with a grey "you played" arrow of the move the player actually made in
  // that game, so they can see what to improve on (curated tactics have no such move to show).
  puzzleShapes = mistakePlayedShape(p);
  puzzleLastMove = null; // no carry-over highlight from the previous puzzle
  puzzleChatReset(); // a new puzzle drops any follow-up chat thread
  clearSolutionPlayback(); // a new puzzle supersedes the previous puzzle's solution step-through
  puzzleSolveColor = p.side_to_move || "white";
  orient = puzzleSolveColor;
  pzStatus("");

  // Reset the result/prompt cards.
  $("pz-result").hidden = true;
  $("pz-explain-out").hidden = true;
  $("pz-explain-out").innerHTML = "";
  $("pz-prompt").hidden = false;
  $("pz-ghosts").hidden = false;
  $("pz-explain").disabled = false;
  $("pz-prompt-line").textContent = (puzzleSolveColor === "white" ? "White" : "Black") + " to move";
  const isMine = p.source === "your_games";
  $("pz-prompt-sub").textContent = isMine ? "Find a better move than you played" : "Find the best move";
  renderPuzzleBadge(isMine ? p : null);
  if (puzzleConfigCache) updatePuzzleStats(p.your_rating, puzzleConfigCache.streak);
  else updatePuzzleStats(p.your_rating, null);

  // Show the position BEFORE the setup move, then play it in with a short animation.
  chess.load(p.fen);
  ground.set({
    fen: chess.fen(),
    orientation: orient,
    turnColor: turnColor(),
    check: chess.inCheck(),
    lastMove: undefined, // clear any highlight carried over from the previous puzzle
    movable: { color: undefined, dests: new Map() },
    animation: movement(),
  });
  drawArrows();

  setTimeout(() => {
    if (myGen !== puzzleGen) return; // a newer puzzle loaded while we waited
    const su = p.setup_move;
    if (su) {
      chess.move({ from: su.slice(0, 2), to: su.slice(2, 4), promotion: su.slice(4) || undefined });
      puzzleLastMove = [su.slice(0, 2), su.slice(2, 4)];
    }
    renderPuzzleBoard(true);
    puzzleBusy = false;
  }, 430);
  updatePrevPuzzleButton(); // show "‹ Previous" if we just auto-advanced off a finished puzzle
}

// Grey "you played" arrow for a mistake puzzle: the move the player actually made in that game, so
// they can see what to beat. Curated tactics (or a puzzle missing the data) get no arrow -> [].
function mistakePlayedShape(p) {
  if (!p || p.source !== "your_games" || !p.played_uci) return [];
  const u = p.played_uci;
  return [{ orig: u.slice(0, 2), dest: u.slice(2, 4), brush: "grey" }];
}

// --- puzzle follow-up chat (revealed only after "Explain why") -----------------------------------

// Drop any follow-up chat thread + hide the panel (called on each new/resumed puzzle).
function puzzleChatReset() {
  puzzleChatSession = null;
  puzzleChatFen = null;
  const box = $("pz-chat-messages");
  if (box) box.innerHTML = "";
  const chat = $("pz-chat");
  if (chat) chat.hidden = true;
  const input = $("pz-chat-input");
  if (input) input.value = "";
}

function pzChatMsg(cls, text) {
  const d = document.createElement("div");
  d.className = `chat-msg ${cls}`;
  if (cls === "bot") d.innerHTML = renderMarkdown(text); // only the final answer is markdown
  else d.textContent = text;
  const box = $("pz-chat-messages");
  box.appendChild(d);
  box.scrollTop = box.scrollHeight;
  return d;
}

async function sendPuzzleChat(ev) {
  ev.preventDefault();
  if (puzzleChatBusy || !puzzleData) return;
  cancelAutoAdvance(); // engaging with the coach means stay on this puzzle
  const input = $("pz-chat-input");
  const q = input.value.trim() || "Can you explain that a bit more?";
  input.value = "";
  pzChatMsg("user", q);
  puzzleChatBusy = true;
  $("pz-chat-send").disabled = true;
  const pending = pzChatMsg("bot pending", "Analyzing the position…");
  // The move to reason about: for a mistake puzzle it's the move played in the game; for a tactic
  // it's whatever wrong move they tried (if any). The chat grounds on the puzzle's solve position.
  const moveInQuestion =
    puzzleData.source === "your_games" ? puzzleData.played_uci : puzzleData._yourMove || null;
  try {
    const res = await postJson("/api/chat", {
      question: q,
      fen: puzzleChatFen || puzzleData.solve_fen || puzzleData.fen || null,
      last_move: moveInQuestion,
      puzzle: true,
      session_id: puzzleChatSession,
      use_profile: personalizeHistory,
    });
    pending.remove();
    if (res.error) {
      pzChatMsg("bot err", res.error);
    } else {
      pzChatMsg("bot", res.answer || "(no answer)");
      if (res.session_id) puzzleChatSession = res.session_id;
    }
  } catch (e) {
    pending.remove();
    pzChatMsg("bot err", "Request failed: " + e);
  } finally {
    puzzleChatBusy = false;
    $("pz-chat-send").disabled = false;
    input.focus();
  }
}

async function onPuzzleMove(orig, dest) {
  if (puzzleDone || puzzleBusy) {
    renderPuzzleBoard(!puzzleDone); // snap the piece back; chessground already moved it visually
    return;
  }
  const promo = isPromotion(orig, dest) ? "q" : undefined;
  const uci = orig + dest + (promo ?? "");
  const mv = chess.move({ from: orig, to: dest, promotion: promo });
  if (!mv) {
    renderPuzzleBoard(true);
    return;
  }
  puzzleLastMove = [orig, dest];
  puzzleBusy = true;
  const myGen = puzzleGen;
  renderPuzzleBoard(false);

  let res;
  try {
    res = await postJson("/api/puzzle/move", { id: puzzleData.id, uci });
  } catch (_) {
    if (myGen !== puzzleGen) return;
    chess.undo();
    renderPuzzleBoard(true);
    puzzleBusy = false;
    pzStatus("Move check failed — try again.");
    return;
  }
  if (myGen !== puzzleGen) return; // a new puzzle loaded while the server was validating

  if (res.error) {
    chess.undo();
    renderPuzzleBoard(true);
    puzzleBusy = false;
    pzStatus(res.error);
    return;
  }

  if (!res.correct) {
    // Wrong move: flash red and take it back, but DON'T reveal the solution — let them try again.
    // The first miss already cost the rating server-side; reflect that, but keep the board live.
    blinkSquare(dest, "bad");
    shakeBoard();
    await sleep(440);
    if (myGen !== puzzleGen) return;
    chess.undo();
    puzzleLastMove = null;
    // Mistake puzzles: show the engine's refutation of the move they tried, as red arrows.
    if (res.source === "your_games" && (res.refutation_uci || []).length) {
      puzzleShapes = res.refutation_uci
        .slice(0, 3)
        .map((u) => ({ orig: u.slice(0, 2), dest: u.slice(2, 4), brush: "red" }));
    }
    renderPuzzleBoard(true);
    if (res.rating) {
      puzzleMissRating = res.rating; // remember the applied loss for the final card
      updatePuzzleStats(res.rating.rating_after, res.rating.streak);
    }
    pzStatus(
      res.source === "your_games"
        ? "Still drops too much — try another move, or press Show solution."
        : res.rating && res.rating.rated
        ? "Not quite — that cost some rating. Try again, or press Show solution."
        : "Not quite — try again, or press Show solution."
    );
    puzzleBusy = false;
    return;
  }

  if (res.is_complete) {
    // Celebratory green for a clean solve, calmer amber when it took a miss — matches the verdict
    // colour so the board and the text tell the same story, and a little confetti off the piece.
    const kind = res.outcome === "solved_after_miss" ? "part" : "ok";
    blinkSquare(dest, kind);
    spawnConfetti(dest, kind);
    puzzleDone = true;
    renderPuzzleBoard(false);
    // Own-game puzzles: the player's own just-played move is the "line" — the step-through shows
    // their move from the mistake position (no stored server line exists for them). Label it with
    // the move they actually played (`mv.san`), NOT `res.better_move_san`: any move under the
    // accept threshold solves these, so the engine's best is often a different move entirely.
    const revealedLine =
      puzzleData.source === "your_games"
        ? { base: puzzleData.solve_fen, ucis: [uci], sans: [mv.san] }
        : null;
    finishPuzzle(res.outcome, res.rating, null, revealedLine);
    puzzleBusy = false;
    return;
  }

  // Correct, more to come: play the forced reply, then hand the move back.
  await sleep(280);
  if (myGen !== puzzleGen) return;
  const reply = res.steps[0].opponent_reply_uci;
  if (reply) {
    chess.move({ from: reply.slice(0, 2), to: reply.slice(2, 4), promotion: reply.slice(4) || undefined });
    puzzleLastMove = [reply.slice(0, 2), reply.slice(2, 4)];
  }
  renderPuzzleBoard(true);
  puzzleBusy = false;
}

// --- puzzle storm (timed rush) -----------------------------------------------------------------

// Switch the rail between the per-puzzle "Solve" trainer and the "Storm" scoreboard. Ending an
// in-progress run when we leave storm is handled by the caller (setStormMode(false)).
function setStormMode(on) {
  if (on === stormShown) return;
  cancelAutoAdvance(); // a solve-trainer auto-advance must not fire into the storm sub-mode
  inStormReview = false; // any open post-run review ends when we switch sub-mode
  clearSolutionPlayback();
  $("pz-next").textContent = "Next puzzle →"; // undo the "‹ Back to results" repurposing
  stormShown = on;
  $("pz-mode-solve").classList.toggle("active", !on);
  $("pz-mode-storm").classList.toggle("active", on);
  $("pz-solve").hidden = on;
  $("pz-storm").hidden = !on;
  if (on) {
    // Leaving the Solve trainer: cancel any in-flight puzzle handler + clear its board state.
    puzzleGen++;
    puzzleData = null;
    puzzleShapes = [];
    puzzleDone = false;
    pzStatus("");
    renderStormBests();
    stormResetBoard();
    stormShowStart(false);
  } else {
    endStormRun({ abandon: true });
    // Back to the Solve trainer: reload a puzzle (we cleared puzzleData on entering storm).
    if (puzzleMode) loadNextPuzzle();
  }
}

// A calm, empty board with the run stats reset — the between-runs resting state.
function stormResetBoard() {
  chess.reset();
  puzzleLastMove = null;
  puzzleShapes = [];
  ground.set({
    fen: chess.fen(),
    orientation: orient,
    lastMove: undefined,
    movable: { color: undefined, dests: new Map() },
    animation: { enabled: false },
  });
  drawArrows();
}

function fmtClock(secs) {
  secs = Math.max(0, Math.ceil(secs));
  const m = Math.floor(secs / 60);
  const s = secs % 60;
  return m + ":" + String(s).padStart(2, "0");
}

// Show the "start / play again" button + the intro/game-over message (vs the live clock).
function stormShowStart(gameOver, view) {
  const btn = $("pz-storm-start");
  btn.hidden = false;
  btn.textContent = gameOver ? "↻ Play again" : "⚡ Start storm";
  setStormSide(null); // no live puzzle on the start / game-over screen
  const clockEl = $("pz-storm-clock");
  const cfg = puzzleConfigCache || {};
  const dur = (view && view.duration) || cfg.storm_duration || 180;
  clockEl.classList.remove("low");
  const msg = $("pz-storm-msg");
  if (gameOver && view) {
    clockEl.textContent = "0:00";
    $("pz-storm-score").textContent = view.score;
    const nh = view.new_high ? ` <span class="pz-storm-nh">new best!</span>` : "";
    msg.innerHTML =
      `Time! You solved <b>${view.score}</b>` +
      (view.misses ? ` · ${view.misses} missed` : "") +
      (view.best_combo ? ` · best combo ${view.best_combo}` : "") +
      nh;
  } else {
    clockEl.textContent = fmtClock(dur);
    $("pz-storm-score").textContent = "0";
    $("pz-storm-combo").hidden = true;
    $("pz-storm-results").innerHTML = "";
    msg.innerHTML =
      "Solve as many as you can before the clock runs out. A combo earns bonus time; a wrong move costs time.";
    $("pz-storm-review").hidden = true; // no run to review on the intro screen
  }
  renderStormBests();
}

function renderStormBests() {
  const el = $("pz-storm-bests");
  if (!el) return;
  const cfg = puzzleConfigCache || {};
  const high = cfg.storm_high || 0;
  const combo = cfg.storm_best_combo || 0;
  el.innerHTML = high || combo
    ? `Best: <b>${high}</b> solved` + (combo ? ` · combo ${combo}` : "")
    : "";
}

async function startStorm() {
  const btn = $("pz-storm-start");
  btn.hidden = true;
  inStormReview = false; // a new run supersedes any previous run's review
  clearSolutionPlayback();
  $("pz-storm-review").hidden = true;
  $("pz-next").textContent = "Next puzzle →";
  pzStatus("");
  let view;
  try {
    view = await postJson("/api/puzzle/storm/start");
  } catch (_) {
    pzStatus("Couldn't start storm.");
    btn.hidden = false;
    return;
  }
  if (!view || view.error || !view.puzzle) {
    pzStatus((view && view.error) || "No puzzles available.");
    btn.hidden = false;
    return;
  }
  stormRunning = true;
  stormScore = 0;
  stormCombo = 0;
  applyStormState(view);
  startStormClock();
  applyStormPuzzle(view.puzzle);
}

function startStormClock() {
  stopStormClock();
  stormTimerId = setInterval(() => {
    const remaining = (stormDeadline - Date.now()) / 1000;
    const el = $("pz-storm-clock");
    el.textContent = fmtClock(remaining);
    el.classList.toggle("low", remaining <= 10);
    if (remaining <= 0) {
      stopStormClock();
      stormTimeUp();
    }
  }, 250);
}

function stopStormClock() {
  if (stormTimerId) {
    clearInterval(stormTimerId);
    stormTimerId = null;
  }
}

// The client clock hit zero: ask the server for the final (it finishes a run whose time is up).
async function stormTimeUp() {
  if (!stormRunning) return;
  let view;
  try {
    view = await getJson("/api/puzzle/storm/next");
  } catch (_) {
    view = { ended: true, score: stormScore };
  }
  finishStorm(view);
}

// Update the live scoreboard from a server view (authoritative remaining/score/combo).
function applyStormState(view) {
  if (typeof view.remaining === "number") stormDeadline = Date.now() + view.remaining * 1000;
  if (typeof view.score === "number") {
    stormScore = view.score;
    $("pz-storm-score").textContent = stormScore;
  }
  if (typeof view.combo === "number") {
    stormCombo = view.combo;
    const el = $("pz-storm-combo");
    if (stormCombo >= 2) {
      el.hidden = false;
      el.textContent = "🔥 " + stormCombo + " combo";
    } else {
      el.hidden = true;
    }
  }
  if (view.results) {
    $("pz-storm-results").innerHTML = view.results
      .slice(-16)
      .map((ok) => `<span class="pz-pip ${ok ? "ok" : "bad"}"></span>`)
      .join("");
  }
  const clockEl = $("pz-storm-clock");
  const remaining = (stormDeadline - Date.now()) / 1000;
  clockEl.textContent = fmtClock(remaining);
  clockEl.classList.toggle("low", remaining <= 10);
}

// Load a storm puzzle onto the board. Storm serves the solve position directly (no setup-move
// animation), so we just render it and hand the move to the solver.
function applyStormPuzzle(pz) {
  const myGen = ++stormGen;
  stormBusy = false;
  puzzleShapes = [];
  puzzleLastMove = null;
  puzzleSolveColor = pz.side_to_move || "white";
  orient = puzzleSolveColor;
  chess.load(pz.fen);
  renderPuzzleBoard(true);
  setStormSide(puzzleSolveColor);
  return myGen;
}

// Show which side the solver plays for the current storm puzzle (the board also flips to it, but
// the explicit label removes any doubt in a fast-paced run). Hidden when no puzzle is on the board.
function setStormSide(color) {
  const el = $("pz-storm-side");
  if (!el) return;
  if (!color) {
    el.hidden = true;
    return;
  }
  const white = color === "white";
  el.innerHTML = `<span class="pz-storm-side-dot ${white ? "w" : "b"}"></span>You play ${white ? "White" : "Black"}`;
  el.hidden = false;
}

async function stormServeNext() {
  let view;
  try {
    view = await getJson("/api/puzzle/storm/next");
  } catch (_) {
    pzStatus("Couldn't load the next puzzle.");
    return;
  }
  if (!stormRunning) return;
  if (view.ended || !view.puzzle) {
    finishStorm(view);
    return;
  }
  applyStormState(view);
  applyStormPuzzle(view.puzzle);
}

async function onStormMove(orig, dest) {
  if (stormBusy || !stormRunning) {
    renderPuzzleBoard(!stormBusy);
    return;
  }
  const promo = isPromotion(orig, dest) ? "q" : undefined;
  const uci = orig + dest + (promo ?? "");
  const mv = chess.move({ from: orig, to: dest, promotion: promo });
  if (!mv) {
    renderPuzzleBoard(true);
    return;
  }
  puzzleLastMove = [orig, dest];
  stormBusy = true;
  const myGen = stormGen;
  renderPuzzleBoard(false);

  let res;
  try {
    res = await postJson("/api/puzzle/storm/move", { uci });
  } catch (_) {
    if (myGen !== stormGen) return;
    chess.undo();
    renderPuzzleBoard(true);
    stormBusy = false;
    return;
  }
  if (myGen !== stormGen || !stormRunning) return;

  if (res.error || res.ended) {
    finishStorm(res);
    return;
  }
  applyStormState(res);

  if (!res.correct) {
    // Wrong move: red flash, undo, and move straight on to the next puzzle (storm never retries).
    blinkSquare(dest, "bad");
    shakeBoard();
    await sleep(360);
    if (myGen !== stormGen || !stormRunning) return;
    chess.undo();
    puzzleLastMove = null;
    stormBusy = false;
    stormServeNext();
    return;
  }

  if (res.puzzle_done && res.solved) {
    // Storm is a race, so a clean solve jumps straight to the next puzzle — no green-tile blink or
    // pause (they'd bleed onto the puzzle that's already replaced them, looking janky). The clock
    // bonus still floats over the clock, which is off-board and doesn't delay anything.
    if (res.time_bonus) floatBonus("+" + Math.round(res.time_bonus) + "s");
    stormBusy = false;
    stormServeNext();
    return;
  }

  // Correct but more to come: play the forced reply, keep the same puzzle.
  await sleep(220);
  if (myGen !== stormGen || !stormRunning) return;
  const reply = res.opponent_reply_uci;
  if (reply) {
    chess.move({ from: reply.slice(0, 2), to: reply.slice(2, 4), promotion: reply.slice(4) || undefined });
    puzzleLastMove = [reply.slice(0, 2), reply.slice(2, 4)];
  }
  renderPuzzleBoard(true);
  stormBusy = false;
}

// A brief floating "+5s" over the clock when a combo grants bonus time.
function floatBonus(text) {
  const clockEl = $("pz-storm-clock");
  if (!clockEl) return;
  const b = document.createElement("span");
  b.className = "pz-storm-bonus";
  b.textContent = text;
  clockEl.appendChild(b);
  setTimeout(() => b.remove(), 900);
}

// The run ended (time up or server-finished). Show the game-over card + refresh personal bests.
function finishStorm(view) {
  stormRunning = false;
  stormBusy = false;
  stopStormClock();
  stormResetBoard();
  if (view) {
    if (view.new_high || typeof view.high === "number") {
      if (puzzleConfigCache) {
        puzzleConfigCache.storm_high = Math.max(puzzleConfigCache.storm_high || 0, view.high || view.score || 0);
        if (view.best_combo) {
          puzzleConfigCache.storm_best_combo = Math.max(puzzleConfigCache.storm_best_combo || 0, view.best_combo);
        }
      }
    }
    stormShowStart(true, view);
  } else {
    stormShowStart(false);
  }
  // Turn the finished rush into study time: list every puzzle for AI review. The finish view
  // usually carries the log inline; fall back to a fetch (refresh-safe while the run lingers).
  if (view && Array.isArray(view.log)) {
    populateStormReview(view.log);
  } else {
    getJson("/api/puzzle/storm/review")
      .then((d) => populateStormReview((d && d.log) || []))
      .catch(() => populateStormReview([]));
  }
}

// --- post-run review: study the puzzles from a finished storm with the AI coach -----------------

// Show the review list on the game-over card (misses pinned first). `has_llm` gates the AI bits.
function populateStormReview(log) {
  stormReviewEntries = Array.isArray(log) ? log : [];
  const wrap = $("pz-storm-review");
  const list = $("pz-storm-review-list");
  const summaryBtn = $("pz-storm-summary-btn");
  $("pz-storm-summary-out").hidden = true;
  $("pz-storm-summary-out").innerHTML = "";
  if (!stormReviewEntries.length) {
    wrap.hidden = true;
    return;
  }
  const hasLlm = !!(puzzleConfigCache && puzzleConfigCache.has_llm);
  summaryBtn.hidden = !hasLlm;
  summaryBtn.disabled = false;
  // Misses first (that's where the learning is), then solves; stable within each group.
  const rows = stormReviewEntries
    .map((e, i) => ({ e, i }))
    .sort((a, b) => (a.e.solved === b.e.solved ? a.i - b.i : a.e.solved ? 1 : -1));
  list.innerHTML = "";
  rows.forEach(({ e }) => {
    const row = document.createElement("button");
    row.type = "button";
    row.className = "pz-storm-review-row " + (e.solved ? "ok" : "bad");
    const label = motifThemes(e.themes).slice(0, 2).join(", ") || "tactic";
    row.innerHTML =
      `<span class="pz-rr-mark">${e.solved ? "✓" : "✗"}</span>` +
      `<span class="pz-rr-theme">${escapeHtml(label)}</span>` +
      `<span class="pz-rr-rating">${e.rating || ""}</span>`;
    row.addEventListener("click", () => openStormReview(e));
    list.appendChild(row);
  });
  wrap.hidden = false;
}

// Open one finished storm puzzle on the board for review, reusing the Solve rail's result card so
// the existing "Explain why" + follow-up chat work unchanged (they ground on puzzleData.id + fen).
function openStormReview(entry) {
  inStormReview = true;
  ++puzzleGen; // become the current puzzle; supersede any in-flight Solve-trainer handler
  puzzleBusy = false;
  puzzleDone = true;
  puzzleSource = "lichess";
  puzzleData = {
    id: entry.id,
    fen: entry.fen,
    solve_fen: entry.fen,
    themes: entry.themes || [],
    source: "lichess",
    side_to_move: entry.side_to_move || "white",
    _outcome: entry.solved ? "solved_first_try" : "failed",
    _yourMove: entry.your_move || null,
  };
  puzzleMissRating = null;
  puzzleChatReset();
  puzzleSolveColor = entry.side_to_move || "white";
  orient = puzzleSolveColor;
  // A miss shows the move the solver played, in red, so the review has a concrete starting point.
  puzzleShapes = !entry.solved && entry.your_move
    ? [{ orig: entry.your_move.slice(0, 2), dest: entry.your_move.slice(2, 4), brush: "red" }]
    : [];

  // Swap the storm scoreboard for the Solve result card (we stay in the storm sub-mode).
  $("pz-storm").hidden = true;
  $("pz-solve").hidden = false;
  $("pz-prompt").hidden = true;
  $("pz-ghosts").hidden = true;
  $("pz-progress").hidden = true;
  $("pz-statcard").hidden = true;
  $("pz-source-badge").hidden = true;
  $("pz-result").hidden = false;

  const verdict = $("pz-verdict");
  verdict.className = "pz-verdict " + (entry.solved ? "ok" : "bad");
  verdict.textContent = entry.solved ? "✓ You solved this" : "✗ You missed this";
  const themes = motifThemes(entry.themes);
  $("pz-theme").innerHTML = themes.length ? "Theme: <b>" + escapeHtml(themes.slice(0, 3).join(", ")) + "</b>" : "";
  $("pz-replay").hidden = true;
  $("pz-explain-out").hidden = true;
  $("pz-explain-out").innerHTML = "";
  $("pz-explain").hidden = !(puzzleConfigCache && puzzleConfigCache.has_llm);
  $("pz-explain").disabled = false;
  $("pz-chat").hidden = true;
  $("pz-chat-messages").innerHTML = "";
  $("pz-next").textContent = "‹ Back to results"; // repurposed while reviewing (routed in the handler)

  chess.load(entry.fen);
  renderPuzzleBoard(false); // locked review board; draws the played-move arrow at the solve position
  pzStatus("Reviewing a storm puzzle — step through the solution below the board, or press Explain.");
  // Fetch + animate the solution, then leave the step-nav for scrubbing (storm review starts at the
  // solve position and plays forward).
  startSolutionPlayback({
    id: entry.id, yourMove: entry.your_move, solved: entry.solved, animate: true,
  });
}

// Fetch a curated puzzle's solution line and set up the step-through nav below the board. Shared by
// Storm review and the normal Solve trainer. `animate` plays the line forward once (storm review);
// otherwise it rests at the final position (the Solve board has already played the moves out).
// `line` ({base, ucis, sans}) supplies the line directly, skipping the fetch — used for own-game
// mistake puzzles, which have no stored line: the giveup/solve response already carries it.
// Cancels cleanly (via `solutionGen`) if the user leaves or loads another puzzle mid-fetch.
async function startSolutionPlayback({ id, yourMove = null, solved = true, animate = false, line = null }) {
  const myGen = ++solutionGen;
  solutionPlay = null;
  updateSolutionNav(); // disabled "No solution yet" while the line fetches; hidden in analyze mode
  let base, ucis, sans;
  if (line) {
    base = line.base;
    ucis = line.ucis || [];
    sans = line.sans || [];
  } else {
    if (!id) return;
    let sol;
    try {
      sol = await getJson("/api/puzzle/solution?id=" + encodeURIComponent(id));
    } catch (_) {
      return; // no solution available (e.g. a mistake puzzle) -> the card still works, just no playback
    }
    if (myGen !== solutionGen) return;
    base = (sol && sol.solve_fen) || null;
    ucis = (sol && sol.solution_uci) || [];
    sans = (sol && sol.solution_san) || [];
  }
  if (!base || !ucis.length) {
    updateSolutionNav(); // the line came back empty -> settle on the disabled row
    return;
  }
  // Build the board position at each step of the solution, starting from the solve position.
  const fens = [base];
  const lastMoves = [null];
  const tmp = new Chess(base);
  for (const u of ucis) {
    const mv = tmp.move({ from: u.slice(0, 2), to: u.slice(2, 4), promotion: u.slice(4) || undefined });
    if (!mv) break; // defensive: a bad line just stops the playback where it is
    fens.push(tmp.fen());
    lastMoves.push([u.slice(0, 2), u.slice(2, 4)]);
  }
  solutionPlay = {
    fens, ucis: ucis.slice(0, fens.length - 1), sans, lastMoves,
    idx: 0, yourMove, solved,
  };
  if (animate) {
    solutionGotoStep(0);
    for (let i = 1; i < fens.length; i++) {
      await sleep(650);
      if (myGen !== solutionGen) return;
      solutionGotoStep(i);
    }
  } else {
    // Rest at the final position (the Solve board is already there); the user scrubs backward.
    solutionGotoStep(fens.length - 1);
  }
}

// Show a specific step of the solution on the board (idx 0 = the solve position).
function solutionGotoStep(i) {
  const p = solutionPlay;
  if (!p) return;
  p.idx = Math.max(0, Math.min(p.fens.length - 1, i));
  chess.load(p.fens[p.idx]);
  puzzleLastMove = p.lastMoves[p.idx] || null;
  if (p.idx === 0) {
    // At the start, a miss shows the move the solver actually played (red); a clean solve shows nothing.
    puzzleShapes = !p.solved && p.yourMove
      ? [{ orig: p.yourMove.slice(0, 2), dest: p.yourMove.slice(2, 4), brush: "red" }]
      : [];
  } else {
    const u = p.ucis[p.idx - 1];
    puzzleShapes = [{ orig: u.slice(0, 2), dest: u.slice(2, 4), brush: "green" }];
  }
  renderPuzzleBoard(false);
  updateSolutionNav();
}

// Manual scrub: cancel any running auto-animation, then step one move.
function solutionStep(delta) {
  if (!solutionPlay) return;
  ++solutionGen;
  solutionGotoStep(solutionPlay.idx + delta);
}

function updateSolutionNav() {
  const nav = $("pz-review-nav");
  const p = solutionPlay;
  if (!p) {
    if (!puzzleMode) {
      nav.hidden = true; // the step-through row only exists in puzzle mode
      return;
    }
    // No solution loaded yet (still solving, or an own-game mistake with no forced line):
    // keep the row visible but inert, so the controls are always in the same place and the
    // layout doesn't jump when a solution appears.
    nav.hidden = false;
    $("pz-review-prev").disabled = true;
    $("pz-review-next").disabled = true;
    $("pz-review-label").textContent = "No solution yet";
    return;
  }
  nav.hidden = false;
  $("pz-review-prev").disabled = p.idx <= 0;
  $("pz-review-next").disabled = p.idx >= p.fens.length - 1;
  const total = p.fens.length - 1;
  $("pz-review-label").textContent =
    p.idx === 0 ? "Start position" : `Move ${p.idx} / ${total}: ${p.sans[p.idx - 1] || ""}`;
}

// Tear down any active solution playback (new puzzle, leaving, mode switch). The step nav shows
// itself disabled in puzzle mode and hides in analyze mode — mode-aware via updateSolutionNav.
function clearSolutionPlayback() {
  ++solutionGen;
  solutionPlay = null;
  updateSolutionNav();
}

// Leave the single-puzzle review and return to the game-over card + review list.
function closeStormReview() {
  inStormReview = false;
  clearSolutionPlayback();
  puzzleChatReset();
  $("pz-next").textContent = "Next puzzle →";
  $("pz-result").hidden = true;
  $("pz-explain-out").hidden = true;
  $("pz-explain-out").innerHTML = "";
  $("pz-solve").hidden = true;
  $("pz-storm").hidden = false;
}

async function summarizeStormRun() {
  const btn = $("pz-storm-summary-btn");
  const out = $("pz-storm-summary-out");
  btn.disabled = true;
  out.hidden = false;
  out.innerHTML = '<p class="muted">Reviewing your run…</p>';
  let res;
  try {
    res = await postJson("/api/puzzle/storm/summary");
  } catch (_) {
    out.innerHTML = '<p class="muted">Summary failed — try again.</p>';
    btn.disabled = false;
    return;
  }
  out.innerHTML = renderMarkdown(res.error || res.answer || "");
  btn.disabled = false;
}

// End the run when leaving storm mode entirely (tell the server so the highscore is banked).
function endStormRun({ abandon } = {}) {
  stopStormClock();
  if (stormRunning && abandon) {
    postJson("/api/puzzle/storm/end").catch(() => {});
  }
  stormRunning = false;
  stormBusy = false;
}

// The amber "From your game" badge for a mistake puzzle (null hides it for curated tactics).
function renderPuzzleBadge(p) {
  const el = $("pz-source-badge");
  if (!p) { el.hidden = true; el.textContent = ""; return; }
  const b = p.badge || {};
  const opp = p.reviewed_side === "white" ? b.black : b.white;
  const bits = ["From your game"];
  if (opp) bits.push("vs " + opp);
  if (b.speed && b.speed !== "unknown") bits.push(b.speed);
  if (b.date) bits.push(b.date);
  // How much win% the original move threw away — small context on the cost of the miss.
  if (p.win_drop != null && p.win_drop >= 1) bits.push("cost −" + Math.round(p.win_drop) + "% win chance");
  el.textContent = bits.join(" · ");
  el.hidden = false;
}

// "Replay in full game": leave puzzle mode and open the source game at the mistake position. Needs
// the game's PGN, which the history list carries; falls back to the external game link if absent.
async function replayMistake(p) {
  let row = null;
  try {
    const { games } = await getJson("/api/history");
    row = games.find(
      (r) => r.game_id === p.game_id && r.reviewed_side === p.reviewed_side && r.has_pgn && r.pgn
    );
  } catch (_) {}
  if (row) {
    pendingGotoPly = p.ply != null ? p.ply - 1 : null; // land on the position BEFORE the played move
    await setPuzzleMode(false);
    openGame(row.pgn, row.reviewed_side, row.source);
  } else if (p.game_url) {
    window.open(p.game_url, "_blank", "noopener");
  }
}

// Cancel a pending auto-advance (manual nav, leaving puzzle mode, or the user chose to Explain/chat
// about this puzzle — in which case yanking them to the next one would be rude).
function cancelAutoAdvance() {
  if (puzzleAdvanceTimer !== null) {
    clearTimeout(puzzleAdvanceTimer);
    puzzleAdvanceTimer = null;
  }
}

// Show/hide the "‹ Previous" ghost button (only meaningful while a restorable snapshot exists).
function updatePrevPuzzleButton() {
  const btn = $("pz-prev");
  if (btn) btn.hidden = !prevPuzzleSnapshot;
}

function clearPrevPuzzle() {
  prevPuzzleSnapshot = null;
  updatePrevPuzzleButton();
}

// Snapshot the current FINISHED puzzle (board + fully-rendered result card, incl. any Explain text
// and follow-up chat) so restorePrevPuzzle can bring it back verbatim for review. Called as we leave
// a done puzzle. Restoring is review-only (board stays locked), so we don't need server puzzle state;
// Explain/chat re-ground on puzzleData.id + the stored fen.
function capturePrevPuzzle() {
  if (!puzzleDone || !puzzleData) return;
  prevPuzzleSnapshot = {
    data: puzzleData,
    shapes: puzzleShapes,
    solveColor: puzzleSolveColor,
    missRating: puzzleMissRating,
    fen: chess.fen(),
    lastMove: puzzleLastMove,
    chatSession: puzzleChatSession,
    chatFen: puzzleChatFen,
    // Rendered result-card DOM so the verdict / theme / explanation / chat all survive intact.
    verdictText: $("pz-verdict").textContent,
    verdictClass: $("pz-verdict").className,
    themeHTML: $("pz-theme").innerHTML,
    replayHidden: $("pz-replay").hidden,
    explainHidden: $("pz-explain").hidden,
    explainDisabled: $("pz-explain").disabled,
    explainOutHTML: $("pz-explain-out").innerHTML,
    explainOutHidden: $("pz-explain-out").hidden,
    chatHTML: $("pz-chat-messages").innerHTML,
    chatHidden: $("pz-chat").hidden,
  };
  updatePrevPuzzleButton();
}

// Bring back the last finished puzzle in review mode: the board (locked) + its result card, so the
// player can still press Explain / ask a follow-up about a puzzle auto-advance already moved past.
function restorePrevPuzzle() {
  const s = prevPuzzleSnapshot;
  if (!s) return;
  cancelAutoAdvance();
  clearSolutionPlayback(); // restored review shows the snapshot board, not a live step-through
  ++puzzleGen; // become the current puzzle; supersede any in-flight handler
  prevPuzzleSnapshot = null; // single-level back; a later Next re-captures this one
  puzzleBusy = false;
  puzzleDone = true;
  puzzleData = s.data;
  puzzleShapes = s.shapes;
  puzzleSolveColor = s.solveColor;
  puzzleMissRating = s.missRating;
  puzzleLastMove = s.lastMove;
  puzzleChatSession = s.chatSession;
  puzzleChatFen = s.chatFen;
  orient = puzzleSolveColor;
  chess.load(s.fen);

  // Restore the result card verbatim; hide the prompt/ghosts (it's a finished puzzle).
  $("pz-prompt").hidden = true;
  $("pz-ghosts").hidden = true;
  $("pz-result").hidden = false;
  $("pz-verdict").textContent = s.verdictText;
  $("pz-verdict").className = s.verdictClass;
  $("pz-theme").innerHTML = s.themeHTML;
  $("pz-replay").hidden = s.replayHidden;
  if (!s.replayHidden) $("pz-replay").onclick = (e) => { e.preventDefault(); replayMistake(puzzleData); };
  $("pz-explain").hidden = s.explainHidden;
  $("pz-explain").disabled = s.explainDisabled;
  $("pz-explain-out").hidden = s.explainOutHidden;
  $("pz-explain-out").innerHTML = s.explainOutHTML;
  $("pz-chat").hidden = s.chatHidden;
  $("pz-chat-messages").innerHTML = s.chatHTML;

  renderPuzzleBoard(false); // locked (done): draws the stored solution/refutation arrows
  pzStatus("Reviewing your previous puzzle — press Explain or ask below, then Next to continue.");
  updatePrevPuzzleButton();
}

// After a solve, queue the next puzzle — but only once the solve animation has had time to play out,
// per the §7A "let the green pulse be the reward" feel. Delay comfortably exceeds the confetti/ripple
// (~1.1s); with animations off, a shorter beat so the result text is still readable first.
function scheduleAutoAdvance() {
  cancelAutoAdvance();
  if (!puzzleAutoAdvance) return;
  const myGen = puzzleGen;
  const delay = puzzleAnimations ? 1900 : 1000;
  puzzleAdvanceTimer = setTimeout(() => {
    puzzleAdvanceTimer = null;
    if (!puzzleMode || stormShown) return; // left the trainer while waiting
    if (myGen !== puzzleGen) return; // a newer puzzle/nav superseded this one
    if (!puzzleDone) return; // defensive: only advance from a finished puzzle
    loadNextPuzzle();
  }, delay);
}

function finishPuzzle(outcome, ratingSummary, yourMove, revealedLine) {
  puzzleDone = true;
  $("pz-prompt").hidden = true;
  $("pz-ghosts").hidden = true;
  $("pz-result").hidden = false;

  const solved = outcome !== "failed";
  const clean = solved && outcome !== "solved_after_miss"; // green only when solved with no wrong move
  const isMine = puzzleData.source === "your_games";
  const verdict = $("pz-verdict");
  // Three states, so a correct final attempt never wears the same red as a genuine failure:
  //   green  = solved first try, orange = solved after a miss (still a win!), red = solution shown.
  verdict.className = "pz-verdict " + (!solved ? "bad" : clean ? "ok" : "part");
  let head;
  if (isMine) {
    // Coaching tone: these are the player's own past positions, not pass/fail tactics, and unrated.
    head = solved ? (clean ? "✓ Better than your game move!" : "✓ Solved after a miss") : "Solution shown";
  } else {
    head = solved ? (clean ? "✓ Solved!" : "✓ Solved after a miss") : "Solution shown";
    // The rating may have been applied on the FIRST wrong move (Lichess-style), so the completion
    // itself returns no fresh summary. Fall back to that stored miss summary so a solve-after-miss
    // still shows the rating already moved — otherwise it looks like the miss cost nothing.
    const applied =
      ratingSummary && ratingSummary.rated
        ? ratingSummary
        : puzzleMissRating && puzzleMissRating.rated
        ? puzzleMissRating
        : null;
    if (applied) {
      const sign = applied.delta >= 0 ? "+" : "";
      head += `  ${applied.rating_before} → ${applied.rating_after} (${sign}${applied.delta})`;
      updatePuzzleStats(applied.rating_after, applied.streak);
    } else if (ratingSummary || puzzleMissRating) {
      const su = ratingSummary || puzzleMissRating;
      head += "  (unrated)";
      updatePuzzleStats(su.rating_after, su.streak);
    }
  }
  verdict.textContent = head;

  // Session pips track curated-tactic outcomes only (mistake puzzles are unrated practice).
  if (!isMine) recordPuzzleResult(clean);

  if (isMine) {
    $("pz-theme").innerHTML = "";
    const replay = $("pz-replay");
    replay.hidden = false;
    replay.onclick = (e) => { e.preventDefault(); replayMistake(puzzleData); };
  } else {
    const themes = motifThemes(puzzleData.themes);
    $("pz-theme").innerHTML = themes.length ? "Theme: <b>" + themes.slice(0, 3).join(", ") + "</b>" : "";
    $("pz-replay").hidden = true;
  }

  // Stash for the Explain call.
  puzzleData._outcome = outcome;
  puzzleData._yourMove = yourMove || null;
  $("pz-explain").hidden = !(puzzleConfigCache && puzzleConfigCache.has_llm);
  loadPuzzleStatCard();

  // Let the player walk the solution move-by-move with the step-nav below the board. Curated tactics
  // fetch their forced line on demand; own-game mistakes have no stored line, but the response that
  // finished the puzzle already carries one (the engine's best move on a shown solution, the player's
  // own move on a solve), so we hand it over directly — same step-through, no server line to fetch.
  if (!isMine) {
    startSolutionPlayback({ id: puzzleData.id, solved, animate: false });
  } else if (revealedLine) {
    startSolutionPlayback({ solved, animate: false, line: revealedLine });
  } else {
    clearSolutionPlayback();
  }

  // Flow-state grinding: on a solve, roll straight into the next puzzle after the animation plays
  // (opt-out in Settings). Never on "Show solution" (outcome "failed") — that's a study moment.
  if (solved) scheduleAutoAdvance();
}

// Weakest-theme stats card, from /api/puzzle/state (quiet; hidden when there's nothing to show).
async function loadPuzzleStatCard() {
  const card = $("pz-statcard");
  if (!card) return;
  let st;
  try {
    st = await getJson("/api/puzzle/state");
  } catch (_) {
    return;
  }
  // Daily streak + the discrete rating curve ride on the same state fetch.
  renderDailyStreak(st && st.daily_streak, st && st.best_daily_streak);
  renderRatingCurve(st && st.history);
  // The server already filters to trainable motifs (no metadata tags like master/oneMove) and
  // ranks them worst-first, so the card just renders what it's given.
  const weak = (st && st.weak_themes) || [];
  if (!weak.length) { card.hidden = true; card.innerHTML = ""; return; }
  // Collapsed by default to keep the rail quiet: just a "Work on" toggle. Click reveals the themes
  // (the open/closed choice is remembered).
  const open = lsGet("pzWorkOnOpen") === "1";
  card.innerHTML =
    `<button type="button" class="pz-statcard-toggle" aria-expanded="${open}">` +
      `Work on <span class="pz-statcard-caret">${open ? "▾" : "▸"}</span></button>` +
    `<div class="pz-statcard-body"${open ? "" : " hidden"}>` +
      weak
        .map((x) => `<span class="pz-weak-theme">${x.theme} <b>${Math.round(x.rate * 100)}%</b></span>`)
        .join("") +
    `</div>`;
  card.hidden = false;
  card.querySelector(".pz-statcard-toggle").addEventListener("click", () => {
    const body = card.querySelector(".pz-statcard-body");
    const nowOpen = body.hidden; // about to open
    body.hidden = !nowOpen;
    card.querySelector(".pz-statcard-caret").textContent = nowOpen ? "▾" : "▸";
    card.querySelector(".pz-statcard-toggle").setAttribute("aria-expanded", String(nowOpen));
    lsSet("pzWorkOnOpen", nowOpen ? "1" : "0");
  });
}

// "Show solution": reveal + play out the remaining solution line, then end the puzzle.
async function puzzleShowSolution() {
  if (!puzzleData || puzzleDone || puzzleBusy) return;
  const myGen = puzzleGen;
  puzzleBusy = true;
  renderPuzzleBoard(false);
  let res;
  try {
    res = await postJson("/api/puzzle/giveup", { id: puzzleData.id });
  } catch (_) {
    if (myGen !== puzzleGen) return;
    puzzleBusy = false;
    renderPuzzleBoard(true);
    return;
  }
  if (myGen !== puzzleGen) return;
  const line = (res && res.solution_uci) || [];
  // Play the solution out move by move so the user sees the idea.
  for (const uci of line) {
    chess.move({ from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci.slice(4) || undefined });
    puzzleLastMove = [uci.slice(0, 2), uci.slice(2, 4)];
    renderPuzzleBoard(false);
    await sleep(480);
    if (myGen !== puzzleGen) return;
  }
  puzzleBusy = false;
  // Own-game puzzles have no stored line on the server, but the giveup response carries the
  // revealed move — use it so the step-through still works (curated ones fetch their own line).
  const revealedLine =
    puzzleData.source === "your_games" && line.length
      ? { base: puzzleData.solve_fen, ucis: line, sans: (res && res.solution_san) || [] }
      : null;
  finishPuzzle("failed", null, null, revealedLine);
}

async function puzzleExplain() {
  cancelAutoAdvance(); // the user wants to study this one — don't yank them to the next puzzle
  const btn = $("pz-explain");
  const out = $("pz-explain-out");
  btn.disabled = true;
  out.hidden = false;
  out.innerHTML = '<p class="muted">Analyzing the position…</p>';
  let res;
  try {
    res = await postJson("/api/puzzle/explain", {
      id: puzzleData.id,
      outcome: puzzleData._outcome,
      your_move: puzzleData._yourMove,
    });
  } catch (_) {
    out.innerHTML = '<p class="muted">Explanation failed — try again.</p>';
    btn.disabled = false;
    return;
  }
  if (res.error) {
    out.innerHTML = renderMarkdown(res.error);
  } else {
    out.innerHTML = renderMarkdown(res.answer || "");
    // Reveal the follow-up chat, threaded onto this explanation so questions have its context.
    puzzleChatSession = res.session_id || null;
    puzzleChatFen = res.chat_fen || puzzleData.solve_fen || puzzleData.fen || null;
    $("pz-chat").hidden = false;
  }
  btn.disabled = false;
}

async function puzzleHint() {
  if (!puzzleData || puzzleDone) return;
  let res;
  try {
    res = await postJson("/api/puzzle/hint", { id: puzzleData.id });
  } catch (_) {
    return;
  }
  if (res && res.from_square) {
    puzzleShapes = [{ orig: res.from_square, brush: "blue" }];
    drawArrows();
    pzStatus("Hint: move the piece on " + res.from_square + " (this attempt is now unrated).");
  }
}

// Reflect the current source in the segmented control + show difficulty/weakness only for tactics.
function syncSourceUI() {
  const mine = puzzleSource === "your_games";
  $("pz-src-tactics").classList.toggle("active", !mine);
  $("pz-src-mine").classList.toggle("active", mine);
  $("pz-controls").style.display = mine ? "none" : "";
}

function setPuzzleSource(src) {
  if (src === puzzleSource) return;
  if (src === "your_games" && !(puzzleConfigCache && puzzleConfigCache.has_engine)) return;
  puzzleSource = src;
  lsSet(PZ_SOURCE_KEY, src); // remember the sub-tab across reloads + full app restarts
  syncSourceUI();
  loadNextPuzzle();
}

function setPuzzleDifficulty(which) {
  puzzleDifficulty = puzzleDifficulty === which ? null : which; // click again to clear
  $("pz-easier").classList.toggle("active", puzzleDifficulty === "easier");
  $("pz-harder").classList.toggle("active", puzzleDifficulty === "harder");
  loadNextPuzzle();
}

function cycleError(direction) {
  if (!mistakes.length) return;
  const from = reviewedMoveNode();
  const order = direction === 1 ? mistakes : [...mistakes].reverse();
  const found = order.find((m) => direction * (m.node_index - from) > 0) || order[0];
  selectMistake(mistakes.indexOf(found));
}

function init() {
  // On small screens the Games panel is a drawer that overlays the board, so start it closed.
  closeHistoryDrawer();
  ground = Chessground($("board"), {
    fen: chess.fen(),
    orientation: orient,
    movable: { free: false, color: "white", dests: computeDests(), showDests: true },
    events: { move: onUserMove },
    drawable: { enabled: true },
  });
  // Add a neutral grey brush for the "move you played" arrow (it marks what you did, not a
  // judgement, so grey reads more intuitively than blue). Keeps all default brushes intact.
  ground.state.drawable.brushes.grey = {
    key: "grey",
    color: "#7c7c7c",
    opacity: 0.9,
    lineWidth: 10,
  };

  initBoardSize(ground);

  $("back").addEventListener("click", stepBack);
  $("fwd").addEventListener("click", stepForward);
  $("prev-mistake").onclick = () => cycleError(-1);
  $("next-mistake").onclick = () => cycleError(1);
  $("first-move").onclick = () => gotoNode(0);
  $("last-move").onclick = () => gotoNode(timeline.length - 1);
  $("board-flip").onclick = flipBoard;
  $("library-sync").onclick = () => refreshLibrary(true);
  $("recheck").onclick = () => { if (currentPgn) openGame(currentPgn, player, "pgn", false); };
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && appMode) refreshLibrary();
  });
  setInterval(() => { if (appMode && !document.hidden) refreshLibrary(); }, 120000);
  $("game-search").oninput = () => {
    historyCount = HISTORY_PAGE;
    renderMyGames();
    $("history-list").scrollTop = 0;
  };
  $("graph").addEventListener("pointermove", (event) => {
    const rect = $("graph").getBoundingClientRect();
    const frac = clamp((event.clientX - rect.left) / rect.width, 0, 1);
    const i = Math.round(frac * (timeline.length - 1));
    if (!timeline[i]) return;
    const tip = $("graph-tip");
    tip.textContent = nodeLabel(i) + " · " + evaluation(timeline[i]);
    tip.hidden = false;
    tip.style.left = clamp(frac * rect.width, tip.offsetWidth / 2, rect.width - tip.offsetWidth / 2) + "px";
  });
  $("graph").onpointerleave = () => { $("graph-tip").hidden = true; };
  document.querySelectorAll("[data-panel-view]").forEach((tab) => {
    tab.onclick = () => {
      document.querySelectorAll("[data-panel-view]").forEach((item) => {
        item.setAttribute("aria-pressed", String(item === tab));
        $("view-" + item.dataset.panelView).hidden = item !== tab;
      });
      document.querySelector(".panel-scroll").scrollTop = 0;
      if (tab.dataset.panelView === "moves") highlightCurrentMove();
      if (tab.dataset.panelView === "coach" && !isPhone()) $("chat-input").focus();
    };
  });
  $("reset").addEventListener("click", returnToReview);
  $("review-retry").onclick = () => { if (currentPgn) openGame(currentPgn, player); };
  $("flip-review").addEventListener("click", reviewOtherSide);
  $("best-toggle").addEventListener("change", (e) => {
    bestArrowOn = e.target.checked;
    refreshBestMoves(); // starts the live search when on, clears arrows when off
  });
  $("threat-toggle").addEventListener("change", (e) => {
    threatArrowOn = e.target.checked;
    refreshBestMoves();
  });
  // Crossing the phone breakpoint (rotating a tablet, resizing a window) swaps layouts.
  PHONE_MQ.addEventListener("change", () => {
    renderMoveBadge();
    highlightCurrentMove();
  });
  $("graph").addEventListener("click", onGraphClick);
  $("movelist-expand").addEventListener("click", toggleMoveList);
  $("coach-ai-btn").addEventListener("click", () => fetchCoachAI());
  $("coach-toggle").addEventListener("click", () => {
    quickSummaryUserExpanded = !quickSummaryUserExpanded;
    syncQuickSummary();
  });
  $("chat-form").addEventListener("submit", sendChat);

  // Games panel: collapse toggle, mode slider, lichess lookup.
  $("history-toggle").addEventListener("click", toggleHistory);
  $("history-collapse").addEventListener("click", toggleHistory);
  $("mode-normal").addEventListener("click", () => setMode("normal"));
  $("mode-lichess").addEventListener("click", () => setMode("lichess"));
  $("mode-chesscom").addEventListener("click", () => setMode("chesscom"));
  $("mode-paste").addEventListener("click", () => setMode("paste"));
  // Paste-PGN: analyze any PGN (e.g. Chess.com), single or multi-game, without the Lichess fetch.
  $("paste-upload").addEventListener("click", () => $("paste-file").click());
  $("paste-file").addEventListener("change", (e) => {
    const file = e.target.files && e.target.files[0];
    loadPgnFile(file, false); // picker just loads into the textarea; user presses Analyze
    e.target.value = ""; // allow re-selecting the same file later
  });
  initPgnDrop(); // drag a .pgn onto the Games panel to load + analyze it
  $("paste-pgn").addEventListener("input", updatePasteHint);
  $("paste-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const pgn = $("paste-pgn").value.trim();
    if (!pgn) {
      $("history-status").textContent = "Paste or upload a PGN first.";
      return;
    }
    startPasteAnalysis(pgn, $("paste-side").value || "auto", ($("paste-username").value || "").trim());
  });
  $("lichess-form").addEventListener("submit", (e) => {
    e.preventDefault();
    lichessCount = LICHESS_PAGE; // a new lookup starts fresh
    loadLichess($("lichess-user").value.trim());
  });
  $("chesscom-form").addEventListener("submit", (e) => {
    e.preventDefault();
    noteChesscomRefresh();
    chesscomCount = LICHESS_PAGE;
    loadChesscom($("chesscom-user").value.trim());
  });
  // Manual "Sync new games": fetch + analyze anything history hasn't seen for the configured user.
  $("chesscom-sync").addEventListener("click", () => {
    if (!chesscomUsername) {
      $("history-status").textContent = "Set your chess.com username in ⚙ Settings first.";
      return;
    }
    noteChesscomRefresh();
    $("chesscom-user").value = chesscomUsername;
    loadSource("chesscom", chesscomUsername, true);
  });
  // Hint shortcut: jump straight to the Paste PGN tab.
  $("chesscom-hint-paste").addEventListener("click", () => setMode("paste"));
  // "Set as my account": make the looked-up Lichess handle your unified identity.
  $("set-as-me").addEventListener("click", async () => {
    const u = ($("lichess-user").value.trim() || lichessUser || "").trim();
    if (!u) return;
    await saveUsername(u);
    lastSync = 0; // a newly linked account shouldn't wait for the next round
    await refreshLibrary();
    reflectSetAsMe((u || "").toLowerCase());
    loadHistory(undefined, { resetPaging: true }); // "My games" now resolves to this account
  });
  // First-run prompt (no configured account): two fields, fill in either. Save both, then sync +
  // open the user's latest game (chess.com sync first, else the Lichess/chess.com autoload).
  $("firstrun-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const lichess = $("firstrun-user").value.trim();
    const chesscom = $("firstrun-chesscom-user").value.trim();
    if (!lichess && !chesscom) return;
    await saveIdentity(lichess, chesscom);
    $("firstrun").hidden = true;
    maybeAutoload();
  });
  // Puzzle mode: top-level Analyze/Puzzles switch + the rail controls.
  $("mode-analyze").addEventListener("click", () => setPuzzleMode(false));
  $("mode-puzzles").addEventListener("click", () => setPuzzleMode(true));
  $("pz-next").addEventListener("click", () => (inStormReview ? closeStormReview() : loadNextPuzzle()));
  $("pz-skip").addEventListener("click", () => loadNextPuzzle());
  $("pz-prev").addEventListener("click", restorePrevPuzzle);
  $("pz-hint").addEventListener("click", puzzleHint);
  $("pz-solution").addEventListener("click", puzzleShowSolution);
  $("pz-explain").addEventListener("click", puzzleExplain);
  $("pz-chat-form").addEventListener("submit", sendPuzzleChat);
  $("pz-src-tactics").addEventListener("click", () => setPuzzleSource("lichess"));
  $("pz-src-mine").addEventListener("click", () => setPuzzleSource("your_games"));
  $("pz-weakness").addEventListener("change", (e) => { puzzleWeakness = e.target.checked; loadNextPuzzle(); });
  $("pz-easier").addEventListener("click", () => setPuzzleDifficulty("easier"));
  $("pz-harder").addEventListener("click", () => setPuzzleDifficulty("harder"));
  $("pz-mode-solve").addEventListener("click", () => setStormMode(false));
  $("pz-mode-storm").addEventListener("click", () => setStormMode(true));
  $("pz-storm-start").addEventListener("click", startStorm);
  $("pz-storm-summary-btn").addEventListener("click", summarizeStormRun);
  $("pz-review-prev").addEventListener("click", () => solutionStep(-1));
  $("pz-review-next").addEventListener("click", () => solutionStep(1));

  initInsights();
  initPhone();
  initSettings({ puzzlesOpen: () => puzzleMode, onSaved: onSettingsSaved });
  window.addEventListener("keydown", (e) => {
    // Escape blurs the chat box (or any field) so board hotkeys work again.
    if (e.key === "Escape" && (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA")) {
      e.target.blur();
      return;
    }
    if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
    if (e.target.tagName === "SELECT" || !$("settings").hidden) return;
    if (e.key === "Escape" && historyIsDrawer()) closeHistoryDrawer();
    if (e.key === " " && ["BUTTON", "SUMMARY"].includes(e.target.tagName)) return;

    if (solutionPlay) {
      // Scrub the solution with the arrow keys, mirroring the ‹ › buttons (Storm review + Solve).
      if (e.key === "ArrowLeft") { e.preventDefault(); solutionStep(-1); return; }
      if (e.key === "ArrowRight") { e.preventDefault(); solutionStep(1); return; }
    }
    if (puzzleMode) return; // puzzle mode has no game-navigation hotkeys
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      stepBack();
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      stepForward();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      gotoNode(0); // jump to the start of the game (Lichess: ↑)
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      gotoNode(timeline.length - 1); // jump to the end of the game (Lichess: ↓)
    } else if (e.key === " ") {
      e.preventDefault();
      stepForward(); // space = next move (Lichess)
    } else if (e.key === "f" || e.key === "F") {
      e.preventDefault();
      flipBoard(); // f = flip board (Lichess)
    } else if (e.key === "l" || e.key === "L") {
      e.preventDefault();
      toggleBestArrows(); // l = toggle best-move arrows (Lichess: local engine)
    } else if (e.key === "t" || e.key === "T") {
      e.preventDefault();
      toggleThreatArrows(); // t = toggle threat arrows
    } else if (e.key === "n" || e.key === "N") {
      e.preventDefault();
      cycleError(1);
    } else if (e.key === "p" || e.key === "P") {
      e.preventDefault();
      cycleError(-1);
    }
  });

  loadAll();
  loadHistory(); // populate the games panel regardless of whether a game is loaded
}

init();
