# Setting up the AI coach

The AI is optional. The game review, move notes, report, arrows and puzzles work with Stockfish
alone. You need an AI only for Snowie's chat, the written game summaries and the puzzle explanations.

Pick one:

| Option | What you need | Cost |
| --- | --- | --- |
| [Claude plan](#claude-plan) | Claude Code, signed in | Included in your plan |
| [ChatGPT plan](#chatgpt-plan) | Codex CLI, signed in (Plus or Pro) | Included in your plan |
| [Your own model](#your-own-model) | A local server, or a hosted provider's API key | Free locally, or what the provider charges |
| [Anthropic API key](#anthropic-api-key) | A key from `console.anthropic.com` | Billed per token |

Claude is used unless you pick something else in **⚙ Settings → Engine & AI**. If you set up several,
the app uses the first of these that is enabled: your own model, ChatGPT, the Anthropic API key, then
the Claude plan.

## Claude plan

The app uses Claude Code, the `claude` program that runs in your computer's **terminal**. It is not the
Claude desktop app or the claude.ai website, but it signs in with the **same Claude subscription**, so
there is no extra account, no API key and no per-token bill.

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

## ChatGPT plan

The app uses OpenAI's [Codex CLI](https://developers.openai.com/codex/cli), signed in with your ChatGPT
Plus or Pro plan. There is no API key and no per-token bill. One-time setup:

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

## Your own model

The coach can run on a model of your choosing, with no Claude or ChatGPT account. Anything exposing an OpenAI-compatible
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

Quality depends on the model you point at, and the Stockfish analysis stays local either way. Small local
models explain less well than Claude or ChatGPT.

## Anthropic API key

In **⚙ Settings → Engine & AI**, under **Claude API key**, paste a key from
`console.anthropic.com` and the chat and coach run on the Anthropic API directly, with no `claude`
CLI and no login. Pick the model from the dropdown (Opus 5, Sonnet 5 or Haiku 4.5, with prices
shown); Opus 5 is the default.

This **bills your Anthropic account per token**, so it makes sense only if you would
rather pay per use than hold a subscription. A line in Settings always tells you which AI is active.

Both this key and the custom-model key are stored on the computer running the app, in a
`settings.json` that is written owner-only, and neither is ever sent to a phone or any other device
that opens the board over your network.
