// What the server says about this app, and the settings the page itself acts on. Read them anywhere;
// they change only here. Something the user can do while the page is still starting waits for
// `settingsLoaded` first.
export let appMode = false; // started by the double-click launcher
export let historyEnabled = true;
export let autoSync = true; // look for new games on launch...
export let syncMax = 5; // ...among this many recent ones per site
export let coachAiAuto = false; // write the AI summary without being asked
export let personalizeHistory = true; // chat questions include the cross-game coaching profile
export let puzzleAnimations = true;
export let puzzleAutoAdvance = false;

let loaded;
export const settingsLoaded = new Promise((resolve) => { loaded = resolve; });

// From /api/app-config. Without a reply ({}) the defaults above hold.
export function useAppConfig(cfg) {
  appMode = !!cfg.app_mode;
  historyEnabled = cfg.history_enabled !== false;
  usePreferences(cfg);
  loaded();
}

// From /api/app-config or a save.
export function usePreferences(s) {
  autoSync = s.chesscom_sync !== false;
  syncMax = Number(s.chesscom_sync_max) || 5;
  coachAiAuto = !!s.coach_ai_auto;
  personalizeHistory = s.personalize_history !== false;
  puzzleAnimations = s.puzzle_animations !== false;
  puzzleAutoAdvance = !!s.puzzle_auto_advance;
}
