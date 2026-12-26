"""The Games panel: saved games, Lichess, Chess.com, pasting, uploading and Insights."""
import re

import chess
import pytest

pytest.importorskip("playwright", reason="needs Playwright (pip install playwright)")

from harness import GAME, MATED, after, expect, game_at, small_games


def status(board):
    return board.page.locator("#history-status")


def settled(board, tab):
    """Open the panel and let the sync that opening the drawer starts (on a phone) finish."""
    panel = board.games(tab)
    expect(board.page.locator("#library-sync")).to_be_enabled()
    return panel


def test_my_games_and_search(board):
    panel = board.games("My games")
    expect(board.rows()).to_have_count(2)
    expect(panel.locator("#history-count")).to_have_text("2")
    expect(board.rows().filter(has_text="Rival")).to_contain_text("72.7%")
    search = panel.get_by_label("Search games")
    search.fill("mater")
    expect(board.rows()).to_have_count(1)
    expect(board.rows()).to_contain_text("Mater")
    search.fill("nobody")
    expect(board.rows()).to_have_count(0)
    expect(status(board)).to_have_text("No matching games.")
    search.fill("")
    expect(board.rows()).to_have_count(2)
    expect(status(board)).to_have_text("")
    board.rows().filter(has_text="Mater").press("Enter")
    board.review_ready(mistakes=1)


def test_space_after_opening_a_game(board):
    """Next move after a click. A row reached with the keyboard is still a button."""
    board.open_saved("Rival", mistakes=2)
    board.page.keyboard.press("Space")
    board.shows(after(["e4"]))
    board.games("My games")
    row = board.rows().filter(has_text="Mater")
    row.focus()
    board.page.keyboard.press("Space")
    board.review_ready(mistakes=1)
    if not board.phone:  # opening a game puts the drawer away on a phone
        expect(row).to_be_focused()


def test_hiding_and_showing_the_panel(board):
    panel = board.page.locator("#history-col")
    board.games()
    expect(panel).to_be_in_viewport()
    panel.get_by_role("button", name="Hide panel").click()
    expect(panel).not_to_be_in_viewport()
    board.button("Toggle games panel").click()
    expect(panel).to_be_in_viewport()


def test_the_panel_follows_the_window_size(board):
    if board.phone:
        pytest.skip("a phone screen doesn't change size")
    panel = board.page.locator("#history-col")
    expect(panel).to_be_in_viewport()
    board.page.set_viewport_size({"width": 1200, "height": 900})  # too narrow for a third column
    expect(panel).not_to_be_in_viewport()
    board.games()
    expect(panel).to_be_in_viewport()
    board.page.keyboard.press("Escape")
    expect(panel).not_to_be_in_viewport()
    board.page.set_viewport_size({"width": 1440, "height": 900})
    expect(panel).to_be_in_viewport()


def test_uploading_many_games_at_once(open_board):
    board = open_board()
    panel = board.games("Paste PGN")
    expect(status(board)).to_contain_text("Paste or upload a PGN")
    panel.get_by_placeholder("Paste a PGN here").fill(GAME)
    expect(status(board)).to_contain_text("1 game ready")
    board.paste("\n".join(small_games(12)))
    expect(board.page.locator("#player-top")).to_contain_text("Opponent1")  # on the board right away
    board.shows(chess.Board())
    board.button("Next move", exact=True).click()
    board.shows(after(["e4"]))
    board.review_ready()
    panel = board.games("My games")
    expect(panel.locator("#history-count")).to_have_text("12")
    expect(board.rows()).to_have_count(10)
    panel.get_by_role("button", name="Show more (2)").click()
    expect(board.rows()).to_have_count(12)
    expect(board.rows().filter(has_text="%")).to_have_count(12)  # every one gets its review


def test_an_upload_goes_on_while_another_game_is_open(board):
    with board.app.engine_on_hold():
        board.paste("\n".join(small_games(4)))
        expect(board.page.locator("#engine-depth")).to_have_text("Analyzing…")
        board.games("My games")
        expect(status(board)).to_have_text("3 awaiting analysis")
        expect(board.rows().filter(has_text="Queued")).to_have_count(3)
        board.open_saved("Rival", mistakes=2)
        board.button("Next move", exact=True).click()
        board.shows(game_at(1))
    board.games()
    expect(board.rows().filter(has_text="%")).to_have_count(6)  # the list follows by itself
    expect(status(board)).to_have_text("")
    board.review_ready(mistakes=2)
    board.shows(game_at(1))


def test_an_upload_cut_short_by_a_restart(open_board):
    board = open_board()
    with board.app.engine_on_hold():
        board.paste("\n".join(small_games(3)))
        expect(board.page.locator("#engine-depth")).to_have_text("Analyzing…")
        board.games("My games")
        expect(status(board)).to_have_text("2 awaiting analysis")
        board.page.goto("about:blank")
        board.app.stop()
    board.app.start()
    board.page.goto("/")
    board.games("My games")
    expect(board.rows().filter(has_text="Not reviewed")).to_have_count(3)
    board.rows().filter(has_text="Opponent2").click()
    board.review_ready()


def test_an_upload_that_starts_with_a_bad_game(open_board):
    board = open_board()
    variant = small_games(1)[0].replace("[White ", '[Variant "Crazyhouse"]\n[White ')
    board.paste("\n".join([variant.replace("Small000", "Crazy000"), MATED]))
    board.review_ready(mistakes=1)
    expect(board.page.locator("#review-error")).to_be_hidden()
    board.button("Next move", exact=True).click()
    board.shows(after(["e4"]))
    expect(board.page.locator("#player-bottom")).to_contain_text("tester")
    board.games("My games")
    expect(board.rows()).to_have_count(1)


def test_the_paste_tab_counts_games(board):
    panel = board.games("Paste PGN")
    panel.get_by_placeholder("Paste a PGN here").fill("\n".join(small_games(3)))
    expect(status(board)).to_contain_text("3 games detected")
    panel.get_by_placeholder("Paste a PGN here").fill("")
    panel.get_by_role("button", name="Analyze", exact=True).click()
    expect(status(board)).to_contain_text("Paste or upload a PGN first")


def test_uploading_a_file(open_board, tmp_path):
    board = open_board()
    file = tmp_path / "game.pgn"
    file.write_text(GAME)
    panel = board.games("Paste PGN")
    with board.page.expect_file_chooser() as chooser:
        panel.get_by_role("button", name="Upload .pgn").click()
    chooser.value.set_files(file)
    expect(panel.get_by_placeholder("Paste a PGN here")).to_have_value(re.compile("Rival"))
    panel.get_by_role("button", name="Analyze", exact=True).click()
    board.review_ready(mistakes=2)


def test_dropping_a_file_on_the_panel(open_board):
    board = open_board()
    board.games()
    files = board.page.evaluate_handle("""(text) => {
        const data = new DataTransfer();
        data.items.add(new File([text], 'game.pgn', {type: 'text/plain'}));
        return data;
    }""", GAME)
    for event in ("dragenter", "dragover", "drop"):
        board.page.locator("#history-col").dispatch_event(event, {"dataTransfer": files})
    board.review_ready(mistakes=2)


def test_browsing_someone_on_lichess(board, outside):
    outside.lichess["magnus"] = small_games(7, "Magnus")
    panel = board.games("Lichess")
    panel.get_by_placeholder("tester").fill("Magnus")
    panel.get_by_role("button", name="Load", exact=True).click()
    expect(board.rows()).to_have_count(5)
    expect(board.rows().first).to_contain_text("Magnus vs Opponent1")
    panel.get_by_text("Load more").click()
    expect(board.rows()).to_have_count(7)
    expect(panel.get_by_role("button", name="Set as my account")).to_be_enabled()
    board.rows().filter(has_text="Opponent2").click()
    board.review_ready()
    expect(board.page.locator("#player-bottom")).to_contain_text("Magnus")
    expect(board.page.locator("#player-bottom")).to_contain_text("Reviewing")


def test_an_unknown_lichess_name(board):
    board.expect_error("/api/lichess/games")
    panel = board.games("Lichess")
    panel.get_by_placeholder("tester").fill("nosuchperson")
    panel.get_by_role("button", name="Load", exact=True).click()
    expect(status(board)).to_contain_text("no such username")
    expect(board.rows()).to_have_count(0)


def test_making_a_lichess_account_mine(open_board, outside):
    outside.lichess["tester"] = [GAME]
    board = open_board(username="")
    panel = board.games("Lichess")
    expect(status(board)).to_contain_text("Enter a Lichess username")
    panel.get_by_placeholder("lichess username").fill("tester")
    panel.get_by_role("button", name="Load", exact=True).click()
    expect(board.rows()).to_have_count(1)
    panel.get_by_role("button", name="Set as my account").click()
    expect(panel.get_by_role("button", name="This is your account")).to_be_disabled()
    board.games("My games")  # linking the account also syncs it
    expect(board.rows()).to_contain_text("Rival")
    expect(board.rows()).to_contain_text("72.7%")


def test_browsing_someone_on_chesscom(board, outside):
    outside.chesscom["hikaru"] = small_games(6, "Hikaru")
    panel = board.games("Chess.com")
    expect(status(board)).to_contain_text("Enter a Chess.com username")
    name = panel.get_by_placeholder("chess.com username")
    name.fill("Hikaru")
    load = panel.locator("#chesscom-form").get_by_role("button", name="Load", exact=True)
    load.click()
    expect(board.rows()).to_have_count(5)
    expect(board.rows().first).to_contain_text("Hikaru vs Opponent1")
    load.click()
    load.click()  # someone waiting for a game to appear is told what else they can do
    panel.get_by_role("button", name="upload its PGN instead").click()
    expect(panel.get_by_placeholder("Paste a PGN here")).to_be_visible()
    panel.get_by_role("button", name="Chess.com", exact=True).click()
    expect(board.rows()).to_have_count(5)
    board.rows().filter(has_text="Opponent1").click()
    board.review_ready()
    expect(board.page.locator("#player-bottom")).to_contain_text("Hikaru")


def test_syncing_my_chesscom_games(open_board, outside):
    outside.chesscom["tester"] = []
    board = open_board(username="", env={"CHESS_CHESSCOM_USERNAME": "tester"})
    panel = settled(board, "Chess.com")
    outside.chesscom["tester"] = [GAME, MATED]
    panel.get_by_role("button", name="Sync new games").click()
    expect(status(board)).to_contain_text("2 new games")
    panel.get_by_role("button", name="My games", exact=True).click()
    expect(board.rows().filter(has_text="%")).to_have_count(2)


def test_the_sync_button(board, outside):
    panel = settled(board, "My games")
    outside.lichess["tester"] = small_games(2) + [GAME, MATED]
    with board.app.engine_on_hold():
        panel.get_by_role("button", name="Sync", exact=True).click()
        expect(status(board)).to_contain_text("Saved 2 new games")
        expect(board.rows()).to_have_count(4)
        expect(board.rows().filter(has_text="Queued")).to_have_count(2)
    expect(board.rows().filter(has_text="%")).to_have_count(4)


def test_a_failed_sync_says_so(board, outside):
    board.expect_error("/api/sync/lichess")
    panel = settled(board, "My games")
    del outside.lichess["tester"]
    panel.get_by_role("button", name="Sync", exact=True).click()
    expect(status(board)).to_contain_text("404")
    expect(board.rows()).to_have_count(2)


def test_insights(board):
    panel = board.games("My games")
    panel.get_by_role("button", name="Insights").click()
    figures = panel.locator("#insights-body")
    panel.get_by_label("Insights time period").select_option("All time")
    expect(figures).to_contain_text("2 games")
    expect(figures).to_contain_text("0W–2L–0D")
    expect(figures).to_contain_text("3 blunders")
    expect(figures).to_contain_text("Most played openings")
    expect(board.rows().first).to_be_hidden()
    panel.get_by_label("Insights time period").select_option("Today")
    expect(figures).to_be_visible()
    panel.get_by_role("button", name="Back to games").click()
    expect(figures).to_be_hidden()
    board.rows().filter(has_text="Rival").click()
    board.review_ready(mistakes=2)
    board.shows(game_at(0))
