# Settings and development

## Settings

Most people never need to configure anything. The common options are in **⚙ Settings** on the board.
Saving applies immediately, to both the app and Claude Code, because they share one `settings.json`.

Everything can also be set with environment variables (`settings.json` wins where both are set):

| Variable | Purpose |
| --- | --- |
| `STOCKFISH_PATH` | Force a specific Stockfish binary (otherwise auto-detected). |
| `CHESS_USERNAME` / `CHESS_ALIASES` | Your handle(s), for side-detection and merging history across accounts. |
| `CHESS_LOCAL_LLM_BASE_URL` / `CHESS_LOCAL_LLM_MODEL` | Run the AI on [your own model](ai-setup.md#your-own-model). |
| `CHESS_LOCAL_LLM_API_KEY` / `CHESS_LOCAL_LLM_API_KEY_HEADER` | API key for a hosted provider, and (rarely needed) which header to send it in. |
| `CHESS_CODEX=1` / `CHESS_CODEX_MODEL` | Run the AI on [your ChatGPT plan](ai-setup.md#chatgpt-plan) through the Codex CLI. |
| `CHESS_CODEX_PATH` | Optional absolute CLI path if several Codex versions are installed. |
| `CHESS_SWEEP_DEPTH` | Full-game search depth, default 16. Saved depth settings take priority. |
| `CHESS_ANTHROPIC_API_KEY` / `CHESS_ANTHROPIC_MODEL` | Run the AI on the Anthropic API with your own key (billed per token) instead of a Claude subscription. |
| `CHESS_UPDATE_CHECK=0` | Don't check for new releases. |
| `CHESS_HISTORY=0` / `CHESS_PUZZLES=0` | Turn off game history, or the puzzle trainer. |

The full list is in `server/config.py`.

## How it fits together

One Python process holds one Stockfish engine pool and one review session. The board's web server and
the MCP server for Claude Code run in that same process, so the terminal and the board always show the
same analysis. Stockfish and the move notes run on your computer. Chat and summaries go to the AI you chose.

```
server/              # Python: MCP tools, the board's web server, and the engine and coaching core
frontend/            # the board: plain HTML, CSS and JavaScript, no build step
scripts/             # start the board on its own, install, update and build helpers
docs/                # how scoring works, screenshots and example games
tests/               # Python, Node and real-browser tests
```

## Build the app

Windows and Linux run straight from the project folder, so there is nothing to build. On macOS, this
builds the same `.app` as the Releases page:

```bash
./scripts/build_app.sh        # → Tintin's AI Chess Analysis.app (in the repo root)
```

This needs a git checkout, not the source ZIP. Drag the app into **/Applications** and open it (first time, unsigned: double-click, then **System
Settings → Privacy & Security → Open Anyway**). The bundle is
immutable at runtime; its Python env + your data live under
`~/Library/Application Support/Tintin AI Chess Analysis/`. To customise the icon, replace
`assets/app_icon.png` (1024×1024) or drop an `assets/AppIcon.icns`, then rebuild. It still needs the
network on first run.

## Use your own Python instead of uv

The project is a standard `pyproject.toml`, so any Python 3.11+
environment works:

```bash
python3.11 -m venv .venv && source .venv/bin/activate   # or conda
pip install -r requirements.txt
```

Then in `.mcp.json` set `"command"` to that interpreter's absolute path (e.g.
`/abs/path/.venv/bin/python`) and `"args"` to `["-m", "server.mcp_server"]`, and run scripts with
that interpreter instead of `uv run python`.

## Run the tests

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
