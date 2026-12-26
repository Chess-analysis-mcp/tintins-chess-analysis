// Chess report rendering. Only derived facts are trusted as markup.
const byId = (id) => document.getElementById(id);
const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
const types = {
  brilliant: ["Brilliant", "!!"],
  best: ["Best", "★"], good: ["Good", "✓"], inaccuracy: ["Inaccuracy", "?!"],
  mistake: ["Mistake", "?"], blunder: ["Blunder", "??"],
};
const colors = ["white", "black"];

function phaseBars(phases) {
  const bar = (value) => value == null ? "<span>—</span>" :
    `<span><b>${Number(value).toFixed(1)}%</b><i><em style="width:${Number(value)}%"></em></i></span>`;
  return Object.entries(phases || {}).map(([name, scores]) =>
    `<div class="phase-row">${bar(scores.white)}<strong>${escape(name)}</strong>${bar(scores.black)}</div>`
  ).join("");
}
export const badge = (cls) => types[cls]
  ? `<span class="mark ${cls}" title="${types[cls][0]}">${types[cls][1]}</span>` : "";

export function evaluation(node) {
  if (!node) return "—";
  if (node.mate_white) return (node.mate_white < 0 ? "−" : "+") + "M" + Math.abs(node.mate_white);
  if (node.cp_white == null) return "—";
  if (Math.abs(node.cp_white) >= 10000) return node.cp_white > 0 ? "1–0" : "0–1";
  return (node.cp_white > 0 ? "+" : "") + (node.cp_white / 100).toFixed(1);
}

function clockText(seconds) {
  if (seconds == null || !Number.isFinite(seconds)) return "";
  seconds = Math.max(0, Math.round(seconds));
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

export function renderPlayers(session, timeline, index, bottom) {
  for (const side of colors) {
    const row = byId(side === bottom ? "player-bottom" : "player-top");
    let remaining = session?.time_control?.match(/^\d+(?:\+\d+)?$/)
      ? Number.parseInt(session.time_control, 10) : null;
    for (let i = index - 1; i >= 0; i--) {
      if (timeline[i]?.color === side && timeline[i].clock != null) {
        remaining = timeline[i].clock;
        break;
      }
    }
    const name = session?.[side] || (side === "white" ? "White" : "Black");
    // "You" only for the user's own account. Otherwise say whose review this is.
    const known = session?.user_side !== undefined;
    const tag = known && session.user_side === side ? '<span class="you">You</span>'
      : known && session.player === side ? '<span class="you reviewing">Reviewing</span>' : "";
    const time = clockText(remaining);
    row.innerHTML = `<i class="side-dot ${side}" aria-label="${side}"></i>
      <strong>${escape(name)}</strong> ${tag}
      <span class="side-score">${escape(session?.player_ratings?.[side])}</span>
      <span class="clock ${timeline[index]?.color === side ? "turn" : ""}">${time}</span>`;
  }
}

export function renderReport(session, nodes, jump) {
  const box = byId("scoreboard");
  const side = (color) => `<div class="report-player">
    <strong>${escape(session[color])}</strong>
    <b>${Number(session["accuracy_" + color]).toFixed(1)}<small>%</small></b></div>`;
  const showRating = colors.some((color) => session.performance?.[color] != null);
  const rating = (color) => {
    const n = session.decisions?.[color] || 0;
    return `<strong title="${n} informative decisions">${session.performance?.[color] ?? "—"}</strong>`;
  };
  const cell = (color, kind) => {
    const hits = nodes.filter((n) => n.color === color && n.classification === kind);
    return `<button type="button" data-color="${color}" data-kind="${kind}" ${hits.length ? "" : "disabled"}
      aria-label="${color}, ${types[kind][0]}, ${hits.length} moves">${hits.length}</button>`;
  };
  const rows = Object.entries(types).map(([key, [title]]) =>
    `<div class="score-row">${cell("white", key)}<span>${badge(key)}${title}</span>${cell("black", key)}</div>`).join("");
  box.innerHTML = `<div class="accuracy-pair">${side("white")}<span>Accuracy</span>${side("black")}</div>
    ${showRating ? `<div class="score-row performance">${rating("white")}<span>Est. game rating</span>${rating("black")}</div>` : ""}
    <div class="class-table">${rows}</div>
    <div class="phase-bars" aria-label="Accuracy by phase">${phaseBars(session.phase_accuracy)}</div>
    <details class="score-notes"><summary>How the scores work</summary>
      Accuracy blends the average move score with a harmonic mean that gives costly moves more weight.
      ${showRating ? `The rating is a very rough single-game estimate, often 400 or more points away from
      a player's real rating. Simple book moves, forced replies and routine conversions are excluded.
      White had ${session.decisions?.white ?? 0} informative decisions, Black had
      ${session.decisions?.black ?? 0}. A dash means no estimate is available.` : ""}
    </details>`;
  box.hidden = false;
  box.querySelectorAll("button[data-kind]").forEach((el) => {
    el.onclick = () => jump(el.dataset.color, el.dataset.kind);
  });
}

export function renderStrip(nodes, onMove) {
  const strip = byId("move-strip");
  strip.innerHTML = nodes.filter((n) => n.move_san).map((n, i) =>
    `${n.color === "white" || !i ? '<span>' + n.move_number + (n.color === "white" ? "." : "…") + "</span>" : ""}
    <button type="button" data-move="${n.node}" title="${escape(n.explanation)}">${escape(n.move_san)}${badge(n.classification)}</button>`).join("");
  strip.onclick = (event) => {
    const btn = event.target.closest("[data-move]");
    if (btn) onMove(Number(btn.dataset.move));
  };
}

export function focusStrip(index) {
  const strip = byId("move-strip");
  strip.querySelector("[aria-current]")?.removeAttribute("aria-current");
  const btn = strip.querySelector(`[data-move="${index}"]`);
  if (btn) {
    btn.setAttribute("aria-current", "step");
    strip.scrollLeft = btn.offsetLeft - (strip.clientWidth - btn.offsetWidth) / 2;
  } else strip.scrollLeft = 0;
}

export function describeMove(nodes, index, tryMove, failed = false) {
  const node = nodes[index], label = byId("status"), hint = byId("comment");
  hint.classList.toggle("sacrifice-line", Boolean(node?.sacrifice));
  byId("explanation").textContent = node?.explanation || "";
  label.className = "status";
  hint.textContent = "";
  if (!node?.move_san) {
    label.textContent = "Starting position";
    hint.textContent = "Step through the game or choose a move on the graph.";
    return;
  }
  const score = nodes[index + 1];
  const cls = node.classification;
  const name = node.forced ? "Forced" : types[cls]?.[0] || (failed ? "Not reviewed" : "Analyzing…");
  const move = node.move_number + (node.color === "white" ? ". " : "… ") + node.move_san;
  label.innerHTML = `${badge(cls)}<strong>${escape(move)}</strong>
    <span class="class-text ${cls || ""}">${name}</span>
    <span class="eval-swing">${failed ? "" : evaluation(node) + " → " + evaluation(score)}</span>`;
  if (node.sacrifice) {
    const evidence = node.sacrifice;
    hint.textContent = "If accepted";
    const line = document.createElement("span");
    line.textContent = [evidence.accept, ...evidence.line].join(" ");
    line.title = line.textContent;
    hint.append(line);
    return;
  }
  if (!node.best_san) return;
  if (node.move_uci === node.best_uci) {
    hint.textContent = node.forced ? "The only legal move." : "Top choice";
  } else {
    const best = document.createElement("button");
    best.className = "try-line";
    best.textContent = "Try " + node.best_san;
    best.onclick = () => tryMove(index);
    hint.appendChild(best);
  }
  if (node.line?.length) {
    const continuation = document.createElement("span");
    continuation.textContent = node.line.slice(node.move_uci === node.best_uci ? 0 : 1, 7).join("  ");
    hint.appendChild(continuation);
  }
}

// When a game was played. UTC times (marked with Z) become local; other PGN times are shown as
// written. The year appears only when it isn't the current one.
export function playedLabel(stamp, now = new Date()) {
  if (!stamp) return "";
  const dateOnly = !stamp.includes("T");
  const when = new Date(dateOnly ? stamp + "T00:00:00" : stamp);
  if (Number.isNaN(when.getTime())) return stamp;
  const options = { month: "short", day: "numeric" };
  if (when.getFullYear() !== now.getFullYear()) options.year = "numeric";
  if (!dateOnly) Object.assign(options, { hour: "2-digit", minute: "2-digit" });
  return when.toLocaleString(undefined, options);
}

export function historyCard(g) {
  const opp = g.reviewed_side === "white" ? g.black : g.white;
  const time = playedLabel(g.played_at || g.date);
  const speed = g.speed && g.speed !== "unknown" ? g.speed.charAt(0).toUpperCase() + g.speed.slice(1) : "";
  const result = {win:"W", loss:"L", draw:"D"}[g.player_result] || "·";
  const count = g.ply_count ? Math.ceil(g.ply_count / 2) + (g.ply_count <= 2 ? " move" : " moves") : "";
  const source = ["chesscom", "lichess"].includes(g.source) ? g.source : "pgn";
  const platform = {chesscom: "Chess.com", lichess: "Lichess", pgn: "PGN"}[source];
  const state = {queued: "Queued", failed: "Failed · Retry", saved: "Not reviewed"}[g.state] || "Saved";
  return `<span class="record-result">${result}</span>
    <span class="record-main"><strong>${escape(opp)} <small>${escape(g.opponent_elo)}</small></strong>
    <small>${escape([speed, time].filter(Boolean).join(" · "))}</small>
    <small class="record-opening">${escape(g.opening)}</small></span>
    <span class="record-score">${g.accuracy == null ? state : Number(g.accuracy).toFixed(1) + "%"}
    <small>${count}</small><small class="source-badge ${source}">${platform}</small></span>`;
}
