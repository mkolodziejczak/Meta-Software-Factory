"""The insight screens' own reads: what is running now, a feed of what happened, and saved tasks
with their schedules and outcomes. Mounted under /api/v by server/views.py.

    GET /api/v/insight/activity     live runs with their steps and latest actions, the queue, recent finishes
    GET /api/v/insight/feed         the latest notable events across runs (steps, checks, questions, runs)
    GET /api/v/insight/schedules    saved tasks (recipes) with schedule, next and last run; upcoming firings
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter

from swarm import factory as factory_mod
from swarm import insights

router = APIRouter(prefix="/insight")

FINISHED = ("completed", "failed", "cancelled")


def _views():
    from server import views  # noqa: PLC0415 — imported lazily: views imports this module at its end

    return views


# ---------------------------------------------------------------------------
# Activity
# ---------------------------------------------------------------------------

_spec_cache: dict[str, tuple[float, dict[str, Any] | None]] = {}


def _spec(run_dir: str | Path) -> dict[str, Any] | None:
    """The compiled workflow a run follows (its snapshot), cached by modification time."""
    f = Path(run_dir) / "harness.snapshot.yaml"
    try:
        m = f.stat().st_mtime
    except OSError:
        return None
    hit = _spec_cache.get(str(f))
    if hit and hit[0] == m:
        return hit[1]
    try:
        import yaml  # noqa: PLC0415

        from swarm.spec import HarnessSpec  # noqa: PLC0415

        # The snapshot is the authored form; validating compiles it into the steps that run.
        spec = HarnessSpec.model_validate(yaml.safe_load(f.read_text(encoding="utf-8"))).model_dump(mode="json", by_alias=True)
    except Exception:  # noqa: BLE001
        spec = None
    _spec_cache[str(f)] = (m, spec)
    return spec


def _summaries(run_id: str, n: int = 8) -> list[dict[str, Any]]:
    """Readable one-line actions written by the tool-summaries module, when it is installed."""
    f = factory_mod.root() / "runs" / "modules" / "ux-tool-summaries" / f"{run_id}.jsonl"
    if not f.exists():
        return []
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
    except OSError:
        return []
    out = []
    for ln in lines:
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


def actions(st: dict[str, Any], n: int = 6) -> list[dict[str, Any]]:
    """The latest things the run's agents did, newest last, in the most readable form there is."""
    ev = insights.run_events(st["run_dir"])
    commands = {t["ts"]: t.get("command") for t in ev.tool_uses if t.get("command")}

    def readable(s: dict[str, Any]) -> str:
        text = s.get("text") or ""
        # A shell summary cut off after the leading `cd <project>`: show the command itself.
        if text.startswith("Ran `cd ") and commands.get(s.get("ts")):
            return f"Ran `{commands[s['ts']][:160]}`"
        return text

    rows = [{"ts": s.get("ts"), "agent": s.get("agent"), "step": s.get("phase"), "text": readable(s)} for s in _summaries(st["run_id"], n)]
    if rows:
        return rows[-n:]
    return [{"ts": t["ts"], "agent": t["agent"], "step": t["phase"],
             "text": f"Ran `{t['command'][:160]}`" if t.get("command") else (t["message"] or t["tool"] or "")} for t in ev.tool_uses[-n:]]


def _top_steps(st: dict[str, Any]) -> list[dict[str, Any]]:
    steps = insights.run_steps(st, _spec(st["run_dir"]))
    return [{k: s.get(k) for k in ("id", "label", "type", "status", "depth", "agent", "started_at", "attempts")} | {"gates": [{"passed": g["passed"], "reason": g["reason"]} for g in s.get("gates") or []]}
            for s in steps]


@router.get("/activity")
def activity(recent: int = 5) -> dict[str, Any]:
    v = _views()
    app = v._app()  # noqa: SLF001
    snap = app.scheduler.snapshot()
    states = [s for s in insights.iter_states(v._root()) if not insights.is_chat(s)]  # noqa: SLF001
    by_id = {s["run_id"]: s for s in states}
    live = []
    for st in states:
        if st.get("status") not in v.ACTIVE or st.get("status") == "pending" and st["run_id"] in snap["queued"]:
            continue
        item = v._work_item(st)  # noqa: SLF001
        steps = _top_steps(st)
        current = next((s for s in steps if s["status"] == "running"), None)
        ev = insights.run_events(st["run_dir"])
        live.append({**item, "steps": steps, "current_step": (current or {}).get("label") or st.get("current_phase"),
                     "current_step_started_at": (current or {}).get("started_at"), "last_event_at": ev.last_ts, "actions": actions(st),
                     "paused_on": st.get("paused_on")})
    queued = []
    for rid in snap["queued"]:
        st = by_id.get(rid)
        queued.append(v._work_item(st) if st else {"run_id": rid, "title": rid, "status": "pending"})  # noqa: SLF001
    finished = []
    for st in states:
        if st.get("status") in FINISHED and not st.get("parent_run_id"):
            finished.append(v._work_item(st))  # noqa: SLF001
        if len(finished) >= recent:
            break
    return {"live": live, "queue": {"max_concurrent": snap["max_concurrent"], "active": len(snap["active"]), "queued": queued},
            "recent": finished, "now": datetime.now(timezone.utc).isoformat()}


# ---------------------------------------------------------------------------
# Feed
# ---------------------------------------------------------------------------

NOTABLE = ("run.started", "run.resumed", "run.finished", "run.failed", "run.cancelled", "run.paused", "phase.started", "phase.finished",
           "phase.failed", "gate.verdict", "question.asked", "question.answered", "ratelimit.wait")
_NOTABLE_KEYS = tuple(f'"kind":"{k}"' for k in NOTABLE) + tuple(f'"kind": "{k}"' for k in NOTABLE)
_feed_cache: dict[str, tuple[float, int, list[dict[str, Any]]]] = {}


def _notable(run_dir: str | Path, keep: int = 60) -> list[dict[str, Any]]:
    f = Path(run_dir) / "events.jsonl"
    try:
        st = f.stat()
    except OSError:
        return []
    hit = _feed_cache.get(str(f))
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    out: list[dict[str, Any]] = []
    try:
        with f.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not any(k in line for k in _NOTABLE_KEYS):
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("kind") not in NOTABLE or e.get("level") == "debug":
                    continue
                d = e.get("data") or {}
                out.append({k: e.get(k) for k in ("id", "ts", "seq", "kind", "run_id", "level", "phase_id", "agent_id", "message", "item", "round")}
                           | {"data": {k: d[k] for k in ("passed", "reason", "type", "kind", "status") if k in d}})
                if len(out) > keep * 2:
                    out = out[-keep:]
    except OSError:
        return []
    out = out[-keep:]
    _feed_cache[str(f)] = (st.st_mtime, st.st_size, out)
    return out


@router.get("/feed")
def feed(hours: int = 72, limit: int = 120) -> dict[str, Any]:
    """The latest notable events of runs touched in the last ``hours`` (newest first), so the live
    feed has history before the first live event arrives."""
    v = _views()
    since = datetime.now(timezone.utc) - timedelta(hours=max(1, min(hours, 24 * 30)))
    events: list[dict[str, Any]] = []
    titles: dict[str, str] = {}
    for st in insights.iter_states(v._root()):  # noqa: SLF001
        if insights.is_chat(st):
            continue
        last = insights.parse_ts(st.get("finished_at")) or insights.parse_ts(st.get("started_at")) or insights.parse_ts(st.get("created_at"))
        if st.get("status") not in v.ACTIVE and (last is None or last < since):
            continue
        titles[st["run_id"]] = insights.run_title(st)
        events.extend(e for e in _notable(st["run_dir"]) if (insights.parse_ts(e.get("ts")) or since) >= since)
    events.sort(key=lambda e: e.get("ts") or "", reverse=True)
    return {"events": events[: max(1, min(limit, 500))], "titles": titles}


# ---------------------------------------------------------------------------
# Schedules and saved tasks
# ---------------------------------------------------------------------------


@router.get("/schedules")
def schedules(days: int = 7) -> dict[str, Any]:
    """Every saved task (with or without a schedule), what happened last time and what comes next.
    ``feature`` says whether this factory has schedules at all, ``enabled`` whether they are on."""
    v = _views()
    app = v._app()  # noqa: SLF001
    feature = factory_mod.has("schedules")
    state = app._schedules_state()  # noqa: SLF001
    runs: dict[str, list[dict[str, Any]]] = {}
    history = []
    for st in v._work_states():  # noqa: SLF001
        rid = (st.get("inputs") or {}).get("_recipe")
        if not rid:
            continue
        item = {**v._work_item(st), "recipe": rid, "trigger": (st.get("inputs") or {}).get("_trigger")}  # noqa: SLF001
        runs.setdefault(str(rid), []).append(item)
        if len(history) < 60:
            history.append(item)
    recipes = []
    for r in app.recipes_lib.list():
        d = app._recipe_json(r)  # noqa: SLF001
        mine = runs.get(r.id, [])
        d["last_run"] = mine[0] if mine else None
        d["run_count"] = len(mine)
        s = state.get(r.id) or {}
        d["schedule_state"] = {k: s.get(k) for k in ("last_fired", "last_decision", "error", "pending", "last_run_id") if s.get(k)}
        recipes.append(d)
    upcoming = v.upcoming(days) if feature else []
    return {"feature": feature, "enabled": feature and app.settings.schedules_enabled, "setting": app.settings.schedules_enabled,
            "timezone": app.settings.timezone, "recipes": recipes, "upcoming": upcoming, "history": history,
            "week": agenda(app.recipes_lib.list(), app.settings.timezone, days=max(1, min(days, 31))) if feature else [],
            "now": datetime.now(timezone.utc).isoformat()}


def agenda(recipes: list[Any], tz_name: str, *, days: int = 7, now: datetime | None = None, cap: int = 5000) -> list[dict[str, Any]]:
    """Firings of the next ``days`` calendar days (factory timezone), one entry per task and day:
    how many times it starts, the first and last time, and the first few times."""
    from swarm import schedule as schedule_mod  # noqa: PLC0415

    zone = schedule_mod._tz(tz_name)  # noqa: SLF001
    now = now or datetime.now(timezone.utc)
    start = now.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    keys = [(start + timedelta(days=i)).date().isoformat() for i in range(days)]
    horizon = (start + timedelta(days=days)).astimezone(timezone.utc)
    out: dict[str, dict[str, dict[str, Any]]] = {k: {} for k in keys}
    for r in recipes:
        if not r.schedule.strip() or not r.schedule_enabled or not schedule_mod.valid(r.schedule):
            continue
        at, n = now, 0
        while n < cap:
            nxt = schedule_mod.next_fire(r.schedule, at, tz_name)
            if nxt is None or nxt >= horizon:
                break
            day = nxt.astimezone(zone).date().isoformat()
            e = out.setdefault(day, {}).setdefault(r.id, {"recipe": r.id, "name": r.name, "icon": r.icon, "count": 0, "first": nxt.isoformat(), "last": None, "times": []})
            e["count"] += 1
            e["last"] = nxt.isoformat()
            if len(e["times"]) < 3:
                e["times"].append(nxt.isoformat())
            at, n = nxt + timedelta(seconds=1), n + 1
    return [{"day": k, "items": sorted(out[k].values(), key=lambda e: e["first"])} for k in keys]
