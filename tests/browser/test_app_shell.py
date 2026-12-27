"""Around the board: settings, first run, launching the app, the phone popover and the notices."""
import re
from pathlib import Path

import pytest

pytest.importorskip("playwright", reason="needs Playwright (pip install playwright)")

from harness import GAME, MATED, expect, game_at


def open_settings(board, tab=None):
    board.button("Settings", exact=True).click()
    form = board.page.locator("#settings-form")
    expect(form).to_be_visible()
    if tab:
        form.get_by_role("tab", name=tab).click()
    return form


def save(form):
    form.get_by_role("button", name="Save", exact=True).click()
    expect(form).to_be_hidden()


# --- settings ------------------------------------------------------------------------------------
def test_settings_are_saved(open_board):
    board = open_board()
    form = open_settings(board, "Account")
    expect(form.get_by_label("Lichess username")).to_have_value("tester")
    form.get_by_label("Chess.com username").fill("tester_cc")
    form.get_by_label("Automatically sync my games").uncheck()
    form.get_by_role("tab", name="Coaching").click()
    form.get_by_label("Personalize AI coach with my history").uncheck()
    form.get_by_label("Auto-scale mistake sensitivity").uncheck()
    form.locator("#set-elo").fill("1800")
    form.get_by_label("Coaching memory").select_option("Recent games only")
    form.get_by_role("tab", name="Puzzles").click()
    form.get_by_label("Auto-start the next puzzle").check()
    form.get_by_role("tab", name="Engine & AI").click()
    form.get_by_label("Review depth").select_option("18")
    save(form)

    def check():
        form = open_settings(board, "Account")
        expect(form.get_by_label("Lichess username")).to_have_value("tester")
        expect(form.get_by_label("Chess.com username")).to_have_value("tester_cc")
        expect(form.get_by_label("Automatically sync my games")).not_to_be_checked()
        form.get_by_role("tab", name="Coaching").click()
        expect(form.get_by_label("Personalize AI coach with my history")).not_to_be_checked()
        expect(form.get_by_label("Auto-scale mistake sensitivity")).not_to_be_checked()
        expect(form.locator("#set-elo")).to_have_value("1800")
        expect(form.get_by_label("Coaching memory")).to_have_value("recent")
        expect(form.get_by_label("Lifetime window")).to_have_value("0")
        form.get_by_role("tab", name="Puzzles").click()
        expect(form.get_by_label("Auto-start the next puzzle")).to_be_checked()
        expect(form.get_by_label("Show solve animations")).to_be_checked()
        form.get_by_role("tab", name="Engine & AI").click()
        expect(form.get_by_label("Review depth")).to_have_value("18")
        expect(form).to_contain_text("engine found")

    board.reload()
    check()
    board.app.restart()
    board.reload()
    check()


def test_settings_leave_codex_alone_until_it_is_turned_on(board):
    home = Path(board.app.env["HOME"])
    codex = home / ".local/bin/codex"
    codex.parent.mkdir(parents=True)
    codex.write_text('#!/bin/sh\ntouch "$HOME/codex-ran"\necho Logged in using ChatGPT\n')
    codex.chmod(0o755)

    def chatgpt():
        form = open_settings(board, "Engine & AI")
        option = form.locator("#set-ai-opt-codex")
        if option.get_attribute("open") is None:
            option.locator("summary").first.click()
        return form, form.locator("#set-codex-status")

    form, status = chatgpt()
    expect(status).to_contain_text("Codex CLI found. Turn this on and save")
    form.get_by_label("Use my ChatGPT subscription").check()
    save(form)
    assert not (home / "codex-ran").exists()
    _, status = chatgpt()
    expect(status).to_have_text("Codex CLI found and signed in with ChatGPT.")


def test_cancelling_settings_changes_nothing(board):
    form = open_settings(board, "Account")
    form.get_by_label("Lichess username").fill("someone_else")
    form.get_by_role("button", name="Cancel").click()
    expect(form).to_be_hidden()
    form = open_settings(board, "Account")
    expect(form.get_by_label("Lichess username")).to_have_value("tester")


def test_a_new_control_is_filled_and_saved_without_more_code(board):
    """All a new setting needs on the page is a control with data-setting="<key>"."""
    saved = []

    def page(route):
        html = route.fetch().text()
        route.fulfill(content_type="text/html", body=html.replace(
            '<div class="set-panel active" data-panel="account">',
            """<div class="set-panel active" data-panel="account">
               <label>Demo flag <input type="checkbox" data-setting="demo_flag"></label>
               <label>Demo key <input type="password" placeholder="usual hint" data-setting="demo_key"></label>
               <label>Demo choice <select data-setting="demo_choice"><option>a</option></select></label>"""))

    def settings(route):
        if route.request.method == "POST":
            saved.append(route.request.post_data_json)
            return route.continue_()
        body = route.fetch().json()
        body["settings"] |= {"demo_flag": True, "demo_key": "", "demo_choice": "set by hand"}
        body["secrets_hidden"] = ["demo_key"]
        route.fulfill(json=body)

    board.page.route(board.app.url + "/", page)
    board.page.route("**/api/settings", settings)
    board.reload()
    form = open_settings(board, "Account")
    expect(form.get_by_label("Demo flag")).to_be_checked()
    expect(form.get_by_label("Demo key")).to_have_attribute("placeholder", "saved (hidden on other devices)")
    expect(form.get_by_label("Demo choice")).to_have_value("set by hand")
    form.get_by_label("Demo flag").uncheck()
    form.get_by_label("Demo key").fill(" typed ")
    save(form)
    assert {k: v for k, v in saved[0].items() if k.startswith("demo")} == {
        "demo_flag": False, "demo_key": "typed", "demo_choice": "set by hand"}


def test_a_wrong_engine_path_is_refused(board):
    board.expect_error("/api/settings")
    form = open_settings(board, "Engine & AI")
    form.get_by_label("Stockfish path").fill("/no/such/stockfish")
    form.get_by_role("button", name="Save", exact=True).click()
    expect(board.page.locator("#settings-status")).to_contain_text("/no/such/stockfish")
    expect(form).to_be_visible()


def test_detecting_local_models(board):
    form = open_settings(board, "Engine & AI")
    expect(form.locator("#set-ai-backend")).to_contain_text(re.compile("model", re.I))
    form.get_by_role("button", name="Detect models").click()
    form.get_by_label("Detected").select_option("other-model")
    expect(form.locator("#set-local-llm-model")).to_have_value("other-model")
    form.get_by_role("button", name="Check saved connection").click()
    expect(form.locator("#connection-state")).to_contain_text("Custom model")


def test_choosing_an_ai_provider(board):
    form = open_settings(board, "Engine & AI")
    using = form.locator("#set-ai-backend")
    expect(using).to_contain_text("your own model")
    expect(form.get_by_label("Send as")).to_be_hidden()
    form.locator("#set-local-llm-key").fill("a-key")
    expect(form.get_by_label("Send as")).to_be_visible()
    form.locator("#set-local-llm-url").fill("")
    expect(using).to_contain_text("Claude subscription")
    form.get_by_text("Claude API key", exact=True).click()
    form.locator("#set-anthropic-key").fill("another-key")
    expect(using).to_contain_text("billed per token")
    form.get_by_text("ChatGPT subscription", exact=True).click()
    form.get_by_label("Use my ChatGPT subscription").check()
    expect(using).to_contain_text("your ChatGPT subscription (it overrides the Claude API with your key)")
    form.get_by_role("button", name="Cancel").click()


def test_about_tab_checks_for_updates(board):
    form = open_settings(board, "About")
    expect(form.locator("#set-version")).to_contain_text(re.compile(r"v\d+\.\d+"))
    expect(form.locator("#set-data-dir")).to_have_value(str(board.app.data))
    offer_update(board)
    form.get_by_role("button", name="Check for updates").click()
    expect(form).to_contain_text("9.9.9")
    requests = accept_updates(board)
    form.get_by_role("button", name="Update now").click()
    expect(form).to_contain_text("Updated. Restart the app")
    assert requests == [{"now": True}]


def test_turning_on_the_estimated_rating(board):
    board.open_saved("Rival", mistakes=2)
    expect(board.page.locator("#scoreboard")).not_to_contain_text("Est. game rating")
    form = open_settings(board, "Coaching")
    form.get_by_label("Show an estimated game rating").check()
    save(form)
    expect(board.page.locator("#scoreboard")).to_contain_text("Est. game rating")


# --- launching the app -------------------------------------------------------------------------------
def test_first_run_asks_who_you_are(open_board, outside):
    outside.lichess["tester"] = [GAME]
    board = open_board(app_mode=True, username="")
    welcome = board.page.locator("#firstrun-form")
    expect(welcome.get_by_role("heading", name="Welcome")).to_be_visible()
    welcome.get_by_role("button", name="Continue").click()
    expect(welcome).to_be_visible()  # nothing filled in yet
    welcome.get_by_label("Lichess username").fill("tester")
    welcome.get_by_role("button", name="Continue").click()
    expect(welcome).to_be_hidden()
    board.review_ready(mistakes=2)  # the latest game opens by itself
    board.shows(game_at(0))
    board.reload()
    board.review_ready(mistakes=2)
    expect(welcome).to_be_hidden()


def test_first_run_with_a_chesscom_name(open_board, outside):
    outside.chesscom["tester"] = [MATED]
    board = open_board(app_mode=True, username="")
    welcome = board.page.locator("#firstrun-form")
    welcome.get_by_label("Chess.com username").fill("tester")
    welcome.get_by_role("button", name="Continue").click()
    board.review_ready(mistakes=1)
    board.white_at_bottom(False)


def test_launching_syncs_and_opens_the_latest_game(open_board, outside, reviewed):
    outside.lichess["tester"] = [MATED.replace("GameTwo2", "GameNew3").replace("4. Qxf7#", "4. Qxf7+").replace(
        "2025.10.14", "2025.12.01").replace("Mater", "Newcomer"), MATED, GAME]
    board = open_board(app_mode=True, data=reviewed)
    board.review_ready(mistakes=1)
    expect(board.page.locator("#game-meta")).to_contain_text("Newcomer")
    board.games("My games")
    expect(board.rows().filter(has_text="%")).to_have_count(3)


def test_launching_without_history_still_opens_the_latest_game(open_board, outside):
    outside.lichess["tester"] = [GAME]
    board = open_board(app_mode=True, env={"CHESS_HISTORY": "0"})
    board.review_ready(mistakes=2)
    expect(board.page.locator("#game-meta")).to_contain_text("Rival")


# --- phone popover --------------------------------------------------------------------------------------
def phone_button(board):
    button = board.page.locator("#phone-toggle")
    if board.phone:  # a phone has no use for it, so it is only offered from 541 pixels up
        expect(button).to_be_hidden()
        board.page.set_viewport_size({"width": 600, "height": 844})
    return button


def test_turning_on_phone_access(open_board):
    board = open_board()
    page, popover = board.page, board.page.get_by_role("dialog", name="Use this board on your phone")
    toggle = phone_button(board)
    toggle.click()
    expect(popover).to_contain_text("only turn this on on a network you trust")
    page.keyboard.press("Escape")
    expect(popover).to_be_hidden()
    toggle.click()
    popover.get_by_role("button", name="More in Settings").click()
    expect(page.get_by_label("Allow other devices on my network to connect")).not_to_be_checked()
    page.get_by_role("button", name="Cancel").click()
    toggle.click()
    popover.get_by_role("button", name="Turn on").click()
    expect(popover).to_contain_text("restart the app")
    page.locator("#board").click(position={"x": 5, "y": 300})
    expect(popover).to_be_hidden()
    form = open_settings(board, "Engine & AI")
    expect(form.get_by_label("Allow other devices on my network to connect")).to_be_checked()


def test_the_phone_popover_shows_a_code_to_scan(opened):
    page = opened.page  # the answer is made up: a test shouldn't open a port to the network
    page.route("**/api/phone-access", lambda route: route.fulfill(json={
        "active": True, "enabled": True, "restart_needed": False,
        "address": "http://192.168.1.20:8765", "url": "http://192.168.1.20:8765/?key=secret"}))
    phone_button(opened).click()
    popover = page.get_by_role("dialog", name="Use this board on your phone")
    code = popover.get_by_role("img", name="QR code")
    expect(code).to_be_visible()
    opened.eventually(lambda: code.evaluate("img => img.naturalWidth"), lambda w: w > 50, "a QR picture")
    expect(popover.locator(".pp-url")).to_have_text("http://192.168.1.20:8765")
    popover.get_by_text("Problems connecting?").click()
    expect(popover.get_by_text("Same Wi-Fi.", exact=True)).to_be_visible()


# --- notices -----------------------------------------------------------------------------------------------
def offer_update(board, **details):
    board.page.route("**/api/update-check*", lambda route: route.fulfill(json={
        "update_available": True, "current": "1.0.0", "latest": "9.9.9", "severity": "minor", "channel": "git",
        "can_self_update": True, "release_url": "https://github.com/example/releases", **details}))


def accept_updates(board):
    requests = []
    board.page.route("**/api/apply-update", lambda route: (
        requests.append(route.request.post_data_json), route.fulfill(json={"ok": True})))
    return requests


def test_the_launcher_applies_updates_on_the_next_start(open_board, outside):
    board = open_board(app_mode=True)
    offer_update(board)
    requests = accept_updates(board)
    board.reload()
    banner = board.page.locator("#update-banner")
    banner.get_by_role("button", name="Update now").click()
    expect(banner).to_contain_text("Quit and reopen the app")
    expect(banner.get_by_role("button", name="Quit now")).to_be_enabled()
    assert requests == [{}]


def test_updating_from_the_banner(open_board, shared_app):
    board = open_board(app=shared_app)
    offer_update(board)
    requests = accept_updates(board)
    board.reload()
    banner = board.page.locator("#update-banner")
    expect(banner).to_contain_text("v9.9.9")
    banner.get_by_role("button", name="Update now").click()
    expect(banner).to_contain_text("Updated. Restart the app")
    assert requests == [{"now": True}]


def test_a_failed_update_says_why(open_board, shared_app):
    board = open_board(app=shared_app)  # conftest answers the update request with an error
    board.expect_error("/api/apply-update")
    offer_update(board)
    board.reload()
    banner = board.page.locator("#update-banner")
    banner.get_by_role("button", name="Update now").click()
    expect(banner).to_contain_text("blocked by the tests")
    expect(banner.get_by_role("button", name="Update now")).to_be_enabled()


def test_dismissing_an_update(open_board, shared_app):
    board = open_board(app=shared_app)
    offer_update(board, can_self_update=False, channel="app", severity="major")
    board.reload()
    banner = board.page.locator("#update-banner")
    expect(banner).to_contain_text("Major update v9.9.9")
    banner.get_by_role("button", name="How to update").click()
    expect(banner.get_by_role("link", name="Download the latest version")).to_have_attribute(
        "href", "https://github.com/example/releases")
    banner.get_by_role("button", name="Dismiss").click()
    expect(banner).to_be_hidden()
    with board.page.expect_response("**/api/update-check*"):
        board.reload()
    expect(board.page.locator("#coach-connection")).to_have_text(re.compile("Snowie"))
    expect(banner).to_be_hidden()
    offer_update(board, latest="9.9.10")
    board.reload()
    expect(banner).to_contain_text("9.9.10")


def test_being_offline(open_board, outside):
    outside.online = False
    board = open_board()
    banner = board.page.locator("#offline-banner")
    expect(banner).to_contain_text("You're offline.")
    banner.get_by_role("button", name="Dismiss").click()
    expect(banner).to_be_hidden()
    board.review(GAME, mistakes=2)  # reviewing needs no internet


def test_missing_programs_are_pointed_out(open_board):
    board = open_board(env={"CHESS_LOCAL_LLM_BASE_URL": ""})  # no AI: the test's PATH has no claude
    banner = board.page.locator("#setup-banner")
    expect(banner).to_contain_text("Coach disconnected")
    banner.get_by_role("button", name="Dismiss").click()
    expect(banner).to_be_hidden()
    without_engine = open_board(env={"STOCKFISH_PATH": "no-such-engine"})
    expect(without_engine.page.locator("#setup-banner")).to_contain_text("Stockfish engine not found")


def test_replacing_a_slow_engine(open_board, shared_app):
    board = open_board(app=shared_app)
    checks = shared_app.get("/api/doctor")
    checks["checks"]["stockfish"]["arch"] = {"suboptimal": True, "can_fix": True}
    board.page.route("**/api/doctor", lambda route: route.fulfill(json=checks))
    answers = [{"ok": False, "error": "No room on the disk."}, {"ok": True}]
    board.page.route("**/api/fix-stockfish-arch", lambda route: route.fulfill(json=answers.pop(0)))
    board.reload()
    banner = board.page.locator("#setup-banner")
    banner.get_by_role("button", name="Download arm64 build").click()
    expect(banner).to_contain_text("No room on the disk.")
    banner.get_by_role("button", name="Retry").click()
    expect(banner).to_contain_text("Now using the native arm64 Stockfish")
    banner.get_by_role("button", name="Dismiss").click()
    expect(banner).to_be_hidden()
