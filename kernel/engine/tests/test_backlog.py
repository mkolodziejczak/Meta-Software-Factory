"""The backlog: items that outlive a run, kept in a standing agent's or a team's home."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from swarm.backlog import Backlog, BacklogError, section
from swarm.events import EventBus
from swarm.org import TeamSpec, compose
from swarm.providers.base import AgentRequest, AgentResponse, Usage
from swarm.runner import Runner, create_run, prepare_inputs
from swarm.spec import HarnessSpec

ENGINE = Path(__file__).resolve().parents[1]


def test_add_update_done_and_projection(tmp_path: Path):
    bl = Backlog(tmp_path)
    a = bl.add("Export the report as CSV", detail="asked for on the 3rd", by="lead", run="R1")
    b = bl.add("Get the API key", by="user", due="2026-11-30")
    assert a.id.startswith("b-") and a.status == "todo" and b.due == "2026-11-30"
    bl.update(a.id[:5], blocked_by=[b.id], status="blocked", note="needs the key first", by="coder", run="R2")  # a unique prefix works
    got = bl.get(a.id)
    assert got.status == "blocked" and got.blocked_by == [b.id] and got.last_run == "R2"
    assert got.notes and "coder: needs the key first" in got.notes[0]
    bl.update(b.id, status="done", by="user")
    assert [i.id for i in bl.open_items()] == [a.id]
    snap = json.loads((tmp_path / "backlog.json").read_text(encoding="utf-8"))
    assert {i["id"] for i in snap} == {a.id, b.id}


def test_bad_input_is_refused_and_a_torn_line_is_skipped(tmp_path: Path):
    bl = Backlog(tmp_path)
    with pytest.raises(BacklogError):
        bl.add("  ")
    with pytest.raises(BacklogError):
        bl.add("x", due="next friday")
    it = bl.add("real")
    with pytest.raises(BacklogError):
        bl.update(it.id, status="maybe")
    with pytest.raises(BacklogError):
        bl.update("b-nope", status="done")
    with open(tmp_path / "backlog.jsonl", "a", encoding="utf-8") as fh:
        fh.write('{"op": "update", "id": "')  # a crash mid-write
    assert [i.title for i in bl.items()] == ["real"]


def test_overdue_and_the_prompt_section(tmp_path: Path):
    bl = Backlog(tmp_path)
    late = bl.add("Renew the certificate", due=(date.today() - timedelta(days=1)).isoformat())
    later = bl.add("Plan the offsite", due=(date.today() + timedelta(days=30)).isoformat())
    assert late.overdue() and not later.overdue()
    text = section(bl.open_items())
    assert "2 open items" in text and "OVERDUE" in text and late.id in text
    assert "swarm backlog add" in text and "Only I set due dates" in text
    assert "The backlog is empty." in section([])


def _cli(env_extra: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    import os

    env = {**os.environ, **env_extra}
    return subprocess.run([sys.executable, "-m", "swarm.cli", "backlog", *args], capture_output=True, text=True, env=env, cwd=ENGINE)


def test_cli_in_a_run_may_not_set_a_due_date(tmp_path: Path):
    in_run = {"SWARM_BACKLOG": str(tmp_path), "SWARM_RUN_ID": "R9", "SWARM_ROLE": "lead"}
    r = _cli(in_run, "add", "Write", "the", "docs", "--detail", "for the parser")
    assert r.returncode == 0, r.stderr
    item_id = re.search(r"added (b-\w+)", r.stdout).group(1)
    r = _cli(in_run, "add", "Ship it", "--due", "2026-12-01")
    assert r.returncode == 4 and "only the person sets due dates" in r.stderr
    r = _cli(in_run, "done", item_id, "--note", "written")
    assert r.returncode == 0 and "done" in r.stdout
    assert Backlog(tmp_path).get(item_id).status == "done" and Backlog(tmp_path).get(item_id).created_by == "lead"
    # Outside a run the person may set one.
    r = _cli({"SWARM_BACKLOG": str(tmp_path), "SWARM_RUN_ID": ""}, "add", "Ship it", "--due", "2026-12-01")
    assert r.returncode == 0, r.stderr
    r = _cli({"SWARM_BACKLOG": "", "SWARM_RUN_ID": "R9"}, "list")
    assert r.returncode == 2 and "no backlog here" in r.stderr


class Fake:
    id = "fake"; label = "Fake"; api_key_env: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.requests: list[AgentRequest] = []

    def run(self, request: AgentRequest, *, on_message=None, cancel=None) -> AgentResponse:
        self.requests.append(request)
        for _, path in re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text("done", encoding="utf-8")
        return AgentResponse(output="ok", success=True, usage=Usage(cost_usd=0.1))


def test_a_remembering_teams_lead_sees_its_backlog_and_gets_the_cli(tmp_path: Path, monkeypatch):
    home, ws = tmp_path / "home", tmp_path / "ws"
    ws.mkdir()
    Backlog(home).add("Finish the CSV export", by="user")
    team = TeamSpec.model_validate({"id": "builders", "name": "Builders", "memory": True, "home": str(home), "roles": [{"id": "lead"}],
                                    "billing": {"subscription_only": False}, "defaults": {"provider": "fake", "model": "x"}})
    spec = HarnessSpec.model_validate(compose(team, None).model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}))
    fake = Fake()
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)
    state = create_run(spec, tmp_path, workspace=ws, inputs={"task": "go"}, runs_root=tmp_path / "runs")
    prepare_inputs(spec, state)
    assert Runner(spec, tmp_path, state, EventBus()).run().status == "completed"
    req = fake.requests[0]
    assert "## The team's backlog" in req.prompt and "Finish the CSV export" in req.prompt
    assert req.env["SWARM_BACKLOG"] == str(home)


def test_due_items_raise_one_inbox_line_until_closed(server, monkeypatch, tmp_path: Path):
    home = tmp_path / "agent-home"
    bl = Backlog(home)
    late = bl.add("Renew the certificate", due=(date.today() - timedelta(days=1)).isoformat())
    bl.add("Plan the offsite", due=(date.today() + timedelta(days=30)).isoformat())
    monkeypatch.setattr(server, "_backlog_owners", lambda: [{"owner": "agent:helper", "name": "Helper", "icon": None, "home": home}])
    assert server.backlog_due_lines() == 1
    assert server.backlog_due_lines() == 0  # once per item and date
    rows = [r for r in server.db.inbox(state="open") if r["kind"] == "due"]
    assert len(rows) == 1 and "Renew the certificate" in rows[0]["title"]
    server.patch_backlog_item("agent:helper", late.id, server.BacklogPatch(status="done"))
    assert not [r for r in server.db.inbox(state="open") if r["kind"] == "due"]


def test_moving_a_due_date_replaces_the_inbox_line(server, monkeypatch, tmp_path: Path):
    home = tmp_path / "agent-home"
    bl = Backlog(home)
    it = bl.add("Renew the certificate", due=(date.today() - timedelta(days=2)).isoformat())
    monkeypatch.setattr(server, "_backlog_owners", lambda: [{"owner": "agent:helper", "name": "Helper", "icon": None, "home": home}])
    assert server.backlog_due_lines() == 1
    # moved to yesterday: the old line goes, a new one comes
    server.patch_backlog_item("agent:helper", it.id, server.BacklogPatch(due=(date.today() - timedelta(days=1)).isoformat()))
    assert server.backlog_due_lines() == 1
    open_lines = [r for r in server.db.inbox(state="open") if r["kind"] == "due"]
    assert len(open_lines) == 1 and (date.today() - timedelta(days=1)).isoformat() in open_lines[0]["title"]
    # moved into the future: nothing open
    server.patch_backlog_item("agent:helper", it.id, server.BacklogPatch(due=(date.today() + timedelta(days=9)).isoformat()))
    server.backlog_due_lines()
    assert not [r for r in server.db.inbox(state="open") if r["kind"] == "due"]
    # cleared, and reassigned from the studio
    got = server.patch_backlog_item("agent:helper", it.id, server.BacklogPatch(due="", owner="researcher"))
    item = next(i for i in got["items"] if i["id"] == it.id)
    assert item["due"] is None and item["owner"] == "researcher"


def test_a_standing_agents_session_gets_its_own_backlog(tmp_path: Path, monkeypatch):
    from swarm.agents_lib import AgentLibrary, SharedAgent
    from swarm.org import agent_team

    lib = AgentLibrary(tmp_path / "agents")
    home = tmp_path / "home"
    agent = SharedAgent(id="helper", home=str(home), instructions="You help.")
    lib.save(agent)
    monkeypatch.setenv("SWARM_AGENTS", str(lib.root))
    Backlog(home).add("Chase the invoice", by="user")
    fake = Fake()
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)
    base = compose(agent_team(agent), None).model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"})
    spec = HarnessSpec.model_validate({**base, "billing": {"subscription_only": False}, "defaults": {**base["defaults"], "provider": "fake", "model": "x"}})
    state = create_run(spec, lib.dir_for("helper"), workspace=home, inputs={"task": "go"}, runs_root=tmp_path / "runs")
    prepare_inputs(spec, state)
    assert Runner(spec, lib.dir_for("helper"), state, EventBus()).run().status == "completed"
    req = fake.requests[0]
    assert "## Backlog" in req.prompt and "Chase the invoice" in req.prompt
    assert req.env["SWARM_BACKLOG"] == str(home) and req.env["SWARM_BACKLOG_BY"] == "helper"
