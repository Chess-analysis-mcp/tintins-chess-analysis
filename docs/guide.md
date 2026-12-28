# Guide

- [The board](#the-board)
- [Loading games](#loading-games)
- [Puzzles](#puzzles)
- [Game history and coaching profile](#game-history-and-coaching-profile)
- [Phone and tablet](#phone-and-tablet)
- [Inside Claude Code](#inside-claude-code)
- [Updating](#updating)

See also [how scoring works](review.md) and [how the move notes work](move-coach.md).

## The board

Step through a game with ← / → or by clicking the win graph.

- **Arrows:** gray is the move you played, green is the engine's best moves (a thicker arrow is a better
  move), red is how your opponent answers a bad move you try, and yellow is what the opponent threatens.
  Toggle **Best lines** and **Threats**, or press `t` for threats.
- **Report** compares both players. Select a count to cycle through the moves with that grade.
  **Moves** lists both sides.
- **Try your own move** by dragging a piece, then use **Return to position** to rejoin the game.
- **AI coach** opens Snowie's chat about the position on the board.
- **Insights** shows your record, average accuracy, most common mistakes, weakest phase and most-played
  openings for a period you choose.

To try it with a sample game from a checkout:

```bash
uv run python scripts/run_web.py docs/examples/opera-game.pgn white
```

Use `white`, `black` or `auto` to choose the side to review. The board opens at `http://127.0.0.1:8765`.

## Loading games

The **Games** panel has four tabs:

- **Paste PGN**: works for *everyone*. Paste any PGN, or **Upload .pgn** a file (e.g. a Chess.com
  export of one *or many* games), pick your side, and click **Analyze**; all games land in **My
  games**. This is the universal path, no account of any kind needed.
- **Lichess**: type any handle to fetch that player's recent games,
  and click **"Set as my account"** to make it yours: that drives **My games**, your coaching
  profile, and (in the app) auto-loading your latest game on launch.
- **Chess.com**: enter any Chess.com username to fetch that player's recent games, or press
  **⟳ Sync new games** to retrieve any new games of your own if your Chess.com username is set.
- **My games**: saved games from all sources, including games waiting for analysis.

Click a game and the board opens **immediately**. You can step through the moves while the analysis runs
in the background; the eval bar, win graph and move notes fill in when it finishes.

**Several games at once.** Chess.com lets you download many
games as a single PGN file. In the **Paste PGN** tab, hit **Upload .pgn** (or paste the file's
contents). The first game opens on the board, and the rest are analyzed one by one in the background
while **My games** shows how many are "awaiting analysis". You can open other games meanwhile. If you
close the app first, the games it didn't get to stay in **My games**; open one to analyze it. It figures out which handle is *you*
(the player present in all the games) automatically; if it can't, type your username in the
optional box. Once a handle is recognized this way it's remembered, so future games from that
account (Chess.com *or* Lichess) fold into the same history and coaching profile.

## Puzzles

Switch from **Analyze** to **Puzzles** at the top of the board.

- **Rated tactics.** Puzzles come from the CC0 **Lichess puzzle database**. Your rating uses **Glicko-2**,
  the same system as Lichess, and a rating curve tracks your progress.
- **Explain why.** The coach names the pattern and walks through the line, using the puzzle's verified
  solution. If you missed it, it first shows why your move failed.
- **From your games.** Positions where you went wrong in your own games come back as practice. Any move
  that holds the evaluation is accepted, and each puzzle links back to the full game. They are unrated
  and come back less often as you get them right.
- **Train my weaknesses** picks more puzzles with the patterns your coaching profile says you miss most.
- **⚡ Storm.** Solve as many as you can before the clock runs out, with a combo counter, bonus time and
  a saved high score. It never changes your rating.
- **Daily streak** counts the days in a row you solved at least one puzzle. Auto-advance and the
  animations are switches under **⚙ Settings → Puzzles**.

A small set of puzzles comes with the app, and the full set (about 16 MB) downloads in the background.
Without an AI you can still solve puzzles and see the engine lines.

## Game history and coaching profile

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

## Phone and tablet

Turn on *Settings → Engine & AI → Allow other devices on
my network to connect* and restart the app, then press **📱 Phone** and scan the QR code with the
device (on the same Wi-Fi). The code carries a private pairing key that is held in memory only, so
other devices on the network can't use the board without it, and you re-scan after each restart. The
connection is plain HTTP, so still only do this on a network you trust.

[See the phone layout](screenshots/phone.png).

## Inside Claude Code

With the server registered in `.mcp.json`, open Claude Code in this directory (reload so it picks
up the `chess` server), then:

1. Paste a PGN and say *"analyze this game"* → Claude calls `mcp__chess__analyze_game`, narrates the
   mistakes, and gives you the board URL.
2. Ask *"why was move 4 bad?"* → Claude calls `mcp__chess__get_engine_line` and explains using the
   returned best line + refutation.
3. Ask *"review it as if I were a 2000 player"* → you get a **trial review** at another skill level. It
   is shown but never saved, so it doesn't affect your history or stats.

A game you already reviewed opens from its saved review. Ask for a new analysis to run the engine again.

The tools are `mcp__chess__analyze_game`, `mcp__chess__fetch_games`, `mcp__chess__fetch_game`,
`mcp__chess__get_engine_line`, `mcp__chess__goto_mistake`, `mcp__chess__get_player_profile` (your
[coaching profile](#game-history-and-coaching-profile)), and `mcp__chess__next_puzzle` /
`mcp__chess__solve_puzzle`, which share the current puzzle with the board.

To check your setup at any time, run `uv run python -m server.doctor`.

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
