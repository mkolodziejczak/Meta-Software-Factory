"""Scheduled recipes: overlap policy (skip / queue / run) and missed firings."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from swarm import schedule
from swarm.recipes import RecipeSpec

MON_0700 = datetime(2026, 9, 14, 7, 0, tzinfo=timezone.utc)


def test_decide_matrix():
    at, now = MON_0700, MON_0700 + timedelta(minutes=1)
    late = MON_0700 + timedelta(hours=2)
    d = schedule.decide
    assert d(on_overlap="skip", on_missed="run_late", at=at, now=now, active=False) == "launch"
    assert d(on_overlap="skip", on_missed="run_late", at=at, now=now, active=True) == "skip"
    assert d(on_overlap="queue", on_missed="run_late", at=at, now=now, active=True) == "queue"
    assert d(on_overlap="run", on_missed="run_late", at=at, now=now, active=True) == "launch"
    assert d(on_overlap="skip", on_missed="run_late", at=at, now=late, active=False) == "launch"
    assert d(on_overlap="skip", on_missed="skip", at=at, now=late, active=False) == "missed"
    assert d(on_overlap="run", on_missed="skip", at=at, now=now, active=False) == "launch"  # on time


def test_recipe_defaults_skip_overlap_and_run_late():
    r = RecipeSpec(id="r", name="R", task="go", schedule="0 7 * * *")
    assert (r.on_overlap, r.on_missed) == ("skip", "run_late")


class _Launches:
    """Stands in for _run_recipe: records launches and makes each one an active run."""

    def __init__(self, server):
        self.server, self.ids = server, []

    def __call__(self, r, task, workspace, *, trigger):
        rid = f"R{len(self.ids) + 1}"
        self.ids.append(rid)
        self.server.db.upsert_run({
            "run_id": rid, "harness_id": "solo", "harness_dir": "", "workspace": "", "run_dir": "",
            "status": "running", "inputs": {"task": "go", "_recipe": r.id, "_trigger": trigger},
            "created_at": datetime.now(timezone.utc).isoformat(), "phases": {},
        })
        return {"state": {"run_id": rid}}

    def finish(self, rid):
        row = self.server.db.run(rid)
        self.server.db.upsert_run({**row, "status": "completed"})


def _setup(server, monkeypatch, **policy):
    launches = _Launches(server)
    monkeypatch.setattr(server, "_run_recipe", launches)
    server.recipes_lib.save(RecipeSpec(id="brief", name="Brief", task="go", schedule="0 * * * *", **policy))
    return launches


def _lines(server):
    return [i["title"] for i in server.db.inbox(state="all") if i["kind"] == "schedule"]


def test_overlap_skip_leaves_a_line_and_launches_nothing(server, monkeypatch):
    launches = _setup(server, monkeypatch)
    assert server.fire_due_recipes(MON_0700 + timedelta(minutes=1)) == ["brief"]
    assert server.fire_due_recipes(MON_0700 + timedelta(hours=1, minutes=1)) == []  # R1 still running
    assert launches.ids == ["R1"]
    assert any("skipped — the previous run is still going" in t for t in _lines(server))


def test_overlap_queue_launches_once_after_the_active_run_ends(server, monkeypatch):
    launches = _setup(server, monkeypatch, on_overlap="queue")
    server.fire_due_recipes(MON_0700 + timedelta(minutes=1))
    server.fire_due_recipes(MON_0700 + timedelta(hours=1, minutes=1))  # queued
    server.fire_due_recipes(MON_0700 + timedelta(hours=2, minutes=1))  # coalesced into the same pending
    assert launches.ids == ["R1"]
    state = json.loads(server.SCHEDULES_PATH.read_text(encoding="utf-8"))
    assert state["brief"]["pending"]
    assert any("queued" in t for t in _lines(server))
    # Still running: the next tick keeps waiting.
    server.fire_due_recipes(MON_0700 + timedelta(hours=2, minutes=2))
    assert launches.ids == ["R1"]
    launches.finish("R1")
    assert server.fire_due_recipes(MON_0700 + timedelta(hours=2, minutes=3)) == ["brief"]
    assert launches.ids == ["R1", "R2"]
    assert "pending" not in json.loads(server.SCHEDULES_PATH.read_text(encoding="utf-8"))["brief"]


def test_overlap_run_launches_in_parallel(server, monkeypatch):
    launches = _setup(server, monkeypatch, on_overlap="run")
    server.fire_due_recipes(MON_0700 + timedelta(minutes=1))
    server.fire_due_recipes(MON_0700 + timedelta(hours=1, minutes=1))
    assert launches.ids == ["R1", "R2"]


def test_a_paused_run_counts_as_still_going(server, monkeypatch):
    launches = _setup(server, monkeypatch)
    server.fire_due_recipes(MON_0700 + timedelta(minutes=1))
    row = server.db.run("R1")
    server.db.upsert_run({**row, "status": "paused"})
    server.fire_due_recipes(MON_0700 + timedelta(hours=1, minutes=1))
    assert launches.ids == ["R1"]


def test_missed_slot_skip_vs_run_late(server, monkeypatch):
    launches = _setup(server, monkeypatch, on_missed="skip")
    assert server.fire_due_recipes(MON_0700 + timedelta(minutes=40)) == []  # 40 min late
    assert launches.ids == []
    assert any("missed its 07:00 slot" in t for t in _lines(server))
    # The same slot is not reconsidered on the next tick.
    assert server.fire_due_recipes(MON_0700 + timedelta(minutes=41)) == []
    server.recipes_lib.save(RecipeSpec(id="late", name="Late", task="go", schedule="0 * * * *"))
    assert server.fire_due_recipes(MON_0700 + timedelta(minutes=42)) == ["late"]  # run_late (the default)
