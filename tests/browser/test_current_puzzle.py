"""One puzzle at a time: late replies, animations and leaving halfway never mix two of them up.

Replies are held back in the page, as in test_opening_games.py, so each test decides when they arrive.
"""
import re

import chess
import pytest

pytest.importorskip("playwright", reason="needs Playwright (pip install playwright)")

from harness import expect, game_at, puzzles_by_position
from test_opening_games import LateReply, shows_rival
from test_puzzle_mode import (OWN_MISTAKES, long_puzzle, next_puzzle, own_puzzle, start_storm, trainer,  # noqa: F401
                              verdict)


def status(board):
    return board.page.locator("#pz-status")


def analyze(board):
    board.button("Analyze", exact=True).click()


def puzzles(board):
    board.button("Puzzles", exact=True).click()


def settles(board, position, milliseconds=300):
    board.shows(position)
    board.stays(position, milliseconds)


def slow_down(board):
    """Make the pauses before a move is taken back or answered longer, so that a test can act in them."""
    board.page.evaluate("""() => {
      const wait = window.setTimeout;
      window.setTimeout = (then, ms, ...rest) => wait(then, ms > 200 && ms < 500 ? 1500 : ms, ...rest);
    }""")


def miss(board, puzzle):
    board.play(puzzle.wrong_move())
    expect(status(board)).to_contain_text("Not quite")
    board.shows(puzzle.start)


def untouched(board, puzzle):
    """The puzzle was just loaded and nothing has happened in it."""
    settles(board, puzzle.start, 600)
    expect(status(board)).to_have_text("")
    expect(verdict(board)).to_be_hidden()
    expect(board.page.locator("#pz-review-label")).to_have_text("No solution yet")
    assert not board.arrows()


# --- replies for the puzzle before ------------------------------------------------------------------------
@pytest.mark.parametrize("what", ["wrong move", "right move", "hint", "solution"])
def test_a_late_reply_for_a_skipped_puzzle(trainer, what):
    first = long_puzzle(trainer)
    late = LateReply(trainer, "**/api/puzzle/" + {"hint": "hint", "solution": "giveup"}.get(what, "move"))
    if what == "hint":
        trainer.button("Hint", exact=True).click()
    elif what == "solution":
        trainer.button("Show solution").click()
    else:
        trainer.play(first.wrong_move() if what == "wrong move" else first.line[0])
    late.wait()
    trainer.button("Skip").click()
    second = trainer.puzzle(other_than=first)
    late.arrive()
    untouched(trainer, second)
    second.solve(trainer)
    expect(verdict(trainer)).to_contain_text("Solved!")


def test_a_late_solution_for_the_puzzle_before(trainer):
    first = trainer.puzzle_mode()
    late = LateReply(trainer, "**/api/puzzle/solution*")
    first.solve(trainer)
    second = next_puzzle(trainer, first)
    late.arrive()
    untouched(trainer, second)
    trainer.page.locator("#pz-prev").click()
    expect(trainer.page.locator("#pz-review-label")).to_contain_text(f"Move {len(first.line)} /")


def test_a_late_explanation_belongs_to_the_puzzle_before(trainer, outside):
    page = trainer.page
    first = trainer.puzzle_mode()
    first.solve(trainer)
    late = LateReply(trainer, "**/api/puzzle/explain")
    trainer.button("Explain why").click()
    second = next_puzzle(trainer, first)
    late.arrive()
    untouched(trainer, second)
    page.locator("#pz-prev").click()
    expect(page.locator("#pz-explain-out")).to_have_text("Develop your pieces first.")
    late = LateReply(trainer, "**/api/chat")
    page.get_by_label("Ask a follow-up question").fill("Why?")
    page.locator("#pz-chat-send").click()
    third = next_puzzle(trainer, first)
    late.arrive()
    third.solve(trainer)
    expect(verdict(trainer)).to_be_visible()
    expect(page.locator("#pz-explain-out")).to_be_hidden()
    expect(page.locator("#pz-chat")).to_be_hidden()


def test_a_late_explanation_is_not_shown_with_the_next_puzzle(trainer):
    first = trainer.puzzle_mode()
    first.solve(trainer)
    late = LateReply(trainer, "**/api/puzzle/explain")
    trainer.button("Explain why").click()
    second = next_puzzle(trainer, first)
    late.arrive()
    second.solve(trainer)
    expect(verdict(trainer)).to_be_visible()
    expect(trainer.page.locator("#pz-explain-out")).to_be_hidden()
    expect(trainer.page.locator("#pz-chat")).to_be_hidden()


def test_a_late_hint_for_the_move_before(trainer):
    puzzle = long_puzzle(trainer)
    late = LateReply(trainer, "**/api/puzzle/hint")
    trainer.button("Hint", exact=True).click()
    late.wait()
    puzzle.solve(trainer, moves=1)
    trainer.shows(puzzle.at(2))
    late.arrive()
    expect(status(trainer)).to_have_text("")
    assert not trainer.arrows()


def test_choosing_other_puzzles_while_one_loads(trainer):
    # Once, the server could get the two requests in the other order, and then refused every move.
    page = trainer.page
    first = trainer.puzzle_mode()
    held = []
    page.route("**/api/puzzle/next*", lambda route: route.continue_() if held else held.append(route))
    trainer.button("Skip").click()
    trainer.eventually(lambda: len(held), 1, "a request for the next puzzle")
    trainer.button("harder").click()
    page.wait_for_timeout(500)  # a second request would be answered by now
    held[0].continue_()
    page.wait_for_timeout(500)
    puzzle = trainer.puzzle(other_than=first)
    puzzle.solve(trainer)
    expect(verdict(trainer)).to_contain_text("Solved!")


def test_pressing_next_twice_gives_one_puzzle(trainer):
    asked = []
    trainer.page.on("request", lambda request: "/puzzle/next" in request.url and asked.append(request.url))
    first = trainer.puzzle_mode()
    first.solve(trainer)
    trainer.button("Next puzzle").dblclick()
    trainer.puzzle(other_than=first).solve(trainer)
    expect(verdict(trainer)).to_contain_text("Solved!")
    assert len(asked) == 2


def test_retrying_while_the_wrong_move_is_taken_back(trainer):
    puzzle = trainer.puzzle_mode()
    slow_down(trainer)
    with trainer.page.expect_response("**/api/puzzle/move"):
        trainer.play(puzzle.wrong_move())
    trainer.play(puzzle.line[0])  # too early
    expect(status(trainer)).to_contain_text("Not quite")
    trainer.shows(puzzle.start)
    puzzle.solve(trainer)
    expect(verdict(trainer)).to_contain_text("Solved after a miss")


# --- leaving halfway -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("held", [True, False])  # while the server is asked, or during what follows
@pytest.mark.parametrize("what", ["wrong move", "right move", "solution"])
def test_leaving_halfway_and_coming_back(board, what, held):
    page = board.page
    board.open_saved("Rival", mistakes=2)
    puzzle = long_puzzle(board)
    path = "**/api/puzzle/" + ("giveup" if what == "solution" else "move")
    act = {"wrong move": lambda: board.play(puzzle.wrong_move()), "right move": lambda: board.play(puzzle.line[0]),
           "solution": lambda: board.button("Show solution").click()}[what]
    if held:
        late = LateReply(board, path)
        act()
        late.wait()
        analyze(board)
        board.shows(game_at(0))
        late.arrive()
    else:
        slow_down(board)
        with page.expect_response(path):
            act()
        analyze(board)
        board.shows(game_at(0))
    board.stays(game_at(0), 2000)  # long enough for whatever was going on
    board.white_at_bottom()
    page.keyboard.press("ArrowRight")
    board.shows(game_at(1))

    puzzles(board)
    board.white_at_bottom(puzzle.start.turn == chess.WHITE)
    if what == "solution":
        board.shows(puzzle.at(len(puzzle.line)))
        expect(verdict(board)).to_contain_text("Solution shown")
        expect(page.locator("#pz-review-label")).to_contain_text(f"Move {len(puzzle.line)} /")
    else:
        done = 0 if what == "wrong move" else 2
        settles(board, puzzle.at(done))
        expect(status(board)).to_have_text(re.compile("Not quite" if what == "wrong move" else "^$"))
        for i in range(done, len(puzzle.line), 2):
            board.shows(puzzle.at(i))
            board.play(puzzle.line[i])
        expect(verdict(board)).to_contain_text("Solved!" if done else "Solved after a miss")
    analyze(board)
    board.shows(game_at(1))


def test_a_puzzle_that_loads_behind_a_game(board):
    late = LateReply(board, "**/api/puzzle/next*")
    puzzles(board)
    late.wait()
    analyze(board)
    board.open_saved("Rival", mistakes=2)
    board.button("Next move", exact=True).click()
    late.arrive()
    shows_rival(board, 1)
    puzzles(board)
    board.puzzle().solve(board)
    expect(verdict(board)).to_contain_text("Solved!")


def test_leaving_before_the_opponents_first_move_and_coming_back(board):
    with board.page.expect_response("**/api/puzzle/next*") as reply:
        puzzles(board)
    analyze(board)
    settles(board, chess.Board(), 700)
    puzzles(board)
    puzzle = board.puzzle()
    assert puzzle.id == reply.value.json()["id"]
    puzzle.solve(board)


def test_leaving_while_the_coach_answers(board):
    puzzle = board.puzzle_mode()
    puzzle.solve(board)
    late = LateReply(board, "**/api/puzzle/explain")
    board.button("Explain why").click()
    analyze(board)
    late.arrive()
    board.shows(chess.Board())
    puzzles(board)
    board.shows(puzzle.at(len(puzzle.line)))
    expect(verdict(board)).to_contain_text("Solved!")
    expect(board.page.locator("#pz-explain-out")).to_have_text("Develop your pieces first.")
    expect(board.page.locator("#pz-chat")).to_be_visible()


def test_leaving_stops_the_countdown_to_the_next_puzzle(open_board, reviewed):
    board = open_board(data=reviewed, env={"CHESS_PUZZLE_AUTO_ADVANCE": "1"})
    puzzle = board.puzzle_mode()
    puzzle.solve(board)
    expect(verdict(board)).to_contain_text("Solved!")
    analyze(board)
    board.open_saved("Rival", mistakes=2)
    puzzles(board)
    settles(board, puzzle.at(len(puzzle.line)), 2500)


def test_a_reload_while_reviewing_keeps_the_puzzle(trainer):
    puzzle = long_puzzle(trainer)
    puzzle.solve(trainer, moves=1)
    trainer.shows(puzzle.at(2))
    analyze(trainer)
    trainer.reload()
    puzzles(trainer)
    trainer.shows(puzzle.at(2))
    expect(status(trainer)).to_contain_text("Resumed")


def test_skipping_while_a_puzzle_is_resumed(trainer):
    puzzle = long_puzzle(trainer)
    late = LateReply(trainer, "**/api/puzzle/current")
    trainer.reload()
    late.wait()
    trainer.button("Skip").click()
    late.arrive()
    second = trainer.puzzle(other_than=puzzle)
    untouched(trainer, second)
    second.solve(trainer)
    expect(verdict(trainer)).to_contain_text("Solved!")


@pytest.mark.parametrize("judged", [True, False])
def test_a_variation_survives_a_visit_to_the_puzzles(board, judged):
    page = board.page
    board.open_saved("Rival", mistakes=2)
    late = None if judged else LateReply(board, "**/api/evaluate")
    board.play("d2d4")
    if judged:
        expect(page.locator("#status")).to_contain_text("d4")
        board.play("d7d5")
    board.puzzle_mode()
    if late:
        late.arrive()
    analyze(board)
    tried = chess.Board()
    for move in ["d2d4", "d7d5"][:2 if judged else 1]:
        tried.push_uci(move)
    board.shows(tried)
    board.white_at_bottom()
    expect(page.locator("#status")).to_contain_text("Variation")
    expect(page.locator("#status")).to_contain_text("d5" if judged else "d4")
    page.keyboard.press("ArrowLeft")
    tried.pop()
    board.shows(tried)
    if judged:  # otherwise that was the only move
        board.button("Return to position").click()
    board.shows(game_at(0))


# --- the puzzle before, as it was left --------------------------------------------------------------------------
def test_the_previous_puzzle_is_as_the_user_left_it(trainer, outside):
    page = trainer.page
    first = long_puzzle(trainer)
    miss(trainer, first)
    first.solve(trainer)
    trainer.button("Explain why").click()
    page.get_by_label("Ask a follow-up question").fill("Why?")
    outside.ai_reply = "Because."
    page.locator("#pz-chat-send").click()
    chat = page.locator("#pz-chat-messages .chat-msg")
    expect(chat).to_have_text(["Why?", "Because."])
    page.locator("#pz-review-prev").click()
    kept = [page.locator(id) for id in ("#pz-verdict", "#pz-theme", "#pz-explain-out", "#pz-review-label")]
    texts = [part.inner_text() for part in kept]
    assert "Solved after a miss" in texts[0]

    next_puzzle(trainer, first)
    page.locator("#pz-prev").click()
    trainer.shows(first.at(len(first.line) - 1))
    for part, text in zip(kept, texts):
        expect(part).to_have_text(text)
    expect(chat).to_have_text(["Why?", "Because."])
    page.get_by_label("Ask a follow-up question").fill("Really?")
    page.locator("#pz-chat-send").click()
    expect(chat).to_have_text(["Why?", "Because.", "Really?", "Because."])
    assert any("Why?" in m["content"] for m in outside.ai_prompts[-1][:-1])
    page.locator("#pz-review-next").click()
    trainer.shows(first.at(len(first.line)))


def test_going_back_to_one_of_my_own_mistakes(board):
    page = board.page
    board.puzzle_mode()
    page.get_by_role("tab", name="From your games").click()
    board.play(OWN_MISTAKES[own_puzzle(board)][1])
    expect(verdict(board)).to_contain_text("Better than your game move")
    solved = chess.Board(None)
    solved.set_board_fen(board.pieces())
    badge = page.locator("#pz-source-badge").inner_text()
    page.get_by_role("tab", name="Tactics").click()
    board.puzzle()
    expect(page.locator("#pz-source-badge")).to_be_hidden()
    page.locator("#pz-prev").click()
    board.shows(solved)
    expect(page.locator("#pz-source-badge")).to_have_text(badge)
    expect(page.locator("#pz-replay")).to_be_visible()


def test_the_streak_is_still_there_at_the_next_puzzle(trainer):
    first = trainer.puzzle_mode()
    first.solve(trainer)
    expect(trainer.page.locator("#pz-streak")).to_contain_text("streak 1")
    next_puzzle(trainer, first)
    expect(trainer.page.locator("#pz-streak")).to_contain_text("streak 1")


def test_a_late_replay_does_not_replace_the_game_opened_since(board):
    board.puzzle_mode()
    board.page.get_by_role("tab", name="From your games").click()
    position = own_puzzle(board)
    board.play(OWN_MISTAKES[position][1])
    late = LateReply(board, "**/api/history")
    board.page.get_by_text("replay in full game").click()
    late.wait()
    analyze(board)
    board.open_saved("Rival", mistakes=2)
    board.button("Next move", exact=True).click()
    late.arrive()
    shows_rival(board, 1)


def test_the_solution_is_asked_for_only_at_the_end(trainer):
    asked = []
    trainer.page.on("request", lambda request: asked.append(request.url))
    puzzle = long_puzzle(trainer)
    miss(trainer, puzzle)
    trainer.button("Hint", exact=True).click()
    puzzle.solve(trainer, moves=1)
    trainer.shows(puzzle.at(2))
    analyze(trainer)
    puzzles(trainer)
    trainer.shows(puzzle.at(2))
    assert not [url for url in asked if "solution" in url or "giveup" in url]


# --- Storm -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", ["start", "move", "next"])
def test_leaving_storm_during_a_request(board, path):
    board.open_saved("Rival", mistakes=2)
    board.puzzle_mode()
    late = LateReply(board, f"**/api/puzzle/storm/{path}")
    board.page.locator("#pz-mode-storm").click()
    board.shows(chess.Board())
    board.button("Start storm").click()
    if path != "start":
        puzzle = board.puzzle()
        board.play(puzzle.wrong_move())
    late.wait()
    analyze(board)
    board.button("Next move", exact=True).click()
    late.arrive()
    shows_rival(board, 1)
    board.puzzle_mode().solve(board)
    expect(verdict(board)).to_contain_text("Solved!")


def test_leaving_storm_as_the_clock_runs_out(open_board, reviewed):
    board = open_board(data=reviewed, env={"CHESS_PUZZLE_STORM_DURATION": "2"})
    board.open_saved("Rival", mistakes=2)
    start_storm(board)
    late = LateReply(board, "**/api/puzzle/storm/next")
    late.wait()
    analyze(board)
    board.button("Next move", exact=True).click()
    late.arrive()
    shows_rival(board, 1)


def test_the_trainer_after_a_storm_review(open_board, tmp_path):
    (tmp_path / "earlier" / "puzzles").mkdir(parents=True)
    (tmp_path / "earlier" / "puzzles" / "state.json").write_text(
        '{"version": 1, "user_seed": 7, "by_theme": {"fork": {"seen": 10, "solved": 2}}}')
    board = open_board(data=tmp_path / "earlier", env={"CHESS_PUZZLE_STORM_DURATION": "9"})
    page = board.page
    puzzle = start_storm(board)
    late = LateReply(board, "**/api/puzzle/solution*")
    board.play(puzzle.wrong_move())  # costs eight of the nine seconds
    page.locator("#pz-storm-review-list").get_by_role("button").click()
    expect(verdict(board)).to_contain_text("You missed this")
    expect(page.locator("#pz-next")).to_have_text("‹ Back to results")
    expect(page.locator("#pz-statcard")).to_be_hidden()
    page.locator("#pz-mode-solve").click()
    known = puzzles_by_position()
    board.eventually(board.pieces, lambda seen: seen in known, "a puzzle")
    late.arrive()
    untouched(board, known[board.pieces()])
    expect(page.locator("#pz-statcard")).to_be_visible()
    known[board.pieces()].solve(board)
    expect(verdict(board)).to_contain_text("Solved!")
    expect(page.locator("#pz-next")).to_have_text("Next puzzle →")


@pytest.mark.parametrize("path", ["start", "move", "next"])
def test_back_to_the_trainer_during_a_storm_request(trainer, path):
    page = trainer.page
    trainer.puzzle_mode()
    late = LateReply(trainer, f"**/api/puzzle/storm/{path}")
    page.locator("#pz-mode-storm").click()
    trainer.shows(chess.Board())
    trainer.button("Start storm").click()
    if path != "start":
        trainer.play(trainer.puzzle().wrong_move())
    late.wait()
    with page.expect_response("**/api/puzzle/next*") as reply:
        page.locator("#pz-mode-solve").click()
    puzzle = next(p for p in puzzles_by_position().values() if p.id == reply.value.json()["id"])
    trainer.shows(puzzle.start)
    late.arrive()
    untouched(trainer, puzzle)
    expect(page.locator("#pz-storm")).to_be_hidden()
    puzzle.solve(trainer)
    expect(verdict(trainer)).to_contain_text("Solved!")


@pytest.mark.parametrize("path", ["move", "next"])
def test_the_clock_runs_out_during_a_storm_request(open_board, path):
    board = open_board(env={"CHESS_PUZZLE_STORM_DURATION": "8" if path == "move" else "12"})
    page = board.page
    puzzle = start_storm(board)
    late = LateReply(board, f"**/api/puzzle/storm/{path}")
    board.play(puzzle.line[0] if path == "move" else puzzle.wrong_move())  # a miss costs eight seconds
    late.wait()
    expect(board.button("Play again")).to_be_visible()
    message = page.locator("#pz-storm-msg").inner_text()
    late.arrive()
    settles(board, chess.Board())
    expect(page.locator("#pz-storm-msg")).to_have_text(message)
    expect(page.locator("#pz-storm-clock")).to_have_text("0:00")
    expect(board.button("Play again")).to_be_visible()


def test_back_to_the_storm_results_before_the_solution_arrives(open_board):
    board = open_board(env={"CHESS_PUZZLE_STORM_DURATION": "9"})
    page = board.page
    puzzle = start_storm(board)
    board.play(puzzle.wrong_move())
    late = LateReply(board, "**/api/puzzle/solution*")
    row = page.locator("#pz-storm-review-list").get_by_role("button")
    row.click()
    board.shows(puzzle.start)
    late.wait()
    board.button("Back to results").click()
    late.arrive()
    settles(board, chess.Board(), 1000)
    expect(page.locator("#pz-storm-msg")).to_contain_text("You solved 0 · 1 missed")
    expect(row).to_have_count(1)
    board.button("Play again").click()
    board.puzzle()


def test_storm_goes_on_after_a_failed_request_for_the_next_puzzle(trainer):
    page = trainer.page
    trainer.expect_error("/api/puzzle/storm/next")
    first = start_storm(trainer)
    page.route("**/api/puzzle/storm/next", lambda route: route.abort(), times=2)
    trainer.play(first.wrong_move())
    expect(status(trainer)).to_have_text("Couldn't load the next puzzle.")
    second = trainer.puzzle(other_than=first)
    expect(status(trainer)).to_have_text("")
    second.solve(trainer)
    expect(page.locator("#pz-storm-score")).to_have_text("1")


def test_bonus_time_is_shown_for_its_full_time(trainer):
    page = trainer.page
    puzzle = start_storm(trainer)

    def with_bonus(route):  # as every fifth solve in a row gives
        reply = route.fetch()
        facts = reply.json()
        route.fulfill(response=reply, json={**facts, "time_bonus": 5.0 if facts["puzzle_done"] else 0})

    page.route("**/api/puzzle/storm/move", with_bonus)
    page.evaluate("""() => new MutationObserver((changes) => {
      for (const { addedNodes, removedNodes } of changes) {
        if ([...addedNodes].some((n) => n.className === "pz-storm-bonus")) window.bonusFrom = performance.now();
        if ([...removedNodes].some((n) => n.className === "pz-storm-bonus")) window.bonusFor = performance.now() - bonusFrom;
      }
    }).observe(document.getElementById("pz-storm"), { childList: true, subtree: true })""")
    puzzle.solve(trainer)
    expect(page.locator(".pz-storm-bonus")).to_have_text("+5s")
    assert trainer.eventually(lambda: page.evaluate("window.bonusFor"), bool, "the end of the label") >= 890
    expect(page.locator("#pz-storm-clock")).to_have_text(re.compile(r"^\d:\d\d$"))


def test_a_reload_during_storm_does_not_turn_its_puzzle_into_a_rated_one(trainer):
    page = trainer.page
    puzzle = long_puzzle(trainer)
    puzzle.solve(trainer, moves=1)
    trainer.shows(puzzle.at(2))
    page.locator("#pz-mode-storm").click()
    trainer.shows(chess.Board())
    trainer.button("Start storm").click()
    trainer.puzzle()
    trainer.reload()
    trainer.shows(puzzle.at(2))  # the trainer's own puzzle, where it was left
    expect(status(trainer)).to_contain_text("Resumed")
    expect(page.locator("#pz-rating")).to_have_text("Puzzle · 1500")


def test_the_previous_button_goes_once_it_is_used(trainer):
    first = trainer.puzzle_mode()
    first.solve(trainer)
    next_puzzle(trainer, first)
    trainer.page.locator("#pz-prev").click()
    trainer.shows(first.at(len(first.line)))
    late = LateReply(trainer, "**/api/puzzle/next*")
    trainer.page.locator("#pz-mode-storm").click()
    trainer.page.locator("#pz-mode-solve").click()
    late.wait()
    expect(trainer.button("Skip")).to_be_visible()
    expect(trainer.page.locator("#pz-prev")).to_be_hidden()
    late.arrive()
    trainer.puzzle(other_than=first)


def test_a_hint_and_the_explanation_keep_the_users_arrows(trainer):
    puzzle = trainer.puzzle_mode()
    trainer.draw_arrow("a1b3")
    trainer.button("Hint", exact=True).click()
    expect(status(trainer)).to_contain_text("Hint: move the piece")
    trainer.shows_arrow("blue")
    puzzle.solve(trainer)
    late = LateReply(trainer, "**/api/puzzle/explain")
    trainer.button("Explain why").click()
    late.wait()
    trainer.draw_arrow("a1b3")
    late.arrive()
    expect(trainer.page.locator("#pz-explain-out")).to_contain_text("Develop your pieces first.")
    trainer.shows_arrow("blue")
