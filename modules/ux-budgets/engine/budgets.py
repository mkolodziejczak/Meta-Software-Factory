"""Budget status, forecast, history and per-run burn, computed from the run folders (stdlib only,
plus the kernel's ``swarm.budget`` for the limits and period boundaries).

Only dollars count toward the limits: Claude Code and Pi report dollars; Codex reports tokens and
Copilot premium requests, which are shown in their own unit and never converted.

- *Status*: today, this week, each run and each workflow's per-run limit against what was spent,
  with what remains.
- *Forecast*: this week's dollars projected to the end of the week from the burn rate of the last
  72 hours (or since the first spend when the factory is younger, but at least
  a day: work comes in bursts), and when the week's limit is
  reached at that pace.
- *History*: warnings (log events carrying ``budget_warning``), pauses (approval questions in the
  ``_budget`` step, with the decision, who answered and when), stops (runs that failed at a
  spending limit) and over-limit alerts.
- *Burn*: one run's cumulative cost over time, against its run and workflow limits (with
  approved extensions), with the moments it warned, paused and stopped.
"""

from __future__ import annotations

import json
import re
import statistics
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

PHASE = "_budget"
ACTIVE = ("running", "pending", "paused", "waiting_rate_limit")
RATE_WINDOW_H = 72.0
RATE_MIN_H = 24.0  # a factory younger than this still spreads its spend over a day: work comes in bursts
_KIND = re.compile(r'"kind":\s*"([a-z_.]+)"')
_lock = threading.Lock()
_cache: dict[str, tuple[float, int, dict[str, Any]]] = {}
_state_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def parse_ts(ts: Any) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def runs_root() -> Path:
    import os  # noqa: PLC0415

    from swarm import factory  # noqa: PLC0415

    return Path(os.getenv("SWARM_RUNS", factory.root() / "runs"))


def load_settings(root: Path) -> dict[str, Any]:
    try:
        return json.loads((root / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def limits(root: Path) -> Any:
    from swarm import budget  # noqa: PLC0415

    return budget.load_limits(root)


def _tz(name: str):  # noqa: ANN202
    try:
        from zoneinfo import ZoneInfo  # noqa: PLC0415

        return ZoneInfo(name)
    except Exception:  # noqa: BLE001
        return timezone.utc


def period_starts(tz_name: str, now: datetime) -> tuple[datetime, datetime]:
    tz = _tz(tz_name)
    local = now.astimezone(tz)
    day = local.replace(hour=0, minute=0, second=0, microsecond=0)
    week = day - timedelta(days=day.weekday())
    return day.astimezone(timezone.utc), week.astimezone(timezone.utc)


def workflow_of(st: dict[str, Any]) -> str:
    """The workflow a run follows, as the budget limits name it (swarm/budget.py)."""
    if st.get("process_id"):
        return str(st["process_id"])
    hid = str(st.get("harness_id") or "")
    return hid.split("__", 1)[1] if "__" in hid else hid


def run_title(st: dict[str, Any]) -> str:
    if st.get("title"):
        return str(st["title"])
    task = (st.get("inputs") or {}).get("task")
    if isinstance(task, list):
        task = ", ".join(str(t) for t in task)
    first = str(task or "").strip().splitlines()[0] if str(task or "").strip() else ""
    return (first[:90] + ("…" if len(first) > 90 else "")) if first else str(st.get("run_id") or "?")


def iter_runs(root: Path) -> list[dict[str, Any]]:
    out = []
    if not root.is_dir():
        return out
    for d in root.iterdir():
        f = d / "run_state.json"
        if not d.is_dir() or d.name.startswith("ASSIST-") or not f.exists():
            continue
        try:
            m = f.stat().st_mtime
        except OSError:
            continue
        with _lock:
            hit = _state_cache.get(str(f))
        if hit and hit[0] == m:
            out.append(hit[1])
            continue
        try:
            st = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        st = {**st, "run_id": st.get("run_id") or d.name, "_dir": str(d)}
        with _lock:
            _state_cache[str(f)] = (m, st)
        out.append(st)
    out.sort(key=lambda s: s.get("created_at") or "", reverse=True)
    return out


def run_state(root: Path, run_id: str) -> dict[str, Any] | None:
    if not run_id or "/" in run_id or "\\" in run_id or run_id.startswith("."):
        return None
    f = root / run_id / "run_state.json"
    try:
        st = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return {**st, "run_id": st.get("run_id") or run_id, "_dir": str(root / run_id)}


def run_events(run_dir: str | Path, run_id: str) -> dict[str, Any]:
    """Cost samples (each with its unit) and budget log events of one run, cached per file version."""
    f = Path(run_dir) / "events.jsonl"
    try:
        stt = f.stat()
    except OSError:
        return {"costs": [], "warnings": [], "alerts": []}
    with _lock:
        hit = _cache.get(str(f))
    if hit and hit[0] == stt.st_mtime and hit[1] == stt.st_size:
        return hit[2]
    costs: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    alerts: list[dict[str, Any]] = []
    try:
        with f.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = _KIND.search(line[:400]) or _KIND.search(line)
                if not m or m.group(1) not in ("cost.sample", "agent.finished", "log"):
                    continue
                if m.group(1) == "log" and "budget" not in line and "spending" not in line:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("run_id") and e.get("run_id") != run_id:
                    continue
                d = e.get("data") or {}
                kind = e.get("kind")
                if kind == "cost.sample":
                    costs.append({"ts": e.get("ts"), "provider": d.get("provider") or "unknown", "usd": float(d.get("cost_usd") or 0),
                                  "tokens": int(d.get("input_tokens") or 0) + int(d.get("output_tokens") or 0) + int(d.get("cache_read_tokens") or 0) + int(d.get("cache_creation_tokens") or 0),
                                  "premium": int(d.get("premium_requests") or 0)})
                elif kind == "agent.finished":
                    if d.get("premium_requests"):  # Copilot reports premium requests at the end of a session
                        costs.append({"ts": e.get("ts"), "provider": d.get("provider") or "copilot", "usd": 0.0, "tokens": 0, "premium": int(d["premium_requests"])})
                elif kind == "log":
                    w = d.get("budget_warning")
                    msg = str(e.get("message") or "")
                    if isinstance(w, dict):
                        warnings.append({"ts": e.get("ts"), "message": msg, **{k: w.get(k) for k in ("scope", "label", "limit", "ceiling", "spent", "pct", "key")}})
                    elif e.get("level") == "warn" and re.match(r"^spending .+ is over the \$[\d.]+ limit", msg):
                        alerts.append({"ts": e.get("ts"), "message": msg})
    except OSError:
        pass
    out = {"costs": costs, "warnings": warnings, "alerts": alerts}
    with _lock:
        _cache[str(f)] = (stt.st_mtime, stt.st_size, out)
    return out


def budget_questions(run_dir: str | Path) -> list[dict[str, Any]]:
    qdir = Path(run_dir) / "questions"
    out = []
    if not qdir.is_dir():
        return out
    for p in sorted(qdir.glob("*.json")):
        try:
            q = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if q.get("phase_id") == PHASE:
            out.append(q)
    return out


# ---------------------------------------------------------------------------
# Status and forecast
# ---------------------------------------------------------------------------


def _limits_dict(lim: Any) -> dict[str, Any]:
    return {"run_usd": lim.run_usd, "day_usd": lim.day_usd, "week_usd": lim.week_usd, "action": lim.action, "warn_pct": lim.warn_pct,
            "workflows": dict(lim.workflows or {}), "timezone": lim.timezone, "any": lim.any}


def _all_costs(root: Path) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    out = []
    for st in iter_runs(root):
        for c in run_events(st["_dir"], st["run_id"])["costs"]:
            out.append((c, st))
    return out


def _run_usd(st: dict[str, Any]) -> float:
    return float(st.get("total_cost_usd") or 0)


def _reach(spent: float, limit: float, rate_h: float, now: datetime, horizon: datetime) -> dict[str, Any]:
    """When a limit is reached at this pace (None when not before the horizon)."""
    if not limit:
        return {"reached": False, "hit_at": None}
    if spent >= limit:
        return {"reached": True, "hit_at": None}
    if rate_h <= 0:
        return {"reached": False, "hit_at": None}
    at = now + timedelta(hours=(limit - spent) / rate_h)
    return {"reached": False, "hit_at": at.isoformat() if at < horizon else None}


def status(root: Path, now: datetime | None = None) -> dict[str, Any]:
    """Every limit against its spend, the week's forecast and the series for its chart."""
    now = now or datetime.now(timezone.utc)
    lim = limits(root)
    day_start, week_start = period_starts(lim.timezone, now)
    day_end, week_end = day_start + timedelta(days=1), week_start + timedelta(days=7)
    costs = _all_costs(root)
    today = week = window = 0.0
    first: datetime | None = None
    other: dict[str, dict[str, int]] = {}
    week_points: list[tuple[datetime, float]] = []
    for c, _st in costs:
        t = parse_ts(c["ts"])
        if t is None or t > now:
            continue
        if c["usd"] > 0:
            first = t if first is None or t < first else first
            if t >= now - timedelta(hours=RATE_WINDOW_H):
                window += c["usd"]
            if t >= week_start:
                week += c["usd"]
                week_points.append((t, c["usd"]))
            if t >= day_start:
                today += c["usd"]
        elif t >= week_start and (c["tokens"] or c["premium"]):
            o = other.setdefault(c["provider"], {"tokens": 0, "premium_requests": 0, "sessions": 0})
            o["tokens"] += c["tokens"]
            o["premium_requests"] += c["premium"]
            o["sessions"] += 1
    span_h = RATE_WINDOW_H
    if first is not None and first > now - timedelta(hours=RATE_WINDOW_H):
        span_h = max(RATE_MIN_H, (now - first).total_seconds() / 3600)
    rate_h = window / span_h if window > 0 else 0.0
    hours_left_week = max(0.0, (week_end - now).total_seconds() / 3600)
    hours_left_day = max(0.0, (day_end - now).total_seconds() / 3600)
    projected_week = week + rate_h * hours_left_week
    projected_day = today + rate_h * hours_left_day

    out_limits: list[dict[str, Any]] = []
    out_limits.append({"scope": "day", "label": "Today", "limit": lim.day_usd, "spent": round(today, 4),
                       "remaining": round(max(0.0, lim.day_usd - today), 4) if lim.day_usd else None,
                       "projected": round(projected_day, 4), "period_end": day_end.isoformat(), **_reach(today, lim.day_usd, rate_h, now, day_end)})
    out_limits.append({"scope": "week", "label": "This week", "limit": lim.week_usd, "spent": round(week, 4),
                       "remaining": round(max(0.0, lim.week_usd - week), 4) if lim.week_usd else None,
                       "projected": round(projected_week, 4), "period_end": week_end.isoformat(), **_reach(week, lim.week_usd, rate_h, now, week_end)})

    # Per-run limits: the general one and each workflow's, against the runs going on now and lately.
    states = iter_runs(root)
    recent_cut = now - timedelta(days=30)
    allow_of = lambda st: dict((st.get("vars") or {}).get("_budget_allow") or {})  # noqa: E731

    def runs_for(wf: str | None, scope: str, limit: float) -> dict[str, Any]:
        mine = [s for s in states if (wf is None or workflow_of(s) == wf) and not (s.get("inputs") or {}).get("_chat")]
        active = []
        for s in mine:
            if s.get("status") in ACTIVE:
                ceiling = limit + float(allow_of(s).get(scope, 0) or 0)
                active.append({"run_id": s["run_id"], "title": run_title(s), "status": s.get("status"), "spent": round(_run_usd(s), 4), "ceiling": ceiling,
                               "remaining": round(max(0.0, ceiling - _run_usd(s)), 4)})
        recent = [s for s in mine if (parse_ts(s.get("created_at")) or now) >= recent_cut and s.get("status") not in ACTIVE and _run_usd(s) > 0]
        costs_ = sorted(_run_usd(s) for s in recent)
        last = recent[0] if recent else None
        return {"active": active, "recent_runs": len(recent), "median_run_usd": round(statistics.median(costs_), 4) if costs_ else None,
                "max_run_usd": costs_[-1] if costs_ else None, "over": sum(1 for c in costs_ if limit and c >= limit),
                "last": {"run_id": last["run_id"], "title": run_title(last), "spent": round(_run_usd(last), 4), "at": last.get("created_at")} if last else None}

    run_limit = {"scope": "run", "label": "Each run", "limit": lim.run_usd, **runs_for(None, "run", lim.run_usd)} if lim.run_usd else None
    wf_limits = [{"scope": f"workflow:{wf}", "workflow": wf, "limit": v, **runs_for(wf, f"workflow:{wf}", v)}
                 for wf, v in sorted((lim.workflows or {}).items()) if v]

    # The forecast chart: cumulative dollars this week, hour by hour up to now, then the projection.
    week_points.sort()
    series = []
    cum = 0.0
    i = 0
    h = week_start
    while h <= now and len(series) < 24 * 7 + 1:
        while i < len(week_points) and week_points[i][0] <= h:
            cum += week_points[i][1]
            i += 1
        series.append({"t": h.isoformat(), "usd": round(cum, 4)})
        h += timedelta(hours=1)
    series.append({"t": now.isoformat(), "usd": round(week, 4)})
    projection = [{"t": now.isoformat(), "usd": round(week, 4)}, {"t": week_end.isoformat(), "usd": round(projected_week, 4)}] if rate_h > 0 else []
    return {
        "now": now.isoformat(), "limits": _limits_dict(lim), "any_limit": lim.any,
        "periods": out_limits, "run": run_limit, "workflows": wf_limits,
        "forecast": {"rate_usd_per_hour": round(rate_h, 4), "rate_window_h": round(span_h, 1), "rate_window_usd": round(window, 4),
                     "week_start": week_start.isoformat(), "week_end": week_end.isoformat(), "day_start": day_start.isoformat(),
                     "projected_week_usd": round(projected_week, 4), "projected_day_usd": round(projected_day, 4),
                     "series": series, "projection": projection},
        "other_units": [{"provider": p, **v} for p, v in sorted(other.items())],
    }


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------


def history(root: Path, since: datetime | None = None, limit: int = 200) -> list[dict[str, Any]]:
    """Every budget moment, newest first: warnings, pauses (with the decision), stops, alerts."""
    out: list[dict[str, Any]] = []
    for st in iter_runs(root):
        base = {"run_id": st["run_id"], "title": run_title(st), "workflow": workflow_of(st), "run_status": st.get("status")}
        ev = run_events(st["_dir"], st["run_id"])
        for w in ev["warnings"]:
            out.append({**base, "kind": "warning", "ts": w["ts"], "scope": w.get("scope"), "label": w.get("label"), "spent": w.get("spent"),
                        "ceiling": w.get("ceiling"), "pct": w.get("pct"), "text": w.get("message")})
        for a in ev["alerts"]:
            out.append({**base, "kind": "over", "ts": a["ts"], "text": a["message"]})
        for q in budget_questions(st["_dir"]):
            scope, _, amount = (q.get("options") or [""])[-1].partition("=")
            decision = q.get("decision") or ""
            if not decision and q.get("status") == "answered":
                ans = str(q.get("answer") or "").strip().lower()
                decision = "reject" if ans in ("no", "stop", "reject") else "approve"
            out.append({**base, "kind": "pause", "ts": q.get("asked_at"), "question_id": q.get("id"), "status": q.get("status"), "decision": decision,
                        "answered_by": q.get("answered_by") or "", "answered_at": q.get("answered_at"), "scope": scope or None,
                        "extra_usd": float(amount) if re.fullmatch(r"[\d.]+", amount or "") else None, "text": q.get("text") or ""})
        err = str(st.get("error") or "")
        if st.get("status") == "failed" and ("spending limit" in err):
            out.append({**base, "kind": "stop", "ts": st.get("finished_at") or st.get("created_at"), "text": err})
    if since is not None:
        out = [h for h in out if (parse_ts(h["ts"]) or since) >= since]
    out.sort(key=lambda h: h["ts"] or "", reverse=True)
    return out[:limit]


# ---------------------------------------------------------------------------
# One run's burn
# ---------------------------------------------------------------------------


def run_burn(root: Path, run_id: str) -> dict[str, Any] | None:
    st = run_state(root, run_id)
    if st is None:
        return None
    lim = limits(root)
    ev = run_events(st["_dir"], run_id)
    pts = []
    usd = tokens = premium = 0
    for c in sorted(ev["costs"], key=lambda c: c["ts"] or ""):
        usd += c["usd"]
        tokens += c["tokens"]
        premium += c["premium"]
        pts.append({"t": c["ts"], "usd": round(usd, 4), "tokens": tokens, "premium_requests": premium, "provider": c["provider"]})
    wf = workflow_of(st)
    allow = dict((st.get("vars") or {}).get("_budget_allow") or {})
    lines = []
    if lim.run_usd:
        lines.append({"scope": "run", "label": "Run limit", "limit": lim.run_usd, "ceiling": lim.run_usd + float(allow.get("run", 0) or 0)})
    wf_limit = float((lim.workflows or {}).get(wf) or 0)
    if wf_limit:
        lines.append({"scope": f"workflow:{wf}", "label": f"Limit for {wf}", "limit": wf_limit, "ceiling": wf_limit + float(allow.get(f"workflow:{wf}", 0) or 0)})
    # When the person approved more at a pause, the ceiling rose from then on: each line's steps.
    raises: list[tuple[str, str, float]] = []
    for q in budget_questions(st["_dir"]):
        scope, _, amount = (q.get("options") or [""])[-1].partition("=")
        if q.get("status") == "answered" and q.get("decision", "approve") != "reject" and re.fullmatch(r"[\d.]+", amount or ""):
            raises.append((q.get("answered_at") or q.get("asked_at") or "", scope, float(amount)))
    raises.sort()
    start = st.get("started_at") or st.get("created_at")
    for ln in lines:
        level = ln["limit"]
        ln["steps"] = [{"t": start, "usd": level}]
        for at, scope, amount in raises:
            if scope == ln["scope"]:
                level += amount
                ln["steps"].append({"t": at, "usd": round(level, 4)})
    marks = [{"kind": "warning", "ts": w["ts"], "text": w["message"], "spent": w.get("spent"), "scope": w.get("scope")} for w in ev["warnings"]]
    marks += [{"kind": "over", "ts": a["ts"], "text": a["message"]} for a in ev["alerts"]]
    for q in budget_questions(st["_dir"]):
        marks.append({"kind": "pause", "ts": q.get("asked_at"), "text": q.get("text") or "", "status": q.get("status"), "decision": q.get("decision") or "",
                      "answered_by": q.get("answered_by") or "", "answered_at": q.get("answered_at")})
    err = str(st.get("error") or "")
    if st.get("status") == "failed" and "spending limit" in err:
        marks.append({"kind": "stop", "ts": st.get("finished_at"), "text": err})
    marks = [m for m in marks if m["ts"]]
    marks.sort(key=lambda m: m["ts"])
    unit = "usd" if usd > 0 else "premium_requests" if premium else "tokens" if tokens else "usd"
    return {
        "run_id": run_id, "title": run_title(st), "status": st.get("status"), "workflow": wf, "unit": unit,
        "start": st.get("started_at") or st.get("created_at"), "end": st.get("finished_at"), "now": datetime.now(timezone.utc).isoformat(),
        "total_usd": round(usd, 4), "total_tokens": tokens, "total_premium_requests": premium,
        "points": pts, "limits": lines, "extensions": allow, "marks": marks, "action": lim.action, "warn_pct": lim.warn_pct,
    }


# ---------------------------------------------------------------------------
# Inbox notice for a warning
# ---------------------------------------------------------------------------


def notice_key(run_id: str, w: dict[str, Any], tz_name: str, at: datetime) -> str:
    """One notice per warning: per run for run and workflow limits; per period for today and this
    week (every run that crosses the share warns, but the person needs to hear it once)."""
    scope = str(w.get("scope") or "")
    ceiling = w.get("ceiling")
    day_start, week_start = period_starts(tz_name, at)
    if scope == "day":
        return f"budget:day:{day_start.astimezone(_tz(tz_name)).date().isoformat()}@{ceiling}"
    if scope == "week":
        return f"budget:week:{week_start.astimezone(_tz(tz_name)).date().isoformat()}@{ceiling}"
    return f"budget:{run_id}:{w.get('key') or f'{scope}@{ceiling}'}"


def notice(run_id: str, title: str, w: dict[str, Any]) -> dict[str, str]:
    spent = float(w.get("spent") or 0)
    ceiling = float(w.get("ceiling") or 0)
    label = str(w.get("label") or w.get("scope") or "")
    pct = w.get("pct")
    head = f"Spending {label} is at ${spent:.2f}, {pct}% of the ${ceiling:.2f} limit" if pct is not None else f"Spending {label} is at ${spent:.2f} of the ${ceiling:.2f} limit"
    body = (f"{head}. Nothing has stopped yet; at the limit the factory does what the budget settings say "
            f"(pause and ask, stop, or only alert). Raised by “{title}”. See Budgets for the forecast and to change the limits.")
    return {"title": head, "body": body}
