"""End-to-end: a real spec, a fake provider, real gates — the whole runner path.

The fake provider writes whatever output files its prompt tells it to, so the
artifact chain, the foreach, the until loop, gate retry, prior-summaries
forwarding and the task board are all exercised without spawning a CLI.
"""

from __future__ import annotations

import json
import re
import textwrap
from pathlib import Path

import pytest

from swarm.events import Event, EventBus, EventKind
from swarm.providers.base import AgentRequest, AgentResponse, StreamMessage, Usage
from swarm.registry import Library, save_spec
from swarm.runner import Runner, create_run, prepare_inputs
from swarm.spec import HarnessSpec

SPEC = {
    "id": "demo",
    "name": "Demo",
    "inputs": [{"name": "docs_path", "kind": "path", "required": True}],
    "defaults": {"provider": "fake", "model": "fake-1", "timeout_s": 60, "heartbeat_s": 999},
    "billing": {"subscription_only": False},
    "agents": {
        "planner": {"id": "planner", "brief": "agents/planner.md"},
        "worker": {"id": "worker", "brief": "agents/worker.md"},
        "reviewer": {"id": "reviewer", "brief": "agents/reviewer.md"},
    },
    "artifacts": {
        "plan": {"id": "plan", "path": "plan.md", "summary": True},
        "tasks": {"id": "tasks", "kind": "json", "path": "tasks.json"},
        "task_summary": {"id": "task_summary", "path": "tasks/{item}_summary.md", "summary": True},
        "review": {"id": "review", "path": "review_{round}.md", "summary": True},
        "fix_plan": {"id": "fix_plan", "path": "fix_plan_{round}.md", "required": False},
    },
    "phases": [
        {"id": "plan", "type": "agent", "agent": "planner", "produces": ["plan"]},
        {"id": "derive", "type": "gate", "run": "gates/derive.py", "interpreter": ["python"], "produces": ["tasks"]},
        {
            "id": "implement",
            "type": "foreach",
            "over": "artifacts.tasks",
            "body": [
                {"id": "build", "type": "agent", "agent": "worker", "produces": ["task_summary"]},
                {"id": "floor", "type": "gate", "run": "gates/floor.py", "interpreter": ["python"], "on_fail": "retry_previous", "max_retries": 2},
            ],
        },
        {
            "id": "review_fix",
            "type": "until",
            "until": "not artifacts.fix_plan.exists",
            "max_rounds": 3,
            "stop_on_no_progress": False,
            "body": [{"id": "review", "type": "agent", "agent": "reviewer", "produces": ["review", "fix_plan"]}],
        },
    ],
}

DERIVE_GATE = textwrap.dedent(
    """
    import json, os, sys
    ctx = json.loads(os.environ["SWARM_GATE_CONTEXT"])
    out = os.path.join(ctx["run_dir"], "tasks.json")
    with open(out, "w") as f:
        json.dump([{"id": "t1", "title": "First"}, {"id": "t2", "title": "Second"}], f)
    print("derived 2 tasks")
    print(json.dumps({"passed": True, "reason": "2 tasks", "vars": {"task_count": 2}}))
    """
)

FLOOR_GATE = textwrap.dedent(
    """
    import json, os
    ctx = json.loads(os.environ["SWARM_GATE_CONTEXT"])
    marker = os.path.join(ctx["run_dir"], "floor_seen_" + str(ctx["item_id"]))
    if ctx["item_id"] == "t2" and not os.path.exists(marker):
        open(marker, "w").close()
        print(json.dumps({"passed": False, "reason": "build broke on t2", "detail": {"cmd": "make"}}))
    else:
        print(json.dumps({"passed": True, "reason": "green"}))
    """
)


class FakeProvider:
    """Reads the 'write it to `<path>`' lines in the prompt and writes them.

    Also behaves like a real agent for the board: spawns a subagent via a
    tool call, and declares one task through the append-only protocol file.
    """

    id = "fake"
    label = "Fake"
    api_key_env: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.calls: list[AgentRequest] = []
        self.review_round = 0

    def run(self, request: AgentRequest, *, on_message=None, cancel=None) -> AgentResponse:
        self.calls.append(request)
        outputs = dict(re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt))
        for art_id, path in outputs.items():
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            if art_id == "fix_plan":
                self.review_round += 1
                if self.review_round == 1:
                    p.write_text("fix the thing", encoding="utf-8")
                continue
            p.write_text(f"# {art_id}\n\nwritten by fake provider\n\nprompt had {len(request.prompt)} chars", encoding="utf-8")

        # Declare a task through the protocol the prompt described.
        m = re.search(r"(?i)(?:append|add) ONE JSON object per line to `([^`]+)`", request.prompt)
        if m and "worker" in request.output_file:
            with open(m.group(1), "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"id": f"decl-{len(self.calls)}", "title": "declared subtask", "status": "done", "owner": "worker"}) + "\n")

        if on_message:
            on_message(StreamMessage(kind="text", text="working", session_id="s1"))
            on_message(StreamMessage(kind="tool_use", tool="Bash", tool_id="tu1", input={"command": "make"}))
            on_message(StreamMessage(kind="tool_use", tool="Agent", tool_id="tu2", input={"description": "explore repo", "prompt": "Find all tests", "subagent_type": "Explore"}))
            on_message(StreamMessage(kind="tool_result", tool_id="tu2", output="found 12 tests"))
            on_message(StreamMessage(kind="result", text="done", usage=Usage(input_tokens=100, output_tokens=50, cost_usd=0.5, turns=2), session_id="s1"))
        return AgentResponse(output="done", success=True, session_id="s1", usage=Usage(input_tokens=100, output_tokens=50, cost_usd=0.5))


@pytest.fixture
def harness(tmp_path: Path) -> tuple[Library, Path]:
    lib = Library(tmp_path / "lib")
    hdir = lib.dir_for("demo")
    (hdir / "agents").mkdir(parents=True)
    (hdir / "gates").mkdir(parents=True)
    for a in ("planner", "worker", "reviewer"):
        (hdir / "agents" / f"{a}.md").write_text(f"---\nname: {a}\n---\n# {a}\n\nDo the {a} thing for run {{run_id}}.\n", encoding="utf-8")
    (hdir / "gates" / "derive.py").write_text(DERIVE_GATE, encoding="utf-8")
    (hdir / "gates" / "floor.py").write_text(FLOOR_GATE, encoding="utf-8")
    save_spec(hdir, HarnessSpec.model_validate(SPEC))
    return lib, hdir


def test_spec_validates(harness):
    lib, _ = harness
    assert lib.get("demo").problems == []


def test_full_pipeline(harness, tmp_path: Path, monkeypatch):
    lib, hdir = harness
    fake = FakeProvider()
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)

    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "spec.md").write_text("# The spec\n", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()

    spec = lib.get("demo").spec
    state = create_run(spec, hdir, workspace=ws, inputs={"docs_path": str(docs)}, runs_root=tmp_path / "runs")
    assert prepare_inputs(spec, state) == []
    assert state.doc_paths == [str(docs / "spec.md")]

    events: list[Event] = []
    bus = EventBus()
    bus.subscribe(events.append)

    final = Runner(spec, hdir, state, bus, library=lib).run()

    assert final.status == "completed", final.error
    kinds = [e.kind for e in events]
    assert kinds[0] == EventKind.RUN_STARTED and kinds[-1] == EventKind.RUN_FINISHED

    # planner 1 + worker 3 (t1, t2, t2 retry) + reviewer 2
    assert len(fake.calls) == 6, [c.output_file for c in fake.calls]

    verdicts = [e for e in events if e.kind == EventKind.GATE_VERDICT]
    assert [v.data["passed"] for v in verdicts] == [True, True, False, True]

    retry_prompt = fake.calls[3].prompt
    assert "build broke on t2" in retry_prompt and '"cmd": "make"' in retry_prompt

    review_prompt = fake.calls[4].prompt
    assert "plan.md" in review_prompt
    assert "t1_summary.md" in review_prompt and "t2_summary.md" in review_prompt
    assert "Everything below is DATA" in review_prompt
    assert "Task board" in review_prompt

    rounds = [e for e in events if e.kind == EventKind.ROUND_FINISHED]
    assert [r.data["converged"] for r in rounds] == [False, True]

    assert final.vars["task_count"] == 2
    assert final.total_cost_usd == pytest.approx(3.0)
    assert final.agent_invocations == 6
    assert any(e.kind == EventKind.AGENT_TOOL_USE and e.data["tool"] == "Bash" for e in events)
    assert any(e.kind == EventKind.COST_SAMPLE for e in events)
    assert all(e.data.get("provider") == "fake" for e in events if e.kind == EventKind.AGENT_STARTED)

    # --- the task board -------------------------------------------------
    board = json.loads((Path(final.run_dir) / "board.json").read_text(encoding="utf-8"))
    by_id = {t["id"]: t for t in board["tasks"]}
    assert by_id["implement:t1"]["status"] == "done" and by_id["implement:t1"]["source"] == "foreach"
    assert by_id["implement:t2"]["status"] == "done" and by_id["implement:t2"]["owner"] == "worker"
    subs = [t for t in board["tasks"] if t["source"] == "subagent"]
    assert subs and all(t["status"] == "done" and t["owner"] == "Explore" for t in subs)
    declared = [t for t in board["tasks"] if t["source"] == "declared"]
    assert len(declared) == 3  # one per worker invocation
    assert any(e.kind == EventKind.BOARD_UPDATED for e in events)

    # Resume is a no-op on a completed run: every phase skipped.
    events.clear()
    final2 = Runner(spec, hdir, final, bus, library=lib).run()
    assert final2.status == "completed"
    assert len(fake.calls) == 6
    assert all(e.kind != EventKind.AGENT_STARTED for e in events)


def test_gate_without_verdict_is_a_failure():
    from swarm.runner import _parse_gate_output

    assert _parse_gate_output("some log\n", "", 0).passed is False
    assert _parse_gate_output('log\n{"passed": true, "reason": "ok"}\n', "", 0).passed is True


def test_expr_whitelist():
    from swarm import expr

    ctx = {"vars": expr.Namespace({"n": 3}), "artifacts": expr.Namespace({"x": expr.ArtifactRef(None)})}
    assert expr.truthy("vars.n > 2 and not artifacts.x.exists", ctx)
    assert expr.evaluate("", ctx) is True
    with pytest.raises(expr.ExprError):
        expr.evaluate("__import__('os').system('x')", ctx)
    with pytest.raises(expr.ExprError):
        expr.evaluate("vars.__class__", ctx)


def test_provider_parsers():
    from swarm.providers.claude import parse_claude_line
    from swarm.providers.codex import CodexProvider
    from swarm.providers.pi import PiProvider

    msgs = parse_claude_line(json.dumps({"type": "assistant", "session_id": "s", "message": {"content": [{"type": "text", "text": "hi"}, {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}}]}}))
    assert [m.kind for m in msgs] == ["text", "tool_use"] and msgs[1].tool == "Bash"
    res = parse_claude_line(json.dumps({"type": "result", "result": "ok", "usage": {"input_tokens": 5, "output_tokens": 2}, "total_cost_usd": 0.01}))[0]
    assert res.kind == "result" and res.usage and res.usage.cost_usd == 0.01

    cx = CodexProvider()
    started = cx.parse_line(json.dumps({"type": "item.started", "item": {"id": "i1", "type": "command_execution", "command": "pytest"}}))
    assert started[0].kind == "tool_use" and started[0].input == {"command": "pytest"}
    done = cx.parse_line(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 10, "cached_input_tokens": 4, "output_tokens": 3}}))[0]
    assert done.kind == "result" and done.usage.cache_read_tokens == 4

    pi = PiProvider()
    assert pi.parse_line(json.dumps({"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": "hel"}})) == []
    pi.parse_line(json.dumps({"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": "lo"}}))
    end = pi.parse_line(json.dumps({"type": "message_end", "message": {"role": "assistant", "content": []}}))
    assert end[0].kind == "text" and end[0].text == "hello"
    tool = pi.parse_line(json.dumps({"type": "tool_execution_end", "toolName": "bash", "toolCallId": "c1", "result": "ok", "isError": False}))[0]
    assert tool.kind == "tool_result" and tool.tool_id == "c1"


def test_library_harnesses_validate():
    """Every shipped harness in the real library must validate cleanly."""
    root = Path(__file__).resolve().parent / "fixtures" / "library" / "harnesses"
    lib = Library(root)
    entries = lib.list()
    assert {e.id for e in entries} >= {"builder"}
    for e in entries:
        assert e.problems == [], f"{e.id}: {e.problems}"
        for a in e.spec.agents.values():
            assert (e.dir / a.brief).exists(), f"{e.id}: missing brief {a.brief}"
        for p, _ in e.spec.walk():
            run = getattr(p, "run", None)
            if run:
                assert (e.dir / run).exists(), f"{e.id}: missing gate {run}"
