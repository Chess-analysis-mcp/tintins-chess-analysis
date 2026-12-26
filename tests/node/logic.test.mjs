// The page's logic that needs no browser: node --test tests/node/*.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { getJson, postJson } from "../../frontend/api.js";
import { countGames, readPgn } from "../../frontend/pgn.js";
import * as preferences from "../../frontend/preferences.js";
import { evaluation, playedLabel } from "../../frontend/review.js";
import { escapeHtml, renderMarkdown } from "../../frontend/util.js";

test("escaped text can't break out of an element or an attribute", () => {
  assert.equal(escapeHtml(`<a href="x" title='y'>&`), "&lt;a href=&quot;x&quot; title=&#39;y&#39;&gt;&amp;");
  assert.equal(escapeHtml(null) + escapeHtml(undefined) + escapeHtml(0), "0");
});

test("an AI answer keeps its formatting but not its markup", () => {
  assert.equal(renderMarkdown("**Develop** with *tempo*:\n- `Nf3`\n* \"Bc4\"\n\nThen castle."),
    "<p><strong>Develop</strong> with <em>tempo</em>:</p>" +
    "<ul><li><code>Nf3</code></li><li>&quot;Bc4&quot;</li></ul><p>Then castle.</p>");
  assert.equal(renderMarkdown("<img src=x onerror=alert(1)>"), "<p>&lt;img src=x onerror=alert(1)&gt;</p>");
  assert.equal(renderMarkdown(""), "<p></p>");
});

test("requests return the JSON body, also when the server refuses", async (t) => {
  const sent = [];
  let body = '{"error": "Stockfish not found"}';
  t.mock.method(globalThis, "fetch", async (path, options) => {
    sent.push([path, options]);
    return { ok: false, status: 400, json: async () => JSON.parse(body) };
  });
  assert.deepEqual(await postJson("/api/settings", { stockfish_path: "x" }), { error: "Stockfish not found" });
  assert.equal(sent[0][0], "/api/settings");
  assert.equal(sent[0][1].method, "POST");
  assert.equal(sent[0][1].headers["Content-Type"], "application/json");
  assert.equal(sent[0][1].body, '{"stockfish_path":"x"}');
  assert.deepEqual(await getJson("/api/settings"), { error: "Stockfish not found" });
  body = "Internal Server Error";
  await assert.rejects(getJson("/api/settings"));
});

test("preferences the server leaves out keep their defaults", () => {
  preferences.useAppConfig({ app_mode: true });
  const { appMode, historyEnabled, autoSync, syncMax, coachAiAuto, personalizeHistory } = preferences;
  assert.deepEqual({ appMode, historyEnabled, autoSync, syncMax, coachAiAuto, personalizeHistory },
    { appMode: true, historyEnabled: true, autoSync: true, syncMax: 5, coachAiAuto: false, personalizeHistory: true });
  preferences.usePreferences({ chesscom_sync: false, chesscom_sync_max: "12", coach_ai_auto: true });
  assert.deepEqual([preferences.autoSync, preferences.syncMax, preferences.coachAiAuto], [false, 12, true]);
  assert.equal(preferences.appMode, true); // a save doesn't say
});

test("evaluations are shown from White's side", () => {
  assert.equal(evaluation({ cp_white: 135 }), "+1.4");
  assert.equal(evaluation({ cp_white: -50 }), "-0.5");
  assert.equal(evaluation({ mate_white: -3, cp_white: null }), "−M3");
  assert.equal(evaluation({ cp_white: 10000 }), "1–0");
  assert.equal(evaluation({ cp_white: null }) + evaluation(undefined), "——");
});

test("the year of a game appears only when it isn't this one", () => {
  const now = new Date(2025, 11, 1);
  assert.doesNotMatch(playedLabel("2025-10-13", now), /2025/);
  assert.match(playedLabel("2024-10-13", now), /2024/);
  assert.equal(playedLabel("????.??.??", now), "????.??.??");
});

test("a PGN can be stepped through before the server has seen it", () => {
  const game = readPgn('[White "tester"]\n[Black "Rival"]\n[Link "https://www.chess.com/game/1"]\n\n1. e4 {[%clk 0:05]} e5 2. Ke2 *');
  assert.deepEqual([game.white, game.black, game.url], ["tester", "Rival", "https://www.chess.com/game/1"]);
  assert.deepEqual(game.nodes.map((n) => [n.node, n.move_number, n.color, n.move_uci]),
    [[0, 1, "white", "e2e4"], [1, 1, "black", "e7e5"], [2, 2, "white", "e1e2"], [3, undefined, "black", undefined]]);
  assert.match(game.nodes[0].fen, /^rnbqkbnr\/pppppppp\/8/);
  assert.match(game.nodes[3].fen, /PPPPKPPP\/RNBQ1BNR b/);
  assert.deepEqual(readPgn("1. Ke4 not a game"), { nodes: [] });
});

test("the games in a PGN file are counted by their tag sections", () => {
  assert.equal(countGames("1. e4 e5"), 1);
  assert.equal(countGames('[White "a"]\n[Black "b"]\n\n1. e4 *\n'), 1);
  assert.equal(countGames('[White "a"]\r\n\r\n1. e4 *\r\n\r\n[White "b"]\r\n\r\n1. d4 *'), 2);
});
