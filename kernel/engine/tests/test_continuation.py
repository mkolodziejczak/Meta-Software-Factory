"""Continuation digests are scoped by organisational position."""

from __future__ import annotations

import json
import re
from pathlib import Path

from swarm.continuity import build_digest, for_lead, for_loose_role, for_subteam_lead, pointer
from swarm.events import Event, EventBus, EventKind
from swarm.org import ProcessLibrary, TeamLibrary, compose
from swarm.providers.base import AgentRequest, AgentResponse, Usage
from swarm.runner import Runner, create_run, prepare_inputs
from swarm.spec import HarnessSpec
from swarm.state import RunState

ROOT = Path(__file__).resolve().parent / "fixtures" / "library"


def _previous_run(tmp_path: Path, spec: HarnessSpec) -> Path:
    """A finished run of Product Org: notes, a board with owners, delegations, messages."""
    run_dir = tmp_path / "runs" / "PREV-1"
    (run_dir / "handoffs").mkdir(parents=True)
    st = RunState(run_id="PREV-1", harness_id=spec.id, harness_dir=str(tmp_path), workspace=str(tmp_path / "ws"), run_dir=str(run_dir), inputs={"task": "Build the login feature"}, team_id="product_org", status="completed", total_cost_usd=3.5)
    notes = {
        "handoff_plan": "# Plan\nDecided: sessions in auth.sessions. Dev lead split into 2 tasks.",
        "handoff_build": "# Build\nBackend built /login; frontend built the form. TODO: remember-me is not done.",
        "handoff_report": "# Report\nLogin works end to end. Not done: remember-me checkbox. Needs a human: prod secret rotation.",
    }
    for k, text in notes.items():
        p = run_dir / "handoffs" / f"{k}.md"
        p.write_text(text, encoding="utf-8")
        st.artifacts[k] = str(p)
    st.save()
    (run_dir / "board.json").write_text(json.dumps({"run_id": "PREV-1", "updated_at": "x", "tasks": [
        {"id": "a", "title": "Build /login endpoint", "status": "done", "source": "subagent", "owner": "backend_dev", "detail": "", "tags": [], "created_at": "1", "updated_at": "1", "data": {}},
        {"id": "b", "title": "Build login form", "status": "done", "source": "subagent", "owner": "frontend_dev", "detail": "", "tags": [], "created_at": "1", "updated_at": "1", "data": {}},
        {"id": "c", "title": "Test login flow", "status": "done", "source": "subagent", "owner": "tester", "detail": "", "tags": [], "created_at": "1", "updated_at": "1", "data": {}},
        {"id": "d", "title": "Clarify remember-me", "status": "done", "source": "subagent", "owner": "analyst", "detail": "", "tags": [], "created_at": "1", "updated_at": "1", "data": {}},
    ]}), encoding="utf-8")
    bus = EventBus()
    from swarm.events import JsonlFileSink

    bus.subscribe(JsonlFileSink(str(run_dir / "events.jsonl")))
    base = dict(run_id="PREV-1", harness_id=spec.id, phase_id="build", agent_id="dev_lead")
    bus.emit(Event(kind=EventKind.AGENT_TOOL_USE, data={"tool": "Agent", "tool_use_id": "t1", "input": {"subagent_type": "backend_dev", "prompt": "build /login"}}, **base))
    bus.emit(Event(kind=EventKind.AGENT_TOOL_RESULT, data={"tool_use_id": "t1", "output": "Built POST /login with bcrypt; tests in tests/test_login.py"}, **base))
    bus.emit(Event(kind=EventKind.AGENT_TOOL_USE, data={"tool": "Agent", "tool_use_id": "t2", "input": {"subagent_type": "tester", "prompt": "test it"}}, **base))
    bus.emit(Event(kind=EventKind.AGENT_TOOL_RESULT, data={"tool_use_id": "t2", "output": "3 tests, all green; remember-me untested (not built)"}, **base))
    bus.emit(Event(kind=EventKind.MESSAGE_SENT, data={"sender": "backend_dev", "to": "frontend_dev", "msg_kind": "message", "text": "API contract: POST /login {email,password}"}, **base))
    return run_dir


def test_digest_is_sliced_by_position(tmp_path: Path):
    org = TeamLibrary(ROOT / "teams").get("product_org")
    spec = compose(org, None)
    run_dir = _previous_run(tmp_path, spec)
    d = build_digest(run_dir, spec)
    assert d is not None and d.run_id == "PREV-1" and d.task == "Build the login feature"
    assert [s["id"] for s in d.steps] == ["plan", "build", "report"]
    assert "remember-me" in " ".join(d.open_items).lower()
    assert d.by_role["backend_dev"].cards == ["Build /login endpoint — done"]
    assert "bcrypt" in d.by_role["backend_dev"].results[0]
    assert d.by_role["backend_dev"].messages_sent == 1

    lead = for_lead(d)
    assert "Login works end to end" in lead  # the final note in full
    assert "*backend_dev*" in lead and "*tester*" in lead  # who did what, so it can brief
    assert "do not redo it" in lead

    dev = for_subteam_lead(d, "dev", "dev_lead", ["backend_dev", "frontend_dev"])
    assert "Your sub-team (dev) last time" in dev
    assert "Build /login endpoint — done" in dev and "Build login form — done" in dev
    assert "Test login flow" not in dev  # QA's work is not the dev lead's business
    assert "The final note of that run" not in dev  # brief overview (with open items), not the full note
    assert "not given this digest" in dev  # told to brief its members itself

    loose = for_loose_role(d, "tester")
    assert "Last time you (tester) did" in loose and "3 tests, all green" in loose
    assert "Build /login endpoint" not in loose

    p = pointer(d)
    assert "handoff_report.md" in p and "Login works end to end" not in p


class Fake:
    id = "fake"; label = "Fake"; api_key_env: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.teams: list[list[dict]] = []

    def prepare_team(self, workspace, team):
        self.teams.append(team)
        return lambda: None

    def run(self, request: AgentRequest, *, on_message=None, cancel=None) -> AgentResponse:
        self.prompts.append(request.prompt)
        for _, path in re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text("done", encoding="utf-8")
        return AgentResponse(output="ok", success=True, usage=Usage())


def test_continuation_run_briefs_each_position(tmp_path: Path, monkeypatch):
    """Product Org × a 2-step process where QA lead owns a step; loose role `writer` outside sub-teams."""
    org = TeamLibrary(ROOT / "teams").get("product_org").model_copy(deep=True)
    from swarm.spec import Role, Step
    from swarm.org import ProcessSpec

    org.roles.append(Role(id="writer", instructions="write docs", description="technical writer", reports_to="lead"))
    proc = ProcessSpec(id="p", name="P", steps=[Step(id="build", title="Build it", assign="dev lead"), Step(id="verify", title="Verify it", assign="QA lead")])
    base = compose(org, proc)
    spec = HarnessSpec.model_validate({**base.model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}), "billing": {"subscription_only": False}, "defaults": {**base.defaults.model_dump(), "provider": "fake", "model": "x"}})
    assert [p.agent for p in spec.phases] == ["dev_lead", "qa_lead"]  # sub-team leads own their steps
    prev = _previous_run(tmp_path, spec)
    (tmp_path / "ws").mkdir(exist_ok=True)

    fake = Fake()
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)
    state = create_run(spec, tmp_path, workspace=tmp_path / "ws", inputs={"task": "Add remember-me"}, runs_root=tmp_path / "runs", run_id="NEXT-1")
    state.update(continues="PREV-1")
    prepare_inputs(spec, state)
    final = Runner(spec, tmp_path, state, EventBus()).run()
    assert final.status == "completed", final.error

    dev_prompt, qa_prompt = fake.prompts
    # Each sub-team lead session gets ITS sub-team's slice.
    assert "## Previous run" in dev_prompt and "Your sub-team (dev) last time" in dev_prompt and "Build /login endpoint" in dev_prompt
    assert "Your sub-team (qa) last time" in qa_prompt and "Test login flow" in qa_prompt and "Build /login endpoint" not in qa_prompt
    # Sub-team members get NO continuation in their materialised briefs; the loose `writer` would (if it were a delegate here).
    dev_team = fake.teams[0]
    for t in dev_team:
        assert "## Previous run" not in t["instructions"], t["id"]
    # A session owned by the lead would give loose roles their own slice.
    r = Runner(spec, tmp_path, state, EventBus())
    r.digest = runner_mod.__dict__["Runner"]._agent_phase and __import__("swarm.continuity", fromlist=["build_digest"]).build_digest(prev, spec)
    notes = r._subagent_notes("lead")
    assert "writer" in notes and "no recorded work" in notes["writer"]
    assert "backend_dev" not in notes and "dev_lead" not in notes  # sub-team people: their lead briefs them
