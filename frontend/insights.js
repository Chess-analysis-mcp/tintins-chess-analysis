// The Insights view of the Games panel.
import { getJson } from "./api.js";
import { $, escapeHtml } from "./util.js";

// Cross-game themes + stats for the configured user over a chosen time window, aggregated
// server-side from the analyzed-games history (GET /api/insights). Refreshed whenever the
// history list reloads (i.e. as new games are analyzed) and when the period changes.
let insightsDays = 30;

export async function loadInsights() {
  const body = $("insights-body");
  let data;
  try {
    data = await getJson(`/api/insights?days=${insightsDays}`);
  } catch (_) {
    body.innerHTML = `<p class="muted">Could not load insights.</p>`;
    return;
  }
  renderInsights(data);
}

function renderInsights(d) {
  const body = $("insights-body");
  if (!d || d.error) {
    body.innerHTML = `<p class="muted">${escapeHtml((d && d.error) || "No data.")}</p>`;
    return;
  }
  if (!d.games) {
    body.innerHTML = `<p class="muted">No analyzed games in this period yet.</p>`;
    return;
  }
  const r = d.results || {};
  const mt = d.mistake_totals || {};
  const parts = [];
  parts.push(
    `<div class="ins-stat"><b>${d.games}</b> game${d.games === 1 ? "" : "s"} · ` +
      `${r.win || 0}W–${r.loss || 0}L–${r.draw || 0}D` +
      (d.avg_accuracy != null ? ` · <b>${d.avg_accuracy}%</b> avg accuracy` : "") +
      `</div>`
  );
  parts.push(
    `<div class="ins-stat muted">${mt.blunder || 0} blunders · ${mt.mistake || 0} mistakes · ` +
      `${mt.inaccuracy || 0} inaccuracies</div>`
  );
  const motifs = (d.top_motifs || []).slice(0, 5);
  if (motifs.length) {
    parts.push(
      `<h3>Recurring themes</h3><ul class="ins-list">` +
        motifs
          .map(
            (m) =>
              `<li>${escapeHtml(m.label || m.motif)} <span class="muted">×${m.count}</span></li>`
          )
          .join("") +
        `</ul>`
    );
  }
  if (d.weakest_phase) {
    parts.push(`<div class="ins-stat">Weakest phase: <b>${escapeHtml(d.weakest_phase)}</b></div>`);
  }
  const ops = (d.openings || []).slice(0, 3);
  if (ops.length) {
    parts.push(
      `<h3>Most played openings</h3><ul class="ins-list">` +
        ops
          .map(
            (o) =>
              `<li>${escapeHtml(o.opening)} <span class="muted">×${o.games}` +
              (o.avg_accuracy != null ? ` · ${o.avg_accuracy}%` : "") +
              `</span></li>`
          )
          .join("") +
        `</ul>`
    );
  }
  body.innerHTML = parts.join("");
}

export function showInsights(show) {
  $("history-col").classList.toggle("show-insights", show);
  $("insights").hidden = !show;
  $("insights-toggle").setAttribute("aria-pressed", String(show));
  $("insights-toggle").textContent = show ? "Back to games" : "Insights";
  if (show) loadInsights();
}

export function initInsights() {
  $("insights-toggle").onclick = () => showInsights($("insights").hidden);
  $("insights-period").addEventListener("change", (e) => {
    insightsDays = Number(e.target.value) || 0;
    loadInsights();
  });
}
