"""The MCP server can't start with mcp 2.x (pull request 29), so a new install must not get it."""
import re
import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("file", ["pyproject.toml", "requirements.txt"])
def test_mcp_stays_below_version_2(file):
    text = (ROOT / file).read_text(encoding="utf-8")
    lines = tomllib.loads(text)["project"]["dependencies"] if file == "pyproject.toml" else text.splitlines()
    mcp = [Requirement(line.split("#")[0]) for line in lines if re.match(r"mcp\b", line)]
    assert len(mcp) == 1
    assert "1.30.0" in mcp[0].specifier and "2.0.0" not in mcp[0].specifier and "2.3.0" not in mcp[0].specifier
