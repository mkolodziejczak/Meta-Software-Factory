"""Codex, Copilot and Pi: argv against their documented interfaces, and the engine around them."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import pytest

from swarm.providers.base import AgentRequest, SpawnResult, StreamMessage
from swarm.providers.codex import CodexProvider
from swarm.providers.copilot import CopilotProvider, copilot_tool
from swarm.providers.pi import PiProvider, pi_tool

READ_ONLY = ["Read", "Glob", "Grep", "Write", "Edit", "WebSearch", "Bash(swarm:*)", "mcp__github"]


def req(tmp_path: Path, **kw) -> AgentRequest:
    base = dict(prompt="do it", model="", working_dir=str(tmp_path / "ws"), output_file=str(tmp_path / "run" / "agents" / "a.jsonl"),
                writable_dirs=[str(tmp_path / "run"), str(tmp_path / "home")])
    return AgentRequest(**{**base, **kw})


# ------------------------------------------------------------------ binaries


def test_an_npm_installed_cli_is_found_on_windows(tmp_path, monkeypatch):
    shim = tmp_path / ("fakecli.CMD" if os.name == "nt" else "fakecli")
    shim.write_text("@echo off\r\necho 1.0\r\n" if os.name == "nt" else "#!/bin/sh\necho 1.0\n", encoding="utf-8")
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setenv("PI_PATH", "fakecli")
    p = PiProvider()
    assert Path(p.binary()).name.lower().startswith("fakecli")
    assert p.check_installed() is None


# ------------------------------------------------------------------ Copilot


def test_copilot_tool_names_are_translated():
    assert copilot_tool("Bash(swarm:*)") == "shell(swarm:*)"
    assert copilot_tool("Bash") == "shell"
    assert copilot_tool("Edit") == copilot_tool("Write") == "write"
    assert copilot_tool("Glob") == "read" and copilot_tool("WebFetch") == "url"
    assert copilot_tool("mcp__github__get_issue") == "github(get_issue)" and copilot_tool("mcp__slack") == "slack"
    assert copilot_tool("Task") is None


def test_copilot_read_only_agent(tmp_path):
    r = req(tmp_path, permission_mode="default", allowed_tools=READ_ONLY, model="gpt-5.4")
    cmd = CopilotProvider().argv(r, "Read the file `x` …")
    assert cmd[1:3] == ["-p", "Read the file `x` …"] and "--no-ask-user" in cmd and "--disallow-temp-dir" in cmd
    assert cmd[cmd.index("--output-format") + 1] == "json" and "--resume" not in cmd
    assert "--allow-all" not in cmd and "--allow-all-tools" not in cmd
    allow = next(a for a in cmd if a.startswith("--allow-tool="))
    assert set(allow.removeprefix("--allow-tool=").split(", ")) == {"read", "write", "url", "shell(swarm:*)", "github"}
    dirs = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--add-dir"]
    assert str(tmp_path / "run") in dirs and str(tmp_path / "home") in dirs and str(tmp_path / "ws") in dirs
    assert str((tmp_path / "run" / "agents").resolve()) in dirs  # where the prompt file is
    assert cmd[cmd.index("--model") + 1] == "gpt-5.4"


def test_copilot_bypass_and_accept_edits(tmp_path):
    bypass = CopilotProvider().argv(req(tmp_path, permission_mode="bypass", allowed_tools=["Bash"]), "x")
    assert "--allow-all" in bypass and not any(a.startswith("--allow-tool") for a in bypass) and "--model" not in bypass
    edits = CopilotProvider().argv(req(tmp_path, permission_mode="accept_edits", allowed_tools=["Bash", "Read"]), "x")
    allow = next(a for a in edits if a.startswith("--allow-tool=")).removeprefix("--allow-tool=").split(", ")
    assert "shell" not in allow and {"write", "read"} <= set(allow)


def test_copilot_json_events(tmp_path):
    """Recorded from Copilot CLI 1.0.98: a delegation to a custom agent, then the lead's answer."""
    import json as _json

    ev = [
        {"type": "assistant.message_delta", "ephemeral": True, "data": {"deltaContent": "TR"}},
        {"type": "assistant.message", "data": {"content": "", "toolRequests": [{"name": "task"}]}},
        {"type": "tool.execution_start", "data": {"toolCallId": "c1", "toolName": "task",
         "arguments": {"description": "Check the claim", "prompt": "Is it true?", "agent_type": "checker", "name": "checker"}}},
        {"type": "assistant.message", "data": {"content": "TRUE (inside)", "parentToolCallId": "c1"}},
        {"type": "tool.execution_complete", "data": {"toolCallId": "c1", "success": True, "result": {"content": "TRUE"}}},
        {"type": "tool.execution_start", "data": {"toolCallId": "c2", "toolName": "powershell", "arguments": {"command": "New-Item x"}}},
        {"type": "tool.execution_complete", "data": {"toolCallId": "c2", "success": False, "error": {"message": "Permission denied", "code": "denied"}}},
        {"type": "assistant.message", "data": {"content": "The checker says:\nTRUE"}},
        {"type": "result", "sessionId": "0f3c-sess", "exitCode": 0, "usage": {"premiumRequests": 2, "sessionDurationMs": 9000}},
    ]
    p = CopilotProvider()
    msgs = [m for e in ev for m in p.parse_line(_json.dumps(e))]
    task = next(m for m in msgs if m.kind == "tool_use" and m.tool_id == "c1")
    assert task.tool == "Task" and task.input["subagent_type"] == "checker"
    shell = next(m for m in msgs if m.tool_id == "c2" and m.kind == "tool_use")
    denied = next(m for m in msgs if m.tool_id == "c2" and m.kind == "tool_result")
    assert shell.tool == "Bash" and denied.is_error and "Permission denied" in denied.output
    assert not any("inside" in m.text for m in msgs)  # a subagent's own messages are not the lead's
    resp = p.finalize(req(tmp_path), msgs, SpawnResult(exit_code=0, stderr="", timed_out=False, cancelled=False, duration_s=1, lines=9))
    assert resp.success and resp.output == "The checker says:\nTRUE" and resp.session_id == "0f3c-sess"
    assert resp.usage.premium_requests == 2 and resp.usage.cost_usd == 0  # Copilot's measure, not dollars


def test_copilot_resumes_and_reports_errors(tmp_path):
    r = req(tmp_path)
    r.resume_session = "0f3c-sess"
    cmd = CopilotProvider().argv(r, "x")
    assert cmd[cmd.index("--resume") + 1] == "0f3c-sess" and CopilotProvider.supports_resume
    p = CopilotProvider()
    msgs = p.parse_line('Error: Model "nope" from --model flag is not available.')
    resp = p.finalize(r, msgs, SpawnResult(exit_code=1, stderr='Error: Model "nope" from --model flag is not available.', timed_out=False, cancelled=False, duration_s=1, lines=1))
    assert not resp.success and "not available" in resp.output


# ------------------------------------------------------------------ Codex


def test_codex_read_only_writes_its_notes_inside_the_sandbox(tmp_path):
    r = req(tmp_path, permission_mode="default", allowed_tools=READ_ONLY, model="gpt-5.3-codex")
    cmd = CodexProvider().argv(r, None)
    assert cmd[cmd.index("--sandbox") + 1] == "workspace-write" and "--full-auto" not in cmd
    roots = next(c for c in cmd if c.startswith("sandbox_workspace_write.writable_roots="))
    assert f"'{tmp_path / 'run'}'" in roots and f"'{tmp_path / 'home'}'" in roots
    assert 'approval_policy="never"' in cmd and cmd[-1] == "-" and cmd[cmd.index("--model") + 1] == "gpt-5.3-codex"
    assert CodexProvider().refuse(r) is None


def test_codex_modes_and_no_model(tmp_path):
    plan = CodexProvider().argv(req(tmp_path, permission_mode="plan"), None)
    assert plan[plan.index("--sandbox") + 1] == "read-only" and "--model" not in plan
    bypass = CodexProvider().argv(req(tmp_path, permission_mode="bypass"), None)
    assert "--dangerously-bypass-approvals-and-sandbox" in bypass and "--sandbox" not in bypass
    # `exec resume` takes none of the sandbox options: they all go before the subcommand.
    resumed = CodexProvider().argv(req(tmp_path, permission_mode="default", resume_session="T-1"), None)
    assert resumed[-3:] == ["resume", "T-1", "-"] and resumed.index("--sandbox") < resumed.index("resume")
    assert resumed.index("-C") < resumed.index("resume")


@pytest.mark.skipif(os.name != "nt", reason="pretending to be Windows breaks pathlib elsewhere")
def test_codex_windows_sandbox_mode(tmp_path, monkeypatch):
    import swarm.providers.codex as codex

    monkeypatch.setattr(codex.os, "name", "nt")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex_home"))
    cmd = CodexProvider().argv(req(tmp_path, permission_mode="default"), None)
    assert 'windows.sandbox="unelevated"' in cmd  # with no mode, workspace-write blocks every command
    (tmp_path / "codex_home").mkdir()
    (tmp_path / "codex_home" / "config.toml").write_text('[windows]\nsandbox = "elevated"\n', encoding="utf-8")
    cmd = CodexProvider().argv(req(tmp_path, permission_mode="default"), None)
    assert not any(c.startswith("windows.sandbox") for c in cmd)  # the user's own choice stands
    assert not any(c.startswith("windows.sandbox") for c in CodexProvider().argv(req(tmp_path, permission_mode="bypass"), None))


# ------------------------------------------------------------------ Pi


def test_pi_tools_and_the_guard_rules(tmp_path):
    import json

    from swarm.providers.pi import PI_GUARD_EXTENSION, guard_rules

    assert pi_tool("Bash(git:*)") == "bash" and pi_tool("Glob") == "find" and pi_tool("WebFetch") is None and pi_tool("mcp__x") is None
    roots = [str(tmp_path / "ws"), str(tmp_path / "run")]
    ro = guard_rules(READ_ONLY, "default", roots)
    assert ro["shell"] == "prefixes" and ro["prefixes"] == ["swarm"] and ro["write_roots"] == roots and "bash" in ro["tools"]
    assert guard_rules(["Read", "Bash"], "default", roots)["shell"] == "any"
    assert guard_rules(["Read"], "default", roots)["shell"] == "none"
    assert guard_rules(["Read", "Bash"], "bypass", roots) == {"tools": None, "shell": "any", "write_roots": None}
    plan = guard_rules(["Read", "Write", "Bash"], "plan", roots)
    assert plan["tools"] == ["read"] and plan["write_roots"] == [] and plan["shell"] == "none"
    p = PiProvider()
    r = req(tmp_path, permission_mode="bypass", allowed_tools=["Read", "Bash", "WebFetch", "Edit"])
    assert p.prepare(r) is None
    cmd = p.argv(r, p.file_instruction(Path("C:/run/a.prompt.txt")))
    assert cmd[cmd.index("--tools") + 1] == "read,bash,edit,mcp__swarm_web__fetch" and "--model" not in cmd  # WebFetch: web_fetch.py
    assert "builtin:mcp" in cmd
    assert "--no-extensions" in cmd and cmd[cmd.index("--no-extensions") + 2] == str(PI_GUARD_EXTENSION) and PI_GUARD_EXTENSION.is_file()
    assert cmd[cmd.index("--session-dir") + 1] == str(tmp_path / "run" / "agents" / "pi_sessions") and "--no-session" not in cmd
    assert cmd[-2] == "@" + str(Path("C:/run/a.prompt.txt")) and "complete task" in cmd[-1]
    assert json.loads(p.session_env(r)["SWARM_PI_GUARD"])["shell"] == "any"
    none = PiProvider()
    rn = req(tmp_path, permission_mode="default", allowed_tools=["WebSearch"])  # nothing Pi can do
    none.prepare(rn)
    assert "--no-tools" in none.argv(rn, "@x")
    web = PiProvider()
    rw = req(tmp_path, permission_mode="default", allowed_tools=["WebFetch"])
    web.prepare(rw)
    cw = web.argv(rw, "@x")
    assert cw[cw.index("--tools") + 1] == "mcp__swarm_web__fetch"  # Pi has no fetch of its own


def test_pi_runs_a_read_only_agent_under_the_guard_and_resumes(tmp_path):
    import json

    p = PiProvider()
    r = req(tmp_path, permission_mode="default", allowed_tools=READ_ONLY)
    assert p.refuse(r) is None  # held by pi_guard.ts now, not refused
    p.prepare(r)
    guard = json.loads(p.session_env(r)["SWARM_PI_GUARD"])
    assert guard["prefixes"] == ["swarm"] and str(tmp_path / "home") in guard["write_roots"]
    r.resume_session = "01a155d2-68fa"
    cmd = p.argv(r, "@x")
    assert cmd[cmd.index("--session-id") + 1] == "01a155d2-68fa" and PiProvider.supports_resume


# ------------------------------------------------------------------ the engine around them


class _Recorder:
    def __init__(self, cls):
        self.cls, self.requests = cls, []

    def __call__(self, pid):
        rec = self

        class P(self.cls):
            def run(self, request, *, on_message=None, cancel=None):
                from swarm.providers.base import AgentResponse, Usage

                rec.requests.append(request)
                for _, path in re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt):
                    Path(path).parent.mkdir(parents=True, exist_ok=True)
                    Path(path).write_text("done", encoding="utf-8")
                return AgentResponse(output="ok", success=True, usage=Usage())
        return P()


def _team_run(tmp_path, monkeypatch, cls, *, seen=None):
    from swarm.events import EventBus
    from swarm.org import TeamSpec, compose
    from swarm.runner import Runner, create_run, prepare_inputs
    from swarm.spec import HarnessSpec

    team = TeamSpec.model_validate({
        "id": "t", "name": "T", "billing": {"subscription_only": False},
        "defaults": {"provider": "claude", "model": "claude-opus-4-8"},
        "roles": [{"id": "lead", "provider": cls.id},
                  {"id": "checker", "description": "checks facts", "instructions": "Check every number twice.", "reports_to": "lead",
                   "tools": ["Read", "Grep", "Bash(git:*)", "WebFetch"]}],
    })
    spec = HarnessSpec.model_validate(compose(team, None).model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}))
    ws = tmp_path / "ws"
    ws.mkdir()

    class Watching(cls):
        def run(self, request, *, on_message=None, cancel=None):
            from swarm.providers.base import AgentResponse, Usage

            if seen is not None:  # what is on disk while the session runs
                seen.extend(str(f.relative_to(ws)).replace("\\", "/") for f in ws.rglob("*") if f.is_file())
            requests.append(request)
            for _, path in re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt):
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                Path(path).write_text("done", encoding="utf-8")
            return AgentResponse(output="ok", success=True, usage=Usage())

    requests: list = []
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: Watching())
    monkeypatch.setattr(runner_mod, "enforce_billing", lambda *a, **k: None)
    state = create_run(spec, tmp_path, workspace=ws, inputs={"task": "go"}, runs_root=tmp_path / "runs")
    prepare_inputs(spec, state)
    assert Runner(spec, tmp_path, state, EventBus()).run().status == "completed"
    return requests[0], ws


@pytest.mark.parametrize("cls,path,hint", [
    (CodexProvider, ".codex/agents/swarm__checker.toml", "agent_type"),
    (CopilotProvider, ".github/agents/swarm__checker.agent.md", "task tool"),
])
def test_native_subagents_on_codex_and_copilot(tmp_path, monkeypatch, cls, path, hint):
    seen: list[str] = []
    r, ws = _team_run(tmp_path, monkeypatch, cls, seen=seen)
    assert path in seen  # materialised for the session...
    assert not (ws / path).exists()  # ...and removed after it
    assert r.model == ""  # not the team's Claude model
    assert hint in r.prompt and "subagent_type" not in r.prompt and "## The roles' briefs" not in r.prompt


def test_codex_and_copilot_agent_files_are_valid():
    import tomllib

    import yaml

    from swarm.providers.copilot import agent_tools
    from swarm.providers.team_files import codex_agent, markdown_agent

    tricky = "Check C:\\temp twice.\nNever " + "'" * 3 + " guess."  # a TOML literal-string terminator
    role = {"id": "checker", "description": 'checks "facts"', "instructions": tricky,
            "tools": ["Read", "Grep", "Bash(git:*)", "WebFetch", "mcp__github__get_issue"]}
    data = tomllib.loads(codex_agent(role))
    assert data["name"] == "checker" and data["description"] == 'checks "facts"'
    assert data["developer_instructions"].strip() == tricky
    plain = tomllib.loads(codex_agent({**role, "instructions": "Check C:\\temp twice."}))
    assert plain["developer_instructions"].strip() == "Check C:\\temp twice."
    text = markdown_agent(tools=agent_tools, tools_as_list=True, model_field=False, max_body=30000)(role)
    fm = yaml.safe_load(text.split("---")[1])
    assert fm["name"] == "checker" and fm["tools"] == ["read", "search", "execute", "web", "github/get_issue"]
    assert text.rstrip().endswith("guess.")


def test_pi_subagents_run_under_the_same_rules(tmp_path, monkeypatch):
    import json

    from swarm.providers.pi import PI_SUBAGENT_EXTENSION

    r, ws = _team_run(tmp_path, monkeypatch, PiProvider)
    assert "`subagent` tool" in r.prompt and "## The roles' briefs" not in r.prompt and not (ws / ".pi").exists()
    p = PiProvider()
    p.prepare_team(str(ws), [{"id": "checker", "description": "checks facts", "instructions": "Check every number twice.",
                              "tools": ["Read", "Grep", "Bash(git:*)", "WebFetch"]}])
    r.permission_mode = "default"
    p.prepare(r)
    cmd = p.argv(r, "@x")
    assert str(PI_SUBAGENT_EXTENSION) in cmd and PI_SUBAGENT_EXTENSION.is_file()
    assert "subagent" in cmd[cmd.index("--tools") + 1].split(",")  # `--tools` would filter it out otherwise
    team = json.loads(Path(p.session_env(r)["SWARM_PI_TEAM"]).read_text(encoding="utf-8"))
    checker = team["roles"]["checker"]
    assert checker["tools"] == ["read", "grep", "bash", "mcp__swarm_web__fetch"] and checker["instructions"] == "Check every number twice."
    assert checker["mcp"] is True  # its WebFetch: Pi has none, so the role gets web_fetch.py
    assert checker["guard"]["shell"] == "prefixes" and checker["guard"]["prefixes"] == ["git"]  # the role's own limits
    assert team["extensions"]["guard"].endswith("pi_guard.ts")


def test_claude_keeps_subagents_and_the_team_model(tmp_path, monkeypatch):
    from swarm.events import EventBus
    from swarm.org import TeamSpec, compose
    from swarm.providers.claude import ClaudeProvider
    from swarm.runner import Runner, create_run, prepare_inputs
    from swarm.spec import HarnessSpec

    team = TeamSpec.model_validate({
        "id": "t", "name": "T", "billing": {"subscription_only": False}, "defaults": {"provider": "claude", "model": "claude-opus-4-8"},
        "roles": [{"id": "lead"}, {"id": "checker", "description": "checks facts", "instructions": "Check every number twice.", "reports_to": "lead"}],
    })
    spec = HarnessSpec.model_validate(compose(team, None).model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}))
    rec = _Recorder(ClaudeProvider)
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", rec)
    ws = tmp_path / "ws"
    ws.mkdir()
    state = create_run(spec, tmp_path, workspace=ws, inputs={"task": "go"}, runs_root=tmp_path / "runs")
    prepare_inputs(spec, state)
    assert Runner(spec, tmp_path, state, EventBus()).run().status == "completed"
    r = rec.requests[0]
    assert r.model == "claude-opus-4-8" and "subagent_type" in r.prompt and "## The roles' briefs" not in r.prompt


@pytest.mark.skipif(shutil.which("pi") is None, reason="Pi is not installed")
def test_the_installed_pi_answers_version():
    assert PiProvider().check_installed() is None


def test_a_custom_cli_must_declare_that_it_restricts_the_shell(tmp_path):
    from swarm.providers.custom import CustomProvider

    r = req(tmp_path, permission_mode="default", allowed_tools=READ_ONLY)
    assert CustomProvider("x", {"binary": "x"}).refuse(r)
    assert CustomProvider("x", {"binary": "x", "restricts_shell": True}).refuse(r) is None


def test_a_parallel_subagent_call_gets_a_card_per_role(tmp_path):
    from swarm.board import Board

    b = Board("R", tmp_path)
    b.observe_tool_use(tool="subagent", tool_id="c1", input={"agentScope": "project", "tasks": [
        {"agent": "fact_checker", "task": "Is Paris the capital of France?"}, {"agent": "word_counter", "task": "Count the words"}]},
        agent_id="lead", phase_id="run", item=None, round=None)
    assert [(t.owner, t.status) for t in b.snapshot().tasks] == [("fact_checker", "in_progress"), ("word_counter", "in_progress")]
    b.observe_tool_result(tool_id="c1", output="TRUE; 5", is_error=False)
    assert [t.status for t in b.snapshot().tasks] == ["done", "done"]
    # a single call is unchanged
    b.observe_tool_use(tool="subagent", tool_id="c2", input={"agent": "counter", "task": "Count letters"}, agent_id="lead", phase_id="run", item=None, round=None)
    assert b.snapshot().tasks[-1].owner == "counter"
