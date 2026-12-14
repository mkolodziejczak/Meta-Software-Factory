"""file_tools.py: what a Codex agent without a shell reads files with."""

from __future__ import annotations

import json
import subprocess
import sys

from swarm.providers import file_tools as ft


def test_read_glob_and_grep(tmp_path, monkeypatch):
    (tmp_path / "teams" / "a").mkdir(parents=True)
    (tmp_path / "teams" / "a" / "team.yaml").write_text("id: a\nname: Alpha\n", encoding="utf-8")
    (tmp_path / "notes.md").write_text("one\ntwo\nthree\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    ok, text = ft.read("notes.md", offset=2, limit=1)
    assert ok and "2\ttwo" in text and "three" not in text and "offset=3" in text
    assert ft.glob("**/*.yaml") == (True, "teams/a/team.yaml")
    ok, text = ft.grep("name:", "", "**/*.yaml")
    assert ok and text == "teams/a/team.yaml:2: name: Alpha"
    assert not ft.read("missing.md")[0]
    assert not ft.grep("(", "")[0]


def test_over_mcp_it_offers_only_the_tools_asked_for(tmp_path):
    (tmp_path / "x.txt").write_text("hello\n", encoding="utf-8")
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "read", "arguments": {"path": "x.txt"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "grep", "arguments": {"pattern": "h"}}},
    ]
    out = subprocess.run([sys.executable, ft.__file__, "read"], input="\n".join(json.dumps(x) for x in lines) + "\n",
                         capture_output=True, text=True, cwd=tmp_path, timeout=30).stdout.splitlines()
    replies = {r["id"]: r for r in map(json.loads, out)}
    assert [t["name"] for t in replies[2]["result"]["tools"]] == ["read"]
    assert "hello" in replies[3]["result"]["content"][0]["text"]
    assert "error" in replies[4]  # grep was not offered
