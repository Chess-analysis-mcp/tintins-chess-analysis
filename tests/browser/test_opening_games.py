"""Opening a game while another one, or the puzzles, are in the way.

The server's replies are held back in the page, so each test decides exactly when a late one arrives.
"""
import re

import pytest

pytest.importorskip("playwright", reason="needs Playwright (pip install playwright)")

from harness import GAME, MATED, expect, game_at, pgn, small_games
from test_app_shell import open_settings, save
from test_coach import ask, messages
from test_puzzle_mode import OWN_MISTAKES, own_puzzle

VARIANT = pgn("1. e4 e5", white="Oddball", extra='[Variant "Crazyhouse"]\n')


class LateReply:
    """The first reply to `path` that satisfies `wanted`, which the page gets only when told."""

    def __init__(self, board, path, wanted=lambda reply: True):
        self.board, self.path, self.wanted, self.held = board, path, wanted, None
        board.page.route(path, self.take)

    def take(self, route):
        reply = route.fetch()
        if self.held is None and self.wanted(reply):
            self.held = route, reply
        else:
            route.fulfill(response=reply)

    def wait(self):
        self.board.eventually(lambda: self.held, bool, f"a request for {self.path}")

    def arrive(self):
        self.wait()
        with self.board.page.expect_response(self.path):
            self.held[0].fulfill(response=self.held[1])
        self.board.page.wait_for_timeout(300)  # it must have had the chance to do harm


def white_below(board):
    return "orientation-white" in board.page.locator("#board").get_attribute("class")


def shows_rival(board, count):
    """The game against Rival is open, reviewed, and `count` half-moves in."""
    board.stays(game_at(count), 300)
    board.review_ready(mistakes=2)
    expect(board.page.locator("#game-meta")).to_contain_text("tester vs Rival")
    expect(board.page.locator("#player-top")).to_contain_text("Rival")
    expect(board.page.locator("#engine-depth")).to_contain_text("Depth")
    expect(board.page.locator("#review-error")).to_be_hidden()
    expect(board.page.locator("#analysis-progress")).to_be_hidden()
    board.white_at_bottom()


@pytest.mark.parametrize("path", ["analyze", "session", "timeline"])
def test_a_late_reply_for_the_previous_game(board, path):
    # Not the page's own first look for an open game, which finds none.
    late = LateReply(board, f"**/api/{path}", lambda reply: not reply.json().get("empty"))
    board.games("My games")
    board.rows().filter(has_text="Mater").click()
    late.wait()
    board.open_saved("Rival", mistakes=2)
    board.button("Next move", exact=True).click()
    board.shows(game_at(1))
    late.arrive()
    shows_rival(board, 1)


@pytest.mark.parametrize("game, status", [(small_games(1)[0], "ready"), (VARIANT, "error")])
def test_the_previous_review_ends_late(board, game, status):
    def pending(route):  # it can fail so fast that the first reply says so already
        reply = route.fetch()
        route.fulfill(response=reply, json={**reply.json(), "status": "pending", "error": None})
    board.page.route("**/api/analyze", pending)
    late = LateReply(board, "**/api/analysis-status", lambda reply: reply.json()["status"] == status)
    with board.app.engine_on_hold():
        board.paste(game)
        expect(board.page.locator("#engine-depth")).to_have_text("Analyzing…")
    late.wait()
    board.page.unroute("**/api/analyze", pending)
    board.open_saved("Rival", mistakes=2)
    board.button("Next move", exact=True).click()
    late.arrive()
    shows_rival(board, 1)


def test_a_late_conversation(board):
    board.open_saved("Mater", mistakes=1)
    board.panel("AI coach")
    ask(board, "About the first game?")
    board.panel("Report")
    late = LateReply(board, "**/api/chat-history")
    board.reload()
    late.wait()
    board.open_saved("Rival", mistakes=2)
    late.arrive()
    board.panel("AI coach")
    expect(messages(board)).to_have_count(0)


def test_switching_sides_and_then_games(board):
    board.open_saved("Rival", mistakes=2)
    late = LateReply(board, "**/api/analysis-status", lambda reply: reply.json()["status"] == "ready")
    board.button("Review Rival's side").click()
    board.white_at_bottom(False)
    late.wait()
    board.open_saved("Mater", mistakes=1)
    board.open_saved("Rival", mistakes=2)
    late.arrive()
    shows_rival(board, 0)


def test_opening_a_game_while_an_upload_is_sent(board):
    late = LateReply(board, "**/api/analyze-batch")
    board.paste("\n".join(small_games(3)))
    late.wait()
    board.open_saved("Rival", mistakes=2)
    board.button("Next move", exact=True).click()
    late.arrive()
    shows_rival(board, 1)
    board.games("My games")
    expect(board.rows()).to_have_count(5)  # the upload is there all the same


def test_an_upload_that_reaches_the_server_after_the_next_game(board):
    late = []
    board.page.route("**/api/analyze-batch", late.append)
    board.paste("\n".join(small_games(3)))
    board.eventually(lambda: late, bool, "the upload")
    board.open_saved("Rival", mistakes=2)
    with board.page.expect_response("**/api/analyze-batch"):
        late[0].continue_()
    board.games("My games")
    expect(board.rows()).to_have_count(5)
    board.eventually(lambda: board.app.get("/api/history")["pending"], 0, "games being reviewed")
    assert {row["state"] for row in board.app.get("/api/history")["games"]} == {"reviewed"}
    assert board.app.get("/api/session")["black"] == "Rival"
    board.reload()
    shows_rival(board, 0)


def test_the_last_of_two_uploads_is_shown(board):
    first = LateReply(board, "**/api/analyze-batch")
    board.paste("\n".join(small_games(2)))
    first.wait()
    last = LateReply(board, "**/api/analyze-batch")
    board.paste("\n".join([GAME, *small_games(2)]))
    last.wait()
    first.arrive()
    last.arrive()
    board.review_ready(mistakes=2)
    shows_rival(board, 0)


@pytest.mark.parametrize("reply", ["during the review", "after it", "an error"])
def test_a_question_during_a_review(board, outside, reply):
    board.open_saved("Mater", mistakes=1)
    board.panel("AI coach")
    ask(board, "About the first game?")
    answer = "Develop your pieces first."
    with board.app.engine_on_hold():
        board.paste(small_games(1)[0])
        expect(board.page.locator("#engine-depth")).to_have_text("Analyzing…")
        if reply == "after it":
            outside.ai_awake.clear()
        if reply == "an error":
            board.expect_error("/api/chat")
            outside.ai_status, answer = 500, re.compile("HTTP 500")
        board.page.get_by_label("Ask your coach").fill("About the new game?")
        board.button("Send", exact=True).click()
        expect(messages(board).last).to_have_text("Checking the position…" if reply == "after it" else answer)
    board.review_ready()
    board.page.wait_for_timeout(300)  # for the conversation the server remembers
    outside.ai_awake.set()
    expect(messages(board)).to_have_text(["About the new game?", answer])
    board.open_saved("Mater", mistakes=1)
    expect(messages(board)).to_have_text(["About the first game?", "Develop your pieces first."])
    if reply != "an error":
        board.open_saved("Opponent1", mistakes=0)
        expect(messages(board)).to_have_text(["About the new game?", answer])


def test_opening_a_game_while_the_latest_one_is_looked_up(open_board, outside):
    outside.lichess["tester"] = [MATED]
    board = open_board(app_mode=True, env={"CHESS_HISTORY": "0"}, wait=False)
    late = LateReply(board, "**/api/lichess/games*")
    board.page.goto("/")
    late.wait()
    board.review(GAME, mistakes=2)
    late.arrive()
    shows_rival(board, 0)


def test_a_game_opened_while_the_page_loads(board):
    board.open_saved("Mater", mistakes=1)
    late = LateReply(board, "**/api/session")
    board.reload()
    late.wait()
    board.open_saved("Rival", mistakes=2)
    late.arrive()
    shows_rival(board, 0)


def test_a_review_that_finishes_behind_a_puzzle(board):
    page = board.page
    with board.app.engine_on_hold():
        board.paste(GAME.replace("d4 Bxd4", "d3 d6"), "black")
        board.white_at_bottom(False)
        for _ in range(3):
            board.button("Next move", exact=True).click()
        board.shows(game_at(3))
        puzzle = board.puzzle_mode()
        solver_below = white_below(board) == puzzle.start.turn
    expect(page.locator("#engine-depth")).to_contain_text("Depth")
    board.stays(puzzle.start, 600)
    assert solver_below and white_below(board) == puzzle.start.turn
    puzzle.solve(board)
    expect(page.locator("#pz-verdict")).to_contain_text("Solved!")
    board.button("Analyze", exact=True).click()
    board.shows(game_at(3))
    board.white_at_bottom(False)
    board.review_ready()


def test_leaving_a_puzzle_keeps_the_games_orientation(board):
    board.open_saved("Rival", mistakes=2)
    puzzle = None
    for _ in range(8):  # until the solver plays Black
        board.button("Puzzles", exact=True).click()
        if puzzle:
            board.shows(puzzle.start)  # it was left as it is
            board.button("Skip").click()
        puzzle = board.puzzle(other_than=puzzle)
        black = not white_below(board)
        board.button("Analyze", exact=True).click()
        board.shows(game_at(0))
        board.white_at_bottom()
        expect(board.page.locator("#player-bottom")).to_contain_text("tester")
        if black:
            return
    pytest.fail("no puzzle for Black came up")


def test_a_replayed_mistake_does_not_move_the_next_game(board):
    board.puzzle_mode()
    board.page.get_by_role("tab", name="From your games").click()
    board.play(OWN_MISTAKES[own_puzzle(board)][1])
    late = LateReply(board, "**/api/session")
    board.page.get_by_text("replay in full game").click()
    late.wait()
    board.open_saved("Rival", mistakes=2)
    late.arrive()
    shows_rival(board, 0)


def test_settings_saved_during_a_review_ask_for_one_summary(open_board, outside):
    board = open_board()
    with board.app.engine_on_hold():
        board.paste(GAME)
        expect(board.page.locator("#engine-depth")).to_have_text("Analyzing…")
        form = open_settings(board, "Coaching")
        form.get_by_label("Automatically generate AI summaries").check()
        save(form)
        board.page.wait_for_timeout(300)
        assert not outside.ai_prompts
        board.panel("AI coach")
        expect(board.page.locator("#coach-ai")).to_be_hidden()
    board.review_ready(mistakes=2)
    expect(board.page.locator("#coach-ai")).to_contain_text("Develop your pieces first.")
    assert len(outside.ai_prompts) == 1


@pytest.mark.parametrize("action", ["sync chesscom", "chesscom", "lichess", "sync"])
def test_using_the_panel_before_the_settings_are_loaded(open_board, outside, action):
    outside.lichess["tester"] = outside.chesscom["tester"] = [GAME]
    board = open_board(env={"CHESS_CHESSCOM_USERNAME": "tester"}, wait=False)
    late = LateReply(board, "**/api/app-config")
    board.page.goto("/")
    late.wait()
    panel = board.games("My games" if action == "sync" else "Lichess" if action == "lichess" else "Chess.com")
    if action == "sync chesscom":
        panel.get_by_role("button", name="Sync new games").click()
    if action == "sync":
        panel.get_by_role("button", name="Sync", exact=True).click()
    late.arrive()
    expect(board.rows()).to_have_count(1)
    expect(board.page.locator("#history-status")).not_to_contain_text("username")
    if action == "lichess":
        expect(panel.get_by_role("button", name="This is your account")).to_be_disabled()
    board.rows().click()
    board.review_ready(mistakes=2)
    expect(board.page.locator("#player-bottom")).to_contain_text("tester")


def test_the_page_works_without_its_settings(open_board, outside):
    outside.lichess["tester"] = [GAME]
    board = open_board(wait=False)
    board.expect_error("/api/app-config")
    board.page.route("**/api/app-config", lambda route: route.fulfill(status=500, body="Internal Server Error"))
    board.page.goto("/")
    panel = board.games("Lichess")
    panel.locator("#lichess-user").fill("tester")
    panel.get_by_role("button", name="Load", exact=True).click()
    board.rows().click()
    board.review_ready(mistakes=2)


def test_a_change_of_settings_never_mixes_in_another_game(board):
    """The terminal, another tab or a phone may have reviewed another game since."""
    board.open_saved("Rival", mistakes=2)
    board.app.post("/api/analyze", {"pgn": MATED, "player": "black", "saved": True})
    with board.page.expect_response("**/api/session"):
        save(open_settings(board))
    shows_rival(board, 0)
    board.page.locator("#flip-review").click()
    board.white_at_bottom(False)
    expect(board.page.locator("#game-meta")).to_contain_text("tester vs Rival")


def test_a_late_verdict_keeps_the_users_arrows(board):
    board.open_saved("Rival", mistakes=2)
    late = LateReply(board, "**/api/evaluate")
    board.play("d2d4")
    late.wait()
    board.draw_arrow("g1f3")
    late.arrive()
    board.shows_arrow("blue")
    board.page.keyboard.press("ArrowLeft")
    board.shows_no_arrow("blue")
