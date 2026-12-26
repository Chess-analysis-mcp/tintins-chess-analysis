// Start-up, and who gets the moves and keys: the review (review-screen.js) or the puzzles (puzzles.js).
import { getJson, postJson } from "./api.js";
import { initBoard } from "./board.js";
import { initCoach, updateCoach } from "./coach.js";
import { askForAccount, closeGamesDrawer, hasAccount, initGamesPanel, openLatestGame, refreshLibrary,
  refreshMyGames, useAccounts } from "./games-panel.js";
import { checkNotices } from "./notices.js";
import { openings, refreshReport, showServerGame } from "./open-game.js";
import { initPhone } from "./phone.js";
import { appMode, historyEnabled, useAppConfig } from "./preferences.js";
import { initPuzzles, onPuzzleKey, openPuzzles, playPuzzleMove, puzzlesOpen, puzzlesWereOpen } from "./puzzles.js";
import { initReviewScreen, onReviewKey, playMove } from "./review-screen.js";
import { initSettings } from "./settings.js";
import { $ } from "./util.js";

async function start() {
  // The server keeps the coach's conversations until it stops, which may be long after the tab was
  // closed. A new tab starts without them; a reload (same sessionStorage) keeps them.
  try {
    if (!sessionStorage.getItem("chessAppSession")) {
      sessionStorage.setItem("chessAppSession", "1");
      await postJson("/api/chat-reset").catch(() => {});
    }
  } catch (_) {}
  const config = await getJson("/api/app-config").catch(() => ({}));
  useAppConfig(config);
  useAccounts({ lichess: config.lichess_username, chesscom: config.chesscom_username });
  $("library-sync").disabled = !historyEnabled;
  if (appMode) startHeartbeat(); // so closing this tab quits the standalone app
  const puzzles = await initPuzzles();
  checkNotices();

  const before = openings;
  const hasGame = await showServerGame();
  if (openings !== before) return; // the user has already opened a game
  const backToPuzzles = puzzles && puzzlesWereOpen();
  if (backToPuzzles || hasGame) {
    if (appMode) refreshLibrary();
    if (backToPuzzles) openPuzzles();
  } else if (!appMode) {
    $("game-meta").textContent = "Waiting to open a game — pick one from the Games panel, or run analyze_game.";
  } else if (hasAccount()) openLatestGame();
  else askForAccount();
}

// App mode: let the server know when this tab is really gone, so it (and its terminal window) can
// quit. The reliable signal is `pagehide` → a close beacon; a slow heartbeat is just a backstop for
// the rare case pagehide never fires. We deliberately do NOT treat "lost focus / backgrounded" as
// closed — background tabs throttle timers, so a short heartbeat would false-quit during use.
function startHeartbeat() {
  const ping = () => fetch("/api/ping", { method: "POST", keepalive: true }).catch(() => {});
  ping();
  setInterval(ping, 15000); // backstop only; server tolerates minutes of silence
  // Fires on tab close, navigation, and refresh. sendBeacon delivers even as the page unloads.
  window.addEventListener("pagehide", () => navigator.sendBeacon("/api/closing"));
}

function onSettingsSaved(settings) {
  useAccounts({ lichess: settings.username || "", chesscom: settings.chesscom_username || "" });
  updateCoach();
  refreshMyGames();
  refreshReport();
}

function onKey(e) {
  const typing = ["INPUT", "TEXTAREA"].includes(e.target.tagName);
  // Escape leaves the chat box (or any field), so that the board's keys work again.
  if (typing && e.key === "Escape") e.target.blur();
  if (typing || e.target.tagName === "SELECT" || !$("settings").hidden) return;
  if (e.key === "Escape") closeGamesDrawer();
  if (e.key === " " && ["BUTTON", "SUMMARY"].includes(e.target.tagName)) return;
  (puzzlesOpen() ? onPuzzleKey : onReviewKey)(e);
}

function init() {
  initBoard((from, to) => (puzzlesOpen() ? playPuzzleMove : playMove)(from, to));
  initReviewScreen();
  initCoach();
  initGamesPanel();
  initPhone();
  initSettings({ puzzlesOpen, onSaved: onSettingsSaved });
  window.addEventListener("keydown", onKey);
  start();
}

init();
