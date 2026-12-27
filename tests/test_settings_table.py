"""`settings.SETTINGS` is the one place that describes a setting.

The main test adds two settings to a copy of the app, exactly as a developer would (a default in
config.py and one table entry each), and then uses that copy: nothing else may be needed, and an
entry marked `secret` or `local_only` must be protected without any more code.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from server.core import settings

ROOT = Path(__file__).resolve().parents[1]

USE_THE_COPY = '''
import json, os, stat
from fastapi.testclient import TestClient
from server import config
from server.core import settings
from server.web.app import create_app

here = TestClient(create_app())
phone = TestClient(create_app(), client=("192.168.1.50", 54321))
path = os.path.join(config.DATA_DIR, "settings.json")
get = lambda client: client.get("/api/settings").json()
save = lambda client, **patch: client.post("/api/settings", json=patch)

# The environment's value shows until one is saved.
assert get(here)["settings"]["demo_key"] == "from-env" and get(here)["settings"]["demo_flag"] is True
res = save(here, demo_key=" sk-demo ", demo_flag=False).json()
assert res["settings"]["demo_key"] == "sk-demo" and res["settings"]["demo_flag"] is False
assert config.DEMO_KEY == "sk-demo" and config.DEMO_FLAG is False
assert save(here, demo_flag="not a boolean").status_code == 422

# A new process: settings.json wins over the environment.
config.DEMO_KEY, config.DEMO_FLAG = "from-env", True
settings.apply_saved()
assert config.DEMO_KEY == "sk-demo" and config.DEMO_FLAG is False

# secret=True
if os.name == "posix":
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
for reply in (get(phone), save(phone, player_elo="1400").json()):
    assert reply["settings"]["demo_key"] == "" and "demo_key" in reply["secrets_hidden"]
    assert "sk-demo" not in json.dumps(reply)
for blank in ("", "  "):
    assert save(phone, demo_key=blank).status_code == 200
    assert config.DEMO_KEY == json.load(open(path))["demo_key"].strip() == "sk-demo"

# local_only=True
assert save(phone, demo_flag=True).status_code == 403 and config.DEMO_FLAG is False
assert save(phone, demo_flag=False).status_code == 200
'''


def test_a_new_setting_takes_a_default_and_one_table_entry(tmp_path):
    shutil.copytree(ROOT / "server", tmp_path / "server", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(ROOT / "pyproject.toml", tmp_path)
    config = tmp_path / "server" / "config.py"
    config.write_text(config.read_text(encoding="utf-8")
                      + '\nDEMO_KEY: str = os.environ.get("CHESS_DEMO_KEY", "")\nDEMO_FLAG: bool = True\n',
                      encoding="utf-8")
    table = tmp_path / "server" / "core" / "settings.py"
    start = "SETTINGS: dict[str, Setting] = {\n"
    code = table.read_text(encoding="utf-8")
    assert start in code
    table.write_text(code.replace(start, start
                                  + '    "demo_key": Setting("DEMO_KEY", secret=True),\n'
                                  + '    "demo_flag": Setting("DEMO_FLAG", bool, local_only=True),\n'),
                     encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(tmp_path), "CHESS_DATA_DIR": str(tmp_path / "data"),
           "CHESS_DEMO_KEY": "from-env"}
    done = subprocess.run([sys.executable, "-c", USE_THE_COPY], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr


def test_every_setting_has_one_form_control():
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    controls = re.findall(r'data-setting="(\w+)"', html)
    by_hand = ["player_elo", "sweep_depth", "web_host"]  # see openSettings and saveSettings in settings.js
    assert sorted(controls + by_hand) == sorted(settings.KEYS)
    for key in settings.SECRET_KEYS:
        assert re.search(rf'<input [^>]*data-setting="{key}" type="password"', html), key
