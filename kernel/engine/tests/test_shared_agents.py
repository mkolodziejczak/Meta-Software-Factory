"""Shared agents: references, channels compiled to ask/tell prose, consult specs, the shim."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from swarm.agents_lib import AgentLibrary, SharedAgent, consult_rules
from swarm.playbook import consult_spec, external_reach, lead_home
from swarm.org import TeamLibrary, compose
from swarm.runner import _shim_env
from swarm.spec import HarnessSpec
from swarm.state import RunState

ROOT = Path(__file__).resolve().parent / "fixtures" / "library"
TEAMS = TeamLibrary(ROOT / "teams")


@pytest.fixture(autouse=True)
def _shipped_agents(monkeypatch):
    """The trip planner consults the example agent that ships in the repo's agents/."""
    monkeypatch.setenv("SWARM_AGENTS", str(ROOT / "agents"))


def trip_planner() -> HarnessSpec:
    return compose(TEAMS.get("trip_planning"), None)


def test_trip_planner_reaches_assistant_by_consult_only():
    spec = trip_planner()
    pb = spec.playbook
    assert pb is not None
    ext = external_reach(pb, "lead")
    assert [(r.id, k) for r, k in ext] == [("assistant", "consult")]
    # External roles are not spawnable subagents and not compiled as agents.
    assert "assistant" not in spec.agents
    lead = spec.agents["lead"].instructions
    assert 'swarm ask example_assistant "<question>"' in lead
    assert "swarm tell" not in lead  # consult never unlocks actions
    assert "ANSWERS ONLY" in lead
    assert "Bash" in spec.agents["lead"].allowed_tools
    roster = spec.phases[0].context.extra
    assert "External agents you may reach" in roster and "(answers only)" in roster
    # The internal researcher is still a normal subagent.
    assert "**researcher**" in roster and "subagent_type" in roster


def test_delegate_channel_unlocks_tell(tmp_path: Path):
    spec = trip_planner()
    data = spec.model_dump(by_alias=True)
    data["playbook"]["channels"] = [{"from": "lead", "to": "assistant", "kind": "delegate"}]
    for k in ("agents", "artifacts", "phases"):
        data.pop(k, None)
    spec2 = HarnessSpec.model_validate(data)
    lead = spec2.agents["lead"].instructions
    assert 'swarm tell example_assistant "<task>"' in lead and "within its remit" in lead
    assert "Its remit:" in lead


def test_external_role_gets_default_consult_channel():
    spec = HarnessSpec.model_validate({
        "id": "x", "name": "x",
        "playbook": {"roles": [{"id": "helper", "ref": "example_assistant"}]},
    })
    assert [(c.from_, c.to, c.kind) for c in spec.playbook.channels] == [("lead", "helper", "consult")]
    assert "swarm ask helper" not in spec.agents["lead"].instructions  # the AGENT id is used, not the role id
    assert "swarm ask example_assistant" in spec.agents["lead"].instructions


def test_consult_spec_is_answer_only_and_runs_in_home():
    spec = consult_spec("example_assistant", "consult")
    lead = spec.playbook.role("lead")
    assert lead.ref == "example_assistant" and lead.home == "~/SwarmAgents/example_assistant"
    assert lead_home(spec) == "~/SwarmAgents/example_assistant"
    rules = spec.playbook.rules
    assert any("CONSULTED" in r for r in rules) and any("Do NOT change" in r for r in rules)
    # The agent's own rules travel with it.
    assert any("read-only towards the world" in r for r in rules)
    assert "# Example assistant" in spec.agents["lead"].instructions
    assert [p.id for p in spec.phases] == ["run"]
    tell = consult_spec("example_assistant", "delegate")
    assert any("handed a TASK" in r for r in tell.playbook.rules)
    assert consult_rules("consult") != consult_rules("delegate")


def test_agent_library_roundtrip_and_home_seed(tmp_path: Path):
    lib = AgentLibrary(tmp_path / "agents")
    home = tmp_path / "home"
    a = SharedAgent(id="helper", home=str(home), description="d", instructions="i", rules=["r"])
    lib.save(a)
    (lib.dir_for("helper") / "memory").mkdir()
    (lib.dir_for("helper") / "memory" / "seed.md").write_text("seed", encoding="utf-8")
    assert lib.get("helper").rules == ["r"]
    assert [x.id for x in lib.list()] == ["helper"]
    lib.ensure_home(a)
    assert (home / "memory" / "seed.md").read_text(encoding="utf-8") == "seed"
    lib.delete("helper")
    assert lib.list() == []


def test_shim_env_points_at_this_engine(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("SWARM_SERVER_URL", raising=False)
    state = RunState(run_id="R1", harness_id="h", harness_dir=str(tmp_path / "lib" / "h"), workspace=str(tmp_path), run_dir=str(tmp_path / "runs" / "R1"))
    env = _shim_env(state)
    bin_dir = tmp_path / "runs" / "R1" / "bin"
    assert env["PATH"].startswith(str(bin_dir) + os.pathsep)
    assert env["SWARM_RUN_ID"] == "R1" and env["SWARM_RUNS"] == str(tmp_path / "runs")
    assert (bin_dir / "swarm").exists() and (bin_dir / "swarm.cmd").exists()
    assert "swarm.cli" in (bin_dir / "swarm").read_text(encoding="utf-8")
    assert "SWARM_SERVER_URL" not in env
