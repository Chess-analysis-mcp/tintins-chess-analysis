// The AI coach for a finished puzzle: the explanation, and questions about it.
import { postJson } from "./api.js";
import { personalizeHistory } from "./preferences.js";
import { isShown, puzzle, showPuzzle } from "./puzzle.js";
import { $ } from "./util.js";

async function explain() {
  const p = puzzle;
  p.explanation = { text: "Analyzing the position…", muted: true, pending: true };
  showPuzzle(p);
  const res = await postJson("/api/puzzle/explain", { id: p.id, outcome: p.outcome, your_move: p.your_move })
    .catch(() => null);
  if (!res) p.explanation = { text: "Explanation failed — try again.", muted: true };
  else p.explanation = { text: res.error || res.answer || "" };
  // Questions continue the conversation the explanation started.
  if (res && !res.error) {
    p.chat = Object.assign(p.chat || { messages: [] }, { session: res.session_id, fen: res.chat_fen });
  }
  showPuzzle(p);
}

async function ask(event) {
  event.preventDefault();
  const p = puzzle;
  const { chat } = p;
  if (chat.busy) return;
  const question = $("pz-chat-input").value.trim() || "Can you explain that a bit more?";
  $("pz-chat-input").value = "";
  chat.busy = true;
  chat.messages.push({ from: "user", text: question }, { from: "bot pending", text: "Analyzing the position…" });
  showPuzzle(p);
  const res = await postJson("/api/chat", {
    question,
    fen: chat.fen,
    last_move: p.own ? p.played_uci : p.your_move, // the move in question, if there is one
    puzzle: true,
    session_id: chat.session,
    use_profile: personalizeHistory,
  }).catch((error) => ({ error: "Request failed: " + error }));
  chat.busy = false;
  chat.messages.pop();
  chat.messages.push(res.error ? { from: "bot err", text: res.error } : { from: "bot", text: res.answer || "(no answer)" });
  chat.session = res.session_id || chat.session;
  showPuzzle(p);
  if (isShown(p)) $("pz-chat-input").focus();
}

export function initPuzzleCoach() {
  $("pz-explain").onclick = explain;
  $("pz-chat-form").onsubmit = ask;
}
