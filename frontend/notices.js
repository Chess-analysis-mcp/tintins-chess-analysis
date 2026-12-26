// The notices above the board: something missing, no internet, or an update.
import { getJson, postJson } from "./api.js";
import { appMode } from "./preferences.js";
import { $, escapeHtml } from "./util.js";

const DISMISS = '<button class="sb-x" type="button" aria-label="Dismiss" title="Dismiss">×</button>';

export function checkNotices() {
  checkSetup();
  checkUpdates();
  checkOnline();
}

// --- setup self-check banner ---------------------------------------------
// Hits /api/doctor (mirrors `python -m server.doctor`). A missing Stockfish is a blocker (red,
// always shown); a missing `claude` CLI only disables the AI chat + coach summary (amber, and
// dismissible — remembered so we don't nag). Fire-and-forget; failures are silent.
export async function checkSetup() {
  const banner = $("setup-banner");
  if (!banner) return;
  let checks;
  try {
    checks = (await getJson("/api/doctor")).checks || {};
  } catch (_) {
    return;
  }
  const sf = checks.stockfish || { ok: true };
  const cl = checks.coach || { ok: true };
  $("coach-connection").textContent = cl.ok ? "Snowie · " + (cl.detail || "AI coach") : "Snowie · Coach disconnected";
  $("connection-state").textContent = cl.ok ? cl.detail : cl.hint;
  $("coach-connection").classList.toggle("connected", !!cl.ok);
  $("chat-hint").textContent = cl.sees_moves
    ? "Questions include this position, engine lines and the game’s moves."
    : "Questions include this position and its engine lines.";
  const arch = sf.arch || { suboptimal: false };

  if (!sf.ok) {
    showSetupBanner(
      banner,
      true,
      `<b>Stockfish engine not found.</b> ${escapeHtml(sf.hint || "Install Stockfish to analyze games.")}`,
      null
    );
  } else if (arch.suboptimal && localStorage.getItem("hideArchBanner") !== "1") {
    showArchFixBanner(banner);
  } else if (!cl.ok && localStorage.getItem("hideCoachSetupBanner") !== cl.detail) {
    showSetupBanner(banner, false, "<b>Coach disconnected</b> · " + escapeHtml(cl.hint || "Check Settings → Engine & AI."),
      () => localStorage.setItem("hideCoachSetupBanner", cl.detail));
  } else {
    banner.hidden = true;
  }
}

// Apple Silicon running the Intel Stockfish under Rosetta 2 (works, but slower for a search-heavy
// engine — the symptom of the old first-run install bug). Offer a one-click swap to the native
// arm64 build: POST /api/fix-stockfish-arch downloads it, pins it, and restarts the engine. Amber,
// dismissible (remembered so we don't nag).
function showArchFixBanner(banner) {
  banner.classList.remove("err");
  const dismiss = () => {
    banner.hidden = true;
    localStorage.setItem("hideArchBanner", "1");
  };
  banner.innerHTML =
    '<span class="sb-msg"><b>Stockfish is the Intel build running under Rosetta&nbsp;2.</b> ' +
    "It works, but the native Apple&nbsp;Silicon (arm64) engine is noticeably faster. " +
    '<button class="sb-fix" type="button">Download arm64 build</button></span>' +
    DISMISS;
  banner.querySelector(".sb-x").addEventListener("click", dismiss);
  const fix = banner.querySelector(".sb-fix");
  fix.addEventListener("click", async () => {
    fix.disabled = true;
    fix.textContent = "Downloading…";
    let res;
    try {
      res = await postJson("/api/fix-stockfish-arch");
    } catch (_) {
      res = null;
    }
    if (res && res.ok) {
      banner.classList.remove("err");
      banner.innerHTML =
        '<span class="sb-msg"><b>Now using the native arm64 Stockfish.</b> Analyses will run faster.</span>' +
        DISMISS;
      banner.querySelector(".sb-x").addEventListener("click", () => (banner.hidden = true));
    } else {
      fix.disabled = false;
      fix.textContent = "Retry";
      const msg = banner.querySelector(".sb-msg");
      if (msg && !msg.querySelector(".sb-err")) {
        const err = document.createElement("span");
        err.className = "sb-err";
        err.textContent = " " + ((res && res.error) || "Download failed — check your internet connection.");
        msg.appendChild(err);
      }
    }
  });
  banner.hidden = false;
}

function showSetupBanner(banner, isErr, msgHtml, onDismiss) {
  banner.classList.toggle("err", isErr);
  banner.innerHTML =
    `<span class="sb-msg">${msgHtml}</span>` +
    DISMISS;
  banner.querySelector(".sb-x").addEventListener("click", () => {
    banner.hidden = true;
    if (onDismiss) onDismiss();
  });
  banner.hidden = false;
}

// --- offline notice ------------------------------------------------------
// Hits /api/connectivity (cached server-side reachability probe). When there's no internet, the
// network-only features won't work: Lichess game fetch + endgame tablebase always, and the Claude-
// backed AI chat / coach summary too — UNLESS a local LLM is configured (then AI stays available
// offline). Amber, informational, dismissible (remembered for the session so we don't nag).
async function checkOnline() {
  const banner = $("offline-banner");
  if (!banner) return;
  if (sessionStorage.getItem("hideOfflineBanner") === "1") return;
  let info;
  try {
    info = await getJson("/api/connectivity");
  } catch (_) {
    return; // can't even reach our own server — leave it to the page-load failure to be visible
  }
  if (!info || info.online !== false) return; // online (or unknown) — nothing to warn about

  let msg =
    "<b>You're offline.</b> Local analysis (Stockfish) works as normal, but " +
    "<b>Lichess game fetch</b> and the <b>endgame tablebase</b> need internet and won't be available.";
  if (!info.local_llm) {
    // No local LLM, so the AI chat / coach summary go through Claude over the network.
    msg +=
      " The <b>AI chat &amp; coach summary</b> also won't work — they need internet (or a " +
      "local LLM, which you can set up in ⚙ Settings).";
  }
  msg += " Paste or upload a PGN to review a game.";
  showSetupBanner(banner, false, msg, () =>
    sessionStorage.setItem("hideOfflineBanner", "1")
  );
}

// --- update-available banner (app mode only) -----------------------------
// Hits /api/update-check (throttled GitHub release lookup). Non-blocking, dismissible notice when a
// newer release is out: info-blue for minor/patch, red for a major bump. Self-updatable installs
// (git/zip) get a one-click "Update now" (staged, applied by the launcher on the next reopen); the
// read-only .app gets a download link. Dismissal is remembered per version, so a newer release
// re-notifies. Fire-and-forget; failures are silent.
async function checkUpdates() {
  // Shown on EVERY launch, not just the double-click app: someone who cloned the repo and runs
  // `uv run python scripts/run_web.py` (or reaches the board through Claude Code) has no other way
  // to find out a release is out. It stays unobtrusive: per-version dismissal, a throttled check,
  // CHESS_UPDATE_CHECK=0 to turn it off, and nothing at all unless this install is actually behind
  // (a dev checkout whose pyproject is already ahead of the latest tag never sees it).
  const banner = $("update-banner");
  if (!banner) return;
  let info;
  try {
    info = await getJson("/api/update-check");
  } catch (_) {
    return;
  }
  if (!info || !info.update_available || !info.latest) return;
  if (localStorage.getItem("hideUpdateBanner") === info.latest) return; // dismissed this version

  const major = info.severity === "major";
  banner.classList.remove("guide");
  banner.classList.toggle("err", major); // red for major, else the info-blue .update
  banner.classList.toggle("update", !major);
  const v = escapeHtml(info.latest);
  const lead = major ? `<b>Major update v${v} available.</b>` : `<b>Update available — v${v}.</b>`;
  // git/zip self-update in place; the read-only .app needs a guided manual download. Without a
  // launcher there's nothing to apply a staged update on the next start, so we update immediately
  // and the user restarts however they started it.
  const how = !info.can_self_update
    ? "A new version is ready."
    : appMode
      ? "Click Update now, then reopen the app to finish. Your games &amp; settings are kept."
      : "Click Update now, then restart the server to finish. Your games &amp; settings are kept.";
  const action = info.can_self_update
    ? `<button class="sb-btn" type="button" id="update-now">Update now</button>`
    : `<button class="sb-btn" type="button" id="update-guide">How to update</button>`;

  banner.innerHTML =
    `<span class="sb-msg">${lead} ${how}</span>` +
    action +
    DISMISS;
  wireDismiss(banner, info);
  const now = banner.querySelector("#update-now");
  if (now) now.addEventListener("click", () => applyUpdate(now));
  const guide = banner.querySelector("#update-guide");
  if (guide) guide.addEventListener("click", () => showAppUpdateGuide(banner, info));
  banner.hidden = false;
}

function wireDismiss(banner, info) {
  banner.querySelector(".sb-x").addEventListener("click", () => {
    banner.hidden = true;
    localStorage.setItem("hideUpdateBanner", info.latest); // remember per version
  });
}

// The .app is read-only at runtime, so it can't self-update — expand the banner into step-by-step
// install instructions (incl. the one-time unsigned-app "Open" step) and reassure that data is kept.
function showAppUpdateGuide(banner, info) {
  const url = escapeHtml(info.release_url || "#");
  banner.classList.add("guide"); // full-width stacked layout
  banner.innerHTML =
    `<span class="sb-msg"><b>Update to v${escapeHtml(info.latest)}</b>` +
    `<ol class="sb-steps">` +
    `<li><a href="${url}" target="_blank" rel="noopener">Download the latest version</a> from the Releases page (the <code>…-macos.zip</code>).</li>` +
    `<li>Double-click the downloaded <code>.zip</code> to unzip it.</li>` +
    `<li>Drag <b>Tintin's AI Chess Analysis.app</b> into your <b>Applications</b> folder, replacing the old one. (Any location works — it doesn't have to be Applications.)</li>` +
    `<li>First open: right-click the app → <b>Open</b> → <b>Open</b> (macOS asks once because the app isn't Apple-signed).</li>` +
    `<li>That's it — your games, analysis, and settings carry over automatically.</li>` +
    `</ol></span>` +
    DISMISS;
  wireDismiss(banner, info);
}

// POST /api/apply-update, the one place that knows WHICH apply path this session has:
//   * launcher-started app (app mode) -> stage a sentinel; the launcher applies it on the next
//     start, when nothing is running from the files being replaced. The safer path, so it stays
//     the default.
//   * anything else (clone run directly, the MCP board) -> `{now: true}`: update the checkout
//     right away, because no launcher will ever consume a sentinel. Deps sort themselves out,
//     since `uv run` syncs the environment on the next start.
async function requestUpdateApply() {
  try {
    const res = await postJson("/api/apply-update", appMode ? {} : { now: true });
    return res || { ok: false };
  } catch (_) {
    return { ok: false, error: "Couldn't reach the server." };
  }
}

// The banner's Update button. We can't reliably relaunch from a browser tab, so the end state is
// always an instruction: reopen the app (staged) or restart the server (applied in place).
async function applyUpdate(btn) {
  btn.disabled = true;
  btn.textContent = appMode ? "Staging…" : "Updating…";
  const msg = $("update-banner").querySelector(".sb-msg");
  const res = await requestUpdateApply();
  if (res && res.ok) {
    if (!appMode) {
      if (msg)
        msg.innerHTML =
          "<b>Updated.</b> Restart the app (stop and re-run it) to load the new version.";
      btn.remove();
      return;
    }
    if (msg) msg.innerHTML = "<b>Update staged.</b> Quit and reopen the app to finish updating.";
    btn.textContent = "Quit now";
    btn.disabled = false;
    btn.onclick = () => {
      try {
        navigator.sendBeacon("/api/closing"); // app-liveness then shuts the server down
      } catch (_) {}
      window.close(); // works if the tab was script-opened; otherwise the message guides the user
    };
  } else {
    if (msg)
      msg.innerHTML =
        "<b>Couldn't update.</b> " + escapeHtml((res && res.error) || "Try again later.");
    btn.textContent = "Update now";
    btn.disabled = false;
  }
}

// Settings -> About -> "Check for updates". The startup banner only runs in app mode and is
// dismissible per version, so this is the way anyone else (a git checkout, a dev run, the board
// behind Claude Code) can find out a release is out, and re-check after dismissing. Forces a fresh
// GitHub lookup rather than trusting the throttled cache.
export async function checkUpdateFromSettings() {
  const btn = $("set-check-update");
  const status = $("set-update-status");
  const detail = $("set-update-detail");
  btn.disabled = true;
  status.textContent = "Checking…";
  detail.textContent = "";
  let info;
  try {
    info = await getJson("/api/update-check?force=1");
  } catch (_) {
    info = null;
  }
  btn.disabled = false;
  if (!info || (!info.latest && !info.current)) {
    status.textContent = "Couldn't check right now (are you online?).";
    return;
  }
  if (!info.update_available) {
    status.textContent = info.latest
      ? `Up to date (v${info.latest} is the latest).`
      : "Up to date.";
    return;
  }
  status.textContent = `v${info.latest} is available.`;
  if (info.can_self_update) {
    // git / zip installs can apply in place: same sentinel the banner's button writes.
    const go = document.createElement("button");
    go.type = "button";
    go.className = "sb-btn";
    go.textContent = "Update now";
    go.addEventListener("click", async () => {
      go.disabled = true;
      go.textContent = appMode ? "Staging…" : "Updating…";
      const res = await requestUpdateApply();
      if (res && res.ok) {
        detail.textContent = appMode
          ? "Update staged. Quit and reopen the app to finish. Your games and settings are kept."
          : "Updated. Restart the app (stop and re-run it) to load the new version. Your games and settings are kept.";
        go.remove();
      } else {
        detail.textContent = (res && res.error) || "Couldn't update. Try again later.";
        go.disabled = false;
        go.textContent = "Update now";
      }
    });
    detail.textContent = "";
    detail.appendChild(go);
  } else {
    // The .app bundle is read-only at runtime, so point at the download instead.
    const link = document.createElement("a");
    link.href = info.release_url || "#";
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = "Download the latest version";
    detail.textContent = "";
    detail.appendChild(link);
    detail.append(
      " — unzip it and drag the app into Applications, replacing the old one. Your games and settings carry over.",
    );
  }
}
