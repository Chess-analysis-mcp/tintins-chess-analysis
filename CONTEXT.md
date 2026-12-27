# Chess review

A tool that analyses finished chess games, finds where a player went wrong and explains why.

## Language

**Game**:
One played chess game, whichever site or file it came from. It appears once in My games, however many times it is reviewed.
_Avoid_: Record, import

**Review**:
The analysis of one game from one player's side. A game can have two reviews, one per side.
_Avoid_: Analysis, report

**Trial review**:
A one-off look at a game using a different skill level from the user's own. It is shown but never saved. A game with no review yet also gets a normal one, and only that one counts in history and stats.
_Avoid_: Custom review, second review

**Reviewed side**:
The colour a review is about. It is not necessarily the user's own colour.
_Avoid_: You, player

**Explanation**:
A plain-English sentence about a move, written for people. It may leave details out but must never be false.
_Avoid_: Comment

**Engine facts**:
The win chances, better move and engine lines behind a move, which the AI coach relies on.
_Avoid_: Comment, evidence

**Sync**:
Automatically fetching the user's own new games from their linked Chess.com and Lichess accounts and reviewing them. Browsing someone's games is not a sync.
_Avoid_: Import, fetch

**Estimated game rating**:
A rough guess at the playing strength shown in one game. It is not the player's rating and says little on its own.
_Avoid_: Rating, performance, Elo

**Variant**:
A game played under rules or a starting setup other than standard chess, such as Chess960.

**Solved after a miss**:
A puzzle where the right move was found after a wrong one. For the rating it counts as a miss.
_Avoid_: Failed, solved with hints
