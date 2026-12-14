"""One conversation across the steps: sessions resumed turn by turn, fallback, continuation."""

from __future__ import annotations

import re
from pathlib import Path

from swarm.events import EventBus, EventKind
from swarm.org import ProcessSpec, TeamLibrary, compose
from swarm.providers.base import AgentRequest, AgentResponse, Usage
from swarm.runner import Runner, create_run, prepare_inputs
from swarm.spec import AgentPhase, ForeachPhase, HarnessSpec, Step

ROOT = Path(__file__).resolve().parent / "fixtures" / "library"


def _proc(memory: str = "conversation") -> ProcessSpec:
    return ProcessSpec(id="p", name="P", memory=memory, steps=[
        Step(id="plan", title="Plan"),
        Step(id="build", title="Build"),
        Step(id="docs", title="Summarise each doc", for_each="document", for_each_concurrency=2),
        Step(id="qa", title="Verify", assign="the QA lead"),
        Step(id="ship", title="Ship"),
    ])


def test_memory_field_is_the_source_of_truth():
    assert ProcessSpec(id="a", name="A").memory == "conversation"
    assert ProcessSpec(id="a", name="A").fresh_context_per_step is False
    assert ProcessSpec(id="a", name="A", memory="fresh").fresh_context_per_step is True
    # old files that only said fresh_context_per_step: true still mean fresh
    assert ProcessSpec.model_validate({"id": "a", "name": "A", "fresh_context_per_step": True}).memory == "fresh"


def test_compile_assigns_conversations_per_owner():
    spec = compose(TeamLibrary(ROOT / "teams").get("product_org"), _proc())
    by_id = {p.id: p for p in spec.phases}
    assert by_id["plan"].conversation == "lead" and by_id["build"].conversation == "lead" and by_id["ship"].conversation == "lead"
    qa = by_id["qa"]
    assert qa.agent != "lead" and qa.conversation == qa.agent  # the sub-team lead keeps its own conversation
    assert by_id["docs_items"].conversation is None  # judges are always fresh
    each = by_id["docs_each"]
    assert isinstance(each, ForeachPhase) and each.body[0].conversation is None  # parallel items cannot share a session
    fresh = compose(TeamLibrary(ROOT / "teams").get("product_org"), _proc("fresh"))
    assert all(p.conversation is None for p in fresh.phases if isinstance(p, AgentPhase))
    # a team without a process: the single session is the lead's conversation too
    alone = compose(TeamLibrary(ROOT / "teams").get("solo"), None)
    assert alone.phases[0].conversation == "lead"


class Fake:
    """Resumable provider: hands out one session id per fresh start and records what was asked."""

    id = "fake"; label = "Fake"; api_key_env: tuple[str, ...] = ()
    supports_resume = True

    def __init__(self, fail_resumes: int = 0) -> None:
        self.calls: list[AgentRequest] = []
        self.fail_resumes = fail_resumes
        self.n = 0

    def run(self, request: AgentRequest, *, on_message=None, cancel=None) -> AgentResponse:
        self.calls.append(request)
        if request.resume_session and self.fail_resumes:
            self.fail_resumes -= 1
            return AgentResponse(output="No conversation found with session ID", success=False, usage=Usage())
        for art_id, path in re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text('{"items": [{"id": "a"}, {"id": "b"}]}' if art_id.startswith("flow_") else f"note {art_id}", encoding="utf-8")
        sid = request.resume_session
        if sid is None:
            self.n += 1
            sid = f"S{self.n}"
        return AgentResponse(output="ok", success=True, session_id=sid, usage=Usage())


def _spec(team: str, proc: ProcessSpec | None) -> HarnessSpec:
    base = compose(TeamLibrary(ROOT / "teams").get(team), proc)
    return HarnessSpec.model_validate({**base.model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}), "billing": {"subscription_only": False}, "defaults": {**base.defaults.model_dump(), "provider": "fake", "model": "x"}})


def _run(spec, fake, tmp_path, monkeypatch, *, continues=None, runs_root=None):
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)
    ws = tmp_path / "ws"; ws.mkdir(exist_ok=True)
    state = create_run(spec, tmp_path, workspace=ws, inputs={"task": "t"}, runs_root=runs_root or tmp_path / "runs")
    if continues:
        state.update(continues=continues)
    prepare_inputs(spec, state)
    events: list = []
    bus = EventBus(); bus.subscribe(events.append)
    final = Runner(spec, tmp_path, state, bus).run()
    assert final.status == "completed", final.error
    return final, events


def test_owner_sessions_are_resumed_turn_by_turn(tmp_path, monkeypatch):
    fake = Fake()
    final, _ = _run(_spec("product_org", _proc()), fake, tmp_path, monkeypatch)
    turns = [(c.resume_session, c.prompt) for c in fake.calls]
    # plan: fresh lead session S1; build: resumes S1; judge: fresh; items a,b: fresh; qa: fresh sub-team lead; ship: resumes S1
    resumes = [r for r, _ in turns]
    assert resumes[0] is None and resumes[1] == "S1" and resumes[-1] == "S1"
    assert resumes[2] is None and resumes[3] is None and resumes[4] is None  # judge + 2 items
    assert resumes[5] is None  # QA lead's first turn
    # a resumed turn does not restate the brief, a fresh one does
    assert turns[1][1].startswith("# Next step") and "Documentation for this run" not in turns[1][1]
    assert not turns[0][1].startswith("# Next step") and "## This step — 1/5" in turns[0][1]
    assert "## This step — 2/5" in turns[1][1]
    assert final.sessions["lead"]["session_id"] == "S1"
    qa_key = next(k for k in final.sessions if k != "lead")
    assert final.sessions[qa_key]["session_id"] != "S1"


def test_fresh_memory_never_resumes(tmp_path, monkeypatch):
    fake = Fake()
    final, _ = _run(_spec("solo", _proc("fresh")), fake, tmp_path, monkeypatch)
    assert all(c.resume_session is None for c in fake.calls)
    assert final.sessions == {}


def test_unresumable_session_falls_back_to_a_fresh_one(tmp_path, monkeypatch):
    fake = Fake(fail_resumes=1)
    final, events = _run(_spec("solo", _proc()), fake, tmp_path, monkeypatch)
    resumes = [c.resume_session for c in fake.calls]
    # build: resume S1 fails → fresh S2 → ship resumes S2
    assert resumes[:3] == [None, "S1", None]
    assert resumes[-1] == "S2" and final.sessions["lead"]["session_id"] == "S2"
    assert any(e.kind == EventKind.LOG and "starting a fresh session" in e.message for e in events)
    assert fake.calls[2].prompt.startswith("# Swarm") or "## This step — 2/5" in fake.calls[2].prompt  # briefed the long way


def test_continuation_resumes_the_previous_runs_conversation(tmp_path, monkeypatch):
    fake = Fake()
    spec = _spec("solo", ProcessSpec(id="p", name="P", steps=[Step(id="a", title="A"), Step(id="b", title="B")]))
    first, _ = _run(spec, fake, tmp_path, monkeypatch)
    assert first.sessions["lead"]["session_id"] == "S1"
    second, events = _run(spec, fake, tmp_path, monkeypatch, continues=first.run_id)
    first_turn = fake.calls[2]
    assert first_turn.resume_session == "S1"
    assert "Continuing from the previous run" in first_turn.prompt and first.run_id in first_turn.prompt
    assert "Previous run" not in first_turn.prompt  # no digest for a session that remembers
    assert second.sessions["lead"]["session_id"] == "S1"  # re-remembered after the turn, same session
    assert any("continuing the conversation" in e.message for e in events if e.kind == EventKind.LOG)


def test_continuation_from_a_different_workspace_gets_the_digest(tmp_path, monkeypatch):
    fake = Fake()
    spec = _spec("solo", ProcessSpec(id="p", name="P", steps=[Step(id="a", title="A")]))
    first, _ = _run(spec, fake, tmp_path, monkeypatch)
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)
    ws2 = tmp_path / "ws2"; ws2.mkdir()
    state = create_run(spec, tmp_path, workspace=ws2, inputs={"task": "t2"}, runs_root=tmp_path / "runs")
    state.update(continues=first.run_id)
    prepare_inputs(spec, state)
    final = Runner(spec, tmp_path, state, EventBus()).run()
    assert final.status == "completed"
    assert fake.calls[-1].resume_session is None
    assert "Previous run" in fake.calls[-1].prompt
