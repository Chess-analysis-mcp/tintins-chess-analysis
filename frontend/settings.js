// The ⚙ Settings panel.
import { getJson, postJson } from "./api.js";
import { checkSetup, checkUpdateFromSettings } from "./notices.js";
import { usePreferences } from "./preferences.js";
import { $ } from "./util.js";

// From initSettings: whether puzzles are on screen, and what the rest of the page does after a save.
let puzzlesOpen, onSaved;

// Network-access checkbox state when the Settings panel was opened, so Save can tell whether it
// changed and warn that a restart is needed for a bind-address change to actually take effect.
let initialLanAccess = false;
let settingsWebPort = 8765; // last-known port, for the LAN-access hint text
let settingsLanIp = null; // this computer's LAN address (from /api/settings), for the same hint
// Credentials that are saved but withheld from this device; their fields show as blank.
let secretsHidden = [];
let codexStatus = null;
let aiOptions = []; // from /api/settings, in order of precedence

// "Coaching memory" is a friendly single-choice front for the two profile windows
// (profile_recent + profile_lifetime). Each preset sets both at once.
const PROFILE_PRESETS = {
  balanced: {
    recent: "100", lifetime: "all",
    hint: "Coaches on your last 100 games for current form, plus your whole history for long-term patterns.",
  },
  recent: {
    recent: "100", lifetime: "0",
    hint: "Focuses only on your last 100 games; older games are ignored.",
  },
  all: {
    recent: "0", lifetime: "all",
    hint: "Weighs every game you've played equally, recent or old.",
  },
};

// The two Advanced number fields are the source of truth; the dropdown is a convenience that
// fills them. Match the current field values to a preset (or "custom" for any other combination).
function profileModeFromFields() {
  const r = $("set-recent").value.trim();
  const l = $("set-lifetime").value.trim().toLowerCase() || "all"; // blank lifetime == "all"
  for (const [mode, p] of Object.entries(PROFILE_PRESETS)) {
    if (r === p.recent && l === p.lifetime) return mode;
  }
  return "custom";
}

// Picking a named preset writes its windows into the Advanced fields.
function applyProfilePreset() {
  const p = PROFILE_PRESETS[$("set-profile-mode").value];
  if (p) {
    $("set-recent").value = p.recent;
    $("set-lifetime").value = p.lifetime;
  }
  updateProfileHint();
}

// Editing a window by hand flips the dropdown to the matching preset (or "Custom").
function syncProfileModeFromFields() {
  $("set-profile-mode").value = profileModeFromFields();
  updateProfileHint();
}

function updateProfileHint() {
  const mode = $("set-profile-mode").value;
  $("set-profile-hint").textContent = PROFILE_PRESETS[mode]
    ? PROFILE_PRESETS[mode].hint
    : "Using your own window sizes from the fields below.";
}

// Mistake sensitivity: a checkbox auto-scales it to each game's PGN rating (default on). Unchecking
// reveals a slider whose value is a representative Elo (stored as `player_elo`; blank = Auto). The
// tier label tracks the same casual/intermediate/advanced/master bands the backend tunes against.
const SKILL_DEFAULT_ELO = "1200"; // where the slider starts when first switching to manual

// Named levels along the slider. Each entry is [minimum Elo, label]; the label shown is the highest
// tier whose minimum the value has reached. Anchors: Beginner 400, Intermediate 1200, Advanced 1800,
// Master 2300, with in-between levels so every slider stop reads as a recognisable strength.
const SKILL_TIERS = [
  [400, "Beginner"],
  [700, "Novice"],
  [1000, "Casual"],
  [1200, "Intermediate"],
  [1500, "Club player"],
  [1800, "Advanced"],
  [2100, "Expert"],
  [2300, "Master"],
];

function eloTier(elo) {
  let label = SKILL_TIERS[0][1];
  for (const [min, name] of SKILL_TIERS) {
    if (elo >= min) label = name;
  }
  return label;
}

// Show/hide the "how many recent games to check" field to match the auto-sync checkbox.
function updateChesscomSyncUI() {
  $("chesscom-sync-max-field").hidden = !$("set-chesscom-sync").checked;
}

// The warning text is static in index.html; once the box is checked, append where the board will
// be reachable so the user knows exactly what to type on their phone.
function updateLanHint() {
  const host = settingsLanIp || "<this computer's LAN IP>";
  $("set-lan-connect").textContent = $("set-lan-access").checked
    ? `Once restarted, on a phone or tablet on the same Wi-Fi scan the QR code under 📱 Phone at the top (the board is at http://${host}:${settingsWebPort}, but other devices must scan the code to pair first).`
    : "";
}

// The "Send key as" picker only matters once there's a key to send (a local server needs none),
// so keep it out of the way until the key field has something in it.
function updateLlmKeyUI() {
  const hasKey = secretsHidden.includes("local_llm_api_key") || !!$("set-local-llm-key").value.trim();
  $("set-llm-key-header-row").hidden = !hasKey;
}

// Under the ChatGPT checkbox: say whether the Codex CLI is ready, or what setup step is missing.
function updateCodexStatus() {
  const el = $("set-codex-status");
  if (!el) return;
  const s = codexStatus;
  if (!s) {
    el.textContent = "";
  } else if (!s.installed) {
    el.textContent = "Codex CLI not found on this computer. Install it first: npm install -g @openai/codex";
  } else if (s.logged_in === null) {
    el.textContent = "Codex CLI found. Turn this on and save, then reopen Settings to check that it is signed in.";
  } else if (!s.logged_in) {
    el.textContent = "Codex CLI found but not signed in with ChatGPT. Run `codex login` in a terminal, then reopen Settings.";
  } else {
    el.textContent = "Codex CLI found and signed in with ChatGPT.";
  }
  // Only flag a missing step as a problem once the user actually wants to use it.
  el.classList.toggle("set-warn", !!s && $("set-codex-enabled").checked && !(s.installed && s.logged_in !== false));
}

// Several backends can answer the "why?" chat, so spell out which one the current fields select:
// the first one that's on, in the server's order of precedence.
function updateAiBackendHint() {
  const on = {
    local: !!$("set-local-llm-url").value.trim(),
    codex: $("set-codex-enabled").checked,
    anthropic: secretsHidden.includes("anthropic_api_key") || !!$("set-anthropic-key").value.trim(),
    claude: true, // the default
  };
  // "On" badge on each collapsed option the current fields enable.
  document.querySelectorAll(".set-ai-opt").forEach((opt) => {
    opt.querySelector(".set-ai-on").hidden = !on[opt.id.replace("set-ai-opt-", "")];
  });
  const [using, ...rest] = aiOptions.filter((o) => on[o.id]);
  if (!using) return; // settings failed to load
  const unused = rest.filter((o) => o.id !== "claude").map((o) => o.name);
  const note = unused.length ? `it overrides ${unused.join(" and ")}` : using.note;
  const b = document.createElement("b");
  b.textContent = using.name;
  $("set-ai-backend").replaceChildren("Now using: ", b, note && ` (${note})`);
}

// Show/hide the slider to match the checkbox and refresh the readout.
function updateSkillUI() {
  const auto = $("set-skill-auto").checked;
  $("skill-manual").hidden = auto;
  if (!auto) {
    const elo = parseInt($("set-elo").value, 10);
    $("set-elo-label").textContent = `${eloTier(elo)} · ~${elo} Elo`;
  }
}

// The controls that map straight to one setting. The few that don't (skill level, review depth,
// network access) are handled by name in openSettings and saveSettings.
const settingControls = () => [...document.querySelectorAll("#settings-form [data-setting]")];

function fillSettingControls(s) {
  for (const el of settingControls()) {
    const key = el.dataset.setting;
    if (el.type === "checkbox") {
      el.checked = s[key];
      continue;
    }
    // A value set by hand (env / settings.json) may not be one of the listed options: add it, so
    // saving keeps it instead of silently replacing it.
    if (el.tagName === "SELECT" && ![...el.options].some((o) => o.value === s[key])) {
      el.add(new Option(`${s[key]} (custom)`, s[key]));
    }
    el.value = s[key];
    // Opened from another device: a saved credential isn't sent here, and a blank field keeps it.
    el.dataset.placeholder ??= el.placeholder || "";
    el.placeholder = secretsHidden.includes(key) ? "saved (hidden on other devices)" : el.dataset.placeholder;
  }
}

export async function openSettings() {
  $("settings-status").textContent = "";
  let data;
  try {
    data = await getJson("/api/settings");
  } catch (_) {
    $("settings-status").textContent = "Could not load settings.";
    $("settings").hidden = false;
    return;
  }
  const s = data.settings || {};
  secretsHidden = data.secrets_hidden;
  fillSettingControls({ ...s, anthropic_model: s.anthropic_model || "claude-opus-5" });
  updateChesscomSyncUI();
  syncProfileModeFromFields();
  // Mistake sensitivity: a stored rating means manual (slider shown); blank means auto-scale.
  const elo = (s.player_elo || "").trim();
  $("set-skill-auto").checked = !elo;
  $("set-elo").value = elo || SKILL_DEFAULT_ELO;
  updateSkillUI();
  const lan = (s.web_host || "").trim().toLowerCase();
  $("set-lan-access").checked = !["", "127.0.0.1", "localhost", "::1"].includes(lan);
  initialLanAccess = $("set-lan-access").checked;
  settingsWebPort = data.web_port || settingsWebPort;
  settingsLanIp = data.lan_ip || null;
  updateLanHint();
  const depthSelect = $("set-depth");
  const depth = String(s.sweep_depth || 16);
  if (![...depthSelect.options].some(o => o.value === depth)) {
    depthSelect.add(new Option(depth + " · Environment default", depth));
  }
  depthSelect.value = depth;
  updateLlmKeyUI();
  codexStatus = data.codex || null;
  aiOptions = data.ai_options;
  updateCodexStatus();
  updateAiBackendHint();
  // Open the options already in use, and leave the rest collapsed.
  $("set-ai-opt-local").open = !!$("set-local-llm-url").value.trim();
  $("set-ai-opt-codex").open = $("set-codex-enabled").checked;
  $("set-ai-opt-anthropic").open =
    secretsHidden.includes("anthropic_api_key") || !!$("set-anthropic-key").value.trim();
  // About tab: version, where the data lives, and a clean slate for the update check.
  $("set-version").textContent = `Tintin's AI Chess Analysis v${data.current_version || "?"}`;
  $("set-data-dir").value = data.data_dir || "";
  $("set-update-status").textContent = "";
  $("set-update-detail").textContent = "";
  $("set-ollama-status").textContent = "";
  $("set-ollama-pick-row").hidden = true; // picker only appears after a successful Detect
  $("set-sf-status").textContent = data.stockfish_ok
    ? "Stockfish engine found ✓"
    : "Stockfish not found — analysis won't run until this points at the engine.";
  // Open on the tab most relevant to what the user is doing (Puzzles while solving, else Account).
  activateSettingsTab(puzzlesOpen() ? "puzzles" : "account");
  $("settings").hidden = false;
  if (!puzzlesOpen()) $("set-username").focus();
}

// Switch the Settings panel to one category tab.
export function activateSettingsTab(name) {
  document
    .querySelectorAll(".set-tab-btn")
    .forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document
    .querySelectorAll(".set-panel")
    .forEach((p) => p.classList.toggle("active", p.dataset.panel === name));
}

// One-click model detection: fill in the default URL if blank, ask the backend what models the
// local server offers (Ollama-native or OpenAI-compatible), populate the picker, and auto-select
// the first one if none is chosen yet.
async function detectOllama() {
  const status = $("set-ollama-status");
  status.textContent = "Looking for models…";
  const url = $("set-local-llm-url").value.trim();
  let data;
  try {
    const q = url ? `?url=${encodeURIComponent(url)}` : "";
    data = await getJson(`/api/ollama/models${q}`);
  } catch (_) {
    status.textContent = "Could not reach the server.";
    return;
  }
  if (!data.ok) {
    status.textContent = data.error || "No model server found.";
    return;
  }
  if (!url) $("set-local-llm-url").value = data.base_url; // adopt the URL we found it at
  const sel = $("set-ollama-model-select");
  sel.innerHTML = "";
  for (const name of data.models) {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    sel.appendChild(opt);
  }
  if (!data.models.length) {
    $("set-ollama-pick-row").hidden = true;
    status.textContent =
      "The server is running but lists no models. Pull/add one first (Ollama: ollama pull qwen2.5-coder).";
    return;
  }
  // Show the picker; keep the existing model if it's one Ollama has, else default to the first.
  $("set-ollama-pick-row").hidden = false;
  const current = $("set-local-llm-model").value.trim();
  const chosen = data.models.includes(current) ? current : data.models[0];
  sel.value = chosen;
  $("set-local-llm-model").value = chosen;
  status.textContent = `Found ${data.models.length} model${data.models.length === 1 ? "" : "s"} ✓ — pick one and Save.`;
}

async function saveSettings(e) {
  e.preventDefault();
  $("settings-status").textContent = "Saving…";
  const patch = Object.fromEntries(settingControls().map((el) =>
    [el.dataset.setting, el.type === "checkbox" ? el.checked : el.value.trim()]));
  const depth = Number($("set-depth").value);
  if ([14, 16, 18, 20].includes(depth)) patch.sweep_depth = depth; // not an environment default
  // Auto-scale on -> blank (read each game's Elo); off -> the slider's chosen Elo.
  patch.player_elo = $("set-skill-auto").checked ? "" : $("set-elo").value.trim();
  // Only send the bind address when the box actually changed, so saving anything else never
  // overwrites a host set another way (e.g. CHESS_WEB_HOST pointing at one specific interface).
  const lanChanged = $("set-lan-access").checked !== initialLanAccess;
  if (lanChanged) patch.web_host = $("set-lan-access").checked ? "0.0.0.0" : "127.0.0.1";
  let res;
  try {
    res = await postJson("/api/settings", patch);
  } catch (_) {
    $("settings-status").textContent = "Could not save settings.";
    return;
  }
  if (res.error) {
    $("settings-status").textContent = res.error;
    return;
  }
  checkSetup();
  usePreferences(res.settings);
  if (lanChanged) {
    // The socket is already bound; the new host only takes effect after a full app restart, so
    // keep the panel open a beat with an explicit note instead of silently closing as usual.
    initialLanAccess = $("set-lan-access").checked;
    $("settings-status").textContent = "Saved. Restart the app for the network-access change to take effect.";
    setTimeout(() => { $("settings").hidden = true; }, 2200);
  } else {
    $("settings").hidden = true;
  }
  onSaved(res.settings);
}

export function initSettings(page) {
  ({ puzzlesOpen, onSaved } = page);
  $("settings-toggle").addEventListener("click", openSettings);
  $("settings-cancel").addEventListener("click", () => ($("settings").hidden = true));
  $("settings-form").addEventListener("submit", saveSettings);
  document
    .querySelectorAll(".set-tab-btn")
    .forEach((b) => b.addEventListener("click", () => activateSettingsTab(b.dataset.tab)));
  $("set-profile-mode").addEventListener("change", applyProfilePreset);
  $("set-recent").addEventListener("input", syncProfileModeFromFields);
  $("set-lifetime").addEventListener("input", syncProfileModeFromFields);
  $("set-skill-auto").addEventListener("change", updateSkillUI);
  $("set-chesscom-sync").addEventListener("change", updateChesscomSyncUI);
  $("set-lan-access").addEventListener("change", () => updateLanHint());
  $("set-elo").addEventListener("input", updateSkillUI);
  $("set-ollama-detect").addEventListener("click", detectOllama);
  $("set-local-llm-key").addEventListener("input", updateLlmKeyUI);
  $("set-local-llm-url").addEventListener("input", updateAiBackendHint);
  $("set-anthropic-key").addEventListener("input", updateAiBackendHint);
  $("set-codex-enabled").addEventListener("change", () => {
    updateCodexStatus();
    updateAiBackendHint();
  });
  $("set-check-update").addEventListener("click", checkUpdateFromSettings);
  $("set-ollama-model-select").addEventListener("change", (e) => {
    $("set-local-llm-model").value = e.target.value; // picking a detected model fills the saved field
  });
  $("check-coach").onclick = async () => {
    $("connection-state").textContent = "Checking…";
    try {
      const result = await getJson("/api/settings");
      codexStatus = result.codex || null;
      updateCodexStatus();
      await checkSetup();
    } catch {
      $("connection-state").textContent = "Could not check the saved provider.";
    }
  };
}
