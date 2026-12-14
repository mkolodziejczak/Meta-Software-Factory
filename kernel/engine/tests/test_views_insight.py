"""The insight screens' backend: checks per check (a step's chained checks split apart), spend
titles and units, readable actions, the activity and feed reads, and the week's schedule agenda."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from swarm import insights
from swarm.recipes import RecipeSpec


def _ev(kind: str, ts: datetime, **kw) -> dict:
    return {"id": f"{kind}-{ts.timestamp()}-{kw.get('phase_id')}", "kind": kind, "ts": ts.isoformat(), "level": "info", **kw}


def _run(root: Path, rid: str, *, created: datetime, events: list[dict], status: str = "completed", phases: dict | None = None,
         title: str | None = None, inputs: dict | None = None, process: str = "tdd") -> Path:
    d = root / rid
    d.mkdir(parents=True)
    state = {"run_id": rid, "harness_id": f"software__{process}", "harness_dir": "x", "workspace": "x", "run_dir": str(d), "status": status,
             "process_id": process, "team_id": "software", "created_at": created.isoformat(), "started_at": created.isoformat(), "title": title,
             "inputs": inputs or {}, "phases": phases or {}}
    (d / "run_state.json").write_text(json.dumps(state), encoding="utf-8")
    (d / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    return d


def test_a_steps_chained_checks_count_one_by_one_with_their_names_in_words(tmp_path):
    root = tmp_path / "runs"
    t = datetime.now(timezone.utc) - timedelta(hours=3)
    chain = "Check: build floor, baseline"
    _run(root, "R1", created=t, phases={"implement": {"status": "passed", "attempts": 3}}, events=[
        _ev("phase.started", t, phase_id="implement", message="Implement task by task", data={"type": "agent"}),
        _ev("phase.started", t + timedelta(minutes=1), phase_id="implement_gates", message=chain, data={"type": "gate"}),
        _ev("gate.verdict", t + timedelta(minutes=2), phase_id="implement_gates",
            data={"passed": False, "reason": "build_floor: api does not build", "detail": {"check": "build_floor"}}),
        # A pass names every check; the baseline's own reason contains "; " and must stay whole.
        _ev("gate.verdict", t + timedelta(minutes=3), phase_id="implement_gates",
            data={"passed": True, "reason": "build_floor: all 1 surface(s) build; baseline: 0 failing token(s); 0 surface(s) with no test command"}),
    ])
    # The configure workflow runs the same build check as a step of its own.
    _run(root, "R2", created=t + timedelta(minutes=5), process="configure", events=[
        _ev("phase.started", t + timedelta(minutes=5), phase_id="build_floor", message="Build floor", data={"type": "gate"}),
        _ev("gate.verdict", t + timedelta(minutes=6), phase_id="build_floor", data={"passed": True, "reason": "all 1 surface(s) build"}),
        _ev("phase.started", t + timedelta(minutes=7), phase_id="scan", message="Inventory", data={"type": "gate"}),
        _ev("gate.verdict", t + timedelta(minutes=8), phase_id="scan", data={"passed": True, "reason": "6 files"}),
    ])
    q = insights.quality(datetime.now(timezone.utc) - timedelta(days=7), root=root)
    by = {g["label"]: g for g in q["gates"]}
    assert set(by) == {"Builds", "Test baseline recorded", "Inventory"}
    builds = by["Builds"]
    assert (builds["gate"], builds["passed"], builds["failed"], builds["runs"]) == ("build_floor", 2, 1, 2)
    assert builds["workflows"] == ["configure", "tdd"] and builds["about"]
    assert builds["last_failures"][0]["reason"] == "api does not build" and builds["last_failures"][0]["run_id"] == "R1"
    assert by["Test baseline recorded"]["passed"] == 1
    assert by["Inventory"]["kind"] == "step"
    assert q["gates"][0]["label"] == "Builds"  # worst first
    assert q["checks"] == {"passed": 4, "failed": 1} and q["success_rate"] == 1.0
    assert q["retries_by_step"] == [{"step": "implement", "label": "Implement task by task", "retries": 2, "runs": 1, "workflows": ["tdd"]}]
    assert len(q["daily"]) in (7, 8) and sum(d["passed"] for d in q["daily"]) == 4  # a continuous axis of days


def test_split_verdict_without_step_labels_and_check_names():
    g = {"phase": "setup_gates", "passed": True, "reason": "build_floor: ok; baseline: 0; nothing"}
    assert insights.split_verdict(g) == [("build_floor", True, "ok"), ("baseline", True, "0; nothing")]
    assert insights.split_verdict({"phase": "detect", "passed": True, "reason": "existing codebase"}) == [(None, True, "existing codebase")]
    assert insights.check_label("stack_python_lint") == "Python static check"
    assert insights.check_label("my_custom_gate") == "My custom gate"


def test_spend_names_runs_by_their_task_and_counts_copilot_requests_per_agent(tmp_path):
    root = tmp_path / "runs"
    t = datetime.now(timezone.utc) - timedelta(hours=1)
    _run(root, "R1", created=t, inputs={"task": "Fix the login\nmore detail"}, events=[
        _ev("cost.sample", t, agent_id="lead", phase_id="s", data={"provider": "claude", "cost_usd": 1.25, "input_tokens": 100, "output_tokens": 10}),
    ])
    _run(root, "R2", created=t, title="Port the API", events=[
        _ev("agent.finished", t, agent_id="coder", phase_id="s", data={"premium_requests": 3}),
    ])
    s = insights.spend(datetime.now(timezone.utc) - timedelta(days=1), root=root)
    runs = {r["run_id"]: r for r in s["top_runs"]}
    assert runs["R1"]["title"] == "Fix the login" and runs["R2"]["title"] == "Port the API"
    assert runs["R2"]["premium_requests"] == 3
    prov = {p["key"]: p for p in s["by_provider"]}
    assert prov["copilot"]["premium_requests"] == 3 and prov["claude"]["usd"] == 1.25
    assert {r["key"]: r["premium_requests"] for r in s["by_role"]}["coder"] == 3
    assert s["total"]["premium_requests"] == 3


def test_strip_cd_keeps_the_command_itself():
    assert insights.strip_cd('cd "C:/Users/a b/proj"; pytest -q') == "pytest -q"
    assert insights.strip_cd("cd /src && git status") == "git status"
    assert insights.strip_cd("ls") == "ls"


def test_agenda_groups_each_tasks_firings_per_day(server):
    from server import views_insight

    every30 = RecipeSpec(id="poll", name="Poll", task="look", schedule="*/30 8-17 * * *")
    weekly = RecipeSpec(id="report", name="Weekly report", task="write", schedule="0 9 * * 1")
    paused = RecipeSpec(id="off", name="Paused", task="x", schedule="0 9 * * *", schedule_enabled=False)
    manual = RecipeSpec(id="manual", name="By hand", task="x")
    now = datetime(2026, 12, 14, 12, 10, tzinfo=timezone.utc)  # a Monday
    week = views_insight.agenda([every30, weekly, paused, manual], "UTC", days=7, now=now)
    assert [d["day"] for d in week][:2] == ["2026-12-14", "2026-12-15"] and len(week) == 7
    today = {i["recipe"]: i for i in week[0]["items"]}
    assert set(today) == {"poll"}  # the weekly report's 09:00 has passed; paused and manual never show
    assert today["poll"]["count"] == 11 and today["poll"]["last"].startswith("2026-12-14T17:30")
    assert all(d["items"][0]["count"] == 20 for d in week[1:])  # 08:00..17:30 every half hour, every day of the week
    assert sum(1 for d in week for i in d["items"] if i["recipe"] == "report") == 0  # next Monday is outside the seven days


def test_insight_endpoints_read_the_run_folders(server, tmp_path, monkeypatch):
    from server import views_insight

    root = tmp_path / "runs"
    monkeypatch.setattr(server, "RUNS_DIR", root)
    monkeypatch.setattr(views_insight.factory_mod, "has", lambda f: True)
    t = datetime.now(timezone.utc) - timedelta(minutes=20)
    _run(root, "LIVE", created=t, status="running", inputs={"task": "Add search"}, events=[
        _ev("run.started", t, message="Software Team", run_id="LIVE"),
        _ev("phase.started", t, phase_id="implement", message="Implement", data={"type": "agent"}, run_id="LIVE"),
        _ev("agent.tool_use", t + timedelta(minutes=1), agent_id="lead", phase_id="implement", message="Bash cd x; pytest",
            data={"tool": "Bash", "input": {"command": 'cd "C:/p"; pytest -q tests'}}, run_id="LIVE"),
    ])
    _run(root, "DONE", created=t - timedelta(hours=2), status="completed", title="Old work", inputs={"_recipe": "nightly", "_trigger": "schedule"}, events=[
        _ev("run.finished", t - timedelta(hours=1), message="$0.10", run_id="DONE"),
        _ev("gate.verdict", t - timedelta(hours=1, minutes=1), phase_id="x_gates", data={"passed": False, "reason": "smoke: no boot"}, run_id="DONE"),
    ])
    server.recipes_lib.save(RecipeSpec(id="nightly", name="Nightly check", task="check", schedule="0 7 * * 1-5"))
    c = TestClient(server.app)

    a = c.get("/api/v/insight/activity").json()
    assert [r["run_id"] for r in a["live"]] == ["LIVE"] and a["live"][0]["title"] == "Add search"
    assert a["live"][0]["actions"][-1]["text"] == "Ran `pytest -q tests`"  # the leading cd is noise
    assert [r["run_id"] for r in a["recent"]] == ["DONE"] and a["queue"]["max_concurrent"] >= 1

    f = c.get("/api/v/insight/feed?hours=24").json()
    kinds = [e["kind"] for e in f["events"]]
    assert "agent.tool_use" not in kinds and {"run.started", "phase.started", "gate.verdict", "run.finished"} <= set(kinds)
    assert f["events"] == sorted(f["events"], key=lambda e: e["ts"], reverse=True) and f["titles"]["DONE"] == "Old work"

    s = c.get("/api/v/insight/schedules").json()
    assert s["feature"] and s["enabled"] and s["timezone"] == "UTC"
    [r] = s["recipes"]
    assert r["id"] == "nightly" and r["last_run"]["run_id"] == "DONE" and r["run_count"] == 1 and r["next_fire"]
    assert len(s["week"]) == 7 and s["history"][0]["trigger"] == "schedule"
    assert c.get("/api/v/quality?period=7d").json()["gates"][0]["label"] == "Starts from scratch"
