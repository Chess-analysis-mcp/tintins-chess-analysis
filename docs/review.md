# Game review

Open a completed game. The panel shows the engine's UCI name and the depth used for
that review. In **Settings → Engine & AI**, choose 14, 16, 18 or 20 for subsequent
reviews. Higher depths can be considerably slower. Choose **Reanalyze at current settings**
in the report to apply a new depth to a saved game.
The live **Best lines** switch deepens the current position separately. Its three
candidate lines do not change the stored score. Positive evaluation numbers favor
White. The bar's physical orientation follows the board.

## Score calculation

1. A fixed-depth, single-line Stockfish search evaluates the positions on both sides
   of each move. We preserve the underlying centipawn or mate values. Depth does
   not depend on either player's rating. The engine can still change its mind
   at another depth, especially in tactical positions.
2. We use the [published Lichess move curve](https://lichess.org/page/accuracy)
   with centipawns limited to ±1,000. A forced mate maps to an endpoint. Legal
   moves with no alternative and moves matching the engine's first choice receive
   full credit even when the next search changes its evaluation.
3. For each side, take the mean of the arithmetic score and the shifted harmonic
   score. For scores `a`, the latter is `n / sum(1 / (a + 10)) - 10`. A costly
   mistake counts more than in a simple average. The ten-point offset prevents
   one zero from wiping out the entire harmonic component. Phase scores use the
   same method on the displayed move scores. Phase boundaries are heuristics.
4. Labels use win-chance losses. Coaching sensitivity and time control affect
   flags for the reviewed player. The opponent's labels use standard thresholds.
   Changing the reviewed side can therefore change labels. Neither person's
   Elo determines the accuracy or the game-rating calculation.

A review asked for at another skill level (from the terminal, or as the third argument of
`scripts/run_web.py`) is a trial: it is shown but never saved, and counts in no statistics.

[ChessRank](https://chessrank.org/blog/how-chess-accuracy-is-calculated) also
blends means. Its opening evaluations, move calibration and exact weights differ.
This implementation is local and makes no call to an external grading service.

A game drawn by repetition or the fifty-move rule ends at 50%. Earlier in a game, a draw
that could merely be claimed is still judged by the engine. Standard chess and Chess960
can be reviewed; other variants are refused.

## Estimated game rating

This is off by default. Turn it on in **Settings → Coaching**. Treat it as a curiosity:
over 34 games from one player rated around 1200, the estimates ranged from 200 to 2500 and
missed the player's rating by about 430 points on average.

We count choices separately for White and Black. Skip single legal moves, positions
after a named opening move in the first 30 plies, and positions already outside
5–95% win chances. Keep genuine losses of at least five percentage points even in
book or one-sided positions. No usable decisions produces a dash.

Apply the same blend to the remaining moves. For `n` decisions and blended score
`A`, use `S = (n × A + 10 × 76) / (n + 10)`. The fixed reference of ten moves at
76% pulls short samples toward 1200. Report `100 × (S - 64)`, rounded to the
nearest 50, bounded between 100 and 3000.

The scale is inspired by [Larry Kaufman's rapid study](https://www.chess.com/blog/hissha/accuracy-and-ratings-on-chess-com).
That analysis relates average Chess.com accuracy to ratings over many 10+0 games.
Here the scoring function, selection of decisions, regularization and one-game
sample are different. This estimate has no measured prediction interval and is
particularly uncertain in short, one-sided or very fast games. It does not update
any account rating. [ChessRank describes](https://chessrank.org/blog/chess-com-game-rating-explained)
a different approach that incorporates PGN ratings.

## Updating an existing collection

The engine comes from the user's configured executable. To use
[Stockfish 19](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19),
select its extracted binary in **Settings → Engine & AI → Stockfish path**.
The stand-alone installer retains its original engine pins.

The board opens a saved review whatever settings it was made with, until you choose
**Reanalyze at current settings**. That button, the terminal and the script below run the
engine only if the depth, engine path and timestamp, hash, threads or skill level changed
since. From the terminal you can also ask for a fresh analysis. A review saved before this scoring update is rescored from its
saved win chances when you open it. That takes no engine time and keeps its AI summary,
but the opponent's engine lines and **!!** marks only appear after **Reanalyze at current
settings**. Reanalyzing keeps the AI summary too; its text may quote the old accuracy.

**My games** keeps showing the previous score for games that have no saved review. Accuracy
averages and "improving" or "slipping" trends use only scores from the current formula, so
the update itself never looks like a change in form.

To refresh everything at once, close the board and run
`uv run python scripts/review_history.py` from the project root with the same data directory
as the launcher. This may take a while. It does not call an AI provider.

## Verification

Run `uv run --extra dev pytest`; [Settings and development](settings-and-development.md#run-the-tests) also describes the Node and browser tests. For manual checks, open a completed game, compare
the two player scores, step through a mistake, flip the board, try an alternative,
and return to the game. Check the game list with two games played on the same day
and imported in reverse order. Test desktop and phone layouts, the personal puzzle
source, and the connection check in Engine & AI. When testing chat with a real
account, verify the answer against the displayed position and engine response.
