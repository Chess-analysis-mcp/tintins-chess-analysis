---
title: "Chess MCP Server for Claude: Stockfish Game Review"
description: "A free, open-source chess MCP server. Claude reviews your games with Stockfish, explains your mistakes, fetches Lichess games and opens an interactive board."
permalink: /chess-mcp-server/
---

# A chess MCP server for Claude

This free, open-source MCP server lets Claude review your chess games with Stockfish. Paste a PGN in Claude
Code and say "analyze this game": Claude explains your mistakes using real engine lines and gives you a link
to an interactive board.
{: .intro}

<div class="buttons">
  <a class="btn primary" href="#install">Install</a>
  <a class="btn secondary" href="https://github.com/Chess-analysis-mcp/tintins-chess-analysis">View on GitHub</a>
</div>

![The board that opens alongside Claude, with a move explained in words, a win graph and a report on both players](/screenshots/review.png)

## Why give Claude a chess engine?

Language models can talk about chess well, but they are unreliable at working out what happens in a
position. Here, Stockfish does the calculating. Claude receives the evaluations, best moves and lines, and
turns them into an explanation.

For example, this is part of what Claude gets for one mistake in Paul Morphy's Opera Game:

```json
{
  "move_number": 10,
  "color": "black",
  "move_san": "cxb5",
  "classification": "mistake",
  "eval_before": -3.09,
  "eval_after": -5.03,
  "best_move_san": "Qb4+",
  "comment": "Win chance 24.3% → 13.6%. Better was Qb4+, then Nc3 Qxb3 axb3 Bb4. Played line: Bxb5+ Nbd7 O-O-O Rd8 Rxd7 Nxd7."
}
```

## Install

You need [Claude Code](https://docs.claude.com/en/docs/claude-code/overview) and Git. The installer sets up
Python and Stockfish.

**macOS and Linux**

```bash
git clone https://github.com/Chess-analysis-mcp/tintins-chess-analysis.git
cd tintins-chess-analysis
./install.sh
```

**Windows (PowerShell)**

```powershell
git clone https://github.com/Chess-analysis-mcp/tintins-chess-analysis.git
cd tintins-chess-analysis
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Then start Claude Code in that folder and approve the `chess` server if it asks. The folder already contains
the `.mcp.json` that registers it. To check the setup, run `uv run python -m server.doctor`.

## What you can ask

- "Analyze this game", followed by a PGN
- "Fetch my last five Lichess games and review the one I lost"
- "Why was move 14 bad?"
- "What if I had played Qb4+ instead?"
- "Review it as if I were a 2000 player"
- "What mistakes do I keep making?"
- "Give me a puzzle on my weak spots"

## The tools

| Tool | What it does |
| --- | --- |
| `analyze_game` | Reviews a whole PGN: accuracy for both players and a list of your mistakes |
| `get_engine_line` | Evaluates a position or a move, with the best line and the refutation |
| `goto_mistake` | Selects one of the mistakes and returns the position before it |
| `fetch_games` | Gets a player's recent Lichess games, filtered by speed, color or date |
| `fetch_game` | Gets one Lichess game from its link or ID |
| `get_player_profile` | Shows recurring mistakes, weakest phase and results by opening |
| `next_puzzle` | Gives you a puzzle near your level, or one from your own games |
| `solve_puzzle` | Checks your answer and returns the facts to explain it |

Chess.com games work too. Load them by username on the board, or paste the PGN into Claude.

## How it differs from a plain Stockfish server

A basic Stockfish MCP server evaluates one position at a time. This one is built around reviewing games:

- **It reviews the whole game** in one call and picks out the moves that mattered.
- **It has a board.** Claude and the board share the same review, so you can switch between them.
- **It remembers.** Your reviews build a profile of the mistakes you repeat.
- **It adjusts to you.** Smaller mistakes are flagged for stronger players.

If you only need an evaluation for a single position, a smaller server is simpler to set up.

## Common questions

### Does it send my games anywhere?

Stockfish and your game history stay on your computer. The review results that Claude reads go to Anthropic,
like anything else in your conversation.

### Does it work with other MCP clients?

It is a standard local (stdio) server, so other clients that can start one should be able to use it. The
setup here is written for Claude Code.

### Do I have to use the terminal?

No. The same review is available as [an app you double-click](/#start), with an optional AI coach built in.
See [the free game review](/free-chess-game-review/).
