"""Team memory: a team led by its own role keeps a home across runs, like a standing agent."""

from __future__ import annotations

import re
from pathlib import Path

from swarm.agents_lib import journal_entries
from swarm.events import EventBus
from swarm.org import TeamSpec, compose
from swarm.providers.base import AgentRequest, AgentResponse, Usage
from swarm.runner import Runner, create_run, prepare_inputs
from swarm.spec import HarnessSpec


class Fake:
    id = "fake"; label = "Fake"; api_key_env: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.requests: list[AgentRequest] = []

    def run(self, request: AgentRequest, *, on_message=None, cancel=None) -> AgentResponse:
        self.requests.append(request)
        for _, path in re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(f"Run {len(self.requests)}: shipped the parser; the CSV export is still open.", encoding="utf-8")
        return AgentResponse(output="ok", success=True, usage=Usage(cost_usd=0.1))


def _team(home: Path, **kw) -> TeamSpec:
    return TeamSpec.model_validate({
        "id": "builders", "name": "Builders", "memory": True, "home": str(home),
        "roles": [{"id": "lead"}, {"id": "coder", "description": "writes code", "reports_to": "lead"}],
        "billing": {"subscription_only": False}, "defaults": {"provider": "fake", "model": "x"}, **kw,
    })


def _run(team: TeamSpec, hdir: Path, ws: Path, runs: Path, task: str, fake: Fake) -> None:
    spec = HarnessSpec.model_validate(compose(team, None).model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}))
    state = create_run(spec, hdir, workspace=ws, inputs={"task": task}, runs_root=runs)
    prepare_inputs(spec, state)
    final = Runner(spec, hdir, state, EventBus()).run()
    assert final.status == "completed", final.error


def test_a_remembering_team_is_primed_and_journaled_across_runs(tmp_path: Path, monkeypatch):
    home, hdir, ws = tmp_path / "team-home", tmp_path / "teams" / "builders", tmp_path / "project"
    (hdir / "memory").mkdir(parents=True)
    (hdir / "memory" / "conventions.md").write_text("- Tests before merging.", encoding="utf-8")  # the seed
    ws.mkdir()
    fake = Fake()
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)
    team = _team(home)

    _run(team, hdir, ws, tmp_path / "runs", "Write the parser", fake)
    first = fake.requests[0]
    assert "## Team memory" in first.prompt and "builders team's memory" in first.prompt
    assert "Tests before merging." in first.prompt  # seeded from teams/<id>/memory/
    assert "the team's first recorded run" in first.prompt
    assert "NOT the team home" in first.prompt  # it works in the project, not in the home
    assert str(home.resolve()) in first.writable_dirs  # so it may update the memory
    entries = journal_entries(home)
    assert len(entries) == 1 and entries[0]["task"] == "Write the parser" and "CSV export is still open" in entries[0]["summary"]

    _run(team, hdir, ws, tmp_path / "runs", "Add the CSV export", fake)
    second = fake.requests[-1].prompt
    assert "Journal — the team's last 1 run" in second and "Task: Write the parser" in second
    assert "CSV export is still open" in second
    assert len(journal_entries(home)) == 2


def test_memory_off_or_a_standing_lead_keeps_no_team_home(tmp_path: Path):
    off = _team(tmp_path / "h1", memory=False)
    assert compose(off, None).playbook.team_home is None
    led = TeamSpec.model_validate({"id": "t", "name": "T", "memory": True, "roles": [{"id": "lead", "ref": "assistant"}]})
    assert not led.remembers and compose(led, None).playbook.team_home is None


def test_default_home_is_outside_the_repository():
    t = TeamSpec.model_validate({"id": "builders", "name": "B", "memory": True, "roles": [{"id": "lead"}]})
    assert t.home_path() == Path("~/SwarmTeams/builders").expanduser()


def test_a_sub_team_lead_running_a_step_shares_the_team_memory(tmp_path: Path, monkeypatch):
    from swarm.org import ProcessSpec

    ws = tmp_path / "ws"
    ws.mkdir()
    team = TeamSpec.model_validate({
        "id": "t", "name": "T", "memory": True, "home": str(tmp_path / "home"),
        "roles": [{"id": "lead"}, {"id": "rl", "label": "Research lead", "description": "research lead", "reports_to": "lead"},
                  {"id": "r1", "description": "researcher", "reports_to": "rl"}],
        "teams": [{"id": "research", "lead": "rl", "members": ["r1"], "purpose": "research"}],
        "billing": {"subscription_only": False}, "defaults": {"provider": "fake", "model": "x"},
    })
    proc = ProcessSpec.model_validate({"id": "p", "name": "P", "steps": [
        {"id": "plan", "title": "Plan", "instructions": "plan", "done_when": "note"},
        {"id": "dig", "title": "Dig", "instructions": "research it", "done_when": "note", "assign": "research lead"},
    ]})
    spec = HarnessSpec.model_validate(compose(team, proc).model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}))
    fake = Fake()
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)
    state = create_run(spec, tmp_path, workspace=ws, inputs={"task": "go"}, runs_root=tmp_path / "runs")
    prepare_inputs(spec, state)
    assert Runner(spec, tmp_path, state, EventBus()).run().status == "completed"
    by_role = {r.env["SWARM_ROLE"]: r for r in fake.requests}
    assert set(by_role) == {"lead", "rl"}
    for r in by_role.values():
        assert "## Team memory" in r.prompt and "a sub-team lead running a step" in r.prompt
        assert r.env["SWARM_BACKLOG"] == str(tmp_path / "home")
    assert len(journal_entries(tmp_path / "home")) == 1  # one run, one entry — not one per session
