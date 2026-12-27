"""Fixtures for the real-browser tests. Every test runs twice: on a desktop and on a phone screen.

Run them with
    pip install playwright pytest-xdist && python -m playwright install chromium
    python -m pytest tests/browser -n 8
Each of the eight processes has its own browser, apps, ports and data folders.
They are skipped when Playwright or its browser is missing, unless REQUIRE_BROWSER=1 (set in CI).
"""
import os
import shutil
import sys
import time

import chess
import pytest

REQUIRED = os.environ.get("REQUIRE_BROWSER") == "1"
SCREENS = {
    "desktop": dict(viewport={"width": 1440, "height": 900}),  # wide enough for the third column
    "phone": dict(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, device_scale_factor=2),
}


def missing(reason):
    (pytest.fail if REQUIRED else pytest.skip)(reason)


@pytest.fixture(scope="package")  # closed before the rest of the suite: it keeps an event loop running
def browser():
    if sys.platform == "win32":
        missing("The browser tests need a Unix-like system.")
    from playwright.sync_api import Error, sync_playwright
    with sync_playwright() as playwright:
        try:
            running = playwright.chromium.launch()
        except Error as error:
            missing(f"Chromium isn't installed (python -m playwright install chromium): {error.message[:200]}")
        yield running
        running.close()


@pytest.fixture(scope="package")
def world(browser):
    from harness import Outside
    world = Outside()
    yield world
    world.close()


@pytest.fixture
def outside(world):
    world.reset()
    yield world
    strays, world.strays = world.strays, []
    assert not strays, f"The app tried to reach the internet: {strays}"


@pytest.fixture(params=SCREENS)
def screen(request):
    return request.param


@pytest.fixture
def open_board(browser, outside, screen, tmp_path):
    """open_board(app_mode=..., username=..., env=..., data=folder to copy) -> Board

    Starts a new app, unless given a running one with app=...
    """
    from harness import App, Board, expect
    expect.set_options(timeout=15_000)
    started, contexts, boards = [], [], []

    def open_(*, app=None, data=None, wait=True, **options):
        if app is None:
            folder = tmp_path / f"app{len(started)}"
            if data:
                shutil.copytree(data, folder / "data")
            app = App(folder, outside, **options)
            started.append(app)
        log_so_far = app.log.stat().st_size
        context = browser.new_context(base_url=app.url, locale="en-US", timezone_id="UTC", **SCREENS[screen])
        context.set_default_timeout(15_000)
        contexts.append(context)
        # Nothing but the app itself, and never the button that updates this very checkout.
        context.route(lambda url: not url.startswith((app.url, "data:", "blob:")), lambda route: (
            outside.strays.append(route.request.url), route.abort()))
        context.route("**/api/apply-update", lambda route: route.fulfill(
            status=409, json={"ok": False, "error": "blocked by the tests"}))
        board = Board(context.new_page(), app, outside, screen == "phone")
        boards.append((board, log_so_far))
        if wait:
            board.page.goto("/")
            expect(board.page.locator("#board cg-board")).to_be_visible()
        return board

    yield open_
    for board, _ in boards:  # a reply the test held back must not fail the next one
        board.page.unroute_all(behavior="ignoreErrors")
    for context in contexts:
        context.close()
    for app in started:
        app.stop()
    for board, log_so_far in boards:
        assert not board.unexpected_problems(), "\n".join(board.unexpected_problems())
        log = board.app.log.read_bytes()[log_so_far:].decode(errors="replace")
        assert "Traceback" not in log, log


@pytest.fixture(scope="package")
def reviewed(world, tmp_path_factory):
    """A data folder in which GAME and MATED are already reviewed, so a test can open them at once."""
    from harness import GAME, MATED, App
    app = App(tmp_path_factory.mktemp("reviewed"), world)
    try:
        for game, side in ((GAME, "white"), (MATED, "black")):
            app.post("/api/analyze", {"pgn": game, "player": side, "source": "lichess", "saved": True})
            deadline = time.monotonic() + 60
            while (status := app.get("/api/analysis-status"))["status"] == "pending":
                assert time.monotonic() < deadline
                time.sleep(0.05)
            assert status["status"] == "ready", status
    finally:
        app.stop()
    return app.data


@pytest.fixture(scope="package")
def shared_app(world, reviewed, tmp_path_factory):
    from harness import App
    folder = tmp_path_factory.mktemp("shared")
    shutil.copytree(reviewed, folder / "data")
    app = App(folder, world)
    yield app
    app.stop()


@pytest.fixture
def board(open_board, reviewed):
    """The board of a player who has two reviewed games, with nothing open yet. The test's own app."""
    return open_board(data=reviewed)


@pytest.fixture
def opened(open_board, shared_app):
    """The same player with GAME open from White's side.

    The app is shared to save time, so use this only for looking at games: a test that changes
    settings, saved games or puzzle progress needs `board` or `open_board`.
    """
    board = open_board(app=shared_app)
    board.open_saved("Rival", mistakes=2)
    board.shows(chess.Board())
    return board
