"""Opening a game and going through its review."""
import re

import pytest

pytest.importorskip("playwright", reason="needs Playwright (pip install playwright)")

from harness import BEFORE_MATE, GAME, GAME_MOVES, KNIGHT_LOSS, MATED, QUEEN_LOSS, after, expect, game_at, pgn


def test_a_pasted_game_is_reviewed(open_board):
    board = open_board()
    page = board.page
    expect(page.locator("#game-meta")).to_contain_text("Waiting to open a game")
    board.review(GAME, mistakes=2)
    board.shows(game_at(0))
    board.white_at_bottom()
    expect(page.locator("#player-bottom")).to_contain_text("tester")
    expect(page.locator("#player-bottom")).to_contain_text("You")
    expect(page.locator("#player-top")).to_contain_text("Rival")
    expect(page.locator("#status")).to_contain_text("Starting position")
    expect(page.locator("#game-meta")).to_contain_text("tester vs Rival")
    expect(page.locator("#game-meta")).to_contain_text("0-1")
    expect(page.locator("#scoreboard").get_by_role("button", name="white, Blunder, 2 moves")).to_be_visible()
    board.games("My games")
    expect(board.rows()).to_have_count(1)
    expect(board.rows()).to_contain_text("Rival")


def test_stepping_with_the_keyboard(opened):
    keys = opened.page.keyboard
    for key, count in [("ArrowRight", 1), ("ArrowRight", 2), ("Space", 3), ("ArrowLeft", 2),
                       ("ArrowDown", len(GAME_MOVES)), ("ArrowLeft", len(GAME_MOVES) - 1), ("ArrowUp", 0)]:
        keys.press(key)
        opened.shows(game_at(count))


def test_stepping_with_the_buttons(opened):
    first, back, forward, last = (opened.button(name, exact=True) for name in (
        "Start of game", "Previous move", "Next move", "End of game"))
    expect(back).to_be_disabled()
    expect(first).to_be_disabled()
    forward.click()
    opened.shows(game_at(1))
    expect(opened.page.locator("#status")).to_contain_text("1. e4")
    forward.click()
    back.click()
    opened.shows(game_at(1))
    last.click()
    opened.shows(game_at(len(GAME_MOVES)))
    expect(forward).to_be_disabled()
    expect(last).to_be_disabled()
    first.click()
    opened.shows(game_at(0))


def test_clicking_the_graph(opened):
    graph = opened.page.locator("#graph")
    expect(graph.locator("path, polygon, polyline").first).to_be_attached()
    box = graph.bounding_box()

    def click(count):
        graph.click(position={"x": box["width"] * count / len(GAME_MOVES), "y": box["height"] / 2})

    click(4)
    opened.shows(game_at(4))
    click(KNIGHT_LOSS + 1)  # a mistake opens at the position in which it was made
    opened.shows(game_at(KNIGHT_LOSS))
    expect(opened.page.locator("#status")).to_contain_text("Blunder")
    if not opened.phone:
        graph.hover(position={"x": box["width"] * 3 / len(GAME_MOVES), "y": 5})
        expect(opened.page.locator("#graph-tip")).to_contain_text("2. Nf3")
        opened.page.locator("#status").hover()
        expect(opened.page.locator("#graph-tip")).to_be_hidden()


def test_opening_mistakes(opened):
    page = opened.page
    opened.panel("Moves")
    moments = page.locator("#mistakes").get_by_role("button")
    expect(moments).to_have_count(2)
    moments.filter(has_text="Nxe5").click()
    opened.shows(game_at(KNIGHT_LOSS))
    opened.shows_arrow("grey")  # the move that was played
    expect(page.locator("#status")).to_contain_text("4. Nxe5")
    expect(page.locator("#status")).to_contain_text("Blunder")
    expect(page.locator("#explanation")).to_contain_text("knight")
    moments.filter(has_text="Qxf7+").press("Enter")
    opened.shows(game_at(QUEEN_LOSS))
    expect(page.locator("#explanation")).to_contain_text("queen")


def test_space_after_opening_a_mistake(opened):
    """Next move after a click. A row reached with the keyboard is still a button."""
    opened.panel("Moves")
    moments = opened.page.locator("#mistakes").get_by_role("button")
    moments.filter(has_text="Nxe5").click()
    opened.shows(game_at(KNIGHT_LOSS))
    opened.page.keyboard.press("Space")
    opened.shows(game_at(KNIGHT_LOSS + 1))
    row = moments.filter(has_text="Qxf7+")
    row.focus()
    opened.page.keyboard.press("Space")
    opened.shows(game_at(QUEEN_LOSS))
    expect(row).to_be_focused()


@pytest.mark.parametrize("moves", ["#move-strip", "#movelist"])
def test_space_after_opening_a_move(opened, moves):
    opened.panel("Moves")
    buttons = opened.page.locator(moves).get_by_role("button")
    buttons.nth(1).click()
    opened.shows(game_at(2))
    opened.page.keyboard.press("Space")
    opened.shows(game_at(3))
    buttons.nth(0).focus()
    opened.page.keyboard.press("Space")
    opened.shows(game_at(1))
    expect(buttons.nth(0)).to_be_focused()


def test_next_and_previous_mistake(opened):
    following = opened.page.locator("#next-mistake")
    previous = opened.button("Previous mistake", exact=True)
    following.click()
    opened.shows(game_at(KNIGHT_LOSS))
    following.click()
    opened.shows(game_at(QUEEN_LOSS))
    following.click()  # round to the first again
    opened.shows(game_at(KNIGHT_LOSS))
    previous.click()
    opened.shows(game_at(QUEEN_LOSS))
    opened.page.locator("body").press("p")
    opened.shows(game_at(KNIGHT_LOSS))
    opened.page.keyboard.press("n")
    opened.shows(game_at(QUEEN_LOSS))


def test_report_counts_jump_to_the_moves(opened):
    blunders = opened.button("white, Blunder, 2 moves")
    blunders.click()
    opened.shows(game_at(KNIGHT_LOSS))
    blunders.click()
    opened.shows(game_at(QUEEN_LOSS))
    expect(opened.button("black, Blunder, 0 moves")).to_be_disabled()
    opened.page.get_by_text("How the scores work").click()
    expect(opened.page.get_by_text("harmonic mean")).to_be_visible()


def test_move_list_and_move_strip(opened):
    page = opened.page
    page.locator("#move-strip").get_by_role("button", name="Bc5").click()
    opened.shows(game_at(6))
    opened.panel("Moves")
    moves = page.locator("#movelist")
    expect(moves.get_by_role("button")).to_have_count(len(GAME_MOVES))
    moves.get_by_role("button", name="Nc6").click()
    opened.shows(game_at(4))
    page.locator("#movelist-expand").click()
    expect(page.locator("#movelist-expand")).to_contain_text("Collapse")
    page.locator("#movelist-expand").click()
    expect(page.locator("#movelist-expand")).to_contain_text("Show all")


def test_review_tabs(opened):
    page = opened.page
    shown = {"Report": "#scoreboard", "Moves": "#mistakes", "AI coach": "#chat-form"}
    for name in ("Moves", "AI coach", "Report"):
        opened.panel(name)
        expect(page.get_by_label("Review panels").get_by_role("button", name=name, exact=True)).to_have_attribute(
            "aria-pressed", "true")
        for tab, content in shown.items():
            expect(page.locator(content)).to_be_visible(visible=tab == name)


def test_trying_another_move(opened):
    page = opened.page
    page.locator("#next-mistake").click()
    opened.shows(game_at(KNIGHT_LOSS))
    opened.play("d2d4")
    tried = game_at(KNIGHT_LOSS)
    tried.push_san("d4")
    opened.shows(tried)
    expect(page.locator("#status")).to_contain_text("Variation")
    expect(page.locator("#verdict")).to_contain_text("d4")
    expect(page.locator("#verdict")).to_contain_text("win")
    tried.push_san("Nxd4")
    opened.play("c6d4")
    opened.shows(tried)
    page.keyboard.press("ArrowLeft")  # one move back, still in the variation
    tried.pop()
    opened.shows(tried)
    expect(page.locator("#status")).to_contain_text("Variation")
    page.get_by_role("button", name="Return to position").click()
    opened.shows(game_at(KNIGHT_LOSS))
    expect(page.locator("#status")).to_contain_text("4. Nxe5")


def test_a_bad_try_shows_the_refutation_and_back_undoes_it(opened):
    page = opened.page
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    opened.shows(game_at(2))
    opened.play("d1g4")
    expect(page.locator("#verdict")).to_contain_text("Qg4")
    page.keyboard.press("ArrowLeft")
    opened.shows(game_at(2))
    expect(page.locator("#reset")).to_be_hidden()


def test_playing_the_game_move_follows_the_game(opened):
    opened.play("e2e4")
    opened.shows(game_at(1))
    expect(opened.page.locator("#status")).to_contain_text("1. e4")
    if not opened.phone:
        opened.drag("e7e5")
        opened.shows(game_at(2))


def test_try_the_better_move(opened):
    page = opened.page
    page.locator("#next-mistake").click()
    page.locator("#comment").get_by_role("button", name="Try Bd5").click()
    better = game_at(KNIGHT_LOSS)
    better.push_san("Bd5")
    opened.shows(better)
    expect(page.locator("#verdict")).to_contain_text("Engine's top choice")


def test_best_lines_and_threats(opened):
    page = opened.page
    page.locator("#next-mistake").click()
    opened.shows(game_at(KNIGHT_LOSS))
    opened.shows_no_arrow("green")
    page.get_by_label("Best lines").check()
    opened.shows_arrow("green")
    expect(page.locator("#engine-pv")).to_contain_text("Bd5")
    page.get_by_label("Best lines").uncheck()
    opened.shows_no_arrow("green")
    before = len(opened.arrows())
    page.get_by_label("Threats").check()
    opened.eventually(lambda: len(opened.arrows()), lambda n: n > before, "threat arrows")
    page.get_by_label("Threats").uncheck()
    opened.eventually(lambda: len(opened.arrows()), before, "threat arrows gone")
    page.locator("#status").click()  # leave the checkbox, so the shortcut is the page's
    page.keyboard.press("l")
    expect(page.get_by_label("Best lines")).to_be_checked()
    page.keyboard.press("t")
    expect(page.get_by_label("Threats")).to_be_checked()


def test_flipping_the_board(opened):
    flip = opened.button("Flip board")
    opened.white_at_bottom()
    flip.click()
    opened.white_at_bottom(False)
    opened.shows(game_at(0))
    expect(opened.page.locator("#player-bottom")).to_contain_text("Rival")
    opened.page.keyboard.press("f")
    opened.white_at_bottom()


def test_reviewing_the_other_side_and_back(opened):
    page = opened.page
    page.get_by_role("button", name="Review Rival's side").click()
    expect(page.locator("#errors-title")).to_have_text("Key moments · 0 mistakes")
    opened.review_ready()
    opened.white_at_bottom(False)
    expect(page.locator("#player-bottom")).to_contain_text("Reviewing")
    expect(page.locator("#player-top")).to_contain_text("You")
    page.get_by_role("button", name="Review tester's side").click()
    opened.review_ready(mistakes=2)
    opened.white_at_bottom()


def test_other_side_is_offered_however_the_game_was_opened(open_board):
    # The button once stayed hidden when the page loaded with a game already open.
    board = open_board()
    board.review(MATED, mistakes=1)
    other_side = board.page.get_by_role("button", name="Review Mater's side")
    expect(other_side).to_be_visible()
    board.reload()
    expect(other_side).to_be_visible()


def test_a_game_can_be_reanalysed(opened):
    with opened.app.engine_on_hold():
        opened.page.get_by_role("button", name="Reanalyze at current settings").click()
        expect(opened.page.locator("#engine-depth")).to_contain_text("Analyzing")
    opened.review_ready(mistakes=2)


def test_stepping_through_a_game_while_it_is_analysed(open_board):
    board = open_board()
    page = board.page
    with board.app.engine_on_hold():
        board.paste(GAME)
        expect(page.locator("#analysis-progress")).to_be_visible()
        expect(page.get_by_label("Best lines")).to_be_disabled()
        board.shows(game_at(0))
        for count in (1, 2, 3):
            board.button("Next move", exact=True).click()
            board.shows(game_at(count))
    board.review_ready(mistakes=2)
    expect(page.locator("#analysis-progress")).to_be_hidden()
    board.shows(game_at(3))  # still where the user was
    expect(page.get_by_label("Best lines")).to_be_enabled()


def test_black_reviews_start_with_black_at_the_bottom(board):
    board.open_saved("Mater", mistakes=1)
    board.white_at_bottom(False)
    board.page.locator("#next-mistake").click()
    board.shows(after("e4 e5 Bc4 Nc6 Qh5".split(), BEFORE_MATE))
    expect(board.page.locator("#explanation")).to_contain_text("mate")


def test_the_open_game_survives_a_reload(opened):
    opened.reload()
    opened.review_ready(mistakes=2)
    opened.shows(game_at(0))
    opened.page.keyboard.press("ArrowRight")
    opened.shows(game_at(1))


def test_a_variant_says_why_it_cannot_be_reviewed(open_board):
    board = open_board()
    board.paste(pgn("1. e4 e5", extra='[Variant "Crazyhouse"]\n'))
    error = board.page.get_by_role("alert")
    expect(error).to_contain_text("Crazyhouse")
    expect(error.get_by_role("button", name="Try again")).to_be_hidden()
    board.button("Next move", exact=True).click()
    board.shows(after(["e4"]))


def test_a_failed_review_can_be_retried(open_board, tmp_path):
    engine = tmp_path / "not-there-yet"
    board = open_board(env={"STOCKFISH_PATH": str(engine)})
    board.paste(GAME)
    error = board.page.get_by_role("alert")
    expect(error).to_contain_text("couldn't be reviewed")
    engine.symlink_to(board.app.log.parent / "engine.sh")
    error.get_by_role("button", name="Try again").click()
    board.review_ready(mistakes=2)
    expect(error).to_be_hidden()


def test_resizing_the_board(opened):
    if opened.phone:
        pytest.skip("the handle only exists beside the board")
    page = opened.page
    handle, squares = page.locator("#col-resizer"), page.locator("#board")
    before = squares.bounding_box()["width"]
    grip = handle.bounding_box()
    page.mouse.move(grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2)
    page.mouse.down()
    page.mouse.move(grip["x"] - 100, grip["y"] + grip["height"] / 2, steps=5)
    page.mouse.up()
    opened.eventually(lambda: squares.bounding_box()["width"], lambda w: w < before - 50, "a smaller board")
    opened.shows(game_at(0))
    handle.dblclick()
    opened.eventually(lambda: squares.bounding_box()["width"], lambda w: abs(w - before) < 5, "the usual board")
    handle.press("ArrowLeft")
    opened.eventually(lambda: squares.bounding_box()["width"], lambda w: w < before - 10, "a smaller board")
    opened.reload()  # the chosen size is remembered
    opened.eventually(lambda: squares.bounding_box()["width"], lambda w: w < before - 10, "a smaller board")


def test_keyboard_help(opened):
    if opened.phone:
        pytest.skip("a phone has no keyboard to explain")
    opened.page.get_by_label("Keyboard shortcuts").focus()
    expect(opened.page.get_by_role("tooltip")).to_contain_text(re.compile("next / previous mistake"))
