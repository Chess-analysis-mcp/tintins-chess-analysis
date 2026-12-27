// The numbers around a puzzle: rating, streaks, recent results and the themes to work on.
import { getJson } from "./api.js";
import { $, recall, remember } from "./util.js";

let streak = 0; // clean solves in a row, from the server
let results = []; // whether each puzzle finished in this tab was solved without a miss
let curveOpen = false;

export function initPuzzleStats({ your_rating, streak, daily_streak, best_daily_streak }) {
  try {
    results = JSON.parse(sessionStorage.getItem("pzResults") || "[]"); // a reload keeps them
  } catch (_) {}
  showRating(your_rating, streak);
  renderDailyStreak(daily_streak, best_daily_streak);
}

export function showRating(rating, newStreak = streak) {
  $("pz-rating").textContent = "Puzzle · " + rating;
  streak = newStreak;
  renderResults();
}

export function addResult(clean) {
  results = [...results, clean].slice(-20);
  try {
    sessionStorage.setItem("pzResults", JSON.stringify(results));
  } catch (_) {}
  renderResults();
}

// Green and red pips for the last five results, and the streak.
function renderResults() {
  $("pz-streak").innerHTML =
    results.slice(-5).map((ok) => `<span class="pz-pip ${ok ? "ok" : "bad"}"></span>`).join("") +
    (streak ? `<span class="pz-streak-n">streak ${streak}</span>` : "");
}

// The days in a row with practice, brighter from the second day.
function renderDailyStreak(days = 0, best = 0) {
  const el = $("pz-daily");
  const inDays = `${days} day${days === 1 ? "" : "s"}`;
  el.hidden = days < 1;
  el.classList.toggle("hot", days >= 2);
  el.innerHTML = `🔥 <b>${days}</b>&nbsp;day${days === 1 ? "" : "s"}`;
  el.title = `Practised ${inDays} in a row` + (best > days ? ` · best ${best}` : "");
}

export async function refreshStats() {
  const stats = await getJson("/api/puzzle/state").catch(() => null);
  if (!stats) return;
  renderDailyStreak(stats.daily_streak, stats.best_daily_streak);
  renderRatingCurve(stats.history || []);
  renderWeakThemes(stats.weak_themes || []);
}

// "Rating 1534", which opens to a line of the recent rated attempts.
function renderRatingCurve(history) {
  const el = $("pz-progress");
  const pts = history.filter((h) => h.rated && typeof h.rating_after === "number").map((h) => h.rating_after);
  el.hidden = pts.length < 2;
  if (el.hidden) return;
  const win = pts.slice(-24); // keep it compact
  const min = Math.min(...win), max = Math.max(...win);
  const span = Math.max(1, max - min);
  const net = Math.round(win[win.length - 1] - win[0]);
  const netCls = net > 0 ? "up" : net < 0 ? "down" : "flat";
  const netStr = (net > 0 ? "+" : "") + net;

  // White trend line (+ faint fill under it) over a dark panel, like the win graph.
  const W = 260, H = 48, PAD = 4;
  const xAt = (i) => (i / (win.length - 1)) * W;
  const yAt = (r) => H - PAD - ((r - min) / span) * (H - 2 * PAD);
  const line = win.map((r, i) => `${xAt(i).toFixed(1)},${yAt(r).toFixed(1)}`).join(" L");
  el.innerHTML =
    `<button type="button" class="pz-progress-head">` +
    `<span class="pz-progress-title">Rating <b>${Math.round(win[win.length - 1])}</b></span>` +
    `<span class="pz-progress-caret">▸</span></button>` +
    `<div class="pz-progress-body">` +
    `<div class="pz-progress-sub"><span class="pz-progress-net ${netCls}">${netStr} · last ${win.length}</span></div>` +
    `<svg class="pz-curve" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">` +
    `<rect x="0" y="0" width="${W}" height="${H}" fill="#121418"/>` +
    `<path d="M0,${H} L${line} L${W},${H} Z" fill="rgba(236,234,228,0.12)"/>` +
    `<path d="M${line}" fill="none" stroke="#e8e6e3" stroke-width="1.5" vector-effect="non-scaling-stroke"/>` +
    `</svg></div>`;
  const head = el.querySelector(".pz-progress-head");
  const toggle = (open) => {
    curveOpen = open;
    el.classList.toggle("open", open);
    head.setAttribute("aria-expanded", open);
  };
  toggle(curveOpen);
  head.onclick = () => toggle(!curveOpen);
}

// "Work on", which opens to the weakest themes. The server picks them, worst first.
function renderWeakThemes(weak) {
  const card = $("pz-statcard");
  card.hidden = !weak.length;
  card.innerHTML =
    `<button type="button" class="pz-statcard-toggle">Work on <span class="pz-statcard-caret"></span></button>` +
    `<div class="pz-statcard-body">` +
    weak.map((x) => `<span class="pz-weak-theme">${x.theme} <b>${Math.round(x.rate * 100)}%</b></span>`).join("") +
    `</div>`;
  const [head, body] = card.children;
  const toggle = (open) => {
    body.hidden = !open;
    head.setAttribute("aria-expanded", open);
    head.querySelector(".pz-statcard-caret").textContent = open ? "▾" : "▸";
  };
  toggle(recall("pzWorkOnOpen") === "1");
  head.onclick = () => {
    toggle(body.hidden);
    remember("pzWorkOnOpen", body.hidden ? "0" : "1");
  };
}
