"""Regression tests for the static frontend mount.

A wheel install (`uv run` for the MCP server) installs only the `server` package; the frontend
used to live as a repo-root sibling of `server/`, so it was NOT shipped in the wheel and the board
served the API but 404'd at `/` ({"detail":"Not Found"}). pyproject force-includes it as
`server/_frontend/` and `app._resolve_frontend_dir` finds it there (or in the source tree). These
tests guard both halves: the resolver locates a real directory, and `/` actually serves the UI.
"""
from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from server.web import app as app_module


def test_frontend_dir_resolves_to_a_real_directory():
    # Whatever the install layout, the resolver must find shipped assets — not None (which would
    # mean the board has no UI and `/` 404s).
    resolved = app_module._resolve_frontend_dir()
    assert resolved is not None, "frontend assets not found — the board would 404 at '/'"
    assert (resolved / "index.html").is_file()


def test_root_serves_the_board_not_a_404():
    client = TestClient(app_module.create_app())
    # The bug: API up, UI missing. Assert the UI is actually mounted.
    assert client.get("/api/app-config").status_code == 200
    root = client.get("/")
    assert root.status_code == 200, "GET / should serve index.html, not 404"
    assert "<!doctype html>" in root.text.lower()


def test_doctor_endpoint_reports_dependency_status():
    # The setup banner (checkSetup() in notices.js) reads /api/doctor; it must always return the three
    # checks with a boolean `ok`, and flag `coach` as optional so a missing AI never reads as a
    # blocker.
    client = TestClient(app_module.create_app())
    r = client.get("/api/doctor")
    assert r.status_code == 200
    checks = r.json()["checks"]
    for name in ("python", "stockfish", "coach"):
        assert isinstance(checks[name]["ok"], bool)
    assert checks["coach"].get("optional") is True


def test_packaged_frontend_location_matches_pyproject_force_include():
    # The wheel ships assets at server/_frontend/ (pyproject [tool.hatch...force-include]); the
    # resolver checks that path first. Keep the two in lockstep so a rename can't silently break
    # installed copies while source checkouts keep working.
    server_pkg = Path(app_module.__file__).resolve().parent.parent  # .../server
    assert server_pkg.name == "server"
    # The resolver's packaged candidate is server/_frontend (a sibling of server/web/).
    assert app_module._resolve_frontend_dir() in (
        server_pkg / "_frontend",
        server_pkg.parent / "frontend",
    )


# --- Offline-capable frontend (vendored chessground/chess.js, no CDN) -----------------------------


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
FILES = sorted(p.relative_to(FRONTEND).as_posix() for p in FRONTEND.rglob("*")
               if p.is_file() and not p.name.startswith("."))
# What makes a browser fetch another file: imports, src/href of scripts, styles and icons, CSS url().
LOADS = re.compile(r'''(?:\bfrom\s*|\bimport\s*\(?\s*|\bsrc\s*=\s*|<link\b[^>]*\bhref=|@import\s+|\burl\(\s*)["']?([\w./:-]+)''')


def test_every_file_the_page_loads_is_our_own():
    """The board must work fully offline, so nothing may be loaded from another site. A missing or
    misspelt file would break it just as badly."""
    code = [name for name in FILES if name.endswith((".html", ".js", ".css"))]
    assert {"index.html", "main.js", "review.css", "vendor/chess.min.js"} <= set(code)
    for name in code:
        text = (FRONTEND / name).read_text(encoding="utf-8")
        text = re.sub(r"(?m)/\*(?s:.*?)\*/|<!--(?s:.*?)-->|^\s*//.*$", "", text)  # comments load nothing
        for host in ("cdn.jsdelivr.net", "esm.sh", "unpkg.com"):
            assert host not in text, f"{name} mentions {host}"
        for target in LOADS.findall(text):
            assert "//" not in target, f"{name} loads {target} from another site"
            if name != "loading.html" and re.search(r"\.(js|css|svg|png|ico)$", target):  # it sits beside progress.js
                found = FRONTEND / target.lstrip("/") if target.startswith("/") else (FRONTEND / name).parent / target
                assert found.is_file(), f"{name} loads {target}, which doesn't exist"


@pytest.mark.parametrize("name", FILES)
def test_every_frontend_file_is_served(name):
    r = TestClient(app_module.create_app()).get("/" + name)
    assert r.status_code == 200
    assert r.content == (FRONTEND / name).read_bytes()
    # Always ask again, or after an update the browser could mix old and new files.
    assert r.headers["cache-control"] == "no-cache"
    if name.endswith(".js"):  # anything else and the browser refuses to import it
        assert r.headers["content-type"].startswith("text/javascript")


def test_an_updated_file_replaces_the_cached_one(tmp_path, monkeypatch):
    """Even one of the same size and with an older date, which an update can leave behind."""
    monkeypatch.setattr(app_module, "_FRONTEND_DIR", tmp_path)
    module = tmp_path / "module.js"
    module.write_text("old")
    client = TestClient(app_module.create_app())
    first = client.get("/module.js")
    cached = {"If-None-Match": first.headers["etag"], "If-Modified-Since": first.headers["last-modified"]}
    assert client.get("/module.js", headers=cached).status_code == 304
    module.write_text("new")
    os.utime(module, (1_000_000_000, 1_000_000_000))
    updated = client.get("/module.js", headers=cached)
    assert (updated.status_code, updated.text) == (200, "new")


def test_installs_include_the_whole_frontend_folder():
    """The wheel and the Mac app take the folder as a whole, so a new file needs no list."""
    root = FRONTEND.parent
    wheel = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["hatch"]["build"]
    assert wheel["targets"]["wheel"]["force-include"]["frontend"] == "server/_frontend"
    build = (root / "scripts" / "build_app.sh").read_text(encoding="utf-8")
    assert re.search(r"git ls-files -z --cached --others --exclude-standard -- (\S+ )*frontend ", build)


def test_js_served_with_javascript_mime_even_if_registry_says_text_plain(monkeypatch):
    # Windows footgun: some installs map `.js` -> `text/plain` in the registry, which makes the
    # browser refuse `<script type="module">` (and thus the vendored chessground/chess.js imports),
    # blanking the offline board. `server.web.app` calls mimetypes.add_type at import to override
    # that. Simulate the hostile mapping, reload the module, and confirm the override wins.
    import importlib
    import mimetypes

    monkeypatch.setitem(mimetypes.types_map, ".js", "text/plain")
    importlib.reload(app_module)
    try:
        assert mimetypes.guess_type("vendor/chessground.min.js")[0] == "text/javascript"
        assert mimetypes.guess_type("main.js")[0] == "text/javascript"
    finally:
        importlib.reload(app_module)  # restore clean module state for the rest of the suite


def test_connectivity_endpoint_reports_shape(monkeypatch):
    # The offline banner (checkOnline() in notices.js) reads /api/connectivity; it must always return
    # booleans for `online` and `local_llm` so the page can decide the warning wording. Mock the
    # probe so the test never hits the network (and exercises the offline branch deterministically).
    from server.web import routes_board

    monkeypatch.setattr(routes_board, "_probe_online", lambda: False)
    client = TestClient(app_module.create_app())
    r = client.get("/api/connectivity")
    assert r.status_code == 200
    body = r.json()
    assert body["online"] is False
    assert isinstance(body["local_llm"], bool)


# --- Local-only request guard (CSRF / DNS-rebinding defence) -------------------------------------


def test_same_origin_request_is_allowed():
    # The board's own frontend sends Origin: http://127.0.0.1:<port> — must pass.
    client = TestClient(app_module.create_app())
    r = client.get("/api/app-config", headers={"origin": "http://127.0.0.1:8765"})
    assert r.status_code == 200


def test_cross_origin_request_is_blocked():
    # A page on evil.com that makes the browser POST to the board must be rejected before any route
    # runs (so it can't spend Claude quota). The Host stays local; the Origin gives it away.
    client = TestClient(app_module.create_app())
    r = client.post("/api/chat", headers={"origin": "https://evil.com"}, json={"question": "hi"})
    assert r.status_code == 403


def test_non_local_host_is_blocked():
    # DNS rebinding: the IP resolves to 127.0.0.1 but the browser still sends the attacker's Host.
    client = TestClient(app_module.create_app())
    r = client.get("/api/app-config", headers={"host": "attacker.example"})
    assert r.status_code == 403


def test_opaque_origin_allowed_for_reads_blocked_for_writes():
    # The file:// loading splash (Origin: null) polls /api/app-config — allow that GET; but a
    # sandboxed iframe also gets Origin: null, so never let it reach a state-changing POST.
    client = TestClient(app_module.create_app())
    assert client.get("/api/app-config", headers={"origin": "null"}).status_code == 200
    assert client.post("/api/chat", headers={"origin": "null"}, json={"question": "hi"}).status_code == 403


def test_the_loading_page_asks_for_new_progress_each_time():
    """Safari reuses the first copy of a script it loads again from the same address."""
    page = (FRONTEND / "loading.html").read_text(encoding="utf-8")
    assert 's.src = "progress.js?" + Date.now();' in page
