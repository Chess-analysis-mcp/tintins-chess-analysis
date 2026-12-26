// The Games panel: My games, browsing Lichess and Chess.com, pasting and uploading, and the user's
// accounts on those sites, which sync and "open my latest game" use.
import { getJson, postJson } from "./api.js";
import { initInsights, loadInsights, showInsights } from "./insights.js";
import { initOpenGame, openGame, requestGame, requests } from "./open-game.js";
import { countGames } from "./pgn.js";
import { appMode, autoSync, historyEnabled, settingsLoaded, syncMax } from "./preferences.js";
import { game, onScreen } from "./review-screen.js";
import { historyCard } from "./review.js";
import { $, asButton, escapeHtml } from "./util.js";

const SITE_PAGE = 5; // games listed at first, and added by "Load more"
const HISTORY_PAGE = 10; // the same for My games
const SITES = { // `user` is the linked account, `shown` the name last looked up, `count` how many games to list
  lichess: { name: "Lichess", inText: "Lichess", user: "", shown: "", count: SITE_PAGE },
  chesscom: { name: "Chess.com", inText: "chess.com", user: "", shown: "", count: SITE_PAGE },
};
const SOURCES = { lichess: "Lichess", chesscom: "Chess.com", pgn: "PGN" };
const TABS = ["normal", "lichess", "chesscom", "paste"];

let tab = "normal";
let myGames = []; // every row of the last /api/history reply
let myGamesCount = HISTORY_PAGE; // how many of them are shown
let myGamesShown = ""; // that reply, to skip pointless redrawing
let myGamesRequest = 0; // these two go up with every request, so that late replies are dropped
let siteRequest = 0;
let libraryPoll = null; // looks again while games wait for their review
let lastSync = 0;
let syncing = null;
let chesscomLookups = []; // when the user recently looked for new Chess.com games

const say = (text) => { $("history-status").textContent = text; };
const added = (count) => `Saved ${count} new game${count === 1 ? "" : "s"}`;
const sameName = (a, b) => !!a && !!b && a.toLowerCase() === b.toLowerCase();
const sideOf = (row, name) => (sameName(row.white, name) ? "white" : sameName(row.black, name) ? "black" : "auto");

// --- the user's accounts -----------------------------------------------------------------------------

// Which accounts are the user's, from the server's settings. A site left out keeps its account.
export function useAccounts(accounts) {
  for (const [key, site] of Object.entries(SITES)) {
    if (accounts[key] === undefined) continue;
    site.user = (accounts[key] || "").trim();
    $(`${key}-user`).placeholder = site.user || `${site.inText.toLowerCase()} username`;
  }
}

async function linkAccounts({ lichess, chesscom }) {
  useAccounts({ lichess, chesscom });
  await postJson("/api/settings", { username: lichess, chesscom_username: chesscom }).catch(() => {});
}

export const hasAccount = () => !!(SITES.lichess.user || SITES.chesscom.user);

export function askForAccount() {
  $("firstrun").hidden = false;
  $("firstrun-user").focus();
}

// Open the user's most recent game, unless they open one themselves first or go to the puzzles.
export async function openLatestGame() {
  const before = requests;
  const overtaken = () => requests !== before || !onScreen;
  await refreshLibrary();
  if (overtaken()) return;
  const saved = myGames.find((row) => row.pgn &&
    Object.values(SITES).some((site) => sideOf(row, site.user) !== "auto"));
  if (saved) return openGame(saved.pgn, saved.reviewed_side, { source: saved.source });
  const tell = (text) => { $("game-meta").textContent = text; };
  if (!autoSync) return tell("Open Games to choose a review or sync your account.");

  const key = SITES.lichess.user ? "lichess" : "chesscom";
  const { name, inText, user } = SITES[key];
  tell(`Loading ${user}'s most recent ${inText} game…`);
  const { error, games } = await siteGames(key, user, 1).catch(() => (
    { error: `Could not reach ${name} — pick a game from the Games panel.` }));
  if (overtaken()) return;
  if (!games?.length) return tell(error || `No ${inText} games found for ${user} — pick one from the Games panel.`);
  openGame(games[0].pgn, sideOf(games[0], user), { source: key });
}

// --- sync: saving the user's own new games, which the server then reviews ----------------------------

async function syncSite(key, count) {
  const result = await postJson("/api/sync/" + key, { max: count });
  if (result.error) throw new Error(result.error);
  if (key === "chesscom" && result.new_games) clearSlowHint();
  return result;
}

// Look for new games on every linked site. By itself (not `manual`) at most every 30 seconds, and only
// if the user wants that. Never changes the open game.
export async function refreshLibrary(manual = false) {
  await settingsLoaded;
  if (syncing) return syncing;
  if (!historyEnabled || (!manual && Date.now() - lastSync < 30000)) return;
  const linked = autoSync || manual ? Object.keys(SITES).filter((key) => SITES[key].user) : [];
  if (!linked.length) {
    if (manual) say("Link an account in Settings to use Sync.");
    return;
  }
  lastSync = Date.now();
  $("library-sync").disabled = true;
  syncing = (async () => {
    const results = await Promise.allSettled(linked.map((key) => syncSite(key, syncMax)));
    const errors = results.filter((r) => r.reason).map((r) => r.reason.message);
    const count = results.reduce((sum, r) => sum + (r.value?.new_games || 0), 0);
    await loadMyGames(errors.join(" ") || (count ? added(count) + "." : manual ? "Up to date." : ""));
  })();
  try {
    await syncing;
  } finally {
    syncing = null;
    $("library-sync").disabled = false;
  }
}

// --- My games ----------------------------------------------------------------------------------------

export function refreshMyGames() {
  if (tab === "normal") loadMyGames();
}

// Keeps the user's place in the list, unless `fromTop`. `polling`: only draw what changed.
async function loadMyGames(message, { fromTop = false, polling = false } = {}) {
  const request = ++myGamesRequest;
  const data = await getJson("/api/history").catch(() => null);
  if (request !== myGamesRequest) return;
  clearTimeout(libraryPoll);
  if (data ? data.pending : polling) libraryPoll = setTimeout(() => loadMyGames("", { polling: true }), 3000);
  if (!data) {
    if (tab === "normal") say("Could not load history.");
    myGamesShown = ""; // redraw, and clear this message, once it works again
    return;
  }
  const reply = JSON.stringify(data);
  if (polling && reply === myGamesShown) return;
  myGamesShown = reply;
  myGames = data.games;
  if (fromTop) {
    myGamesCount = HISTORY_PAGE;
    $("history-list").scrollTop = 0;
  }
  if (tab === "normal") {
    say(message || (data.pending ? `${data.pending} awaiting analysis` : myGames.length ? "" : "No saved games yet."));
    renderMyGames();
  }
  loadInsights();
}

function renderMyGames() {
  const list = $("history-list");
  const scroll = list.scrollTop; // redrawing loses the place and the focus
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset.game : null;
  const query = $("game-search").value.trim().toLowerCase();
  const games = myGames.filter((g) =>
    [g.white, g.black, g.opening, g.speed, g.date, SOURCES[g.source]].join(" ").toLowerCase().includes(query));
  $("history-count").textContent = games.length;
  if (query) say(games.length ? "" : "No matching games.");
  else if ($("history-status").textContent === "No matching games.") say("");
  list.replaceChildren(...games.slice(0, myGamesCount).map(myGameRow));
  if (games.length > myGamesCount) {
    list.appendChild(moreRow(`Show more (${games.length - myGamesCount})`, () => {
      myGamesCount += HISTORY_PAGE;
      renderMyGames();
    }));
  }
  if (focused) [...list.children].find((row) => row.dataset.game === focused)?.focus({ preventScroll: true });
  list.scrollTop = scroll;
}

const RESULTS = { win: "Won", loss: "Lost", draw: "Drew" };

function myGameRow(g) {
  const row = gameRow(g, g.reviewed_side, g.source, historyCard(g));
  row.dataset.game = g.library_id || g.game_id;
  if (RESULTS[g.player_result]) row.classList.add(g.player_result);
  row.classList.toggle("mine", !!g.is_me); // not a game reviewed for someone else
  row.classList.toggle("selected", !!g.pgn && g.pgn === game?.pgn);
  const opponent = (g.reviewed_side === "white" ? g.black : g.white) || "?";
  row.title = g.pgn
    ? [`${RESULTS[g.player_result] || "vs"} ${opponent}`, g.played_at, g.opening].filter(Boolean).join(" · ")
    : "Can't reopen — this game was analyzed before PGNs were stored. Re-analyze it from Lichess.";
  return row;
}

// --- browsing a site ---------------------------------------------------------------------------------

const siteGames = (key, username, max) => getJson(`/api/${key}/games?${new URLSearchParams({ username, max })}`);

// List the games of the name last looked up, or else of the user. This saves nothing, except with
// `sync`, for the user's own games.
async function listSiteGames(key, sync = false) {
  const request = ++siteRequest;
  const site = SITES[key];
  $("history-list").replaceChildren();
  await settingsLoaded;
  if (request !== siteRequest) return;
  const who = site.shown || site.user;
  if (!who) {
    say(`Enter a ${site.name} username to browse games.`);
    if (key === "lichess") reflectSetAsMe();
    return;
  }
  say(`Fetching from ${site.name}…`);
  const saving = sync && historyEnabled;
  let data;
  try {
    data = saving ? await syncSite(key, Math.max(site.count, syncMax)) : await siteGames(key, who, site.count);
    if (saving) await loadMyGames();
  } catch (e) {
    data = { error: e.message || `Could not reach ${site.name}.` };
  }
  if (request !== siteRequest) return;
  if (data.error) return say(data.error);
  if (key === "lichess") reflectSetAsMe(who);
  $("history-list").replaceChildren(...data.games.slice(0, site.count).map((g) => siteGameRow(g, key, who)));
  say(!data.games.length ? "No games found." : !saving ? "Open a game to review it."
    : data.new_games ? `${added(data.new_games)} in My games.` : "Saved in My games.");
  if (data.games.length >= site.count) {
    $("history-list").appendChild(moreRow("Load more", () => {
      site.count += SITE_PAGE;
      listSiteGames(key);
    }));
  }
}

function siteGameRow(g, key, who) {
  const row = gameRow(g, sideOf(g, who), key,
    `<div class="h-title"><span>${escapeHtml(`${g.white || "?"} vs ${g.black || "?"}`)}</span></div>` +
    `<div class="h-sub">${escapeHtml(`${g.date || ""} · ${g.opening || "—"} · ${g.speed} · ${g.result || ""}`)}</div>` +
    `<small class="source-badge ${key}">${SITES[key].name}${g.state ? " · Saved" : ""}</small>`);
  if (!g.pgn) row.title = "No PGN available for this game.";
  return row;
}

function lookUp(key) {
  SITES[key].shown = $(`${key}-user`).value.trim();
  SITES[key].count = SITE_PAGE;
  listSiteGames(key);
}

// "Set as my account" exists for Lichess only.
function reflectSetAsMe(who) {
  const mine = sameName(SITES.lichess.user, who);
  $("set-as-me").disabled = mine;
  $("set-as-me").textContent = mine ? "✓ This is your account" : "Set as my account";
}

async function setAsMe() {
  await settingsLoaded; // or the reply would undo this
  const lichess = $("lichess-user").value.trim() || SITES.lichess.shown;
  if (!lichess) return;
  await linkAccounts({ lichess });
  lastSync = 0; // the new account doesn't wait for its turn
  await refreshLibrary();
  reflectSetAsMe(lichess);
  loadMyGames("", { fromTop: true });
}

async function syncChesscom() {
  await settingsLoaded;
  const { user } = SITES.chesscom;
  if (!user) return say("Set your chess.com username in ⚙ Settings first.");
  noteChesscomLookup();
  $("chesscom-user").value = SITES.chesscom.shown = user;
  listSiteGames("chesscom", true);
}

// Chess.com takes a while to publish a game. Someone who keeps looking for one is told what else they
// can do.
function noteChesscomLookup() {
  chesscomLookups = [...chesscomLookups.filter((time) => Date.now() - time <= 20000), Date.now()];
  if (chesscomLookups.length >= 3) $("chesscom-hint").hidden = false;
}

function clearSlowHint() {
  chesscomLookups = [];
  $("chesscom-hint").hidden = true;
}

// --- rows, in either list ----------------------------------------------------------------------------

function gameRow(g, side, source, html) {
  const row = document.createElement("li");
  row.innerHTML = html;
  if (g.pgn) asButton(row, () => openGame(g.pgn, side, { source }));
  else row.className = "disabled";
  return row;
}

function moreRow(text, action) {
  const row = document.createElement("li");
  row.className = "load-more";
  row.textContent = text;
  asButton(row, action);
  return row;
}

// --- pasting and uploading ---------------------------------------------------------------------------

function updatePasteHint() {
  if (tab !== "paste") return;
  const pgn = $("paste-pgn").value.trim();
  const count = countGames(pgn);
  say(!pgn ? "Paste or upload a PGN (one or many games), then Analyze."
    : count > 1 ? `${count} games detected — all will be analyzed into My games.` : "1 game ready to analyze.");
}

function analyzePasted(nothing) {
  const pgn = $("paste-pgn").value.trim();
  if (!pgn) return say(nothing);
  $("firstrun").hidden = true; // a file can be dropped behind it
  say("");
  const side = $("paste-side").value;
  if (countGames(pgn) > 1) openUpload(pgn, side, $("paste-username").value.trim());
  else openGame(pgn, side);
}

// A file with several games: the server opens the first and reviews the others in the background.
async function openUpload(pgn, player, username) {
  const upload = requestGame("/api/analyze-batch", { pgn, player, username });
  const request = requests;
  const reply = await upload.catch(() => ({ error: "Could not start analysis." }));
  if (!reply.first_pgn) return say(reply.error || "No valid games found in that PGN.");
  if (request !== requests) return refreshMyGames(); // the user went on to another game
  openGame(reply.first_pgn, reply.first_side, { started: reply });
  showTab("normal");
  loadMyGames();
}

// Put a file's text in the Paste tab, where the user can still pick a side, or `analyze` it at once.
function loadPgnFile(file, analyze) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    pickTab("paste");
    $("paste-pgn").value = reader.result;
    updatePasteHint();
    if (analyze) analyzePasted("That file had no PGN text.");
  };
  reader.onerror = () => say("Could not read that file.");
  reader.readAsText(file);
}

// A .pgn file can be dropped anywhere on the panel, whatever tab is open.
function initPgnDrop() {
  const panel = $("history-col");
  const hasFiles = (event) => [...(event.dataTransfer?.types || [])].includes("Files"); // not selected text
  let depth = 0; // dragenter and dragleave also fire for everything inside the panel
  const setDepth = (value) => {
    depth = Math.max(0, value);
    panel.classList.toggle("drag-over", depth > 0);
  };
  panel.addEventListener("dragenter", (event) => { if (hasFiles(event)) setDepth(depth + 1); });
  panel.addEventListener("dragleave", (event) => { if (hasFiles(event)) setDepth(depth - 1); });
  panel.addEventListener("dragover", (event) => { if (hasFiles(event)) event.dataTransfer.dropEffect = "copy"; });
  panel.addEventListener("drop", (event) => {
    if (!hasFiles(event)) return;
    setDepth(0);
    // By name: many programs set no file type.
    const file = [...event.dataTransfer.files].find((f) => /\.(pgn|txt)$/i.test(f.name));
    if (file) return loadPgnFile(file, true);
    pickTab("paste");
    say("Drop a .pgn file to analyze it.");
  });
  // Anywhere on the page, a dropped file must not replace the page.
  for (const type of ["dragenter", "dragover", "drop"]) {
    document.addEventListener(type, (event) => { if (hasFiles(event)) event.preventDefault(); });
  }
}

// --- the panel itself --------------------------------------------------------------------------------

function showTab(name) {
  tab = name;
  siteRequest++; // a list still on its way belongs to the previous tab
  for (const other of TABS) $("mode-" + other).classList.toggle("active", other === name);
  for (const form of ["lichess", "chesscom", "paste"]) $(form + "-form").style.display = form === name ? "flex" : "none";
  for (const id of ["library-sync", "game-search", "history-count"]) $(id).hidden = name !== "normal";
  $("history-list").style.display = name === "paste" ? "none" : "";
  showInsights(false);
  clearSlowHint();
}

function pickTab(name) {
  showTab(name);
  if (name === "paste") updatePasteHint();
  else if (name !== "normal") lookUp(name);
  else {
    loadMyGames();
    refreshLibrary();
  }
}

// Up to this width the panel is a drawer over the board (see the stylesheets), closed until asked for.
const isDrawer = () => window.innerWidth <= 1400;

export function closeGamesDrawer() {
  if (isDrawer()) document.body.classList.add("history-hidden");
}

function togglePanel() {
  const hidden = document.body.classList.toggle("history-hidden");
  if (!hidden && tab === "normal") refreshLibrary();
}

export function initGamesPanel() {
  closeGamesDrawer();
  let wasDrawer = isDrawer();
  window.addEventListener("resize", () => {
    if (isDrawer() === wasDrawer) return;
    wasDrawer = !wasDrawer;
    document.body.classList.toggle("history-hidden", wasDrawer);
  });
  $("history-toggle").onclick = $("history-collapse").onclick = togglePanel;
  for (const name of TABS) $("mode-" + name).onclick = () => pickTab(name);

  $("library-sync").onclick = () => refreshLibrary(true);
  const refresh = () => { if (appMode && !document.hidden) refreshLibrary(); };
  document.addEventListener("visibilitychange", refresh);
  setInterval(refresh, 120000);
  $("game-search").oninput = () => {
    myGamesCount = HISTORY_PAGE;
    renderMyGames();
    $("history-list").scrollTop = 0;
  };

  const onSubmit = (form, action) => {
    $(form).onsubmit = (event) => {
      event.preventDefault();
      action();
    };
  };
  onSubmit("lichess-form", () => lookUp("lichess"));
  onSubmit("chesscom-form", () => {
    noteChesscomLookup();
    lookUp("chesscom");
  });
  $("set-as-me").onclick = setAsMe;
  $("chesscom-sync").onclick = syncChesscom;
  $("chesscom-hint-paste").onclick = () => pickTab("paste");
  onSubmit("firstrun-form", async () => {
    const [lichess, chesscom] = ["firstrun-user", "firstrun-chesscom-user"].map((id) => $(id).value.trim());
    if (!lichess && !chesscom) return;
    await linkAccounts({ lichess, chesscom });
    $("firstrun").hidden = true;
    openLatestGame();
  });

  $("paste-upload").onclick = () => $("paste-file").click();
  $("paste-file").onchange = (event) => {
    loadPgnFile(event.target.files[0], false);
    event.target.value = ""; // so the same file can be picked again
  };
  $("paste-pgn").oninput = updatePasteHint;
  onSubmit("paste-form", () => analyzePasted("Paste or upload a PGN first."));
  initPgnDrop();

  initInsights();
  initOpenGame({ onOpen: closeGamesDrawer, onEnd: refreshMyGames });
  loadMyGames();
}
