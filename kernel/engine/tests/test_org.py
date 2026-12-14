"""Teams × Processes: libraries, composition, and the shipped library."""

from __future__ import annotations

from pathlib import Path

import pytest

from swarm.org import ProcessLibrary, ProcessSpec, TeamLibrary, TeamSpec, compose, match_role, problems_for, resolve_assignments
from swarm.spec import Role, Step, Team

ROOT = Path(__file__).resolve().parent / "fixtures" / "library"
TEAMS = TeamLibrary(ROOT / "teams")
PROCS = ProcessLibrary(ROOT / "processes")


def test_shipped_library_validates():
    teams = {t.id: t for t in TEAMS.list()}
    procs = {p.id: p for p in PROCS.list()}
    assert set(teams) >= {"solo", "software", "research", "design_studio", "trip_planning"}
    assert set(procs) >= {"tdd", "implement_first"}
    for t in teams.values():
        assert problems_for(t, None) == [], f"{t.id}: {problems_for(t, None)}"
    for p in procs.values():
        if p.id not in ("tdd", "implement_first"):
            continue  # user-created processes may be drafts without a default team
        team = teams[p.default_team]
        assert problems_for(team, p) == [], f"{p.id}: {problems_for(team, p)}"


def test_same_team_two_processes():
    software = TEAMS.get("software")
    tdd, first = PROCS.get("tdd"), PROCS.get("implement_first")
    a, b = compose(software, tdd), compose(software, first)
    assert a.id == "software__tdd" and b.id == "software__implement_first"
    assert set(a.agents) == set(b.agents) == {"lead", "architect", "test_designer", "implementer", "reviewer"}
    # Different order of the same work.
    assert [p.id for p in a.phases].index("tests") < [p.id for p in a.phases].index("implement")
    assert [p.id for p in b.phases].index("implement") < [p.id for p in b.phases].index("tests")
    # Process rules are appended to team rules.
    assert any("tests written in the tests step are the specification" in r.lower() or "tests" in r.lower() for r in a.playbook.rules)
    assert any("test the SPEC" in r for r in b.playbook.rules)


def test_team_alone_is_one_session():
    solo = TEAMS.get("solo")
    spec = compose(solo, None)
    assert spec.id == "solo" and [p.id for p in spec.phases] == ["run"]
    assert spec.playbook.fresh_context_per_step is False
    assert "prove the result" in spec.playbook.verification


def test_libraries_roundtrip(tmp_path: Path):
    tl, pl = TeamLibrary(tmp_path / "t"), ProcessLibrary(tmp_path / "p")
    team = TeamSpec(id="ops", name="Ops", roles=[Role(id="lead", reports_to=None), Role(id="sre", instructions="keep it up", description="site reliability")])
    tl.save(team)
    proc = ProcessSpec(id="incident", name="Incident", steps=[Step(id="triage", title="Triage", assign="site reliability")], default_team="ops")
    pl.save(proc)
    assert tl.get("ops").roles[1].id == "sre" and pl.get("incident").steps[0].assign == "site reliability"
    dup = tl.duplicate("ops", "ops2")
    assert dup.id == "ops2" and dup.name == "Ops (copy)" and [t.id for t in tl.list()] == ["ops", "ops2"]
    with pytest.raises(FileExistsError):
        tl.duplicate("ops", "ops2")
    spec = compose(tl.get("ops"), pl.get("incident"))
    assert spec.phases[0].agent == "lead"  # sre has no team of its own, so the lead runs the session
    assert "on this team that is **sre**" in spec.phases[0].context.extra
    tl.delete("ops2")
    assert [t.id for t in tl.list()] == ["ops"]


def test_problems_name_unknown_roles():
    team = TeamSpec(id="t", name="T", roles=[Role(id="lead", reports_to=None), Role(id="a", instructions="x", may_consult=["ghost"])])
    proc = ProcessSpec(id="p", name="P", steps=[Step(id="s", title="S", assign="nobody in particular")])
    problems = problems_for(team, proc)
    assert any("ghost" in p for p in problems)
    # An assign hint that matches nobody is NOT a problem — the lead improvises.
    assert not any("nobody" in p for p in problems)


def test_processes_are_portable_across_teams():
    tdd = PROCS.get("tdd")
    software, solo, research = TEAMS.get("software"), TEAMS.get("solo"), TEAMS.get("research")
    # On the software team the hints resolve to real roles.
    fit = {a["step"]: a["matched"] for a in resolve_assignments(software, tdd)}
    assert fit == {"setup": None, "plan": "architect", "tests": "test_designer", "implement": "implementer", "review": "reviewer", "report": None}
    # On a solo lead nothing matches; the lead is told to improvise, and the composition is still valid.
    assert all(a["matched"] is None for a in resolve_assignments(solo, tdd))
    assert problems_for(solo, tdd) == []
    spec = compose(solo, tdd)
    assert "Nobody on this team matches" in spec.phases[1].context.extra
    assert "ad-hoc subagent briefed as: architect" in spec.phases[1].context.extra
    # A research team has no reviewer-shaped role either; the critic is not mistaken for one.
    assert match_role(research, "reviewer") is None
    assert match_role(research, "researcher").id == "researcher"
    assert match_role(software, "Test designer").id == "test_designer"
    assert match_role(software, "implementation plan").id == "architect"  # matched on description words
    assert match_role(software, "someone who writes the plan") is None  # conservative: unmatched words mean no match


def test_sub_team_lead_owns_its_step():
    team = TeamSpec(
        id="org", name="Org",
        roles=[Role(id="lead", reports_to=None), Role(id="qa_lead", instructions="run QA", description="quality lead"), Role(id="tester", instructions="test")],
        teams=[Team(id="qa", lead="qa_lead", members=["tester"])],
    )
    proc = ProcessSpec(id="p", name="P", steps=[Step(id="verify", title="Verify", assign="quality lead")])
    spec = compose(team, proc)
    assert spec.phases[0].agent == "qa_lead"
    assert "Assigned to you" in spec.phases[0].context.extra
