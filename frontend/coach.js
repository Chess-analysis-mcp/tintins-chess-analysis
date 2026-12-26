// The AI coach tab: questions about the open game, and the summary of it.
import { getJson, postJson } from "./api.js";
import { chess } from "./board.js";
import { coachAiAuto, personalizeHistory, settingsLoaded } from "./preferences.js";
import { game, moveInQuestion, reviewStatus } from "./review-screen.js";
import { $, addMessage, renderMarkdown } from "./util.js";

let gameGen = 0; // goes up with every game, so that late answers about the previous one are dropped
let chatSession = null; // the AI's id for the conversation, which follow-up questions continue
let unanswered = []; // the lines of a question the server doesn't remember: it is waiting, or failed
let quickExpanded = false; // the quick summary was opened next to the AI's

// Another game is being opened: forget everything about the previous one.
export function clearCoach() {
  gameGen++;
  chatSession = null;
  unanswered = [];
  $("chat-messages").innerHTML = "";
  $("coach").textContent = "";
  $("coach-ai-btn").hidden = true;
  showSummary("hidden");
}

// The open game has its review: show its quick summary and what was asked and written about it before.
export async function showCoach(session) {
  const gen = gameGen;
  $("coach").textContent = session.coach_summary || "";
  quickExpanded = false;
  restoreChat();
  if (session.coach_ai_text) return showSummary("ready", session.coach_ai_text);
  showSummary("hidden");
  await settingsLoaded;
  if (gen === gameGen) offerSummary();
}

// The setting for automatic summaries may have changed. Leaves a summary that is there or on its way.
export function updateCoach() {
  const card = $("coach-ai");
  if (reviewStatus === "ready" && (card.hidden || card.classList.contains("err"))) offerSummary();
}

function offerSummary() {
  if (coachAiAuto) return writeSummary();
  showSummary("hidden");
  $("coach-ai-btn").hidden = false;
}

// --- the summary -------------------------------------------------------------------------------------

// `state` is "hidden", "pending", "ready" or "err", as the card's class.
function showSummary(state, text = "") {
  const card = $("coach-ai");
  card.hidden = state === "hidden";
  card.className = `coach-ai ${state}`;
  card.textContent = text;
  if (state === "ready") {
    card.innerHTML =
      `<span class="coach-ai-tag">AI coach` +
      `<button id="coach-ai-refresh" class="coach-ai-refresh" type="button" ` +
      `title="Regenerate this summary with your current coach" aria-label="Regenerate summary">⟳</button>` +
      `</span>${renderMarkdown(text)}`;
    $("coach-ai-refresh").onclick = () => writeSummary(true);
  }
  showQuickSummary();
}

// The quick summary makes way for the AI's, but stays one click away.
function showQuickSummary() {
  const written = $("coach").textContent !== "";
  const replaced = $("coach-ai").classList.contains("ready");
  $("coach").hidden = !written || (replaced && !quickExpanded);
  $("coach-toggle").hidden = !written || !replaced;
  $("coach-toggle").textContent = quickExpanded ? "▾ Hide quick summary" : "▸ Show quick summary";
}

// Costs the user AI usage, so only for a button they pressed or a setting they turned on. The server
// keeps the text; `force` has it written again.
async function writeSummary(force = false) {
  const gen = gameGen;
  $("coach-ai-btn").hidden = true;
  showSummary("pending", "Reviewing your game…");
  const res = await postJson("/api/coach", { force }).catch(() => ({ error: "Couldn't reach the summary service." }));
  if (gen !== gameGen) return;
  if (res.summary) return showSummary("ready", res.summary);
  showSummary(res.error ? "err" : "hidden", res.error);
  $("coach-ai-btn").hidden = false;
}

// --- questions ---------------------------------------------------------------------------------------

// The server remembers the conversation about each game until the app closes.
async function restoreChat() {
  const gen = gameGen;
  const history = await getJson("/api/chat-history").catch(() => null);
  if (!history || gen !== gameGen) return;
  $("chat-messages").innerHTML = "";
  for (const m of history.messages) addMessage($("chat-messages"), m.role === "bot" ? "bot" : "user", m.text);
  $("chat-messages").append(...unanswered); // asked during the review
  chatSession = history.session_id;
}

async function ask(event) {
  event.preventDefault();
  const input = $("chat-input");
  const gen = gameGen;
  const about = {
    pgn: game?.pgn, player: game?.player,
    fen: chess.fen(), last_move: moveInQuestion.san, move_fen: moveInQuestion.fen,
  };
  const question = input.value.trim() || (about.last_move
    ? `Why is ${about.last_move} bad here?`
    : "What's the best move in this position, and why?");
  input.value = "";
  $("chat-send").disabled = true;
  const line = addMessage($("chat-messages"), "user", question);
  const pending = addMessage($("chat-messages"), "bot pending", "Checking the position…");
  unanswered = [line, pending];
  await settingsLoaded;
  const res = await postJson("/api/chat", {
    question, ...about, session_id: chatSession, use_profile: personalizeHistory,
  }).catch((error) => ({ error: "Request failed: " + error }));
  pending.remove();
  $("chat-send").disabled = false;
  if (gen !== gameGen) return;
  unanswered = res.error ? [line, addMessage($("chat-messages"), "bot err", res.error)] : [];
  if (!res.error) addMessage($("chat-messages"), "bot", res.answer || "(no answer)");
  chatSession = res.session_id || chatSession;
  if (document.activeElement === document.body) input.focus();
}

export function initCoach() {
  $("chat-form").onsubmit = ask;
  $("coach-ai-btn").onclick = () => writeSummary();
  $("coach-toggle").onclick = () => {
    quickExpanded = !quickExpanded;
    showQuickSummary();
  };
}
