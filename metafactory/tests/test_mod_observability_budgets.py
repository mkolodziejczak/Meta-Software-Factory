"""ux-agent-observability and ux-budgets: their engine computations against synthetic run folders
(sessions, tool errors, timeline lanes, forecast, budget history, per-run burn), the Inbox notice
on a budget warning, the settings save that keeps every other field, and the routes through a
FastAPI TestClient (run in the kernel engine's environment, which has FastAPI)."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from msf.catalog import Catalog, repo_root

KERNEL = repo_root() / "kernel" / "engine"
if str(KERNEL) not in sys.path:
    sys.path.append(str(KERNEL))  # swarm.budget, server.settings (pydantic only)

OBS = "ux-agent-observability"
BUD = "ux-budgets"


def _engine(mid: str):
    """A module's engine package, loaded the way the kernel loads it (relative imports work)."""
    init = repo_root() / "modules" / mid / "engine" / "__init__.py"
    name = f"test_factory_modules.{mid.replace('-', '_')}"
    if "test_factory_modules" not in sys.modules:
        pkg = importlib.util.module_from_spec(importlib.machinery.ModuleSpec("test_factory_modules", None, is_package=True))
        pkg.__path__ = []  # type: ignore[attr-defined]
        sys.modules["test_factory_modules"] = pkg
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, init, submodule_search_locations=[str(init.parent)])
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


obs = _engine(OBS)
bud = _engine(BUD)
stats = sys.modules[f"test_factory_modules.{OBS.replace('-', '_')}.stats"]
budgets = sys.modules[f"test_factory_modules.{BUD.replace('-', '_')}.budgets"]

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)  # a Thursday


def iso(dt: datetime) -> str:
    return dt.isoformat()


# ---------------------------------------------------------------------------
# Synthetic run folders
# ---------------------------------------------------------------------------


class Run:
    """Writes runs/<id>/run_state.json and events.jsonl the way the engine does."""

    def __init__(self, root: Path, run_id: str, *, status: str = "completed", process: str = "tdd", start: datetime = NOW - timedelta(hours=2),
                 cost: float = 0.0, error: str | None = None, vars: dict | None = None):
        self.dir = root / run_id
        self.dir.mkdir(parents=True)
        self.run_id = run_id
        self.events: list[dict] = []
        self.state = {"run_id": run_id, "harness_id": f"software__{process}", "team_id": "software", "process_id": process, "title": f"Run {run_id}",
                      "run_dir": "/elsewhere/old/place", "status": status, "created_at": iso(start), "started_at": iso(start),
                      "finished_at": None if status in ("running", "paused") else iso(start + timedelta(hours=1)), "total_cost_usd": cost, "error": error,
                      "vars": vars or {}, "inputs": {"task": "do it"}}
        self.write_state()

    def write_state(self) -> None:
        (self.dir / "run_state.json").write_text(json.dumps(self.state), encoding="utf-8")

    def ev(self, kind: str, ts: datetime, *, phase: str | None = None, agent: str | None = None, message: str = "", item: str | None = None, level: str = "info", **data):
        self.events.append({"kind": kind, "ts": iso(ts), "run_id": self.run_id, "harness_id": "x", "level": level, "phase_id": phase, "agent_id": agent,
                            "item": item, "round": None, "message": message, "data": data})
        return self

    def session(self, role: str, phase: str, start: datetime, minutes: float, *, provider: str = "claude", model: str = "", usd: float = 0.0, tokens: int = 0,
                premium: int = 0, tools: list[tuple[str, bool]] = (), failed: bool = False, item: str | None = None, retries: int = 0, wait: bool = False):
        self.ev("agent.started", start, phase=phase, agent=role, item=item, message=f"{provider} · {model}", provider=provider, model=model)
        t = start
        for i, (tool, err) in enumerate(tools):
            t = start + timedelta(seconds=10 * (i + 1))
            self.ev("agent.tool_use", t, phase=phase, agent=role, item=item, message=f"{tool} x", provider=provider, tool=tool, tool_use_id=f"{role}{phase}{i}",
                    input={"command": f'cd "/w" && run {i}'} if tool == "Bash" else {"file_path": "a.py"})
            self.ev("agent.tool_result", t + timedelta(seconds=2), phase=phase, agent=role, item=item, level="warn" if err else "debug", provider=provider,
                    tool=None, tool_use_id=f"{role}{phase}{i}", is_error=err, output="boom: command failed" if err else "ok")
        for _ in range(retries):
            self.ev("agent.retry", t, phase=phase, agent=role, item=item, level="warn", provider=provider)
        if wait:
            self.ev("ratelimit.wait", t, phase=phase, agent=role, item=item, level="warn", provider=provider)
            self.ev("ratelimit.resumed", t, phase=phase, agent=role, item=item, provider=provider)
        end = start + timedelta(minutes=minutes)
        if usd or tokens:
            self.ev("cost.sample", end, phase=phase, agent=role, item=item, provider=provider, cost_usd=usd, input_tokens=tokens // 2, output_tokens=tokens - tokens // 2)
        if failed:
            self.ev("agent.failed", end, phase=phase, agent=role, item=item, level="error", provider=provider, duration_s=minutes * 60, message="it broke")
        elif minutes >= 0:
            self.ev("agent.finished", end, phase=phase, agent=role, item=item, provider=provider, duration_s=minutes * 60, cost_usd=usd, premium_requests=premium)
        return self

    def gate(self, phase: str, start: datetime, seconds: float, passed: bool, reason: str = "fine"):
        self.ev("phase.started", start, phase=phase, message=f"Check: {phase}", type="gate")
        self.ev("gate.started", start, phase=phase)
        return self.ev("gate.verdict", start + timedelta(seconds=seconds), phase=phase, passed=passed, reason=reason)

    def question(self, qid: str, asked: datetime, *, phase: str = "plan", by: str = "lead", kind: str = "question", status: str = "answered",
                 decision: str = "", answered_by: str = "", options: list[str] | None = None, text: str = "Which way?"):
        qd = self.dir / "questions"
        qd.mkdir(exist_ok=True)
        (qd / f"{qid}.json").write_text(json.dumps({
            "id": qid, "run_id": self.run_id, "phase_id": phase, "asked_by": by, "kind": kind, "text": text, "options": options or [], "status": status,
            "asked_at": iso(asked), "answer": decision, "decision": decision, "answered_at": iso(asked + timedelta(minutes=5)) if status == "answered" else None,
            "answered_by": answered_by,
        }), encoding="utf-8")
        return self

    def save(self) -> "Run":
        with (self.dir / "events.jsonl").open("w", encoding="utf-8") as fh:
            for e in self.events:
                fh.write(json.dumps(e) + "\n")
        return self


@pytest.fixture()
def runs(tmp_path) -> Path:
    root = tmp_path / "factory" / "runs"
    root.mkdir(parents=True)
    t0 = NOW - timedelta(hours=3)
    a = Run(root, "TDD-1", cost=3.5)
    a.ev("phase.started", t0, phase="plan", message="Plan the implementation")
    a.session("lead", "plan", t0, 2, usd=0.5, tools=[("Bash", False), ("Read", False)])
    a.ev("phase.started", t0 + timedelta(minutes=3), phase="implement", message="Implement task by task")
    # Two implementers in parallel (a for-each), one fails a tool call, one session fails.
    a.session("implementer", "implement", t0 + timedelta(minutes=3), 10, usd=1.0, tools=[("Bash", True), ("Edit", False)], item="T1", retries=1)
    a.session("implementer", "implement", t0 + timedelta(minutes=4), 6, usd=1.5, tools=[("Bash", False)], item="T2", failed=True, wait=True)
    a.gate("implement_gates", t0 + timedelta(minutes=15), 20, False, "regression_floor: 2 new failures")
    a.session("reviewer", "review", t0 + timedelta(minutes=16), 4, usd=0.5, tools=[("Read", False)])
    a.question("q-1", t0 + timedelta(minutes=1), by="lead")
    a.save()
    # A Codex run: tokens, not dollars; still running.
    b = Run(root, "CODEX-1", status="running", process="explore", start=NOW - timedelta(minutes=30))
    b.session("analyst", "explore", NOW - timedelta(minutes=30), 5, provider="codex", model="gpt-5", tokens=12000, tools=[("Bash", False)])
    b.session("analyst", "explore", NOW - timedelta(minutes=20), -1, provider="codex", model="gpt-5", tools=[("Bash", False), ("Bash", False), ("Write", False)])
    b.events = [e for e in b.events]  # the second session never finished: it is live
    b.save()
    return root


# ---------------------------------------------------------------------------
# Agent observability
# ---------------------------------------------------------------------------


def test_role_stats(runs):
    d = stats.agents_stats(runs, NOW - timedelta(days=7), NOW)
    by = {r["key"]: r for r in d["by_role"]}
    imp = by["implementer"]
    assert imp["sessions"] == 2 and imp["passed"] == 1 and imp["failed"] == 1 and imp["success_rate"] == 0.5
    assert imp["retries"] == 1 and imp["rate_limit_waits"] == 1 and imp["tool_errors"] == 1
    assert imp["usd"] == pytest.approx(2.5) and imp["usd_per_session"] == pytest.approx(1.25)
    assert imp["median_s"] == 360 and imp["p90_s"] == 600 and imp["tool_calls_per_session"] == pytest.approx(1.5)
    assert by["lead"]["questions"] == 1 and d["total"]["questions"] == 1
    an = by["analyst"]
    assert an["sessions"] == 2 and an["running"] == 1 and an["usd"] == 0 and an["usd_per_session"] is None and an["tokens"] == 12000
    prov = {r["key"]: r for r in d["by_provider"]}
    assert prov["codex"]["sessions"] == 2 and prov["claude"]["sessions"] == 4
    models = {r["key"]: r for r in d["by_model"]}
    assert models["codex:gpt-5"]["model"] == "gpt-5" and models["claude:"]["provider"] == "claude"
    tools = {t["tool"]: t for t in d["tools"]}
    assert tools["Bash"]["calls"] == 6 and tools["Bash"]["errors"] == 1
    assert d["slowest"][0]["duration_s"] == 600 and d["slowest"][0]["run_title"] == "Run TDD-1"
    assert d["most_expensive"][0]["usd"] == 1.5
    assert sum(x["sessions"] for x in d["daily"]) == 6


def test_tool_errors_are_named_from_the_call(runs):
    d = stats.agents_stats(runs, NOW - timedelta(days=7), NOW)
    assert len(d["tool_errors"]) == 1
    e = d["tool_errors"][0]
    assert e["tool"] == "Bash" and e["role"] == "implementer" and e["run_id"] == "TDD-1" and "boom" in e["text"] and e["session"] == 1


def test_role_detail(runs):
    r = stats.role_detail(runs, "implementer", NOW - timedelta(days=7), NOW)
    assert r["stats"]["sessions"] == 2 and len(r["sessions"]) == 2 and r["sessions"][0]["item"] == "T2"
    assert r["tool_errors"][0]["tool"] == "Bash" and sum(d["failed"] for d in r["daily"]) == 1


def test_timeline_lanes_and_parallel_rows(runs):
    t = stats.timeline(runs, "TDD-1", NOW)
    assert [ln["id"] for ln in t["lanes"]] == ["lead", "implementer", "reviewer", "checks"]
    lanes = {ln["id"]: ln for ln in t["lanes"]}
    assert lanes["implementer"]["rows"] == 2 and lanes["lead"]["rows"] == 1
    imp = sorted((b for b in t["bars"] if b["lane"] == "implementer"), key=lambda b: b["start"])
    assert [b["row"] for b in imp] == [0, 1] and [b["status"] for b in imp] == ["passed", "failed"]
    gate = next(b for b in t["bars"] if b["kind"] == "gate")
    assert gate["status"] == "failed" and gate["duration_s"] == 20 and gate["step_label"] == "Check: implement_gates" and "regression" in gate["reason"]
    assert t["marks"][0]["kind"] == "question"
    # The folder read is authoritative even though run_dir inside points elsewhere.
    assert stats.timeline(runs, "nope", NOW) is None


def test_live_sessions(runs):
    lv = stats.live(runs, "CODEX-1", NOW)
    assert lv["active"] and len(lv["sessions"]) == 1
    s = lv["sessions"][0]
    assert s["role"] == "analyst" and s["elapsed_s"] == 1200 and [x["tool"] for x in s["recent"]] == ["Write", "Bash", "Bash"]
    assert s["recent"][1]["text"] == "Bash: run 1"  # the leading cd is dropped
    assert stats.live(runs, "TDD-1", NOW)["sessions"] == []
    assert [r["run_id"] for r in stats.live_all(runs, NOW)["runs"]] == ["CODEX-1"]


def test_digest_is_cached_until_the_file_changes(runs):
    st = stats.run_state(runs, "TDD-1")
    a = stats.digest(st["_dir"], "TDD-1")
    assert stats.digest(st["_dir"], "TDD-1") is a
    with (runs / "TDD-1" / "events.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "agent.started", "ts": iso(NOW), "run_id": "TDD-1", "phase_id": "report", "agent_id": "lead", "data": {"provider": "claude"}}) + "\n")
    assert len(stats.digest(st["_dir"], "TDD-1")["sessions"]) == len(a["sessions"]) + 1


# ---------------------------------------------------------------------------
# Budgets
# ---------------------------------------------------------------------------


def _settings(root: Path, **kw) -> None:
    base = {"timezone": "UTC", "retention_days": 45, "slack_webhook_url": "https://hooks.example/x", "budget_action": "pause"}
    (root / "settings.json").write_text(json.dumps({**base, **kw}), encoding="utf-8")


def _spend_run(root: Path, run_id: str, points: list[tuple[datetime, float]], **kw) -> Run:
    r = Run(root, run_id, cost=sum(u for _, u in points), **kw)
    for t, usd in points:
        r.ev("cost.sample", t, phase="implement", agent="lead", provider="claude", cost_usd=usd)
    return r


def test_forecast_math(tmp_path):
    root = tmp_path / "runs"
    root.mkdir()
    _settings(root, budget_week_usd=100, budget_day_usd=30)
    # Week starts Monday 2026-12-07 00:00 UTC; now is Thursday 12:00 (84 h in, 84 h left).
    pts = [(NOW - timedelta(hours=80), 20.0),  # this week (Monday 04:00), outside the 72 h window
           (NOW - timedelta(hours=48), 12.0), (NOW - timedelta(hours=10), 12.0), (NOW - timedelta(hours=2), 12.0)]
    _spend_run(root, "R1", pts).save()
    s = budgets.status(root, NOW)
    week = next(p for p in s["periods"] if p["scope"] == "week")
    day = next(p for p in s["periods"] if p["scope"] == "day")
    assert week["spent"] == 56 and week["remaining"] == 44 and day["spent"] == 24 and day["remaining"] == 6
    f = s["forecast"]
    assert f["rate_usd_per_hour"] == pytest.approx(0.5) and f["rate_window_h"] == 72
    assert f["projected_week_usd"] == pytest.approx(56 + 0.5 * 84)
    # 44 dollars left at 0.5/h: 88 hours, past the end of the week -> not reached this week.
    assert week["hit_at"] is None and not week["reached"]
    # Today: 6 left at 0.5/h = 12 h -> exactly midnight, the end of the day: not before it.
    assert day["hit_at"] is None
    # A lower weekly limit is reached on Saturday at this pace.
    _settings(root, budget_week_usd=80)
    s = budgets.status(root, NOW)
    week = next(p for p in s["periods"] if p["scope"] == "week")
    assert week["hit_at"] == iso(NOW + timedelta(hours=48)) and datetime.fromisoformat(week["hit_at"]).strftime("%A") == "Saturday"
    assert s["forecast"]["series"][0]["usd"] == 0 and s["forecast"]["series"][-1]["usd"] == 56
    assert s["forecast"]["projection"][-1]["t"] == iso(datetime(2026, 12, 14, tzinfo=timezone.utc))


def test_young_factory_rate_and_other_units(tmp_path):
    root = tmp_path / "runs"
    root.mkdir()
    _settings(root, budget_week_usd=50)
    _spend_run(root, "R1", [(NOW - timedelta(hours=4), 8.0)]).save()
    c = Run(root, "C1", process="explore")
    c.session("analyst", "explore", NOW - timedelta(hours=1), 3, provider="codex", tokens=5000).save()
    s = budgets.status(root, NOW)
    # Four hours old, but spend comes in bursts: spread over at least a day.
    assert s["forecast"]["rate_window_h"] == 24 and s["forecast"]["rate_usd_per_hour"] == pytest.approx(8 / 24, abs=1e-4)
    assert s["other_units"] == [{"provider": "codex", "tokens": 5000, "premium_requests": 0, "sessions": 1}]


def test_workflow_limits_status(tmp_path):
    root = tmp_path / "runs"
    root.mkdir()
    _settings(root, budget_workflows={"tdd": 5, "explore": 0})
    _spend_run(root, "OLD", [(NOW - timedelta(days=2), 6.0)], start=NOW - timedelta(days=2)).save()
    _spend_run(root, "NOW", [(NOW - timedelta(minutes=5), 3.0)], status="running", vars={"_budget_allow": {"workflow:tdd": 5}}).save()
    s = budgets.status(root, NOW)
    assert [w["workflow"] for w in s["workflows"]] == ["tdd"]
    w = s["workflows"][0]
    assert w["over"] == 1 and w["recent_runs"] == 1 and w["last"]["run_id"] == "OLD"
    assert w["active"] == [{"run_id": "NOW", "title": "Run NOW", "status": "running", "spent": 3.0, "ceiling": 10.0, "remaining": 7.0}]


def test_history_parsing(tmp_path):
    root = tmp_path / "runs"
    root.mkdir()
    r = _spend_run(root, "R1", [(NOW - timedelta(hours=3), 8.0)])
    r.ev("log", NOW - timedelta(hours=2), phase="implement", level="warn", message="spending this week is at $82.00, 80% of the $100.00 limit",
         budget_warning={"scope": "week", "label": "this week", "limit": 100, "ceiling": 100, "spent": 82, "pct": 80, "key": "week@100.0"})
    r.ev("log", NOW - timedelta(hours=1), phase="implement", level="warn", message="spending this run $12.00 is over the $10.00 limit")
    r.ev("log", NOW - timedelta(hours=1), phase="implement", level="info", message="unrelated budget talk")
    r.question("q-b1", NOW - timedelta(minutes=50), phase="_budget", by="factory", kind="approval", decision="approve", answered_by="ana",
               options=["run=10.0"], text="[budget] Spending this run has reached $10.00")
    r.save()
    Run(root, "R2", status="failed", error="spending limit reached: today $31.00 of $30.00").save()
    Run(root, "R3", status="failed", error="tests failed").save()
    h = budgets.history(root)
    kinds = [x["kind"] for x in h]
    assert sorted(kinds) == ["over", "pause", "stop", "warning"]
    pause = next(x for x in h if x["kind"] == "pause")
    assert pause["decision"] == "approve" and pause["answered_by"] == "ana" and pause["scope"] == "run" and pause["extra_usd"] == 10
    warn = next(x for x in h if x["kind"] == "warning")
    assert warn["scope"] == "week" and warn["pct"] == 80 and warn["run_id"] == "R1"
    assert next(x for x in h if x["kind"] == "stop")["run_id"] == "R2"


def test_run_burn(tmp_path):
    root = tmp_path / "runs"
    root.mkdir()
    _settings(root, budget_run_usd=10, budget_workflows={"tdd": 6})
    r = _spend_run(root, "R1", [(NOW - timedelta(hours=3), 4.0), (NOW - timedelta(hours=2), 3.0)], vars={"_budget_allow": {"workflow:tdd": 6}})
    r.ev("log", NOW - timedelta(hours=2, minutes=30), level="warn", message="spending this run of tdd is at $4.00",
         budget_warning={"scope": "workflow:tdd", "label": "this run of tdd", "limit": 6, "ceiling": 6, "spent": 4, "pct": 60, "key": "workflow:tdd@6.0"})
    r.question("q-b", NOW - timedelta(hours=2), phase="_budget", by="factory", kind="approval", decision="approve", options=["workflow:tdd=6.0"])
    r.save()
    b = budgets.run_burn(root, "R1")
    assert [p["usd"] for p in b["points"]] == [4.0, 7.0] and b["unit"] == "usd" and b["total_usd"] == 7
    assert {ln["scope"]: ln["ceiling"] for ln in b["limits"]} == {"run": 10, "workflow:tdd": 12}
    assert [m["kind"] for m in b["marks"]] == ["warning", "pause"]
    wf = next(ln for ln in b["limits"] if ln["scope"] == "workflow:tdd")
    assert [x["usd"] for x in wf["steps"]] == [6, 12] and wf["steps"][1]["t"] == iso(NOW - timedelta(hours=2) + timedelta(minutes=5))
    assert [x["usd"] for x in next(ln for ln in b["limits"] if ln["scope"] == "run")["steps"]] == [10]
    assert budgets.run_burn(root, "../x") is None


def test_inbox_notice_once_per_warning(tmp_path, monkeypatch):
    root = tmp_path / "runs"
    root.mkdir()
    _settings(root)
    Run(root, "R1").save()
    written = []
    fake = types.ModuleType("server.app")
    fake.db = types.SimpleNamespace(run=lambda rid: {"run_id": rid, "title": "Add search", "team_id": "software"}, upsert_inbox=written.append)
    monkeypatch.setitem(sys.modules, "server.app", fake)
    monkeypatch.setattr(budgets, "runs_root", lambda: root)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    n = bud.Notices(types.SimpleNamespace(data_dir=data_dir))

    def event(run_id: str, scope: str, ts: datetime, ceiling: float = 100):
        w = {"scope": scope, "label": "this week" if scope == "week" else "this run", "limit": ceiling, "ceiling": ceiling, "spent": ceiling * 0.8, "pct": 80, "key": f"{scope}@{ceiling}"}
        return types.SimpleNamespace(kind="log", run_id=run_id, parent_run_id=None, ts=iso(ts), data={"budget_warning": w})

    n.on_event(event("R1", "week", NOW))
    n.on_event(event("R2", "week", NOW + timedelta(hours=1)))  # the same week's warning from another run: once
    n.on_event(event("R1", "run", NOW, 10))
    n.on_event(event("R1", "run", NOW, 10))
    n.on_event(types.SimpleNamespace(kind="log", run_id="R1", parent_run_id=None, ts=iso(NOW), data={}))
    assert len(written) == 2
    week, run = written
    assert week["kind"] == "spend" and week["key"] == "budget:week:2026-12-07@100" and week["run_id"] == "R1" and week["who"] == "software"
    assert week["title"] == "Spending this week is at $80.00, 80% of the $100.00 limit" and "Add search" in week["body"]
    assert run["key"] == "budget:R1:run@10"
    # A restart remembers what was already said.
    n2 = bud.Notices(types.SimpleNamespace(data_dir=data_dir))
    n2.on_event(event("R1", "run", NOW, 10))
    assert len(written) == 2


def test_settings_save_preserves_other_fields(tmp_path, monkeypatch):
    root = tmp_path / "runs"
    root.mkdir()
    _settings(root, budget_week_usd=100)
    monkeypatch.delitem(sys.modules, "server.app", raising=False)
    out = bud.save(root, {"workflows": {"tdd": 25, "explore": 0}, "warn_pct": 70, "day_usd": "12.5"})
    assert out["workflows"] == {"tdd": 25} and out["warn_pct"] == 70 and out["day_usd"] == 12.5 and out["week_usd"] == 100
    saved = json.loads((root / "settings.json").read_text(encoding="utf-8"))
    assert saved["retention_days"] == 45 and saved["slack_webhook_url"] == "https://hooks.example/x" and saved["budget_workflows"] == {"tdd": 25}
    for bad in ({"warn_pct": 120}, {"day_usd": -1}, {"action": "explode"}, {"workflows": {"tdd": "lots"}}, {"colour": "red"}):
        with pytest.raises(ValueError):
            bud.validate(bad)


def test_modules_in_catalog():
    cat = Catalog.load()
    for mid in (OBS, BUD):
        m = cat.get(mid)
        assert m.spec.category == "ux" and "core" in m.spec.requires
        assert (m.dir / "ui" / "index.tsx").exists() and (m.dir / "engine" / "__init__.py").exists()


# ---------------------------------------------------------------------------
# Routes, through FastAPI in the kernel engine's environment
# ---------------------------------------------------------------------------

ROUTES = r"""
import json, sys, importlib.util, importlib.machinery
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from swarm.modules import ModuleContext

def load(mid):
    init = Path(sys.argv[1]) / mid / "engine" / "__init__.py"
    if "factory_modules" not in sys.modules:
        pkg = importlib.util.module_from_spec(importlib.machinery.ModuleSpec("factory_modules", None, is_package=True)); pkg.__path__ = []
        sys.modules["factory_modules"] = pkg
    name = "factory_modules." + mid.replace("-", "_")
    spec = importlib.util.spec_from_file_location(name, init, submodule_search_locations=[str(init.parent)])
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m); return m

app = FastAPI(); out = {}
for mid in ("ux-agent-observability", "ux-budgets"):
    ctx = ModuleContext(id=mid, dir=Path(sys.argv[1]) / mid, meta={})
    load(mid).register(ctx)
    for r in ctx.routers:
        app.include_router(r, prefix=f"/api/m/{mid}")
    out[mid + ":commands"] = [c.name for c in ctx.commands]
    out[mid + ":listeners"] = len(ctx.listeners)
c = TestClient(app)
def get(p):
    r = c.get(p); return {"code": r.status_code, "body": r.json()}
out["stats"] = get("/api/m/ux-agent-observability/stats?period=3650d")
out["bad_period"] = get("/api/m/ux-agent-observability/stats?period=forever")["code"]
out["role"] = get("/api/m/ux-agent-observability/roles/implementer?period=3650d")
out["timeline"] = get("/api/m/ux-agent-observability/runs/TDD-1/timeline")
out["timeline_404"] = get("/api/m/ux-agent-observability/runs/NOPE/timeline")["code"]
out["live"] = get("/api/m/ux-agent-observability/runs/CODEX-1/live")
out["live_all"] = get("/api/m/ux-agent-observability/live")
out["status"] = get("/api/m/ux-budgets/status")
out["history"] = get("/api/m/ux-budgets/history?days=3650")
out["burn"] = get("/api/m/ux-budgets/runs/TDD-1/burn")
r = c.put("/api/m/ux-budgets/limits", json={"workflows": {"tdd": 9}, "warn_pct": 75})
out["put"] = {"code": r.status_code, "body": r.json()}
out["put_bad"] = c.put("/api/m/ux-budgets/limits", json={"warn_pct": 300}).status_code
out["limits"] = get("/api/m/ux-budgets/limits")
print(json.dumps(out))
"""


def test_routes_through_fastapi(runs):
    factory = runs.parent
    _settings(runs, budget_week_usd=50)
    r = Run(runs, "BUDGET-1", status="completed", cost=2.0)
    r.ev("log", NOW - timedelta(hours=1), level="warn", message="spending this week is at $40.00",
         budget_warning={"scope": "week", "label": "this week", "limit": 50, "ceiling": 50, "spent": 40, "pct": 80, "key": "week@50.0"})
    r.question("q-b", NOW - timedelta(minutes=50), phase="_budget", by="factory", kind="approval", decision="reject", answered_by="you", options=["week=50.0"])
    r.save()
    env = {**os.environ, "FACTORY_ROOT": str(factory)}
    env.pop("SWARM_RUNS", None)
    proc = subprocess.run(["uv", "run", "--quiet", "--project", str(KERNEL), "--extra", "dev", "python", "-c", ROUTES, str(repo_root() / "modules")],
                          env=env, capture_output=True, text=True, encoding="utf-8", check=False, cwd=str(factory))
    assert proc.returncode == 0, proc.stderr[-3000:]
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["ux-agent-observability:commands"] == ["agents-stats"] and out["ux-budgets:commands"] == ["budgets"] and out["ux-budgets:listeners"] == 1
    assert out["stats"]["code"] == 200 and {r["key"] for r in out["stats"]["body"]["by_role"]} == {"lead", "implementer", "reviewer", "analyst"}
    assert out["bad_period"] == 422
    assert out["role"]["body"]["stats"]["sessions"] == 2
    assert [ln["id"] for ln in out["timeline"]["body"]["lanes"]] == ["lead", "implementer", "reviewer", "checks"] and out["timeline_404"] == 404
    assert out["live"]["body"]["active"] and out["live_all"]["code"] == 200
    assert out["status"]["code"] == 200 and out["status"]["body"]["limits"]["week_usd"] == 50
    kinds = sorted(h["kind"] for h in out["history"]["body"]["items"])
    assert kinds == ["pause", "warning"] and next(h for h in out["history"]["body"]["items"] if h["kind"] == "pause")["decision"] == "reject"
    assert out["burn"]["code"] == 200 and out["burn"]["body"]["total_usd"] == pytest.approx(3.5)
    assert out["put"]["code"] == 200 and out["put"]["body"]["workflows"] == {"tdd": 9} and out["put"]["body"]["warn_pct"] == 75 and out["put_bad"] == 422
    assert out["limits"]["body"]["week_usd"] == 50
    saved = json.loads((runs / "settings.json").read_text(encoding="utf-8"))
    assert saved["retention_days"] == 45 and saved["budget_workflows"] == {"tdd": 9}
