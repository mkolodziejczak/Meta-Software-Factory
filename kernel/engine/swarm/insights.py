"""Numbers about the factory's work, computed from the run folders.

The run folders are the source of truth (runs started from the CLI never touch the server's
database), so everything here reads ``runs/<id>/run_state.json``, ``events.jsonl``,
``gates/*/outcome.json`` and ``questions/*.json``, cached by file modification time.

Cost units differ per coding agent: Claude Code and Pi report dollars, Codex reports tokens,
Copilot CLI counts premium requests. Spend keeps all three, per coding agent, and never turns
tokens into invented dollars.
"""

from __future__ import annotations

import json
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

_lock = threading.Lock()
_state_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_events_cache: dict[str, tuple[float, int, "RunEvents"]] = {}

EXCLUDED_PREFIXES = ("ASSIST-",)


def parse_ts(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def runs_root() -> Path:
    import os  # noqa: PLC0415

    from swarm import factory  # noqa: PLC0415

    return Path(os.getenv("SWARM_RUNS", factory.root() / "runs"))


def iter_states(root: Path | None = None) -> Iterator[dict[str, Any]]:
    """Every run's state (newest first), skipping the studio assistant's internal runs."""
    root = root or runs_root()
    if not root.is_dir():
        return
    items: list[dict[str, Any]] = []
    for d in root.iterdir():
        f = d / "run_state.json"
        if not d.is_dir() or not f.exists() or d.name.startswith(EXCLUDED_PREFIXES):
            continue
        try:
            m = f.stat().st_mtime
        except OSError:
            continue
        key = str(f)
        with _lock:
            hit = _state_cache.get(key)
        if hit and hit[0] == m:
            items.append(hit[1])
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        with _lock:
            _state_cache[key] = (m, data)
        items.append(data)
    items.sort(key=lambda s: s.get("created_at") or "", reverse=True)
    yield from items


def is_chat(state: dict[str, Any]) -> bool:
    return bool((state.get("inputs") or {}).get("_chat"))


@dataclass
class RunEvents:
    costs: list[dict[str, Any]] = field(default_factory=list)  # one per agent session turn
    finished: list[dict[str, Any]] = field(default_factory=list)
    gates: list[dict[str, Any]] = field(default_factory=list)
    retries: dict[str, int] = field(default_factory=dict)
    tool_uses: list[dict[str, Any]] = field(default_factory=list)  # last 200
    phases: list[dict[str, Any]] = field(default_factory=list)  # phase.started / finished / failed
    last_ts: str | None = None


def run_events(run_dir: str | Path) -> RunEvents:
    f = Path(run_dir) / "events.jsonl"
    if not f.exists():
        return RunEvents()
    try:
        st = f.stat()
    except OSError:
        return RunEvents()
    key = str(f)
    with _lock:
        hit = _events_cache.get(key)
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    ev = RunEvents()
    try:
        with f.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                kind = _kind(line)
                if kind is None:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                ev.last_ts = e.get("ts") or ev.last_ts
                d = e.get("data") or {}
                if kind == "cost.sample":
                    ev.costs.append({"ts": e.get("ts"), "agent": e.get("agent_id"), "phase": e.get("phase_id"), "provider": d.get("provider") or "unknown",
                                     "usd": float(d.get("cost_usd") or 0), "input_tokens": int(d.get("input_tokens") or 0) + int(d.get("cache_read_tokens") or 0) + int(d.get("cache_creation_tokens") or 0),
                                     "output_tokens": int(d.get("output_tokens") or 0), "premium_requests": int(d.get("premium_requests") or 0)})
                elif kind == "agent.finished":
                    ev.finished.append({"ts": e.get("ts"), "agent": e.get("agent_id"), "phase": e.get("phase_id"), "duration_s": d.get("duration_s"),
                                        "premium_requests": int(d.get("premium_requests") or 0)})
                elif kind == "gate.verdict":
                    ev.gates.append({"ts": e.get("ts"), "phase": e.get("phase_id"), "item": e.get("item"), "round": e.get("round"), "passed": bool(d.get("passed")),
                                     "reason": d.get("reason") or e.get("message", ""), "on_fail": d.get("on_fail"), "check": (d.get("detail") or {}).get("check")})
                elif kind == "agent.retry" or (kind == "log" and "retrying" in (e.get("message") or "")):
                    ev.retries[e.get("phase_id") or "?"] = ev.retries.get(e.get("phase_id") or "?", 0) + 1
                elif kind == "agent.tool_use":
                    ev.tool_uses.append({"ts": e.get("ts"), "agent": e.get("agent_id"), "phase": e.get("phase_id"), "tool": d.get("tool"), "message": e.get("message", "")})
                    if len(ev.tool_uses) > 400:
                        ev.tool_uses = ev.tool_uses[-200:]
                elif kind in ("phase.started", "phase.finished", "phase.failed", "phase.skipped"):
                    ev.phases.append({"ts": e.get("ts"), "kind": kind, "phase": e.get("phase_id"), "path": e.get("phase_path"), "message": e.get("message", ""), "item": e.get("item"), "round": e.get("round")})
    except OSError:
        return ev
    ev.tool_uses = ev.tool_uses[-200:]
    with _lock:
        _events_cache[key] = (st.st_mtime, st.st_size, ev)
    return ev


_KINDS = ('"cost.sample"', '"agent.finished"', '"gate.verdict"', '"agent.retry"', '"agent.tool_use"', '"phase.started"', '"phase.finished"', '"phase.failed"', '"phase.skipped"', '"log"')


def _kind(line: str) -> str | None:
    i = line.find('"kind":')
    if i < 0:
        return None
    rest = line[i + 7:].lstrip()
    for k in _KINDS:
        if rest.startswith(k):
            return k.strip('"')
    return None


# ---------------------------------------------------------------------------
# Spend
# ---------------------------------------------------------------------------


def _bucket(dt: datetime, by: str, tz) -> str:
    local = dt.astimezone(tz)
    if by == "week":
        start = (local - timedelta(days=local.weekday())).date()
        return start.isoformat()
    if by == "month":
        return local.strftime("%Y-%m")
    return local.date().isoformat()


def workflow_of(state: dict[str, Any]) -> str:
    if is_chat(state):
        return "conversation"
    if state.get("process_id"):
        return str(state["process_id"])
    hid = str(state.get("harness_id") or "")
    if "__" in hid:
        return hid.split("__", 1)[1] or "no process"
    if state.get("team_id"):
        return "no process"
    return hid or "unknown"


def spend(since: datetime, until: datetime | None = None, *, by: str = "day", tz=timezone.utc, root: Path | None = None) -> dict[str, Any]:
    """Totals and breakdowns of every agent session's cost in [since, until)."""
    until = until or datetime.now(timezone.utc)
    zero = lambda: {"usd": 0.0, "input_tokens": 0, "output_tokens": 0, "premium_requests": 0, "sessions": 0}  # noqa: E731
    total = zero()
    series: dict[str, dict[str, Any]] = defaultdict(zero)
    by_provider: dict[str, dict[str, Any]] = defaultdict(zero)
    by_workflow: dict[str, dict[str, Any]] = defaultdict(zero)
    by_role: dict[str, dict[str, Any]] = defaultdict(zero)
    by_run: dict[str, dict[str, Any]] = {}

    def add(target: dict[str, Any], c: dict[str, Any]) -> None:
        target["usd"] += c["usd"]
        target["input_tokens"] += c["input_tokens"]
        target["output_tokens"] += c["output_tokens"]
        target["premium_requests"] += c["premium_requests"]
        target["sessions"] += 1

    for st in iter_states(root):
        ev = run_events(st["run_dir"])
        wf = workflow_of(st)
        for c in ev.costs:
            dt = parse_ts(c["ts"])
            if dt is None or dt < since or dt >= until:
                continue
            add(total, c)
            add(series[_bucket(dt, by, tz)], c)
            add(by_provider[c["provider"]], c)
            add(by_workflow[wf], c)
            add(by_role[c["agent"] or "?"], c)
            r = by_run.setdefault(st["run_id"], {**zero(), "run_id": st["run_id"], "title": st.get("title") or st["run_id"], "workflow": wf, "status": st.get("status"), "created_at": st.get("created_at")})
            add(r, c)
        for f in ev.finished:  # Copilot's premium requests arrive on agent.finished
            if f["premium_requests"]:
                dt = parse_ts(f["ts"])
                if dt is None or dt < since or dt >= until:
                    continue
                total["premium_requests"] += f["premium_requests"]
    # Fill empty days/weeks so charts have a continuous axis.
    keys = []
    cur = since.astimezone(tz)
    end = until.astimezone(tz)
    step = timedelta(days=7 if by == "week" else 1)
    while cur < end and len(keys) < 400:
        keys.append(_bucket(cur, by, tz))
        cur += step
    for k in keys:
        series.setdefault(k, zero())
    srt = lambda d: [{"key": k, **v} for k, v in sorted(d.items(), key=lambda kv: -kv[1]["usd"])]  # noqa: E731
    return {
        "since": since.isoformat(), "until": until.isoformat(), "by": by, "total": total,
        "series": [{"key": k, **series[k]} for k in sorted(series)],
        "by_provider": srt(by_provider), "by_workflow": srt(by_workflow), "by_role": srt(by_role),
        "top_runs": sorted(by_run.values(), key=lambda r: -r["usd"])[:15],
    }


def period_spend_usd(since: datetime, root: Path | None = None) -> float:
    return spend(since, root=root)["total"]["usd"]


# ---------------------------------------------------------------------------
# Quality
# ---------------------------------------------------------------------------


def gate_name(g: dict[str, Any], label_of: dict[str, str]) -> str:
    if g.get("check"):
        return str(g["check"])
    reason = str(g.get("reason") or "")
    if ": " in reason and reason.split(": ", 1)[0].replace("_", "").isalnum() and g.get("phase", "").endswith("_gates"):
        return reason.split(": ", 1)[0]
    return label_of.get(g.get("phase") or "", g.get("phase") or "?")


def quality(since: datetime, *, tz=timezone.utc, root: Path | None = None) -> dict[str, Any]:
    gates: dict[str, dict[str, Any]] = defaultdict(lambda: {"runs": set(), "passed": 0, "failed": 0, "last_failures": []})
    daily: dict[str, dict[str, int]] = defaultdict(lambda: {"passed": 0, "failed": 0})
    retries_by_step: dict[str, int] = defaultdict(int)
    outcomes: dict[str, int] = defaultdict(int)
    questions = {"asked": 0, "approvals": 0, "rejected": 0, "revised": 0, "unanswered": 0, "waits_s": []}
    runs = 0
    for st in iter_states(root):
        created = parse_ts(st.get("created_at"))
        if created is None or created < since or is_chat(st):
            continue
        runs += 1
        outcomes[st.get("status") or "unknown"] += 1
        ev = run_events(st["run_dir"])
        labels = {p["phase"]: p["message"] for p in ev.phases if p["kind"] == "phase.started" and p.get("phase")}
        for g in ev.gates:
            name = gate_name(g, labels)
            rec = gates[name]
            rec["runs"].add(st["run_id"])
            dt = parse_ts(g["ts"])
            day = _bucket(dt, "day", tz) if dt else "?"
            if g["passed"]:
                rec["passed"] += 1
                daily[day]["passed"] += 1
            else:
                rec["failed"] += 1
                daily[day]["failed"] += 1
                rec["last_failures"].append({"run_id": st["run_id"], "title": st.get("title"), "ts": g["ts"], "reason": g["reason"], "phase": g["phase"]})
        for phase, rec in (st.get("phases") or {}).items():
            attempts = int((rec or {}).get("attempts") or 0)
            if attempts > 1:
                retries_by_step[phase.split("/")[-1]] += attempts - 1
        qdir = Path(st["run_dir"]) / "questions"
        if qdir.is_dir():
            for qf in qdir.glob("*.json"):
                try:
                    q = json.loads(qf.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                questions["asked"] += 1
                if q.get("kind") == "approval":
                    questions["approvals"] += 1
                if q.get("decision") == "reject":
                    questions["rejected"] += 1
                if q.get("decision") == "revise":
                    questions["revised"] += 1
                if q.get("status") == "open":
                    questions["unanswered"] += 1
                a, b = parse_ts(q.get("asked_at")), parse_ts(q.get("answered_at"))
                if a and b:
                    questions["waits_s"].append((b - a).total_seconds())
    waits = sorted(questions.pop("waits_s"))
    questions["median_wait_s"] = waits[len(waits) // 2] if waits else None
    out_gates = []
    for name, rec in gates.items():
        total = rec["passed"] + rec["failed"]
        out_gates.append({"gate": name, "runs": len(rec["runs"]), "passed": rec["passed"], "failed": rec["failed"],
                          "pass_rate": (rec["passed"] / total) if total else None,
                          "last_failures": sorted(rec["last_failures"], key=lambda f: f["ts"] or "", reverse=True)[:5]})
    out_gates.sort(key=lambda g: (g["pass_rate"] if g["pass_rate"] is not None else 1, -g["failed"]))
    return {
        "since": since.isoformat(), "runs": runs, "outcomes": dict(outcomes), "gates": out_gates,
        "daily": [{"day": k, **v} for k, v in sorted(daily.items())],
        "retries_by_step": sorted(({"step": k, "retries": v} for k, v in retries_by_step.items()), key=lambda x: -x["retries"]),
        "people": questions,
    }


# ---------------------------------------------------------------------------
# Run checks (the gates of one run, with their logs) and activity
# ---------------------------------------------------------------------------


def run_checks(run_dir: str | Path) -> list[dict[str, Any]]:
    """Every gate that ran in this run, in order, with its verdict, detail and output."""
    out = []
    gdir = Path(run_dir) / "gates"
    if not gdir.is_dir():
        return out
    for d in sorted(gdir.iterdir(), key=lambda p: p.stat().st_mtime):
        oc = d / "outcome.json"
        if not oc.exists():
            continue
        try:
            outcome = json.loads(oc.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        read = lambda n: (d / n).read_text(encoding="utf-8", errors="replace")[-20000:] if (d / n).exists() else ""  # noqa: E731
        out.append({"id": d.name, "at": datetime.fromtimestamp(oc.stat().st_mtime, timezone.utc).isoformat(), **outcome, "stdout": read("stdout.txt"), "stderr": read("stderr.txt")})
    return out


def run_steps(state: dict[str, Any], spec: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The run as the steps a person thinks in: each step with its status, timing, owner and the
    checks that ran after it."""
    phases = state.get("phases") or {}
    steps = []
    ev = run_events(state["run_dir"])
    gates_by_phase: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for g in ev.gates:
        gates_by_phase[g["phase"] or ""].append(g)

    def walk(items: list[dict[str, Any]], depth: int) -> None:
        for p in items or []:
            pid = p.get("id")
            rec = phases.get(pid) or {}
            kind = p.get("type", "agent")
            entry = {"id": pid, "label": p.get("label") or pid, "type": kind, "agent": p.get("agent"), "depth": depth,
                     "status": rec.get("status", "pending"), "started_at": rec.get("started_at"), "finished_at": rec.get("finished_at"),
                     "attempts": rec.get("attempts", 0), "error": rec.get("error"), "gates": gates_by_phase.get(pid, [])}
            if kind == "gate":
                entry["checks"] = [Path(a).stem for a in (p.get("args") or [])] or [Path(p.get("run", "")).stem]
            steps.append(entry)
            if p.get("body"):
                walk(p["body"], depth + 1)

    walk((spec or {}).get("phases") or [], 0)
    return steps


def activity(root: Path | None = None, *, limit_runs: int = 12) -> dict[str, Any]:
    live = []
    for st in iter_states(root):
        if st.get("status") not in ("running", "pending", "paused", "waiting_rate_limit"):
            continue
        ev = run_events(st["run_dir"])
        current = st.get("current_phase")
        live.append({
            "run_id": st["run_id"], "title": st.get("title") or st["run_id"], "status": st.get("status"), "workflow": workflow_of(st),
            "current_phase": current, "started_at": st.get("started_at"), "cost_usd": st.get("total_cost_usd", 0),
            "last_event": ev.last_ts, "recent_tools": ev.tool_uses[-8:],
        })
        if len(live) >= limit_runs:
            break
    return {"live": live}
