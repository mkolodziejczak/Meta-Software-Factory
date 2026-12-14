"""Standing agents never start blind: primed from memory + journal, journaled on exit."""

from __future__ import annotations

import re
from pathlib import Path

from swarm.agents_lib import AgentLibrary, SharedAgent, journal_entries, prime_digest
from swarm.events import EventBus
from swarm.org import agent_team, compose
from swarm.providers.base import AgentRequest, AgentResponse, Usage
from swarm.runner import Runner, create_run, prepare_inputs
from swarm.spec import HarnessSpec


def test_prime_digest_reads_memory_journal_and_prime(tmp_path: Path):
    home = tmp_path / "home"
    (home / "memory").mkdir(parents=True)
    (home / "memory" / "profile.md").write_text("# Profile\n- Time zone: Europe/Warsaw\n", encoding="utf-8")
    (home / "memory" / "big.md").write_text("x" * 20000, encoding="utf-8")
    (home / "summaries").mkdir()
    (home / "summaries" / "2026-09-13.md").write_text("Yesterday: booked nothing.", encoding="utf-8")
    a = SharedAgent(id="a", home=str(home), prime="Check the calendar for today first.", prime_memory_chars=3000)
    d = prime_digest(a, home)
    assert "Check the calendar for today first." in d
    assert "Europe/Warsaw" in d
    assert "clipped" in d  # the big file was cut to the budget
    assert "first recorded session" in d
    assert "Yesterday: booked nothing." in d
    assert "Do not paste the whole journal back into memory" in d


class Fake:
    id = "fake"; label = "Fake"; api_key_env: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def run(self, request: AgentRequest, *, on_message=None, cancel=None) -> AgentResponse:
        self.prompts.append(request.prompt)
        for _, path in re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(f"Did session {len(self.prompts)}: reviewed the inbox, drafted two replies.", encoding="utf-8")
        return AgentResponse(output="ok", success=True, usage=Usage(cost_usd=0.2))


def _spec(agent: SharedAgent) -> HarnessSpec:
    base = compose(agent_team(agent), None)
    data = base.model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"})
    data["billing"] = {"subscription_only": False}
    data["defaults"] = {**data["defaults"], "provider": "fake", "model": "x"}
    return HarnessSpec.model_validate(data)


def test_sessions_are_journaled_and_the_next_one_is_primed(tmp_path: Path, monkeypatch):
    lib = AgentLibrary(tmp_path / "agents")
    home = tmp_path / "home"
    agent = SharedAgent(id="helper", home=str(home), description="helps", instructions="You help.", prime="Read open threads first.")
    lib.save(agent)
    (lib.dir_for("helper") / "memory").mkdir()
    (lib.dir_for("helper") / "memory" / "profile.md").write_text("- Likes: short answers", encoding="utf-8")
    lib.ensure_home(agent)
    monkeypatch.setenv("SWARM_AGENTS", str(lib.root))

    fake = Fake()
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)

    def run_once(task: str) -> None:
        spec = _spec(agent)
        state = create_run(spec, lib.dir_for("helper"), workspace=home, inputs={"task": task}, runs_root=tmp_path / "runs")
        prepare_inputs(spec, state)
        final = Runner(spec, lib.dir_for("helper"), state, EventBus()).run()
        assert final.status == "completed", final.error

    run_once("Triage my inbox")
    # First session: primed with memory + prime text, no journal yet; journaled afterwards.
    p1 = fake.prompts[0]
    assert "Your memory" in p1 and "Likes: short answers" in p1 and "Read open threads first." in p1
    assert "first recorded session" in p1
    entries = journal_entries(home)
    assert len(entries) == 1 and entries[0]["kind"] == "task" and entries[0]["status"] == "completed"
    assert "reviewed the inbox" in entries[0]["summary"] and entries[0]["task"] == "Triage my inbox"
    assert (home / "sessions" / f"{entries[0]['run_id']}.md").exists()

    # A consult from another team's run: a session of the AGENT (primed, journaled), attributed to that team.
    trip = tmp_path / "runs" / "TRIP-1"
    trip.mkdir(parents=True)
    from swarm.state import RunState

    RunState(run_id="TRIP-1", harness_id="trip_planning", harness_dir=str(tmp_path), workspace=str(tmp_path), run_dir=str(trip), team_id="trip_planning", title="Plan a week in Lisbon", inputs={"task": "Plan a week in Lisbon"}).save()
    from swarm.playbook import consult_spec

    cspec = consult_spec("helper", "consult")
    cspec = HarnessSpec.model_validate({**cspec.model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}), "billing": {"subscription_only": False}, "defaults": {**cspec.defaults.model_dump(), "provider": "fake", "model": "x"}})
    cstate = create_run(cspec, lib.dir_for("helper"), workspace=home, inputs={"task": "When is the person free in October?"}, runs_root=tmp_path / "runs", run_id="ASK-HELPER-1")
    cstate.update(parent_run_id="TRIP-1")
    prepare_inputs(cspec, cstate)
    assert Runner(cspec, lib.dir_for("helper"), cstate, EventBus()).run().status == "completed"
    consult = journal_entries(home)[-1]
    assert consult["kind"] == "consult" and consult["for"]["team"] == "trip_planning" and "Plan a week in Lisbon" in consult["for"]["who"]
    # The consult session itself was primed with the agent's memory, and the trip run's lead got nothing of it.
    assert "Likes: short answers" in fake.prompts[-1] and "CONSULTED" in fake.prompts[-1]

    run_once("What did you do last time?")
    # Second session: sees the first one in its journal digest.
    p2 = fake.prompts[-1]
    assert "Journal — your last 2 sessions" in p2
    assert "Task: Triage my inbox" in p2 and "reviewed the inbox, drafted two replies" in p2
    # ...and it knows it answered the trip planning team in between.
    assert "consult · for the trip_planning team (run TRIP-1: Plan a week in Lisbon)" in p2
    assert len(journal_entries(home)) == 3
