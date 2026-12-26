// Small helpers every part of the page uses.
export const $ = (id) => document.getElementById(id);
export const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));
export const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

// After a click with the mouse, take the focus away, so that Space means "next move" again.
export const dropFocus = (event) => { if (event.detail) document.activeElement?.blur(); };

// Make a list row work like a button, for the mouse and the keyboard.
export function asButton(row, action) {
  row.tabIndex = 0;
  row.setAttribute("role", "button");
  row.onclick = (event) => {
    dropFocus(event);
    action();
  };
  row.onkeydown = (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    event.stopPropagation();
    row.click();
  };
}

// Add a line to a conversation. Only the coach's answers ("bot") are Markdown.
export function addMessage(box, cls, text) {
  const line = document.createElement("div");
  line.className = `chat-msg ${cls}`;
  if (cls === "bot") line.innerHTML = renderMarkdown(text);
  else line.textContent = text;
  box.appendChild(line);
  box.scrollTop = box.scrollHeight;
  return line;
}

// Safe inside text and inside a quoted attribute.
export const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));

// Minimal, safe markdown → HTML: escape first, then bold / italic / code / lists / paragraphs.
export function renderMarkdown(text) {
  const lines = escapeHtml(text).split("\n");
  let html = "";
  let inList = false;
  const inline = (s) =>
    s
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  for (const raw of lines) {
    const line = raw.trim();
    const li = line.match(/^[-*]\s+(.*)/);
    if (li) {
      if (!inList) {
        html += "<ul>";
        inList = true;
      }
      html += `<li>${inline(li[1])}</li>`;
    } else {
      if (inList) {
        html += "</ul>";
        inList = false;
      }
      if (line) html += `<p>${inline(line)}</p>`;
    }
  }
  if (inList) html += "</ul>";
  return html || "<p></p>";
}

// What the page remembers in this browser, also after the app was closed.
export function recall(key) {
  try { return localStorage.getItem(key); } catch (_) { return null; }
}
export function remember(key, value) {
  try { localStorage.setItem(key, value); } catch (_) {}
}
