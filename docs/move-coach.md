# Move coach and game library

## Reading a move

Step through a completed review or click a move in the strip. The Coach message
uses chess rules and the saved principal variations. It works offline and does
not call a language model. The AI coach tab is still available for follow-up questions.

The explanation checks the legal position before and after the move. It looks
for checks, pins, attacks on multiple pieces, exposed material, defense, development,
opened lines, passed pawns and castling. For errors it also replays the engine's
reply and the recommended alternative. A same-square exchange calculation discounts
immediate recaptures. A piece is named as won only when the material gained is about its
value. After a trade or a longer exchange, the note gives the overall gain instead. A line illustrates a possible continuation. Only engine mate
scores are used to state a mate distance. Quiet positional judgments and combinations
beyond the saved line can be difficult to express, so some notes describe a concrete
board change without a claim about a long-term plan.

The AI coach and the terminal don't use these notes. They get the engine facts directly:
win chances, the better move and both lines.

## Brilliant moves

The starting point is [Chess.com's public classification guide](https://support.chess.com/en/articles/8572705-how-are-moves-classified-what-is-a-blunder-or-brilliant-etc).
The thresholds below are specific to this project. The platform's exact algorithm
and its adjustments for player strength are unavailable.

- Consider a Best or Good move losing at most 2.5 win-percentage points. Reject
  forced replies, narrow evasions, immediate recaptures, promotions, and castling.
- Check for an actual legal capture of an offered minor piece, rook or queen,
  worth at least two pawns more than material just gained. A legal exchange search
  must leave at least one pawn invested. For an offer of a different piece, the
  played piece has to participate in the ensuing tactic.
- Only candidates need a separate single-threaded depth-18 verification. Each search stops
  after three million positions, so sharp positions can't hold up a review and every computer
  reaches the same answer. Compare
  two root lines and check the position after the move independently. Accept the
  first choice or a second choice within 25 centipawns. Reject losing positions
  below −55 centipawns and positions with another win of at least +300. Below
  +50, require another choice at −80 or worse and a gap of at least 45 centipawns.
- Check the acceptance with Stockfish. Require at least +50 for the sacrificing
  side and a concrete forcing line, mate or multi-capture recovery. Closely matched
  alternatives require a larger investment and repeated checks. The defense can
  decline the sacrifice. The line under **If accepted** is conditional.
- A successful annotation preserves the base grade, score, engine line, evaluation,
  win chances and game rating. If verification fails, the ordinary grade remains.
  These conservative rules may miss positional sacrifices, later combinations or
  clever finishes in positions with multiple winning moves.

## Regression positions

Try the [Opera Game](examples/opera-game.pgn) or [four short PGN excerpts](examples/brilliant-positions.pgn).

Use `CHESS_TEST_ENGINE` to point to a Stockfish 19 executable and run
`uv run --extra dev pytest tests/test_brilliance_stockfish.py`. The tests use
positions reconstructed from published game scores and the actual reviewer.

| Historical position | Expected highlight |
|---|---|
| [Byrne–Fischer, 1956](https://www.chess.com/article/view/the-game-of-the-century) | 17…Be6 offers the queen |
| [Kasparov–Topalov, 1999](https://www.chessage.com/famous-games/kasparovs-immortal) | 24.Rxd4 invites a king hunt |
| [Morphy’s Opera Game, 1858](https://www.greychess.com/chess-lessons/famous-games/opera-game) | 10.Nxb5 opens lines |
| [Anderssen–Dufresne, 1852](https://www.chessage.com/famous-games/evergreen-game) | 21.Qxd7+ forces mate |

The Opera Game's 13.Rxd7 and 16.Qb8+ are intentional boundary cases. Both are
excellent but other lines are already winning. Negative controls include early
bishop and queen giveaways, development, equal trades and a queen recapture.
These are regression checks, not a population-wide precision or recall estimate.

## Library behavior

The library writes imports to `library.sqlite3` in the data directory before
starting Stockfish. Completed results still live in the existing history and
analysis cache. Pending imports are excluded from coaching statistics. Synced games and
all but the first game of an uploaded file are reviewed one at a time in the background,
and opening another game doesn't stop them. After a restart, the next sync resumes unfinished
synced games. Games left over from an upload wait in **My games** until you open them. A synced game that fails is tried once more, then waits in **My games**
for you to retry it. If the library file is damaged, reviewed games still open and list as usual. To preserve an existing score, opening a game uses its saved
review. Use **Reanalyze at current settings** to apply a changed depth.

In the double-click app, the board refreshes linked accounts on launch, when you return to
it and every two minutes while it is visible. Any other board does so when you open **My games**. **Automatically sync my games** and its recent-game
limit apply to Chess.com and Lichess alike. The My games **Sync** button requests a
refresh immediately, even with automatic sync off. Sync skips Chess960 and other variants.
The Chess.com and Lichess tabs only list games until you open one.

**My games** has one row per game, from your side when your username is known. Use
**Review other side** in the report for the opponent's.
A manual PGN needs no account. Source badges distinguish Chess.com, Lichess and
PGN imports. Older reviews infer the platform from PGN headers.

The library uses stable game links, including Chess.com feed and PGN links, or
player names, timestamp, starting position and moves when no link exists.
Two anonymous PGNs with identical moves and identical or absent identifying tags
cannot be distinguished reliably. Sorting uses UTC game time where available.
An unavailable upstream archive may delay new games. Local games remain accessible.
