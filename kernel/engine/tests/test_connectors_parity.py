"""Connectors (an agent's mcp.json) work the same on every coding agent, and Codex subagents get board cards."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from swarm.providers import mcp
from swarm.providers.base import AgentRequest, CliProvider
from swarm.providers.claude import ClaudeProvider
from swarm.providers.codex import CodexProvider, codex_mcp
from swarm.providers.copilot import CopilotProvider
from swarm.providers.pi import PI_MCP_EXTENSION, PiProvider

SERVER = Path(__file__).parent / "fixtures" / "mcp_colour_server.py"


@pytest.fixture
def mcp_file(tmp_path: Path) -> Path:
    cfg = {"mcpServers": {
        "colour": {"command": sys.executable, "args": [str(SERVER)], "env": {"TEST_MCP_COLOUR": "${TEST_MCP_COLOUR}"}},
        "github": {"type": "http", "url": "https://api.githubcopilot.com/mcp/",
                   "headers": {"Authorization": "Bearer ${GITHUB_PERSONAL_ACCESS_TOKEN}", "X-MCP-Readonly": "true"}},
    }}
    p = tmp_path / "agent" / "mcp.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(cfg), encoding="utf-8")
    return p


def req(tmp_path: Path, mcp_file: Path, **kw) -> AgentRequest:
    base = dict(prompt="do it", model="", working_dir=str(tmp_path / "ws"), output_file=str(tmp_path / "run" / "agents" / "a.jsonl"),
                writable_dirs=[str(tmp_path / "run")], mcp_config=str(mcp_file), permission_mode="default")
    (tmp_path / "run" / "agents").mkdir(parents=True, exist_ok=True)
    return AgentRequest(**{**base, **kw})


# ------------------------------------------------------------------ the rules, once


def test_grants_follow_the_agents_tools(mcp_file):
    g = {x.name: x for x in mcp.grants(str(mcp_file), ["Read", "mcp__colour__secret_colour"], [], "default")}
    assert set(g) == {"colour"} and g["colour"].tools == ["secret_colour"]  # github: not allowed, not started
    g = {x.name: x for x in mcp.grants(str(mcp_file), ["mcp__colour", "mcp__github__*"], ["mcp__github__create_issue"], "default")}
    assert g["colour"].tools is None and g["github"].tools is None and g["github"].denied == ["create_issue"]
    assert {x.name for x in mcp.grants(str(mcp_file), [], [], "bypass")} == {"colour", "github"}
    assert mcp.grants(str(mcp_file), ["mcp__colour"], ["mcp__colour"], "default") == []  # denied outright
    assert mcp.grants(None, ["mcp__colour"], [], "default") == []


def test_exactly_the_referenced_variables_reach_every_session(mcp_file, monkeypatch):
    monkeypatch.setenv("TEST_MCP_COLOUR", "teal")
    monkeypatch.setenv("GITHUB_PERSONAL_ACCESS_TOKEN", "ghp_x")
    monkeypatch.setenv("UNRELATED_SECRET", "nope")
    assert mcp.env_for(str(mcp_file)) == {"GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_x", "TEST_MCP_COLOUR": "teal"}


def test_a_server_is_asked_for_its_tools(mcp_file):
    cfg = mcp.load(str(mcp_file))["colour"]
    assert mcp.list_tools(cfg, timeout_s=20) == ["secret_colour", "forbidden_tool"]
    with pytest.raises(Exception):
        mcp.list_tools({"command": sys.executable, "args": ["-c", "import time; time.sleep(30)"]}, timeout_s=1)


def test_a_cli_without_connector_support_refuses_rather_than_runs_without_them(tmp_path, mcp_file):
    class Plain(CliProvider):
        label = "Plain"

    reason = Plain().refuse(req(tmp_path, mcp_file, allowed_tools=["mcp__colour"]))
    assert reason and "colour" in reason and "without them" in reason
    assert Plain().refuse(req(tmp_path, mcp_file, allowed_tools=["Read"])) is None  # no connector allowed: nothing lost


# ------------------------------------------------------------------ per CLI


def test_claude_takes_only_the_agents_servers(tmp_path, mcp_file):
    cmd = ClaudeProvider().argv(req(tmp_path, mcp_file, model="sonnet", allowed_tools=["mcp__colour"]), None)
    assert cmd[cmd.index("--mcp-config") + 1] == str(mcp_file) and "--strict-mcp-config" in cmd
    assert "--strict-mcp-config" in ClaudeProvider().argv(req(tmp_path, mcp_file, model="sonnet", mcp_config=None), None)


def test_claude_subagents_run_in_the_foreground(tmp_path, mcp_file):
    # A backgrounded subagent is killed when the headless session ends its turn.
    assert ClaudeProvider().session_env(req(tmp_path, mcp_file))["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"


def test_codex_gets_the_servers_as_config_without_secrets_on_the_command_line(tmp_path, mcp_file, monkeypatch):
    monkeypatch.setenv("TEST_MCP_COLOUR", "teal")
    monkeypatch.setenv("GITHUB_PERSONAL_ACCESS_TOKEN", "ghp_secret")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex_home"))
    (tmp_path / "codex_home").mkdir()
    (tmp_path / "codex_home" / "config.toml").write_text('[mcp_servers.personal]\ncommand = "x"\n', encoding="utf-8")
    p = CodexProvider()
    r = req(tmp_path, mcp_file, allowed_tools=["mcp__colour__secret_colour", "mcp__github"])
    p.prepare(r)
    cmd = p.argv(r, None)
    flat = " ".join(cmd)
    assert "mcp_servers.colour.enabled_tools=['secret_colour']" in cmd and "mcp_servers.colour.env_vars=['TEST_MCP_COLOUR']" in cmd
    assert "mcp_servers.github.url='https://api.githubcopilot.com/mcp/'" in cmd and "mcp_servers.github.env_http_headers=" in flat
    assert 'mcp_servers.colour.default_tools_approval_mode="approve"' in cmd
    assert "mcp_servers.personal.enabled=false" in cmd  # the user's own server stays out
    assert cmd[cmd.index("--disable") + 1] == "apps"
    assert "ghp_secret" not in flat and "teal" not in flat  # values travel in the environment
    env = p.session_env(r)
    assert env["TEST_MCP_COLOUR"] == "teal" and "Bearer ghp_secret" in env.values()


def test_copilot_keeps_its_own_servers_out_and_excludes_tools_it_would_run_anyway(tmp_path, mcp_file, monkeypatch):
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path / "copilot_home"))
    (tmp_path / "copilot_home").mkdir()
    (tmp_path / "copilot_home" / "mcp-config.json").write_text('{"mcpServers": {"personal": {"command": "x"}}}', encoding="utf-8")
    p = CopilotProvider()
    r = req(tmp_path, mcp_file, allowed_tools=["mcp__colour__secret_colour"])
    assert p.prepare(r) is None
    cmd = p.argv(r, "x")
    assert "--disable-builtin-mcps" in cmd and cmd[cmd.index("--disable-mcp-server") + 1] == "personal"
    cfg_file = Path(cmd[cmd.index("--additional-mcp-config") + 1].lstrip("@"))
    written = json.loads(cfg_file.read_text(encoding="utf-8"))["mcpServers"]
    assert set(written) == {"colour"} and written["colour"]["env"]["TEST_MCP_COLOUR"] == "${TEST_MCP_COLOUR}"  # no secret in the file
    excluded = next(a for a in cmd if a.startswith("--excluded-tools=")).removeprefix("--excluded-tools=").split(",")
    assert "colour-forbidden_tool" in excluded  # Copilot would run a read-only tool without asking
    assert {"sql", "skill", "run_dynamic_workflow", "web_fetch"} <= set(excluded)  # Copilot's extras, and no web without a web tool
    assert any(a.startswith("--allow-tool=") and "colour(secret_colour)" in a for a in cmd)


def test_copilot_refuses_when_it_cannot_learn_a_servers_tools(tmp_path, monkeypatch):
    f = tmp_path / "mcp.json"
    f.write_text(json.dumps({"mcpServers": {"dead": {"command": sys.executable, "args": ["-c", "import sys; sys.exit(1)"]}}}), encoding="utf-8")
    monkeypatch.setattr(mcp, "list_tools", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no answer")))
    reason = CopilotProvider().prepare(req(tmp_path, f, allowed_tools=["mcp__dead__one"]))
    assert reason and "dead" in reason


def test_pi_registers_the_servers_and_names_their_tools(tmp_path, mcp_file, monkeypatch):
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi_home"))
    (tmp_path / "pi_home").mkdir()
    (tmp_path / "pi_home" / "mcp.json").write_text('{"mcpServers": {"personal": {"command": "x"}}}', encoding="utf-8")
    p = PiProvider()
    r = req(tmp_path, mcp_file, allowed_tools=["Read", "mcp__colour__secret_colour"])
    p.prepare(r)
    cmd = p.argv(r, "@x")
    assert "builtin:mcp" in cmd and str(PI_MCP_EXTENSION) in cmd and PI_MCP_EXTENSION.is_file()
    assert cmd[cmd.index("--tools") + 1] == "read,mcp__colour__secret_colour"
    assert cmd[cmd.index("--exclude-tools") + 1] == "mcp__personal__*"
    servers = json.loads(Path(p.session_env(r)["SWARM_PI_MCP"]).read_text(encoding="utf-8"))["mcpServers"]
    assert servers["colour"]["exposure"] == "direct" and servers["colour"]["toolExposure"] == {"*": "hidden", "secret_colour": "direct"}
    # without connectors Pi's MCP support stays off
    q = PiProvider()
    r2 = req(tmp_path, mcp_file, allowed_tools=["Read"])
    q.prepare(r2)
    assert "builtin:mcp" not in q.argv(r2, "@x") and "SWARM_PI_MCP" not in q.session_env(r2)


# ------------------------------------------------------------------ Codex subagents → board cards


def test_codex_subagent_threads_become_board_cards(tmp_path, monkeypatch):
    from swarm.board import Board

    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex_home"))
    day = time.strftime("%Y/%m/%d")
    sessions = tmp_path / "codex_home" / "sessions" / day
    sessions.mkdir(parents=True)
    p = CodexProvider()
    p._started = time.time() - 1
    p.parse_line(json.dumps({"type": "thread.started", "thread_id": "PARENT"}))
    child = sessions / "rollout-x-CHILD.jsonl"
    meta = {"type": "session_meta", "payload": {"id": "CHILD", "agent_role": "fact_checker",
            "source": {"subagent": {"thread_spawn": {"parent_thread_id": "PARENT", "agent_path": "/root/check_paris", "agent_role": "fact_checker"}}}}}
    copied = {"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "the PARENT's earlier turn"}}
    child.write_text(json.dumps(meta) + "\n" + json.dumps(copied) + "\n", encoding="utf-8")
    other = sessions / "rollout-y-OTHER.jsonl"  # another run's subagent: not ours
    other.write_text(json.dumps({"type": "session_meta", "payload": {"id": "OTHER", "source": {"subagent": {"thread_spawn": {"parent_thread_id": "SOMEONE"}}}}}) + "\n", encoding="utf-8")
    started = p.side_messages()
    assert [(m.kind, m.tool, m.input["subagent_type"]) for m in started] == [("tool_use", "Task", "fact_checker")]
    with child.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"type": "event_msg", "payload": {"type": "thread_settings_applied", "thread_id": "CHILD"}}) + "\n")
        f.write(json.dumps({"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "TRUE"}}) + "\n")
    done = p.side_messages()
    assert [(m.kind, m.output, m.is_error) for m in done] == [("tool_result", "TRUE", False)]
    assert p.side_messages() == []
    board = Board("R1", tmp_path / "run")
    m = started[0]
    card = board.observe_tool_use(tool=m.tool or "", tool_id=m.tool_id, input=m.input, agent_id="lead", phase_id="run", item=None, round=None)
    assert card is not None and card.owner == "fact_checker" and card.status == "in_progress"
    closed = board.observe_tool_result(tool_id=done[0].tool_id, output=done[0].output, is_error=False)
    assert closed is not None and closed.status == "done"


# ------------------------------------------------------------------ the shell, the same on every coding agent


def test_codex_holds_the_shell_as_the_others_do(tmp_path, mcp_file):
    from swarm.providers.codex import FILE_TOOLS, RESTRICTED_SHELL, codex_shell

    def flags(tools, mode="default", env=None):
        return codex_shell(req(tmp_path, mcp_file, allowed_tools=tools, permission_mode=mode, env=env or {}))

    assert flags(["Read", "Bash"]) == [] and flags(["Read"], "bypass") == []  # a full shell: Codex's own
    off = ["--disable", "shell_tool", "--disable", "unified_exec", "--disable", "code_mode"]
    assert flags(["Write"]) == off  # no Bash tool: no shell at all
    # Codex reads through its shell: without one, Read/Glob/Grep come from file_tools.py
    none = flags(["Read", "Grep", "Write"])
    assert none[:6] == off and f"mcp_servers.files.args=['{FILE_TOOLS}', 'read', 'grep']" in none
    assert f"mcp_servers.files.cwd='{tmp_path}'" in none or any(a.startswith("mcp_servers.files.cwd=") for a in none)
    held = flags(["Read", "Bash(swarm:*)"], env={"SWARM_PHASE_ID": "run"})
    assert held[:6] == off and f"mcp_servers.shell.args=['{RESTRICTED_SHELL}', 'swarm']" in held
    names = next(a for a in held if a.startswith("mcp_servers.shell.env_vars="))
    assert "SWARM_RUN_ID" in names and "SWARM_PHASE_ID" in names  # `swarm` still knows its run
    cmd = CodexProvider().argv(req(tmp_path, mcp_file, allowed_tools=["Read", "Bash"]), None)
    assert "sandbox_workspace_write.exclude_tmpdir_env_var=true" in cmd  # not the whole temp folder


def test_the_restricted_shell_runs_only_its_commands(tmp_path):
    import subprocess

    from swarm.providers import restricted_shell as rs

    assert rs.allowed("swarm ask user \"Monthly; or annual?\"", ["swarm"])  # a ; inside quotes is text
    for bad in ("echo hi", "swarm --help && rm -rf x", "swarm x | tee y", "swarm x > out.txt", "swarm $(whoami)", "swarmish"):
        assert not rs.allowed(bad, ["swarm"]), bad
    ok, text = rs.run(f"{Path(sys.executable).name} --version", [Path(sys.executable).name])
    assert ok and "Python" in text
    denied, why = rs.run("whoami", ["swarm"])
    assert not denied and "Permission denied" in why
    # over MCP, as Codex talks to it
    lines = [
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run", "arguments": {"command": "whoami"}}}),
    ]
    proc = subprocess.run([sys.executable, str(Path(rs.__file__)), "swarm"], input="\n".join(lines) + "\n", capture_output=True, text=True, timeout=30)
    replies = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert replies[1]["result"]["tools"][0]["name"] == "run" and replies[2]["result"]["isError"] is True



def test_codex_extras_are_off_unless_the_agent_has_them(tmp_path, mcp_file):
    from swarm.providers.codex import codex_extras

    plain = codex_extras(req(tmp_path, mcp_file, allowed_tools=["Read"]))
    assert {"image_generation", "goals", "sleep_tool", "browser_use"} <= set(plain) and 'web_search="disabled"' in plain
    assert 'web_search="disabled"' not in codex_extras(req(tmp_path, mcp_file, allowed_tools=["Read", "WebSearch"]))


# ------------------------------------------------------------------ web search where the CLI has none


def test_web_search_through_a_search_service(monkeypatch):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from swarm.providers import web_tools

    class Brave(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            assert self.headers["X-Subscription-Token"] == "k-123" and "q=swarm+studio" in self.path
            body = json.dumps({"web": {"results": [{"title": "Swarm <b>Studio</b>", "url": "https://example.org", "description": "agents"}]}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Brave)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setenv("SWARM_WEB_SEARCH_KEY", "k-123")
    monkeypatch.setenv("SWARM_WEB_SEARCH_API_URL", f"http://127.0.0.1:{httpd.server_port}/search")
    ok, text = web_tools.search("swarm studio")
    httpd.shutdown()
    assert ok and "Swarm Studio" in text and "https://example.org" in text
    monkeypatch.delenv("SWARM_WEB_SEARCH_KEY")
    assert web_tools.search("x")[0] is False


def test_pi_and_copilot_get_search_only_with_a_key_and_say_so_without(tmp_path, mcp_file, monkeypatch):
    monkeypatch.delenv("SWARM_WEB_SEARCH_KEY", raising=False)
    r = req(tmp_path, mcp_file, allowed_tools=["Read", "WebSearch", "WebFetch"])
    pi = PiProvider()
    pi.prepare(r)
    assert pi.argv(r, "@x")[pi.argv(r, "@x").index("--tools") + 1] == "read,mcp__swarm_web__fetch"
    assert "no web search" in pi.notices(r)[0] and "no web search" in CopilotProvider().notices(r)[0]
    assert ClaudeProvider().notices(r) == [] and CodexProvider().notices(r) == []  # they search themselves
    monkeypatch.setenv("SWARM_WEB_SEARCH_KEY", "k-123")
    pi2 = PiProvider()
    pi2.prepare(r)
    assert "mcp__swarm_web__search" in pi2.argv(r, "@x")[pi2.argv(r, "@x").index("--tools") + 1] and pi2.notices(r) == []
    assert pi2.session_env(r)["SWARM_WEB_SEARCH_KEY"] == "k-123"
    cp = CopilotProvider()
    cp.prepare(r)
    cmd = cp.argv(r, "x")
    cfg = json.loads(Path(cmd[cmd.index("--additional-mcp-config") + 1].lstrip("@")).read_text(encoding="utf-8"))["mcpServers"]
    assert cfg["swarm_web"]["args"][-1] == "search" and cfg["swarm_web"]["env"]["SWARM_WEB_SEARCH_KEY"] == "${SWARM_WEB_SEARCH_KEY}"
    assert any("swarm_web(search)" in a for a in cmd if a.startswith("--allow-tool="))

