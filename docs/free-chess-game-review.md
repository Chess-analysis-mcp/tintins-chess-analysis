---
title: "Free Chess Game Review: an Alternative to Chess.com's"
description: "Review as many chess games as you like for free. Stockfish checks every move and each one is explained in words. Works with Chess.com, Lichess and any PGN."
permalink: /free-chess-game-review/
---

# A free alternative to Chess.com Game Review

Tintin's AI Chess Analysis reviews as many of your games as you like, for free, and explains every move
in plain words. It is an open-source app that runs Stockfish on your own computer, and it works with games
from Chess.com, Lichess or any PGN.
{: .intro}

<div class="buttons">
  <a class="btn primary" href="https://github.com/Chess-analysis-mcp/tintins-chess-analysis/releases/latest">Download for Mac</a>
  <a class="btn secondary" href="/#start">Windows and Linux</a>
</div>

![A reviewed game: a brilliant knight sacrifice explained in words, a win graph, and a report on both players](/screenshots/review.png)

## How it compares

| | Tintin's AI Chess Analysis | Chess.com Game Review |
| --- | --- | --- |
| **Full reviews** | No limit | [One a day](https://www.chess.com/terms/game-review) without a paid plan, unlimited on Platinum and Diamond |
| **Cost** | Free and open source | Free account, or a paid membership for more |
| **Setup** | Download an app; the first launch takes a couple of minutes | Nothing to install |
| **Move explanations** | A short note on every move | [Coach explanations on all your moves](https://support.chess.com/en/articles/8562418-what-does-each-level-of-premium-membership-get-me) need a Diamond membership |
| **Games from** | Chess.com, Lichess and any PGN | Mainly games played on Chess.com |
| **On your phone** | Yes, while the app is running on a computer on the same Wi-Fi | Yes, in its own app |

Chess.com's limits were checked in December 2026 and may have changed since.

## Which one should you use?

**Stay with Chess.com** if you play there, review a game a day or less, and want everything in one place.
It needs no setup, and reviewing on your phone is much easier.

**Try this app** if you:

- run into the daily review limit
- play on both Chess.com and Lichess and want all your games in one history
- want to ask why a move was bad, and get an answer based on Stockfish's analysis
- want to see which mistakes you keep repeating across games
- prefer to keep your reviews on your own computer

You can also use both. If you play on Lichess, try its built-in computer analysis too: it needs no
download.

## What a review looks like

Here is a real example from Paul Morphy's Opera Game of 1858, reviewed from Black's side. White has just
sacrificed a knight on b5, and Black takes it with **10...cxb5**.

An engine alone shows the evaluation going from +3.1 to +5.0. The app marks the move as a **mistake** and
adds:

> This allows Bxb5+, which takes the pawn on b5 with check.

It also shows that Black's chance of winning fell from about 24% to 14%, and that **10...Qb4+** was better
because it leads to a queen trade. You can then play Qb4+ on the board and see how the engine answers.

These notes come from chess rules and Stockfish's lines, not from an AI, so they work offline.
[How the move notes work](/move-coach.html)

## How to review a Chess.com game for free

1. [Download the app](/#start) and open it. It fetches Stockfish the first time.
2. Open **Games** and choose the **Chess.com** tab.
3. Enter your username to load your recent games. You don't need to log in.
4. Click a game. You can step through it right away while the analysis runs.
5. Press **Next mistake** to go through your mistakes one by one.

For Lichess, use the **Lichess** tab. For anything else, paste the PGN or upload a file with many games.

## Common questions

### Is it really free?

Yes. The code is open source under the MIT license, and there is no account or paid version. The AI coach is
optional. It uses a Claude or ChatGPT plan you already have, a model on your computer, or an API key that
your provider bills.

### Will the accuracy match Chess.com's?

No, not exactly. Each site calculates accuracy its own way, so compare your scores within one tool. This
app's method is public: [how scoring works](/review.html).

### Does it find brilliant moves?

Yes. It marks good sacrifices as brilliant after an extra Stockfish check. Its rules differ from
Chess.com's, so the two won't always agree.

### Can I use it while I'm playing?

No. Use it only for finished games. Engine help during a game is cheating on Chess.com and Lichess.
