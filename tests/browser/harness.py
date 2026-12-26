"""Everything the browser tests share: the running app, the fake outside world, and a `Board` that
does what a person does on the page.

The app is the real one, started the way the launchers start it, in its own process with its own
port and data folder. Only its edges are fake: the engine (fake_engine.py) and the internet
(`Outside`). Tests therefore know nothing about how the code is organised.
"""
import gzip
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from urllib.parse import parse_qs, urlsplit

import chess
from playwright.sync_api import expect

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
WAIT = 15  # seconds; generous for slow CI machines, never slept through


# --- games -------------------------------------------------------------------------------------
def pgn(moves, *, white="tester", black="Rival", site="", result="*", date="2025.10.13", tc="300+0", extra=""):
    link = f'[Site "{site}"]\n' if site else ""
    return (f'[Event "Rated game"]\n{link}[UTCDate "{date}"]\n[UTCTime "09:00:00"]\n[White "{white}"]\n'
            f'[Black "{black}"]\n[WhiteElo "1500"]\n[BlackElo "1510"]\n[TimeControl "{tc}"]\n'
            f'[Result "{result}"]\n{extra}\n{moves} {result}\n')


# "tester" is White and hangs a knight on move 4 and a queen on move 6. Black makes no mistakes.
GAME_MOVES = "e4 e5 Nf3 Nc6 Bc4 Bc5 Nxe5 Nxe5 Qh5 Nxc4 Qxf7+ Kxf7 O-O Nf6 d4 Bxd4".split()
GAME = pgn("1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. Nxe5 Nxe5 5. Qh5 Nxc4 6. Qxf7+ Kxf7 7. O-O Nf6 8. d4 Bxd4",
           site="https://lichess.org/GameOne1", result="0-1")
KNIGHT_LOSS, QUEEN_LOSS = 6, 10  # half-moves played before each of those mistakes

# "tester" is Black and walks into scholar's mate on move 3.
MATED = pgn("1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7#", white="Mater", black="tester", tc="600+0",
            site="https://lichess.org/GameTwo2", result="1-0", date="2025.10.14")
BEFORE_MATE = 5


def after(moves, count=None):
    """The position after the first `count` of these moves (SAN)."""
    board = chess.Board()
    for san in moves[:count]:
        board.push_san(san)
    return board


def game_at(count):
    return after(GAME_MOVES, count)


def small_games(count, name="tester"):
    """Short, different games between `name` and a new opponent each time."""
    firsts = ["e4", "d4", "c4", "Nf3", "g3", "b3", "f4", "Nc3", "e3", "d3", "a3", "h3", "c3", "a4"]
    return [pgn(f"1. {firsts[i]} e6 2. h4", white=name, black=f"Opponent{i + 1}",
                site=f"https://lichess.org/Small{i:03d}", date=f"2025.09.{i + 1:02d}") for i in range(count)]


# --- the outside world ---------------------------------------------------------------------------
class Outside:
    """Lichess, Chess.com and an AI provider, all on one local port.

    The app's proxy settings point here too, so a request for any other site ends up in `strays`
    instead of on the internet.
    """

    def __init__(self):
        self.strays = []
        self.reset()
        outside = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body="", kind="application/json"):
                data = (body if isinstance(body, str) else json.dumps(body)).encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)

            def do_CONNECT(self):
                outside.strays.append(self.path)
                self.reply(502)

            def do_HEAD(self):
                self.reply(200 if outside.online else 503)

            def do_GET(self):
                if self.path.startswith("http"):  # sent here as a proxy
                    outside.strays.append(self.path)
                    return self.reply(502)
                url = urlsplit(self.path)
                parts = url.path.strip("/").split("/")
                if parts == ["v1", "models"]:
                    return self.reply(200, {"data": [{"id": "test-model"}, {"id": "other-model"}]})
                if parts[:3] == ["api", "games", "user"]:
                    games = outside.lichess.get(parts[3].lower())
                    if games is None:
                        return self.reply(404)
                    wanted = int(parse_qs(url.query)["max"][0])
                    return self.reply(200, "\n".join(json.dumps(lichess_json(g)) for g in games[:wanted]))
                if parts[:2] == ["pub", "player"]:
                    games = outside.chesscom.get(parts[2].lower())
                    if games is None:
                        return self.reply(404)
                    if parts[-1] == "archives":
                        return self.reply(200, {"archives": [f"{outside.url}/pub/player/{parts[2]}/games/2025/10"]})
                    return self.reply(200, {"games": [chesscom_json(g, len(games) - i) for i, g in enumerate(games)]})
                self.reply(404)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if urlsplit(self.path).path != "/v1/chat/completions" or self.path.startswith("http"):
                    outside.strays.append(self.path)
                    return self.reply(502)
                outside.ai_prompts.append(json.loads(body)["messages"])
                outside.ai_awake.wait(30)
                if outside.ai_status != 200:
                    return self.reply(outside.ai_status, "out of order")
                self.reply(200, {"choices": [{"message": {"content": outside.ai_reply}}]})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        Thread(target=self.server.serve_forever, daemon=True).start()

    def reset(self):
        self.lichess, self.chesscom = {"tester": []}, {}  # username (lower case) -> list of PGNs, newest first
        self.online = True
        self.ai_reply, self.ai_status, self.ai_prompts = "**Develop** your pieces first.", 200, []
        self.ai_awake = Event()  # clear it and the AI keeps the question waiting until it is set
        self.ai_awake.set()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def header(game, name):
    found = re.search(rf'\[{name} "([^"]*)"\]', game)
    return found[1] if found else ""


def lichess_json(game):
    result = header(game, "Result")
    return {"id": header(game, "Site").rsplit("/", 1)[-1], "pgn": game, "speed": "blitz", "status": "resign",
            "createdAt": 1760346000000, "winner": {"1-0": "white", "0-1": "black"}.get(result),
            "players": {side: {"user": {"name": header(game, side.title())}, "rating": 1500}
                        for side in ("white", "black")}}


def chesscom_json(game, order):
    result = header(game, "Result")
    return {"url": header(game, "Link") or header(game, "Site"), "pgn": game, "time_class": "blitz",
            "rules": "chess", "end_time": 1760346000 + order,
            "white": {"username": header(game, "White"), "rating": 1500, "result": "win" if result == "1-0" else "lose"},
            "black": {"username": header(game, "Black"), "rating": 1500, "result": "win" if result == "0-1" else "lose"}}


# --- the app ---------------------------------------------------------------------------------------
class App:
    """The real app in its own process, port and data folder."""

    def __init__(self, folder: Path, outside: Outside, *, app_mode=False, username="tester", env=None):
        folder.mkdir(parents=True, exist_ok=True)
        self.data, self.hold, self.log = folder / "data", folder / "hold-engine", folder / "server.log"
        progress = self.data / "puzzles" / "state.json"
        if not progress.exists():  # the seed decides which puzzles come up
            progress.parent.mkdir(parents=True, exist_ok=True)
            progress.write_text('{"version": 1, "user_seed": 7}')
        engine = folder / "engine.sh"
        engine.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{HERE / "fake_engine.py"}"\n')
        engine.chmod(0o755)
        # Built from nothing, so no setting, key or AI program of the machine's owner can leak in.
        self.env = {
            "PATH": "/usr/bin:/bin", "HOME": str(folder), "TMPDIR": str(folder), "PYTHONDONTWRITEBYTECODE": "1",
            "CHESS_DATA_DIR": str(self.data), "CHESS_WEB_OPEN": "0",
            "CHESS_APP_MODE": "1" if app_mode else "0", "CHESS_USERNAME": username,
            "STOCKFISH_PATH": str(engine), "FAKE_ENGINE_HOLD": str(self.hold),
            "CHESS_UPDATE_CHECK": "0", "CHESS_PUZZLE_DOWNLOAD": "0", "CHESS_TABLEBASE": "0",
            "CHESS_PUZZLE_MISTAKE_INTERLEAVE": "0",  # one in five puzzles would be a random other kind
            "LICHESS_API_BASE": outside.url, "CHESS_CHESSCOM_API_BASE": outside.url,
            "CHESS_LOCAL_LLM_BASE_URL": outside.url, "CHESS_LOCAL_LLM_MODEL": "test-model",
            "HTTP_PROXY": outside.url, "HTTPS_PROXY": outside.url, "NO_PROXY": "127.0.0.1,localhost",
            **(env or {}),
        }
        for last_try in (False, False, True):
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            self.url = f"http://127.0.0.1:{port}"
            self.env["CHESS_WEB_PORT"] = str(port)
            try:
                return self.start()
            except AssertionError:  # another test process may have taken the port in the meantime
                if last_try:
                    raise

    def start(self):
        with self.log.open("ab") as log:
            self.process = subprocess.Popen(
                [sys.executable, str(ROOT / "scripts" / "run_web.py"), "--serve"],
                cwd=ROOT, env=self.env, stdout=log, stderr=log, start_new_session=True)
        deadline = time.monotonic() + 60
        while True:
            try:
                if self.get("/api/settings")["data_dir"] == str(self.data):  # this app, not a neighbour's
                    return
            except OSError:
                pass
            if self.process.poll() is not None or time.monotonic() > deadline:
                self.stop()
                raise AssertionError("The app didn't start:\n" + self.log.read_text(errors="replace"))
            time.sleep(0.05)

    def stop(self):
        """Stops the app and its engines, which share a process group of their own."""
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.process.wait()

    def restart(self):
        self.stop()
        self.start()

    def get(self, path):
        with urllib.request.urlopen(self.url + path, timeout=5) as response:
            return json.load(response)

    def post(self, path, body):
        request = urllib.request.Request(self.url + path, json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)

    @contextmanager
    def engine_on_hold(self):
        """Reviews started in here don't finish until the block ends."""
        self.hold.touch()
        try:
            yield
        finally:
            self.hold.unlink(missing_ok=True)


# --- the page ----------------------------------------------------------------------------------------
PIECES = """() => {
  const wrap = document.querySelector('#board'), board = wrap.querySelector('cg-board');
  if (!board) return [];  // being redrawn at a new size
  const box = board.getBoundingClientRect(), black = wrap.classList.contains('orientation-black');
  return [...board.querySelectorAll('piece:not(.ghost):not(.fading)')].map((el) => {
    const r = el.getBoundingClientRect();
    let file = Math.floor((r.x + r.width / 2 - box.x) / box.width * 8);
    let rank = 7 - Math.floor((r.y + r.height / 2 - box.y) / box.height * 8);
    if (black) { file = 7 - file; rank = 7 - rank; }
    return [rank * 8 + file, el.className];
  });
}"""
ARROWS = """() => [...document.querySelectorAll('#board svg.cg-shapes g line, #board svg.cg-shapes line')]
  .map((el) => el.getAttribute('stroke'))"""
COLOURS = {"#15781b": "green", "#882020": "red", "#003088": "blue", "#7c7c7c": "grey"}
SYMBOLS = {"pawn": "p", "knight": "n", "bishop": "b", "rook": "r", "queen": "q", "king": "k"}


class Board:
    """The page, plus what a person can see on the chessboard and do with it."""

    def __init__(self, page, app: App, outside: Outside, phone: bool):
        self.page, self.app, self.outside, self.phone = page, app, outside, phone
        self.problems, self.expected = [], []
        page.on("pageerror", lambda error: self.problems.append(f"page error: {error}"))
        page.on("console", lambda message: message.type == "error" and self.problems.append(
            f"console error: {message.text} ({message.location.get('url', '')})"))

    def expect_error(self, pattern):
        """Allow console errors matching `pattern`: for a test whose point is that something fails."""
        self.expected.append(pattern)

    def unexpected_problems(self):
        return [p for p in self.problems if not any(re.search(e, p) for e in self.expected)]

    def eventually(self, look, wanted, what):
        """Wait until `look()` returns `wanted` (or satisfies it, if it is a function)."""
        good = wanted if callable(wanted) else lambda value: value == wanted
        deadline = time.monotonic() + WAIT
        while not good(seen := look()):
            if time.monotonic() > deadline:
                raise AssertionError(f"{what}: expected {'something else' if callable(wanted) else wanted}, saw {seen}")
            self.page.wait_for_timeout(30)
        return seen

    # What is on the board
    def pieces(self):
        """The pieces where they are drawn, as the first field of a FEN."""
        board = chess.Board(None)
        for square, name in self.page.evaluate(PIECES):
            colour, kind = name.split()[:2]
            if not 0 <= square < 64:
                continue  # mid-animation
            board.set_piece_at(square, chess.Piece.from_symbol(
                SYMBOLS[kind].upper() if colour == "white" else SYMBOLS[kind]))
        return board.board_fen()

    def shows(self, position):
        wanted = position.board_fen() if isinstance(position, chess.Board) else position
        self.eventually(self.pieces, wanted, "pieces on the board")

    def stays(self, position, milliseconds):
        """The pieces must not move for a while. Only for proving that something does NOT happen."""
        deadline = time.monotonic() + milliseconds / 1000
        while time.monotonic() < deadline:
            assert self.pieces() == position.board_fen()
            self.page.wait_for_timeout(50)

    def arrows(self):
        return [COLOURS.get((c or "").lower(), c) for c in self.page.evaluate(ARROWS)]

    def shows_arrow(self, colour):
        self.eventually(self.arrows, lambda seen: colour in seen, f"a {colour} arrow")

    def shows_no_arrow(self, colour):
        self.eventually(self.arrows, lambda seen: colour not in seen, f"no {colour} arrow")

    def white_at_bottom(self, yes=True):
        expect(self.page.locator("#board")).to_have_class(
            re.compile("orientation-white" if yes else "orientation-black"))

    # Moving pieces
    def play(self, uci):
        """Move a piece by clicking its square and then the target (tapping on a phone)."""
        for square in (uci[:2], uci[2:4]):
            x, y = self.point(square)
            if self.phone:
                self.page.touchscreen.tap(x, y)
            else:
                self.page.mouse.click(x, y)

    def drag(self, uci):
        self.page.mouse.move(*self.point(uci[:2]))
        self.page.mouse.down()
        self.page.mouse.move(*self.point(uci[2:4]), steps=5)
        self.page.mouse.up()

    def draw_arrow(self, uci):
        """The user's own arrow (blue), drawn with Alt and the right mouse button."""
        self.page.keyboard.down("Alt")
        self.page.mouse.move(*self.point(uci[:2]))
        self.page.mouse.down(button="right")
        self.page.mouse.move(*self.point(uci[2:4]), steps=5)
        self.page.mouse.up(button="right")
        self.page.keyboard.up("Alt")
        self.shows_arrow("blue")

    def point(self, square):
        board = self.page.locator("#board")
        board.scroll_into_view_if_needed()
        box = board.bounding_box()
        file, rank = "abcdefgh".index(square[0]), int(square[1]) - 1
        if "orientation-black" in board.get_attribute("class"):
            file, rank = 7 - file, 7 - rank
        return box["x"] + (file + 0.5) * box["width"] / 8, box["y"] + (7.5 - rank) * box["height"] / 8

    # Getting around
    def button(self, name, **kw):
        return self.page.get_by_role("button", name=name, **kw)

    def panel(self, name):
        """Report, Moves or AI coach."""
        self.page.get_by_label("Review panels").get_by_role("button", name=name, exact=True).click()

    def games(self, tab=None):
        """Show the Games panel (a drawer on a phone) and pick one of its tabs."""
        panel = self.page.locator("#history-col")
        if "history-hidden" in (self.page.locator("body").get_attribute("class") or ""):
            self.page.locator("#history-toggle").click()
        if tab:
            panel.get_by_role("button", name=tab, exact=True).click()
        return panel

    def rows(self):
        return self.page.locator("#history-list > li:not(.load-more)")

    def paste(self, text, side="auto"):
        """Paste a PGN into the Games panel and press Analyze."""
        panel = self.games("Paste PGN")
        panel.get_by_placeholder("Paste a PGN here").fill(text)
        panel.get_by_label("You played").select_option(side)
        panel.get_by_role("button", name="Analyze", exact=True).click()

    def review_ready(self, mistakes=None):
        expect(self.page.locator("#scoreboard")).to_contain_text("Accuracy")
        expect(self.page.locator("#engine-depth")).to_contain_text("Depth")
        if mistakes is not None:
            expect(self.page.locator("#errors-title")).to_have_text(re.compile(rf"Key moments · {mistakes}\b"))

    def review(self, text, side="auto", mistakes=None):
        self.paste(text, side)
        self.review_ready(mistakes)

    def open_saved(self, opponent, mistakes):
        """Open a reviewed game from My games."""
        self.games("My games")
        self.rows().filter(has_text=opponent).click()
        self.review_ready(mistakes)
        if self.phone:  # opening a game puts the drawer away
            expect(self.page.locator("body")).to_have_class(re.compile("history-hidden"))

    def reload(self):
        self.page.reload()
        expect(self.page.locator("#board cg-board")).to_be_visible()

    # Puzzles
    def puzzle_mode(self):
        self.button("Puzzles", exact=True).click()
        return self.puzzle()

    def puzzle(self, other_than=None):
        """The puzzle on the board, recognised by its position once the opponent's move has been played.

        `other_than` waits for the next one. The trainer and a Storm run each avoid repeating themselves,
        but one can show what the other just did, so don't use it across the two.
        """
        known = puzzles_by_position()
        pieces = self.eventually(self.pieces, lambda seen: seen in known and known[seen] != other_than, "a puzzle")
        return known[pieces]


class Puzzle:
    def __init__(self, data):
        self.id, self.rating = data["id"], data["rating"]
        self.start = chess.Board(data["fen"])
        self.start.push_uci(data["moves"][0])
        self.line = data["moves"][1:]  # the solver's moves and the forced replies, alternating

    def at(self, count):
        board = self.start.copy()
        for uci in self.line[:count]:
            board.push_uci(uci)
        return board

    def wrong_move(self):
        """A legal move that isn't the answer, doesn't mate and isn't a promotion."""
        for move in sorted(self.start.legal_moves, key=chess.Move.uci):
            board = self.start.copy()
            board.push(move)
            if move.uci() != self.line[0] and not move.promotion and not board.is_checkmate():
                return move.uci()
        raise AssertionError(f"puzzle {self.id} has only one move")

    def solve(self, board: Board, moves=None):
        """Play the solver's moves, waiting for each forced reply. `moves` stops early."""
        for i in range(0, len(self.line) if moves is None else moves * 2, 2):
            board.shows(self.at(i))
            board.play(self.line[i])


@lru_cache(maxsize=1)
def puzzles_by_position():
    found = {}
    with gzip.open(ROOT / "server" / "data" / "puzzles" / "baseline.jsonl.gz", "rt", encoding="utf-8") as lines:
        for line in lines:
            puzzle = Puzzle(json.loads(line))
            found[puzzle.start.board_fen()] = puzzle
    return found
