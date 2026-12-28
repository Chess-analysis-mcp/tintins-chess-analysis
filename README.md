# Tintin's AI Chess Analysis

[![CI](https://github.com/Chess-analysis-mcp/tintins-chess-analysis/actions/workflows/ci.yml/badge.svg)](https://github.com/Chess-analysis-mcp/tintins-chess-analysis/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Website](https://img.shields.io/badge/Website-chess--analysis--mcp.github.io-2ea44f)](https://chess-analysis-mcp.github.io/tintins-chess-analysis/)

Stockfish reviews your whole chess game, and every move gets a note in plain words. Want to know more?
Ask **Snowie**, your AI coach, who answers from the engine's analysis instead of guessing. There is a
puzzle trainer too.

![A brilliant knight sacrifice from Paul Morphy's Opera Game, explained in words next to a report on both players](docs/screenshots/review.png)

It's free and runs on your own computer. The AI coach is **optional** and works with an existing Claude
or ChatGPT plan, or your own model. [See the website](https://chess-analysis-mcp.github.io/tintins-chess-analysis/)
for a quick tour.

## Installation

You don't need to install anything first. The app fetches Stockfish and everything else the first time
you open it, which takes a couple of minutes and needs the internet.

<a id="-i-just-want-to-review-my-games"></a><a id="review-mac"></a>
### Mac

1. Download the zip from the
   [latest release](https://github.com/Chess-analysis-mcp/tintins-chess-analysis/releases/latest) and unzip it.
2. Drag **Tintin's AI Chess Analysis.app** into **Applications** and open it.
3. The app is unsigned, so macOS blocks it the first time. Click **Done**, go to **System Settings →
   Privacy & Security**, scroll down and click **Open Anyway**. You only do this once.

<a id="review-windows-linux"></a>
### Windows and Linux

1. [Download the ZIP](https://github.com/Chess-analysis-mcp/tintins-chess-analysis/archive/refs/heads/main.zip)
   and unzip it. On Windows, right-click it and choose **Extract All**.
2. Open the folder and double-click the launcher:
   - **Windows:** `Tintin's AI Chess Analysis.bat`. If SmartScreen warns you, choose **More info → Run anyway**.
   - **Linux:** `Tintin's AI Chess Analysis.command`

### Then load a game

The board opens in your browser. Enter your **Lichess** or **Chess.com** username to load your recent
games, or paste any PGN. To quit, close the browser tab.

If Stockfish isn't found, set its path in **⚙ Settings → Engine & AI** or with `STOCKFISH_PATH`.

## What you get

- **Every move explained in words**, with no AI or internet needed
- **An interactive board** where you can try your own moves and see how the engine answers
- **A report on both players**, with accuracy, move grades, brilliant moves and a win graph
- **Snowie, the AI coach** 🐶, for questions about any move and a summary of the game
- **A coaching profile** that tracks the mistakes you keep making across games
- **Automatic sync** of your new Lichess and Chess.com games
- **The same board on your phone or tablet**, over your Wi-Fi

The [guide](docs/guide.md) covers all of it in detail.

## Connect the AI coach

Choose one. The [setup page](docs/ai-setup.md) has the steps for each.

| Use | You need |
| --- | --- |
| [Your Claude plan](docs/ai-setup.md#claude-plan) | Claude Code, signed in |
| [Your ChatGPT plan](docs/ai-setup.md#chatgpt-plan) | Codex CLI, signed in |
| [Your own model](docs/ai-setup.md#your-own-model) | Ollama, LM Studio or another server, or a hosted provider's API key |
| [An Anthropic API key](docs/ai-setup.md#anthropic-api-key) | A key, billed per token |

## Puzzles

![Puzzle mode: a solved mate in two, the new puzzle rating, and the AI coach explaining the attack on f7](docs/screenshots/puzzle_img1_chess.png)

Switch to **Puzzles** at the top of the board for rated tactics from the Lichess database. Snowie explains
the idea behind each solution. You can also practice positions from your own games, or play **Storm**
against the clock. [More about puzzles](docs/guide.md#puzzles)

<a id="-i-want-it-inside-claude-code"></a>
## Optional: use it inside Claude Code

The same reviews are available as an MCP server. Clone or download this project, then run the installer
in its folder:

```bash
# macOS / Linux
./install.sh
```

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Reload Claude Code in that folder, paste a PGN and say *"analyze this game."* You get the web board too.
[What you can ask for](docs/guide.md#inside-claude-code)

## Updating

The app tells you when a new version is out. On a Mac you download the new version; on Windows and
Linux you click **Update now**. Your games and settings are kept. [Details](docs/guide.md#updating)

## Privacy

Games, reviews and settings stay on your computer. The app goes online to fetch your games, download
puzzles, look up endgames for the coach and check for updates. If you use an online AI, your question goes
to that provider with the position and the engine's analysis. Your recurring mistakes are sent too, unless
you turn that off in **⚙ Settings → Coaching**.

## Contributing

Issues and pull requests are welcome. [Settings and development](docs/settings-and-development.md) covers
the project layout, tests and building the app. See also [how scoring works](docs/review.md) and
[how the move notes work](docs/move-coach.md).

## License and credits

Created by **[Dmitri Demler](https://github.com/DimaPdemler)** and licensed under the [MIT License](LICENSE).

With thanks to the contributors:

- **[FloopyG](https://github.com/FloopyG)**: the 2.4 redesign of the board and reports, the move
  explanations and the brilliant move check
- **[riskydissonance](https://github.com/riskydissonance)** and **[Leland Olney](https://github.com/JohnnyPrimus)**: Chess.com support
- **[Ulthran](https://github.com/Ulthran)**: security hardening
- **[rmarabini](https://github.com/rmarabini)**: finding models on any local server
- **[Vishal Habib](https://github.com/vishalhabib99)**: an installation fix

It is built on:

- **[Stockfish](https://stockfishchess.org/)** (GNU GPL v3), run as a separate program. The app downloads
  the official build and does not include or change its source.
- **[python-chess](https://python-chess.readthedocs.io/)** (GPL v3),
  **[chessground](https://github.com/lichess-org/chessground)** and **[chess.js](https://github.com/jhlywa/chess.js)**
- The **[Lichess puzzle database](https://database.lichess.org/#puzzles)** and
  **[opening names](https://github.com/lichess-org/chess-openings)** (both CC0)
- **[FastAPI](https://fastapi.tiangolo.com/)**, **[uvicorn](https://www.uvicorn.org/)**,
  **[Pydantic](https://docs.pydantic.dev/)** and the **[MCP](https://modelcontextprotocol.io/)** Python SDK

Lichess, Chess.com, Claude, Anthropic, ChatGPT and OpenAI are trademarks of their owners. This is an
independent project, not affiliated with any of them.
