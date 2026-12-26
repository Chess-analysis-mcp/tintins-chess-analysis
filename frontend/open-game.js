// Opening a game: show its moves at once, have the server review it, then show the review.
import { getJson, postJson } from "./api.js";
import { clearCoach, showCoach } from "./coach.js";
import { readPgn } from "./pgn.js";
import { game, reviewStatus, showFailure, showGame, showProgress, showReview, updateReport } from "./review-screen.js";
import { $, sleep } from "./util.js";

// Goes up with every game opened. Whatever arrives for an earlier one is dropped: compare it with the
// value from before the request.
export let openings = 0;
let onOpen, onEnd;

// Goes up with every game asked for, which for an upload is before it opens. Requests can arrive in
// the wrong order, so the server gets the number too and ignores all but the page's latest.
export let requests = 0;
const PAGE = String(Math.random());
export const requestGame = (path, body) => postJson(path, { ...body, opening: [PAGE, ++requests] });

// Review `side` ("white", "black" or "auto") of a game.
//   source   where the game came from: chesscom, lichess or pgn
//   saved    false to review it again although a review is saved
//   ply      show this position once the review is there, instead of the one the user is looking at
//   started  the server's status, when it has already been asked to review this game
export async function openGame(pgn, side, { source = "pgn", saved = true, ply, started } = {}) {
  const opening = ++openings;
  const player = side || "auto";
  onOpen();
  clearCoach();
  const { nodes, ...facts } = readPgn(pgn);
  showGame({ ...facts, pgn, player }, nodes);

  let status = started || await requestGame("/api/analyze", { pgn, player, source, saved }).catch(() => ({}));
  if (!status.status) status = { ...status, status: "error", retryable: true };
  while (opening === openings && status.status !== "ready" && status.status !== "error") {
    showProgress(status);
    await sleep(800);
    status = await getJson("/api/analysis-status").catch(() => status);
  }
  if (opening !== openings) return;
  if (status.status === "error") showFailure(status.error || "Could not open game.", status.retryable);
  else await showServerGame(ply);
  if (opening === openings) onEnd();
}

// Show the reviewed game the server has, all of it in one go. False if it has none. Dropped when a
// game is opened in the meantime.
export async function showServerGame(ply) {
  const opening = openings;
  const session = await getJson("/api/session");
  if (session.empty) return false;
  const { nodes } = await getJson("/api/timeline");
  if (opening !== openings) return true;
  showReview(session, nodes, ply);
  showCoach(session);
  return true;
}

// Some settings change the names' badges and the estimated rating. The server may be on another game by
// now: the terminal, another tab or a phone can have reviewed one.
export async function refreshReport() {
  const opening = openings;
  if (reviewStatus !== "ready") return;
  const session = await getJson("/api/session").catch(() => null);
  if (opening === openings && session?.pgn === game.pgn && session.player === game.player) updateReport(session);
}

// `onOpen` runs as a game is opened, `onEnd` when its review is on the screen or has failed.
export function initOpenGame(page) {
  ({ onOpen, onEnd } = page);
  $("review-retry").onclick = () => openGame(game.pgn, game.player);
  $("recheck").onclick = () => openGame(game.pgn, game.player, { saved: false });
  // The user may have played the other side, or want to see it. Each side has a review of its own.
  $("flip-review").onclick = () => openGame(game.pgn, game.player === "black" ? "white" : "black");
}
