"""Playbook → engine compilation, team materialisation, and a full run."""

from __future__ import annotations

import re
from pathlib import Path

from swarm.events import EventBus, EventKind
from swarm.playbook import delegates_for, team_manifest
from swarm.providers.base import AgentRequest, AgentResponse, StreamMessage, Usage
from swarm.providers.team_files import write_team
from swarm.org import ProcessLibrary, TeamLibrary, compose
from swarm.registry import save_spec, load_spec
from swarm.runner import Runner, create_run, prepare_inputs
from swarm.spec import HarnessSpec

ROOT = Path(__file__).resolve().parent / "fixtures" / "library"
TEAMS, PROCS = TeamLibrary(ROOT / "teams"), ProcessLibrary(ROOT / "processes")


def tdd_build() -> HarnessSpec:
    return compose(TEAMS.get("software"), PROCS.get("tdd"))


def test_tdd_build_compiles_to_one_phase_per_step():
    spec = tdd_build()
    assert spec.is_playbook
    steps = [s.id for s in spec.playbook.steps]
    assert [p.id for p in spec.phases] == steps == ["setup", "plan", "tests", "implement", "review", "report"]
    # Every step hands off via a summary artifact so the next fresh-context step reads it.
    for p in spec.phases:
        assert p.produces == [f"handoff_{p.id}"]
        assert spec.artifacts[p.produces[0]].summary is True
        assert p.agent == "lead"
    assert set(spec.agents) == {"lead", "architect", "test_designer", "implementer", "reviewer"}
    # The lead delegates; roles do not get the subagent tool.
    assert "Agent" in spec.agents["lead"].allowed_tools
    assert "Agent" not in (spec.agents["implementer"].allowed_tools or [])
    # Communication compiled to prose.
    assert "You report to **lead**" in spec.agents["implementer"].instructions
    assert "You may consult: **architect**" in spec.agents["implementer"].instructions
    extra = spec.phases[3].context.extra
    assert "This step — 4/6: Implement task by task" in extra
    assert "**implementer**" in extra and "subagent_type" in extra
    assert "Ground rules" in extra
    # Verification only on the last step.
    assert "Verification" not in extra and "Verification" in spec.phases[-1].context.extra
    assert [d.id for d in delegates_for(spec.playbook, "lead")] == ["architect", "test_designer", "implementer", "reviewer"]
    assert delegates_for(spec.playbook, "implementer") == []


def test_swarm_lead_is_a_single_session():
    spec = compose(TEAMS.get("solo"), None)
    assert [p.id for p in spec.phases] == ["run"]
    assert spec.agents["lead"].instructions.startswith("# Lead")
    assert "no predefined roles" in spec.phases[0].context.extra
    assert [i.name for i in spec.inputs] == ["task", "docs_path"]


def test_save_strips_compiled_sections(tmp_path: Path):
    spec = tdd_build()
    save_spec(tmp_path, spec)
    text = (tmp_path / "harness.yaml").read_text(encoding="utf-8")
    assert "phases:" not in text and "artifacts:" not in text and "agents:" not in text
    again = load_spec(tmp_path)
    assert [p.id for p in again.phases] == [p.id for p in spec.phases]


def test_team_files_write_and_cleanup(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / ".claude" / "agents").mkdir(parents=True)
    (ws / ".claude" / "agents" / "mine.md").write_text("---\nname: reviewer\n---\nuser's own\n", encoding="utf-8")
    spec = tdd_build()
    team = team_manifest(spec, "lead", str(tmp_path / "board.events.jsonl"))
    assert [t["id"] for t in team] == ["architect", "test_designer", "implementer", "reviewer"]
    cleanup = write_team(str(ws), ".claude/agents", team)
    files = sorted(p.name for p in (ws / ".claude" / "agents").glob("*.md"))
    # The user's own `reviewer` agent is not shadowed.
    assert files == ["mine.md", "swarm__architect.md", "swarm__implementer.md", "swarm__test_designer.md"]
    body = (ws / ".claude" / "agents" / "swarm__implementer.md").read_text(encoding="utf-8")
    assert body.startswith("---\nname: implementer\n") and "tools: Read, Write" in body and "Task board" in body
    cleanup()
    assert sorted(p.name for p in (ws / ".claude" / "agents").glob("*.md")) == ["mine.md"]


class FakeProvider:
    id = "fake"
    label = "Fake"
    api_key_env: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.calls: list[AgentRequest] = []
        self.teams: list[list[str]] = []

    def prepare_team(self, workspace: str, team):
        self.teams.append([t["id"] for t in team])
        return lambda: None

    def run(self, request: AgentRequest, *, on_message=None, cancel=None) -> AgentResponse:
        self.calls.append(request)
        for _, path in re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(f"handoff {len(self.calls)}", encoding="utf-8")
        if on_message:
            on_message(StreamMessage(kind="tool_use", tool="Agent", tool_id=f"t{len(self.calls)}", input={"description": "do a thing", "subagent_type": "implementer"}))
            on_message(StreamMessage(kind="tool_result", tool_id=f"t{len(self.calls)}", output="ok"))
            on_message(StreamMessage(kind="result", text="done", usage=Usage(cost_usd=0.1)))
        return AgentResponse(output="done", success=True, usage=Usage(cost_usd=0.1))


def test_playbook_run_end_to_end(tmp_path: Path, monkeypatch):
    base = tdd_build()
    spec = base.model_copy(update={"billing": base.billing.model_copy(update={"subscription_only": False})})
    spec = HarnessSpec.model_validate(spec.model_dump(by_alias=True))
    hdir = TEAMS.dir_for("software")
    lib = None
    fake = FakeProvider()
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)
    ws = tmp_path / "ws"
    ws.mkdir()
    state = create_run(spec, hdir, workspace=ws, inputs={"task": "build the thing"}, runs_root=tmp_path / "runs")
    assert prepare_inputs(spec, state) == []
    events = []
    bus = EventBus()
    bus.subscribe(events.append)
    final = Runner(spec, hdir, state, bus, library=lib).run()
    assert final.status == "completed", final.error
    assert len(fake.calls) == 6
    assert all(t == ["architect", "test_designer", "implementer", "reviewer"] for t in fake.teams)
    # Step 3 sees the handoffs of steps 1 and 2, not its own.
    p3 = fake.calls[2].prompt
    assert "01_setup.md" in p3 and "02_plan.md" in p3 and "03_tests.md" not in p3.split("Prior work summaries")[1].split("##")[0]
    assert "build the thing" in p3 and "This step — 3/6" in p3
    board = [e for e in events if e.kind == EventKind.BOARD_UPDATED][-1].data["tasks"]
    assert any(t["source"] == "subagent" and t["owner"] == "implementer" and t["status"] == "done" for t in board)
