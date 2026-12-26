# Chess Review MCP

[![CI](https://github.com/Chess-analysis-mcp/tintins-chess-analysis/actions/workflows/ci.yml/badge.svg)](https://github.com/Chess-analysis-mcp/tintins-chess-analysis/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Website](https://img.shields.io/badge/Website-chess--analysis--mcp.github.io-2ea44f)](https://chess-analysis-mcp.github.io/tintins-chess-analysis/)

A chess coach you can actually **talk to**, and one that **doesn't make things up**. Ask why a move
was a mistake or what you should have played, and get a straight answer **in words**, grounded in
real **Stockfish** lines instead of guessed. Under the hood it reviews your game with the engine and
finds exactly where you went wrong; the difference is it then explains it. Works with games from
**anywhere** (Lichess, Chess.com, or any PGN you can paste). Both Lichess and Chess.com games can
be fetched by username, your latest game auto-loads on launch, and your new **games sync
automatically** from both sites. Lichess players get a few extras. It runs two ways: from the **Claude Code
terminal** (as an MCP server) and as an **interactive web board** that share one engine and one
analysis, so they never disagree.

It has **two modes**, side by side in the same board:

- **Analyze** your games: the full-game review described above.
- **Puzzles**: a built-in tactics trainer with a faithful **Glicko-2** rating, a timed **Storm**
  rush, and, uniquely, an AI coach that **teaches the pattern** behind each solution. It can also
  turn your **own past blunders** into practice puzzles. See [Puzzle trainer](#puzzle-trainer).

![Paul Morphy's 10.Nxb5, the sacrifice explanation and both players' game reports](docs/screenshots/review.png)

> **AI coaching is optional.** The board, move notes, reports and personal puzzles work
> with Stockfish alone. Snowie's chat and summaries use Claude Code by default. You can also
> [use ChatGPT via Codex](#use-your-chatgpt-subscription-codex-cli) or
> [connect your own model](#run-the-ai-on-your-own-model-instead-of-claude).

> **New here? Pick your goal:**
> - 🎯 **I just want to review my games (and train puzzles)** → [get the app](#-i-just-want-to-review-my-games) (download on Mac, or double-click the launcher on Windows/Linux; it sets itself up).
> - 🤖 **I want chess analysis inside Claude Code** → [run the installer](#-i-want-it-inside-claude-code).
> - 🌐 **I just want to see what it looks like** → [the project website](https://chess-analysis-mcp.github.io/tintins-chess-analysis/) (screenshots, a tour of both modes, and the download button).

---

## Features

- **Full-game review** → an ordered list of your inaccuracies / mistakes / blunders with per-side
  accuracy, using Lichess-style win%-drop thresholds.
- **Local move explanations.** Review tactical ideas, stronger alternatives and engine-checked
  sacrifice highlights for both sides.
- **Interactive board** (chessground): replay each mistake, try your own moves, free-explore down
  any line.
- **Eval bar + Lichess-style win graph** that orient to the side you're reviewing (black-on-bottom
  when you played black). Click the graph or use ← / → to scrub the whole game.
- **Move arrows:** gray = the move you played, green = engine best moves (live **multi-PV** with
  **progressive deepening**, thicker arrow = better move), red = the refutation of a move you try and yellow = threats (toggle **Threats** or press `t`) to show what the opponent is threatening to play next.
- **Game library.** Save recent Chess.com and Lichess games and your PGNs. New games from your linked accounts are reviewed in the background (**⚙ Settings → Automatically sync my games** turns this off for both sites).
- **Insights panel.** Recurring themes and stats aggregated across every analyzed game in a chosen
  period (today / past 7 days / past 30 days / all time). Insights include record, average accuracy, your most common mistake motifs, weakest phase, and most-played openings.
- **In-browser AI coach (Snowie).** Ask about a move or a variation with Stockfish facts supplied to the model.
- **Cross-game history + coaching profile.** Every reviewed game is saved locally, tagged with
  recurring mistake motifs (hung pieces, missed forks, back-rank, time trouble…), and rolled up
  into a per-player profile. With **"Personalize AI coach with my history"** on (in **⚙ Settings**),
  the coach can reference recurring patterns when they help explain a position.
- **Puzzle trainer.** A second mode alongside Analyze: solve tactical puzzles with a faithful
  **Glicko-2** rating, a timed **Storm** rush, a **daily streak**, and a **"train my weaknesses"**
  filter that biases selection toward the motifs you miss most. Unlike a bare puzzle site, the AI
  coach **explains the motif** behind each solution, and you can practice **your own past blunders**
  as engine-checked puzzles. See [Puzzle trainer](#puzzle-trainer).
- **Fully offline board.** The board (chessground + chess.js) is **vendored**, not loaded from a
  CDN, so it renders with zero network. Only the optional extras (Lichess/Chess.com fetch, puzzle
  downloads, the AI coach, update checks) reach the network, and each is individually disablable.

---

## How it works

One Python process holds one Stockfish engine pool and one in-memory review session. The MCP server
(for Claude Code) and the FastAPI web server run in that **same process** and share the session, so
the terminal and the board are always looking at the same analysis.

<p align="center">
  <img src="docs/chess_mcp_architecture.svg" alt="Architecture: Claude Code (terminal) and a browser board both connect into one Python process holding an MCP server, a shared Stockfish engine + session core, and a FastAPI web server; the backend shells out to headless claude -p for in-browser chat." width="660">
</p>

Stockfish and the rule-based notes run locally. Chat and AI summaries use the selected provider.

---

## Installation

Two ways to use it (the goal-picker links at the top jump straight there). Either way you need
**nothing installed first**, no Python and no Stockfish: the app/installer fetches everything, using
[uv](https://docs.astral.sh/uv/) to download a compatible Python for you.

### 🎯 I just want to review my games

Zero terminal required. Open the app and it brings up a chess board in your browser, ready to
review a game from **any source**: paste or upload a PGN, or, if you
play on **Lichess** or **Chess.com**, just give it your username and it loads your recent games for you.

<a id="review-mac"></a>
**macOS: the app.** Download the zip from the
[Releases page](https://github.com/Chess-analysis-mcp/tintins-chess-analysis/releases). Unzipping it
gives you **`Tintin's AI Chess Analysis.app`**. Drag that into **Applications**, and open it.

- **First open:** it's unsigned, so macOS blocks it once. Double-click it (you'll get a "cannot
  verify" / "blocked" message, click **Done**), then go to **System Settings → Privacy &
  Security**, scroll down to the message about the app, and click **Open Anyway → Open**. You only
  do this once. *(On older macOS you can instead right-click the app → **Open** → **Open**.)*
- The app installs Stockfish + its Python env on first run (needs internet once), then opens the
  board. Its environment and your games/settings live in
  `~/Library/Application Support/Tintin AI Chess Analysis/`, **outside** the app, so your data
  survives updates. Setup problems show in a dialog; logs go to that folder's `launch.log`.

<a id="review-windows-linux"></a>
**Windows / Linux: the double-click launcher.** Three steps, no terminal, no GitHub account needed.

**Step 1: download the project as a ZIP.** On this project's GitHub page, scroll to the **top**,
click the green **`< > Code`** button, and choose **Download ZIP** (see the circled buttons below).

<p align="center">
  <img src="docs/screenshots/install_image.png" alt="On the GitHub page, click the green 'Code' button near the top right, then 'Download ZIP'." width="560">
</p>

**Step 2: unzip it.** Double-click the downloaded `.zip` to extract it. You'll get a folder named
something like **`tintins-chess-analysis`**; open it. (On Windows, if it opens "inside" the zip
first, drag the folder out to your Desktop, or right-click the zip → **Extract All**.)

**Step 3: double-click the launcher** inside that folder:

- **Windows:** **`Tintin's AI Chess Analysis.bat`** (if SmartScreen warns: **More info → Run anyway**)
- **Linux:** **`Tintin's AI Chess Analysis.command`**

The **first launch** installs everything (uv + Stockfish + the env) and can take a couple of
minutes; a loading page opens in your browser while it works. Every launch after opens straight to
the board.

**Once the board is open (any platform), load a game from wherever you play**, via the **Games**
panel, which has four tabs:

- **Paste PGN**: works for *everyone*. Paste any PGN, or **Upload .pgn** a file (e.g. a Chess.com
  export of one *or many* games), pick your side, and click **Analyze**; all games land in **My
  games**. This is the universal path, no account of any kind needed.
- **Lichess**: type any handle to fetch that player's recent games,
  and click **"Set as my account"** to make it yours: that drives **My games**, your coaching
  profile, and (in the app) auto-loading your latest game on launch.
- **Chess.com**: Enter any chess.com username to fetch that player's recent games, or press 
  **⟳ Sync new games** to retrieve any new games of your own if your Chess.com username is set.
- **My games**: saved games from all sources, including games waiting for analysis.

Your usernames are set under **⚙ Settings → Account** (or with the Lichess tab's button)
and saved server-side, so it's the same everywhere. **To quit:** just close the browser tab; the
server stops a few seconds later (and the launcher's terminal window closes itself).

### 🤖 I want it inside Claude Code

Run the one-command installer from the repo root, then reload Claude Code; the `chess` MCP server
is already registered in `.mcp.json` (no path editing; it runs via `uv`, which is machine-independent).

```bash
# macOS / Linux
./install.sh
```

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

The script is safe to re-run (each step is skipped if already done), prompts for your username, and
finishes with a self-check you can re-run any time:

```bash
uv run python -m server.doctor
```

Then open Claude Code in this folder, paste a PGN, and say *"analyze this game."* You also get the
web board for free; see [Usage](#usage).

<details>
<summary>Advanced: build the macOS .app yourself, or skip uv</summary>

**Build the `.app` from source** (instead of downloading it); produces the same bundle the
Releases page ships:

```bash
./scripts/build_app.sh        # → Tintin's AI Chess Analysis.app (in the repo root)
```

This needs a git checkout, not the source ZIP. Drag the app into **/Applications** and open it (first time, unsigned: double-click, then **System
Settings → Privacy & Security → Open Anyway**). The bundle is
immutable at runtime; its Python env + your data live under
`~/Library/Application Support/Tintin AI Chess Analysis/`. To customise the icon, replace
`assets/app_icon.png` (1024×1024) or drop an `assets/AppIcon.icns`, then rebuild. It still needs the
network on first run and the `claude` CLI for the in-browser chat.

**Skip uv (plain venv / conda).** The project is a standard `pyproject.toml`, so any Python 3.11+
environment works:

```bash
python3.11 -m venv .venv && source .venv/bin/activate   # or conda
pip install -r requirements.txt
```

Then in `.mcp.json` set `"command"` to that interpreter's absolute path (e.g.
`/abs/path/.venv/bin/python`) and `"args"` to `["-m", "server.mcp_server"]`, and run scripts with
that interpreter instead of `uv run python`.

</details>

### Prerequisites (what the app/installer handles for you)

- **Stockfish** is installed for you (via `brew` / `apt` / `winget`, or a direct download of the
  official build) and auto-detected, so no path setup is needed; set `STOCKFISH_PATH` only to force
  a custom build.
- **Internet** is needed for first-time setup only (Python, Stockfish, and the puzzle set). After
  that the board runs fully offline: chessground and chess.js are vendored, with no build step or CDN.
- **Optional AI** uses Claude Code by default. See [ChatGPT via Codex](#use-your-chatgpt-subscription-codex-cli) or [model settings](#run-the-ai-on-your-own-model-instead-of-claude) for alternatives.

---

## Usage

### Option A: the web board (no Claude Code required)

The quickest way to review a game. Pass a PGN file and which color you played:

```bash
uv run python scripts/run_web.py docs/examples/opera-game.pgn white
```

The board opens at `http://127.0.0.1:8765`. Try these steps with the sample game.

1. Choose **10.Nxb5** on the move strip. Read the local note and the line if Black accepts the sacrifice.
2. Select a count in **Report** to cycle through moves with that grade. **Moves** lists both sides.
3. Try a legal alternative and use **Return to position** to rejoin the game.
4. Toggle **Best lines** and **Threats**, then use ← / → or the graph to navigate.
5. Open **AI coach** to ask Snowie a follow-up question with your chosen provider.

See [how scoring works](docs/review.md), [the move coach and game library](docs/move-coach.md)
and [the phone layout](docs/screenshots/phone.png).

After the PGN path, use `white`, `black` or `auto` to choose the side to review.

**Browse & reopen past games (the Games panel).** A collapsible third column (toggle with the
**Games** button) lists games you can open in the board. The panel has four tabs: **My games**
(your saved library), **Lichess**, **Chess.com**, and **Paste PGN**. Paste
a PGN from anywhere, pick which color you played (or leave it on *auto*), and click **Analyze**. 
Click any game (or paste PGN data) and the board opens **immediately**; you can step through 
the moves with ← / → while the engine analysis runs in the background; the eval bar, win graph, 
mistake list and move notes fill in as soon as it finishes.

**Bulk-analyze a Chess.com export (multiple games at once).** Chess.com lets you download many
games as a single PGN file. In the **Paste PGN** tab, hit **Upload .pgn** (or paste the file's
contents). The first game opens on the board, and the rest are analyzed one by one in the background
while **My games** shows how many are "awaiting analysis". You can open other games meanwhile. If you
close the app first, the games it didn't get to stay in **My games**; open one to analyze it. It figures out which handle is *you*
(the player present in all the games) automatically; if it can't, type your username in the
optional box. Once a handle is recognized this way it's remembered, so future games from that
account (Chess.com *or* Lichess) fold into the same history and coaching profile.

### Option B: from the Claude Code terminal (MCP)

With the server registered in `.mcp.json`, open Claude Code in this directory (reload so it picks
up the `chess` server), then:

1. Paste a PGN and say *"analyze this game"* → Claude calls `mcp__chess__analyze_game`, narrates the
   mistakes, and gives you the board URL.
2. Ask *"why was move 4 bad?"* → Claude calls `mcp__chess__get_engine_line` and explains using the
   returned best line + refutation.
3. Ask *"review it as if I were a 2000 player"* → you get a **trial review** at another skill level. It
   is shown but never saved, so it doesn't affect your history or stats.

A game you already reviewed opens from its saved review. Ask for a new analysis to run the engine again.

Tools exposed: `mcp__chess__analyze_game`, `mcp__chess__fetch_games`, `mcp__chess__fetch_game`,
`mcp__chess__get_engine_line`, `mcp__chess__goto_mistake`, `mcp__chess__get_player_profile` (your
cross-game coaching profile, see below), and the puzzle-trainer pair `mcp__chess__next_puzzle` /
`mcp__chess__solve_puzzle` (drive the same puzzle session as the board; see
[Puzzle trainer](#puzzle-trainer)).

#### Example (terminal)

> **You:** *(paste PGN)* analyze this as white
>
> **Claude:** Your accuracy: 92.7%, a clean game. 3 flagged moments…
> 1. **Move 4: Nf3** was the big one. After 3…Nd4?? the crushing reply was **4. c3!**, kicking the
>    knight with nowhere to go (~+3.7). Instead 4. Nf3 invited 4…Nxf3+ and dropped to roughly equal.
> 2. **Move 10: Qf3** (a mistake, but you were already winning)…
>
> 📊 Open the interactive board: http://127.0.0.1:8765

### Snowie: the in-browser AI coach

Open **AI coach** for Snowie's position-aware chat. Claude Code remains the default.
Configure a local model, a hosted API or ChatGPT in **Settings → Engine & AI**.
The **Coach** note beside each move works independently of these optional services.

### Run the AI on your own model (instead of Claude)

The chat and AI coach can run on a model of your choosing instead of your Claude subscription, with
no Claude account or `claude` CLI at all. Anything exposing an OpenAI-compatible
`/v1/chat/completions` endpoint works, whether it runs on your own machine
([Ollama](https://ollama.com), LM Studio, llama.cpp, a [LiteLLM](https://github.com/BerriAI/litellm)
proxy) or is a hosted provider (OpenRouter, Groq, Together, DeepSeek, Mistral, Azure OpenAI, …).

Everything lives in **⚙ Settings → Engine & AI → Local or custom model**:

- **Any local server (one click):** start it and load a model (Ollama: `ollama pull
  qwen2.5-coder`), then click **Detect models**, pick a model, and **Save**. Detection understands
  both listing styles, so Ollama, LM Studio, llama.cpp and a LiteLLM proxy all work. If your server
  is not on Ollama's default port, type its **URL** first and then click Detect.
- **By hand:** fill in the server **URL** (e.g. `http://localhost:1234/v1` for LM Studio) and the
  **Model** name. Leave **API key** empty; local servers do not want one.
- **A hosted provider:** fill in its **URL** and **Model**, and paste its **API key**. The key is
  sent as `Authorization: Bearer <key>`, which is what almost every provider expects, so no gateway
  in front of it is needed. Azure OpenAI is auto-detected and gets its own `api-key` header instead.
  **Send as** forces one of those two. If a provider uses some other header, set
  `CHESS_LOCAL_LLM_API_KEY_HEADER` to its name, e.g. `X-Api-Key`.

Clear the **URL** to use the next enabled provider. The key is stored in `settings.json` under your data
directory, and is never sent to other devices that open the board over your network.

Quality depends on the model you point at, and the Stockfish analysis stays local either way. The
terminal MCP workflow still uses Claude; this covers the in-browser chat and coach summary.

### Use your ChatGPT subscription (Codex CLI)

Have a ChatGPT Plus or Pro plan? The chat, AI coach and puzzle coach can run on it through OpenAI's
[Codex CLI](https://developers.openai.com/codex/cli), at no extra cost and with no `claude` CLI.
One-time setup:

1. Install the Codex CLI (`npm install -g @openai/codex`, or see the link above).
2. Run `codex login` in a terminal and choose **Sign in with ChatGPT**.
3. In **Settings → Engine & AI → ChatGPT subscription**, select **Use my ChatGPT subscription** and **Save**. The line
   under it tells you whether Codex was found and is signed in. Leave **Model** blank to use
   Codex's default, or type one your plan offers.

When enabled, Codex receives the selected position, the played moves, Stockfish
evaluations and the flagged mistakes from both sides. The extra review context omits
raw PGN comments and player names. Puzzle questions stay separate from the open game.
Codex uses your ChatGPT allowance. On Windows the app also looks for the native desktop
binary if the terminal and desktop launchers have different paths.
A custom model URL takes precedence over this option, and this option over a Claude API key.

### Use an Anthropic API key instead of a Claude subscription

Also in **⚙ Settings → Engine & AI**, under **Claude API key**. Paste a key from
`console.anthropic.com` and the chat and coach run on the Anthropic API directly, with no `claude`
CLI and no login. Pick the model from the dropdown (Opus 5, Sonnet 5 or Haiku 4.5, with prices
shown); Opus 5 is the default.

This **bills your Anthropic account per token**, so it is not the cheap path: if you have a Claude
subscription, the default `claude` CLI already covers the AI at no extra cost. The key is worth it
only if you would rather pay per use than hold a subscription. A settings line always tells you
which backend is active, and a custom model URL or the ChatGPT option takes precedence over the
key if you set both.

Both this key and the custom-model key are stored on the computer running the app, in a
`settings.json` that is written owner-only, and neither is ever sent to a phone or any other device
that opens the board over your network.

---

## Puzzle trainer

A **tactics trainer** built into the same board. Flip the header switch from **Analyze** to
**Puzzles** and the whole workspace collapses to a calm, board-first solve layout: one big board,
one clear prompt, and a slim rail.

![Puzzle mode: a tactics position with the Solve / Storm switch, the Tactics / From your games source toggle, a "train my weaknesses" filter, easier/harder controls, the daily-streak flame, and the AI coach explaining why the tempting captures fail](docs/screenshots/puzzle_img1_chess.png)

- **Rated tactics with real Glicko-2.** Puzzles come from the CC0 **Lichess puzzle database**,
  sliced into rating-banded, theme-stratified shards. Each solve or miss moves your rating with a
  faithful **Glicko-2** update (the same system Lichess uses), and a quiet rating curve tracks your
  progress. A per-user seed means two players of the same rating get different, non-repeating
  streams from identical files.
- **The AI coach teaches the pattern.** Press **✨ Explain why** and the coach names the motif and
  walks the forced line, grounded in the puzzle's verified solution and its theme tags. On a miss it
  first shows concretely **why your move failed** (the engine refutation), then teaches the winning
  idea. This is the part a bare puzzle site can't do.
- **"From your games" mistake puzzles.** A second source resurfaces positions where **you actually
  blundered** in a past game as practice. These are engine-checked (any move that holds the eval is
  accepted, so positional spots allow several answers), badged with the matchup and date, and carry
  a **"replay in the full game"** link back to the review board. They stay **unrated** so your own
  losses never pollute the Glicko score, and space themselves out Anki-style as you get them right.
- **Train my weaknesses.** A toggle that biases puzzle selection toward the motifs your coaching
  profile says you miss most (forks, back-rank, loose conversion…), closing the loop between the
  games you played and the puzzles you drill.
- **Storm (timed rush).** A **⚡ Storm** sub-mode: solve as many as you can before the clock runs
  out, with a combo counter, bonus time for streaks, and a saved high score. Unrated by design, so
  it never touches your Glicko rating.
- **Flow-state extras.** A **daily streak** (consecutive days you've solved at least one), optional
  **auto-advance** to the next puzzle after a solve, and green/yellow/red square-blink feedback.
  Auto-advance and the animations are switches under **⚙ Settings → Puzzles**.

Everything degrades gracefully: the first puzzle serves instantly from a small vendored offline
baseline while the full set (~16 MB) downloads in the background; with no engine, only the static
tactics track shows; without an AI provider you can still solve puzzles and review
the engine lines. Puzzles are drivable from Claude Code too via the `mcp__chess__next_puzzle` /
`mcp__chess__solve_puzzle` tools, which share the same session as the board.

---

## Game history & coaching profile

**My games** combines locally saved Chess.com games, Lichess games and PGN imports.
It sorts by play time and shows the source and analysis state. In the app, linked accounts sync
on launch and every two minutes while the board is visible. Started any other way, the board looks for
new games when you open **My games**. Use **Sync** to refresh now.
Searching another username only browses games until you open one.

Imports are saved in `library.sqlite3` before Stockfish starts. Completed reviews
are recorded in the existing history and cache. Pending imports stay out of coaching
statistics. Back up the entire data folder with the app closed before upgrading.

- **Privacy.** Account sync and some optional features make network requests.
  Online coaching sends the question and relevant position data to your provider.
  You can turn off cross-game context in **Settings → Coaching**.
- **Mistake motifs.** Each flagged mistake is tagged with engine-free heuristics (hung pieces,
  missed forks, back-rank, time trouble, …) that build up your profile.
- **Game-mode aware.** Games are tagged bullet / blitz / rapid / classical, and the flagging
  thresholds scale by mode and by your skill level, so a bullet blunder is judged more leniently
  than a classical one.
- **Coaching profile.** A hybrid of a `recent` sliding window (so fixed weaknesses fade) and a
  `lifetime` view, with an "improving / slipping" trend. Available in the terminal via
  `mcp__chess__get_player_profile`, or fed to the board's chat.
- **Personalized chat.** The **"Personalize AI coach with my history"** setting (on by default) lets
  Snowie refer to recurring patterns when they help explain a position.

### Who is "you"? (identity & aliases)

History is keyed to a canonical player, not a username, so games across your Lichess and Chess.com
accounts merge into one profile. Set your handles in ⚙ Settings (or `CHESS_USERNAME` / `CHESS_ALIASES`)
and they all fold into one player, which also drives `player="auto"` side detection. To turn history
off entirely, set `CHESS_HISTORY=0`.

---

## Updating

Every install checks for a new release on launch and shows a banner when one is out. The banner is
dismissible per version, and **⚙ Settings → About** has a **Check for updates** button that always
re-checks on demand, plus the version you are on and where your data lives.

How the update is applied depends on how you installed:

| Install | Update |
| --- | --- |
| macOS `.app` | The banner walks you through it: download the new `…-macos.zip`, unzip, drag into Applications replacing the old one. A launched `.app` is read-only, so it cannot replace itself. |
| Double-click launcher (`.command` / `.bat`) | **Update now** stages it; the launcher applies it the next time you open the app. |
| `git clone`, run directly or via Claude Code | **Update now** runs `git pull --ff-only` right away, then asks you to restart. A checkout with uncommitted changes is refused untouched, so your work in progress is never stashed or clobbered; run `git pull` yourself once it is clean. |

Your games, analysis cache, puzzle progress and settings live outside the app folder, so updates
never touch them. Set `CHESS_UPDATE_CHECK=0` to turn the check off entirely.

---

## Configuration

Most people never need to configure anything. The common options live in the in-app **⚙ Settings**
panel (no file editing): your **username** and other accounts, an optional **Lichess token**, your
**skill level**, and puzzle preferences. **Engine & AI** contains the Stockfish path,
review depth and provider choices. Saving applies immediately, to both the standalone app and the Claude Code workflow (they
share one `settings.json`).

To use the board from a **phone or tablet**, turn on *Settings → Engine & AI → Allow other devices on
my network to connect* and restart the app, then press **📱 Phone** and scan the QR code with the
device (on the same Wi-Fi). The code carries a private pairing key that is held in memory only, so
other devices on the network can't use the board without it, and you re-scan after each restart. The
connection is plain HTTP, so still only do this on a network you trust.

Everything is also settable via environment variables (`settings.json` wins where both are set). The
handful worth knowing:

| Variable | Purpose |
| --- | --- |
| `STOCKFISH_PATH` | Force a specific Stockfish binary (otherwise auto-detected). |
| `CHESS_USERNAME` / `CHESS_ALIASES` | Your handle(s), for side-detection and merging history across accounts. |
| `CHESS_LOCAL_LLM_BASE_URL` / `CHESS_LOCAL_LLM_MODEL` | Run the AI on [your own model](#run-the-ai-on-your-own-model-instead-of-claude) instead of Claude. |
| `CHESS_LOCAL_LLM_API_KEY` / `CHESS_LOCAL_LLM_API_KEY_HEADER` | API key for a hosted provider, and (rarely needed) which header to send it in. |
| `CHESS_CODEX=1` / `CHESS_CODEX_MODEL` | Run the AI on [your ChatGPT subscription](#use-your-chatgpt-subscription-codex-cli) through the Codex CLI. |
| `CHESS_CODEX_PATH` | Optional absolute CLI path if several Codex versions are installed. |
| `CHESS_SWEEP_DEPTH` | Full-game search depth, default 16. Saved depth settings take priority. |
| `CHESS_ANTHROPIC_API_KEY` / `CHESS_ANTHROPIC_MODEL` | Run the AI on the Anthropic API with your own key (billed per token) instead of a Claude subscription. |
| `CHESS_UPDATE_CHECK=0` | Don't check for new releases. |
| `CHESS_HISTORY=0` / `CHESS_PUZZLES=0` | Turn off game history, or the puzzle trainer. |

The full list (analysis depths, ports, cache sizes, profile windows, data directory, puzzle knobs, …)
lives in `server/config.py`.

---

## Running the tests

```bash
uv sync --locked --extra dev
uv run --locked --extra dev pytest
```

The page's own logic is tested with Node (20.19+ or 22.7+), without any packages:

```bash
node --test tests/node/*.test.mjs
```

The tests in `tests/browser` drive the board in a real browser, on a desktop and a phone screen, and
are skipped unless you add it (macOS and Linux). `-n 8` runs eight at a time, which takes about two
minutes instead of eight:

```bash
uv run --locked --extra dev --extra browser playwright install --only-shell chromium
uv run --locked --extra dev --extra browser pytest tests/browser -n 8
```

The regular suite uses mocks. To include the historical sacrifice tests, set
`CHESS_TEST_ENGINE` to an extracted Stockfish 19 executable before running pytest.
These optional tests use no AI or account credentials.

---

## Project layout

```
server/              # Python: MCP tools, the board's web server, and the engine and coaching core
frontend/            # the board: plain HTML, CSS and JavaScript, no build step
scripts/             # start the board on its own, install, update and build helpers
docs/                # how scoring works, screenshots and example games
tests/               # Python, Node and real-browser tests
```

---

## Limitations / notes

- The web board is **no-build and vendored** (chessground & chess.js ship with it), so once set up
  it renders fully offline; only first-time setup needs the network.
- In-browser AI features use the selected provider and count toward its usage limits. Check suggested variations against the engine.
- Engine analysis is fixed-depth and cached for reproducibility, so evals can differ slightly from
  Lichess near classification boundaries. That's expected.

---

## FAQ

### How do I install the `claude` CLI, and how is it different from the Claude app?

The `claude` CLI (Claude Code) is a separate program that runs in your computer's **terminal**. It
is not the Claude desktop app or the claude.ai website, but it signs in with the **same Claude
subscription**, so there's no extra account, no API key, and no per-token bill. This tool uses the
CLI behind the scenes to write the plain-English coaching, which is why you need it installed and
logged in.

<details>
<summary><strong>Show installation steps</strong></summary>

<br>

Open a terminal and install Claude Code with one of these (the native install is recommended):

```bash
# macOS / Linux / WSL
curl -fsSL https://claude.ai/install.sh | bash

# Windows (PowerShell)
irm https://claude.ai/install.ps1 | iex
```

Or use a package manager: `brew install --cask claude-code` (macOS) or
`winget install Anthropic.ClaudeCode` (Windows).

Then run `claude` once and follow the prompt to log in with your Claude subscription. After that,
restart the app (or reload Claude Code) and the AI coach will work. Full details are in the
[Claude Code docs](https://docs.claude.com/en/docs/claude-code/overview).

</details>

> The engine review itself (the mistake list, eval bar, win graph, and arrows) works without the
> CLI. You only need it for the conversational coaching and the AI summaries.

---

## License & credits

Created and developed by **[Dmitri Demler](https://github.com/DimaPdemler)**.

Project website: **[chess-analysis-mcp.github.io/tintins-chess-analysis](https://chess-analysis-mcp.github.io/tintins-chess-analysis/)**.

This project is licensed under the **MIT License**. See [`LICENSE`](LICENSE).

With thanks to contributors:

- **[riskydissonance](https://github.com/riskydissonance)** and **[Leland Olney](https://github.com/JohnnyPrimus)**: Chess.com API integration.

It also stands on the shoulders of others:

- **[Stockfish](https://stockfishchess.org/)**: the chess engine doing the actual analysis.
  Stockfish is licensed under the **GNU GPL v3**; this project invokes it as a separate binary and
  does not include or modify its source. The app/launcher downloads the official Stockfish build
  when no system install is found.
- **[python-chess](https://python-chess.readthedocs.io/)** (GPL v3): PGN parsing, move
  generation, and board logic.
- **[chessground](https://github.com/lichess-org/chessground)** & **[chess.js](https://github.com/jhlywa/chess.js)**: the interactive board UI (vendored under `frontend/vendor/`, no CDN).
- **[Lichess puzzle database](https://database.lichess.org/#puzzles)** (CC0): the tactics puzzles behind the trainer.
- **Opening names** come from the **[Lichess `chess-openings`](https://github.com/lichess-org/chess-openings)** ECO dataset (CC0), vendored in `server/data/eco/`.
- **[FastAPI](https://fastapi.tiangolo.com/)**, **[uvicorn](https://www.uvicorn.org/)**,
  **[Pydantic](https://docs.pydantic.dev/)**, and the **[MCP](https://modelcontextprotocol.io/)**
  Python SDK power the server.

Trademarks (Lichess, Chess.com, Claude, Anthropic) belong to their respective owners; this is an
independent project not affiliated with any of them.
