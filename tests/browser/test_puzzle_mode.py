"""Puzzle mode: solving, the coach, the player's own mistakes and Storm."""
import re

import chess
import pytest

pytest.importorskip("playwright", reason="needs Playwright (pip install playwright)")

from harness import BEFORE_MATE, KNIGHT_LOSS, QUEEN_LOSS, after, expect, game_at, puzzles_by_position


@pytest.fixture
def trainer(open_board):
    return open_board()


def verdict(board):
    return board.page.locator("#pz-verdict")


def rating(board):
    return board.page.locator("#pz-rating")


def rating_becomes(board, good, what):
    board.eventually(lambda: float(rating(board).inner_text().split()[-1]), good, what)


def next_puzzle(board, old):
    board.button("Next puzzle").click()
    return board.puzzle(other_than=old)


def long_puzzle(board):
    """Skip to a puzzle that takes at least two moves."""
    puzzle = board.puzzle_mode()
    while len(puzzle.line) < 3:
        board.button("Skip").click()
        puzzle = board.puzzle(other_than=puzzle)
    return puzzle


# --- solving ----------------------------------------------------------------------------------------
def test_solving_a_puzzle(trainer):
    page = trainer.page
    puzzle = trainer.puzzle_mode()
    trainer.white_at_bottom(puzzle.start.turn == chess.WHITE)
    side = "White" if puzzle.start.turn == chess.WHITE else "Black"
    expect(page.locator("#pz-prompt")).to_contain_text(f"{side} to move")
    expect(rating(trainer)).to_have_text("Puzzle · 1500")
    puzzle.solve(trainer)
    expect(verdict(trainer)).to_contain_text("Solved!")
    expect(verdict(trainer)).to_contain_text(re.compile(r"1500 → 1\d+ \(\+\d+\)$"))
    trainer.shows(puzzle.at(len(puzzle.line)))
    rating_becomes(trainer, lambda r: r > 1500, "a higher rating")
    expect(page.locator("#pz-streak")).to_contain_text("streak 1")
    next_puzzle(trainer, puzzle)
    expect(verdict(trainer)).to_be_hidden()


def test_solving_after_a_miss_costs_rating(trainer):
    puzzle = trainer.puzzle_mode()
    trainer.play(puzzle.wrong_move())
    expect(trainer.page.locator("#pz-status")).to_contain_text("Not quite")
    trainer.shows(puzzle.start)  # the piece goes back
    puzzle.solve(trainer)
    expect(verdict(trainer)).to_contain_text(re.compile(r"Solved after a miss  1500 → 1\d+ \(-\d+\)$"))
    expect(trainer.page.locator("#pz-status")).to_have_text("")  # no longer asks to try again
    rating_becomes(trainer, lambda r: r < 1500, "a lower rating")


def test_a_hint_makes_the_puzzle_unrated(trainer):
    puzzle = trainer.puzzle_mode()
    trainer.button("Hint", exact=True).click()
    expect(trainer.page.locator("#pz-status")).to_contain_text(f"move the piece on {puzzle.line[0][:2]}")
    puzzle.solve(trainer)
    expect(verdict(trainer)).to_contain_text("unrated")
    expect(rating(trainer)).to_have_text("Puzzle · 1500")


def test_showing_the_solution_and_stepping_through_it(trainer):
    page = trainer.page
    puzzle = long_puzzle(trainer)
    trainer.button("Show solution").click()
    expect(verdict(trainer)).to_contain_text("Solution shown")
    expect(rating(trainer)).to_have_text("Puzzle · 1500")
    last = len(puzzle.line)
    label = page.locator("#pz-review-label")
    expect(label).to_contain_text(f"Move {last} / {last}")
    trainer.shows(puzzle.at(last))
    trainer.shows_arrow("green")
    page.locator("#pz-review-prev").click()
    trainer.shows(puzzle.at(last - 1))
    page.locator("#pz-review-next").click()
    trainer.shows(puzzle.at(last))
    expect(page.locator("#pz-review-next")).to_be_disabled()
    for _ in range(last):
        page.keyboard.press("ArrowLeft")
    trainer.shows(puzzle.start)
    expect(label).to_have_text("Start position")
    page.keyboard.press("ArrowRight")
    trainer.shows(puzzle.at(1))


def test_skipping_and_choosing_difficulty(trainer):
    page = trainer.page
    puzzle = trainer.puzzle_mode()
    trainer.button("Skip").click()
    puzzle = trainer.puzzle(other_than=puzzle)
    for name in ("harder", "easier"):
        with page.expect_response(re.compile(rf"/api/puzzle/next\?.*difficulty={name}")):
            trainer.button(name).click()
        puzzle = trainer.puzzle(other_than=puzzle)
    page.get_by_label("Train my weaknesses").check()
    trainer.puzzle(other_than=puzzle)
    expect(rating(trainer)).to_have_text("Puzzle · 1500")


def test_going_back_to_the_previous_puzzle(trainer):
    first = trainer.puzzle_mode()
    first.solve(trainer)
    expect(verdict(trainer)).to_contain_text("Solved!")
    trainer.button("Explain why").click()
    expect(trainer.page.locator("#pz-explain-out")).to_contain_text("Develop your pieces first.")
    second = next_puzzle(trainer, first)
    trainer.page.locator("#pz-prev").click()
    trainer.shows(first.at(len(first.line)))
    expect(verdict(trainer)).to_contain_text("Solved!")
    expect(trainer.page.locator("#pz-explain-out")).to_contain_text("Develop your pieces first.")
    third = next_puzzle(trainer, first)
    assert third.id != second.id
    third.solve(trainer)
    expect(verdict(trainer)).to_contain_text("Solved!")


def test_the_next_puzzle_can_start_by_itself(open_board):
    board = open_board(env={"CHESS_PUZZLE_AUTO_ADVANCE": "1"})
    first = board.puzzle_mode()
    first.solve(board)
    expect(verdict(board)).to_contain_text("Solved!")
    second = board.puzzle(other_than=first)
    expect(board.page.locator("#pz-prev")).to_be_visible()
    second.solve(board)
    expect(verdict(board)).to_contain_text("Solved!")
    board.button("Explain why").click()  # wanting to study it stops the countdown
    expect(board.page.locator("#pz-chat")).to_be_visible()
    board.stays(second.at(len(second.line)), 2500)


def test_a_reload_resumes_the_same_puzzle(trainer):
    puzzle = long_puzzle(trainer)
    puzzle.solve(trainer, moves=1)
    trainer.shows(puzzle.at(2))
    trainer.reload()
    trainer.shows(puzzle.at(2))
    expect(trainer.page.locator("#pz-status")).to_contain_text("Resumed")
    for i in range(2, len(puzzle.line), 2):
        trainer.shows(puzzle.at(i))
        trainer.play(puzzle.line[i])
    expect(verdict(trainer)).to_contain_text("Solved!")


def test_rating_progress(trainer):
    puzzle = trainer.puzzle_mode()
    puzzle.solve(trainer)
    expect(verdict(trainer)).to_contain_text("Solved!")
    next_puzzle(trainer, puzzle).solve(trainer)
    expect(verdict(trainer)).to_contain_text("Solved!")
    progress = trainer.page.locator("#pz-progress")
    expect(progress).to_contain_text("Rating")
    expect(progress.locator("svg")).to_be_hidden()
    progress.get_by_role("button").click()
    expect(progress.locator("svg")).to_be_visible()


def test_themes_to_work_on(open_board, tmp_path):
    (tmp_path / "earlier" / "puzzles").mkdir(parents=True)
    (tmp_path / "earlier" / "puzzles" / "state.json").write_text(
        '{"version": 1, "user_seed": 7, "by_theme": {"fork": {"seen": 10, "solved": 2}}}')
    board = open_board(data=tmp_path / "earlier")
    board.puzzle_mode()
    fork = board.page.locator("#pz-statcard").get_by_text("fork")
    expect(fork).to_be_hidden()
    board.button("Work on").click()
    expect(fork).to_have_text(re.compile("20%"))


# --- the coach ------------------------------------------------------------------------------------------
def test_explanation_and_follow_up(trainer, outside):
    page = trainer.page
    puzzle = trainer.puzzle_mode()
    puzzle.solve(trainer)
    expect(verdict(trainer)).to_contain_text("Solved!")
    expect(page.locator("#pz-chat")).to_be_hidden()
    outside.ai_reply = "It is a **fork**."
    trainer.button("Explain why").click()
    expect(page.locator("#pz-explain-out").locator("strong, b")).to_have_text("fork")
    outside.ai_reply = "Both pieces are attacked."
    ask = page.get_by_label("Ask a follow-up question")
    ask.fill("Why does it work?")
    page.locator("#pz-chat-send").click()
    chat = page.locator("#pz-chat-messages .chat-msg")
    expect(chat).to_have_text(["Why does it work?", "Both pieces are attacked."])
    assert "It is a **fork**." in [m["content"] for m in outside.ai_prompts[-1]], "the explanation was forgotten"
    ask.fill("Which ones?")
    ask.press("Enter")
    expect(chat).to_have_text(["Why does it work?", outside.ai_reply, "Which ones?", outside.ai_reply])
    earlier = [m["content"] for m in outside.ai_prompts[-1][:-1]]
    assert any("Both pieces are attacked." in text for text in earlier), "the follow-up lost the conversation"
    next_puzzle(trainer, puzzle)
    expect(chat).to_have_count(0)


def test_a_failing_coach_can_be_asked_again(trainer, outside):
    trainer.expect_error("/api/puzzle/explain")
    puzzle = trainer.puzzle_mode()
    puzzle.solve(trainer)
    outside.ai_status = 500
    trainer.button("Explain why").click()
    expect(trainer.page.locator("#pz-explain-out")).to_contain_text("HTTP 500")
    outside.ai_status = 200
    trainer.button("Explain why").click()
    expect(trainer.page.locator("#pz-explain-out")).to_contain_text("Develop your pieces first.")


# --- the player's own games ---------------------------------------------------------------------------------
# Position before each mistake -> (the move played in the game, the better move).
OWN_MISTAKES = {
    game_at(KNIGHT_LOSS).board_fen(): ("f3e5", "c4d5"),
    game_at(QUEEN_LOSS).board_fen(): ("h5f7", "h5c5"),
    after("e4 e5 Bc4 Nc6 Qh5".split(), BEFORE_MATE).board_fen(): ("g8f6", "d8f6"),
}


def own_puzzle(board, other_than=None):
    return board.eventually(board.pieces, lambda p: p in OWN_MISTAKES and p != other_than, "one of my mistakes")


def test_practising_my_own_mistakes(board):
    page = board.page
    board.puzzle_mode()
    board.page.get_by_role("tab", name="From your games").click()
    position = own_puzzle(board)
    played, better = OWN_MISTAKES[position]
    expect(page.locator("#pz-prompt")).to_contain_text("Find a better move than you played")
    expect(page.locator("#pz-source-badge")).to_contain_text(re.compile(r"From your game · vs (Rival|Mater)"))
    board.shows_arrow("grey")
    board.play(played)
    expect(page.locator("#pz-status")).to_contain_text("Still drops too much")
    board.shows(position)
    board.play(better)
    expect(verdict(board)).to_have_text("✓ Solved after a miss")
    expect(page.get_by_text("replay in full game")).to_be_visible()
    expect(rating(board)).to_have_text("Puzzle · 1500")  # never rated

    board.button("Next puzzle").click()
    position = own_puzzle(board, other_than=position)
    board.button("Hint", exact=True).click()
    expect(page.locator("#pz-status")).to_contain_text(OWN_MISTAKES[position][1][:2])
    board.button("Show solution").click()
    expect(verdict(board)).to_contain_text("Solution shown")
    solved = chess.Board(None)
    solved.set_board_fen(position)
    solved.turn = solved.piece_at(chess.parse_square(OWN_MISTAKES[position][1][:2])).color
    solved.push_uci(OWN_MISTAKES[position][1])
    board.shows(solved)

    board.reload()  # the choice of source is remembered
    own_puzzle(board)
    board.page.get_by_role("tab", name="Tactics").click()
    board.puzzle()


def test_replaying_a_mistake_in_its_game(board):
    board.puzzle_mode()
    board.page.get_by_role("tab", name="From your games").click()
    position = own_puzzle(board)
    board.play(OWN_MISTAKES[position][1])
    expect(verdict(board)).to_contain_text("Better than your game move")
    board.page.get_by_text("replay in full game").click()
    board.review_ready()
    board.shows(position)


def test_no_own_mistakes_yet(trainer):
    trainer.expect_error("/api/puzzle/next")
    trainer.puzzle_mode()
    trainer.page.get_by_role("tab", name="From your games").click()
    expect(trainer.page.locator("#pz-status")).to_contain_text("No mistake puzzles yet")
    trainer.page.get_by_role("tab", name="Tactics").click()
    trainer.puzzle()


# --- entering and leaving ---------------------------------------------------------------------------------------
def test_entering_and_leaving_puzzle_mode(board):
    page = board.page
    board.open_saved("Rival", mistakes=2)
    board.button("Next move", exact=True).click()
    board.shows(game_at(1))
    board.puzzle_mode()
    expect(page.locator("#graph")).to_be_hidden()
    expect(page.locator("#puzzle-rail")).to_be_visible()
    board.button("Analyze", exact=True).click()
    expect(page.locator("#puzzle-rail")).to_be_hidden()
    expect(page.locator("#pz-review-nav")).to_be_hidden()
    board.shows(game_at(1))  # back where we were in the game
    page.keyboard.press("ArrowRight")
    board.shows(game_at(2))
    board.reload()
    board.shows(game_at(0))
    expect(page.locator("#puzzle-rail")).to_be_hidden()


def test_leaving_while_a_puzzle_loads_leaves_the_game_alone(board):
    # Once, "Next puzzle" followed quickly by Analyze played a puzzle move onto the analysis board.
    board.open_saved("Rival", mistakes=2)
    puzzle = board.puzzle_mode()
    puzzle.solve(board)
    expect(verdict(board)).to_contain_text("Solved!")
    held = []
    board.page.route("**/api/puzzle/next*", lambda route: held.append(route))
    board.button("Next puzzle").click()
    board.eventually(lambda: len(held), 1, "a request for the next puzzle")
    board.button("Analyze", exact=True).click()
    board.shows(game_at(0))
    with board.page.expect_response("**/api/puzzle/next*"):
        held[0].continue_()
    board.stays(game_at(0), 1200)


def test_leaving_before_the_opponents_first_move_leaves_the_game_alone(board):
    board.open_saved("Rival", mistakes=2)
    with board.page.expect_response("**/api/puzzle/next*"):
        board.button("Puzzles", exact=True).click()
    board.button("Analyze", exact=True).click()
    board.shows(game_at(0))
    board.stays(game_at(0), 1200)


# --- Storm ------------------------------------------------------------------------------------------------------------
def start_storm(board):
    board.puzzle_mode()
    board.page.locator("#pz-mode-storm").click()
    board.shows(chess.Board())
    board.button("Start storm").click()
    return board.puzzle()


def test_a_storm_run_and_its_review(open_board):
    board = open_board(env={"CHESS_PUZZLE_STORM_DURATION": "90"})
    page = board.page
    score, combo = page.locator("#pz-storm-score"), page.locator("#pz-storm-combo")
    puzzle = start_storm(board)
    expect(page.locator("#pz-storm-clock")).to_have_text(re.compile(r"1:[23]\d"))
    for count in range(1, 6):
        side = "White" if puzzle.start.turn == chess.WHITE else "Black"
        expect(page.locator("#pz-storm-side")).to_have_text(f"You play {side}")
        puzzle.solve(board)
        expect(score).to_have_text(str(count))
        puzzle = board.puzzle(other_than=puzzle)
    expect(combo).to_contain_text("5 combo")
    missed = puzzle
    again = board.button("Play again")
    board.play(puzzle.wrong_move())
    expect(combo).to_be_hidden()
    known = puzzles_by_position()
    while True:  # every miss costs eight seconds, so the run is soon over
        # The wrong move itself changes the board, so wait for the next puzzle or the end of the run.
        board.eventually(lambda: again.is_visible() or known.get(board.pieces(), puzzle) != puzzle, True, "a next step")
        if again.is_visible():
            break
        puzzle = board.puzzle(other_than=puzzle)
        board.play(puzzle.wrong_move())
    expect(page.locator("#pz-storm-msg")).to_contain_text("You solved 5")
    expect(page.locator("#pz-storm-msg")).to_contain_text("new best")
    expect(page.locator("#pz-storm-bests")).to_contain_text("Best: 5 solved")

    review = page.locator("#pz-storm-review")
    rows = page.locator("#pz-storm-review-list").get_by_role("button")
    expect(rows.filter(has_text="✓")).to_have_count(5)
    rows.filter(has_text="✗").first.click()  # misses come first, in the order they were played
    expect(verdict(board)).to_contain_text("You missed this")
    label = page.locator("#pz-review-label")
    last = len(missed.line)
    expect(label).to_contain_text(f"Move {last} / {last}")  # it plays the solution by itself
    board.shows(missed.at(last))
    for _ in range(last):
        page.locator("#pz-review-prev").click()
    board.shows(missed.start)
    board.shows_arrow("red")
    board.button("Explain why").click()
    expect(page.locator("#pz-explain-out")).to_contain_text("Develop your pieces first.")
    board.button("Back to results").click()
    expect(review).to_be_visible()
    rows.filter(has_text="✓").first.click()
    expect(verdict(board)).to_contain_text("You solved this")
    board.button("Back to results").click()
    board.button("Summarize my run").click()
    expect(page.locator("#pz-storm-summary-out")).to_contain_text("Develop your pieces first.")
    again.click()
    board.puzzle()
    expect(score).to_have_text("0")
    expect(review).to_be_hidden()


def test_storm_ends_when_the_clock_runs_out(open_board):
    board = open_board(env={"CHESS_PUZZLE_STORM_DURATION": "3"})
    start_storm(board)
    expect(board.button("Play again")).to_be_visible()
    expect(board.page.locator("#pz-storm-clock")).to_have_text("0:00")
    expect(board.page.locator("#pz-storm-msg")).to_contain_text("You solved 0")


def test_leaving_storm(trainer):
    page = trainer.page
    start_storm(trainer)
    # The trainer may pick the very puzzle Storm was showing, so the position can't tell them apart.
    # The opponent's last move can: only the trainer plays and highlights it.
    last_move = page.locator("#board square.last-move")
    expect(last_move).to_have_count(0)
    page.locator("#pz-mode-solve").click()
    expect(page.locator("#pz-storm")).to_be_hidden()
    expect(last_move).to_have_count(2)
    trainer.puzzle().solve(trainer)  # the ordinary trainer works again
    expect(verdict(trainer)).to_contain_text("Solved!")
    page.locator("#pz-mode-storm").click()
    expect(page.locator("#pz-storm-start")).to_have_text(re.compile("Start storm"))
    trainer.button("Start storm").click()
    trainer.puzzle()
    trainer.button("Analyze", exact=True).click()
    trainer.shows(chess.Board())
    trainer.puzzle_mode()
    expect(page.locator("#pz-solve")).to_be_visible()
    expect(page.locator("#pz-storm")).to_be_hidden()
