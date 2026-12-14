"""What the agents do and how well, computed from the run folders (stdlib only).

Every number comes from ``runs/<id>/events.jsonl`` (agent sessions, tool calls and their
results, cost samples, retries, rate-limit waits, gates) and ``runs/<id>/questions/*.json``,
parsed once per file version (modification time and size) and cached.

A *session* is one coding-agent process for one role in one step (the same key the run page's
Agents tab uses, so indexes match). Cost stays in the unit each coding agent reports: dollars
(Claude Code, Pi), tokens (Codex), premium requests (Copilot). Nothing is converted.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

ACTIVE = ("running", "pending", "paused", "waiting_rate_limit")
EXCLUDED_PREFIXES = ("ASSIST-",)
_KIND = re.compile(r'"kind":\s*"([a-z_.]+)"')
WANTED = {
    "agent.started", "agent.finished", "agent.failed", "agent.retry", "agent.tool_use", "agent.tool_result", "agent.heartbeat",
    "cost.sample", "ratelimit.wait", "ratelimit.resumed", "gate.started", "gate.verdict", "phase.started",
}
_lock = threading.Lock()
_state_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_digest_cache: dict[str, tuple[float, int, dict[str, Any]]] = {}
_q_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


# ---------------------------------------------------------------------------
# Reading the run folders
# ---------------------------------------------------------------------------


def parse_ts(ts: Any) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def runs_root() -> Path:
    from swarm import factory  # noqa: PLC0415

    return Path(os.getenv("SWARM_RUNS", factory.root() / "runs"))


def tz_of(root: Path):  # noqa: ANN201
    """The factory's timezone (studio settings), for day buckets."""
    name = "UTC"
    try:
        name = json.loads((root / "settings.json").read_text(encoding="utf-8")).get("timezone") or "UTC"
    except (OSError, ValueError):
        pass
    try:
        from zoneinfo import ZoneInfo  # noqa: PLC0415

        return ZoneInfo(name)
    except Exception:  # noqa: BLE001
        return timezone.utc


def iter_runs(root: Path) -> Iterator[dict[str, Any]]:
    """Every run's state with ``_dir`` (the folder it was read from: authoritative even when the
    folder was moved and ``run_dir`` inside points elsewhere), newest first."""
    if not root.is_dir():
        return
    items = []
    for d in root.iterdir():
        f = d / "run_state.json"
        if not d.is_dir() or d.name.startswith(EXCLUDED_PREFIXES) or not f.exists():
            continue
        try:
            m = f.stat().st_mtime
        except OSError:
            continue
        with _lock:
            hit = _state_cache.get(str(f))
        if hit and hit[0] == m:
            items.append(hit[1])
            continue
        try:
            st = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        st = {**st, "run_id": st.get("run_id") or d.name, "_dir": str(d)}
        with _lock:
            _state_cache[str(f)] = (m, st)
        items.append(st)
    items.sort(key=lambda s: s.get("created_at") or "", reverse=True)
    yield from items


def run_state(root: Path, run_id: str) -> dict[str, Any] | None:
    d = root / run_id
    f = d / "run_state.json"
    if not f.exists() or "/" in run_id or "\\" in run_id or run_id.startswith("."):
        return None
    try:
        st = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return {**st, "run_id": st.get("run_id") or run_id, "_dir": str(d)}


def run_title(st: dict[str, Any]) -> str:
    if st.get("title"):
        return str(st["title"])
    task = (st.get("inputs") or {}).get("task")
    if isinstance(task, list):
        task = ", ".join(str(t) for t in task)
    first = str(task or "").strip().splitlines()[0] if str(task or "").strip() else ""
    return (first[:90] + ("…" if len(first) > 90 else "")) if first else str(st.get("run_id") or "?")


def workflow_of(st: dict[str, Any]) -> str:
    if (st.get("inputs") or {}).get("_chat"):
        return "conversation"
    if st.get("process_id"):
        return str(st["process_id"])
    hid = str(st.get("harness_id") or "")
    if "__" in hid:
        return hid.split("__", 1)[1] or "no process"
    return hid or "unknown"


def _skey(e: dict[str, Any]) -> str:
    """The same session key as the run page's Agents tab (server/views_work.py)."""
    return f"{e.get('phase_id') or ''}|{e.get('item') or ''}|{e.get('round') if e.get('round') is not None else ''}|{e.get('agent_id') or ''}"


def _brief(text: Any, n: int = 300) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


_CD = re.compile(r"""^\s*(?:cd|Set-Location|pushd)\s+(?:"[^"]*"|'[^']*'|\S+)\s*(?:;|&&)\s*""", re.I)


def _action(tool: str, inp: Any, message: str) -> str:
    """A tool call in one line: the command for a shell, else the engine's own summary."""
    if isinstance(inp, dict) and isinstance(inp.get("command"), str):
        cmd = inp["command"].strip()
        for _ in range(2):
            cmd = _CD.sub("", cmd, count=1)
        return _brief(f"{tool}: {cmd}", 200)
    return _brief(message or tool, 200)


def digest(run_dir: str | Path, run_id: str) -> dict[str, Any]:
    """Sessions, gates, tool errors and step labels of one run, cached per file version."""
    f = Path(run_dir) / "events.jsonl"
    try:
        stt = f.stat()
    except OSError:
        return {"sessions": [], "gates": [], "tool_errors": [], "labels": {}, "last_ts": None}
    with _lock:
        hit = _digest_cache.get(str(f))
    if hit and hit[0] == stt.st_mtime and hit[1] == stt.st_size:
        return hit[2]
    sessions: list[dict[str, Any]] = []
    open_: dict[str, dict[str, Any]] = {}
    tool_names: dict[str, str] = {}
    gates: list[dict[str, Any]] = []
    gate_open: dict[str, str] = {}
    errors: list[dict[str, Any]] = []
    labels: dict[str, str] = {}
    last_ts = None
    try:
        fh = f.open(encoding="utf-8", errors="replace")
    except OSError:
        return {"sessions": [], "gates": [], "tool_errors": [], "labels": {}, "last_ts": None}
    with fh:
        for line in fh:
            m = _KIND.search(line[:400]) or _KIND.search(line)
            if not m or m.group(1) not in WANTED:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("run_id") and e.get("run_id") != run_id:
                continue
            kind = e.get("kind")
            ts = e.get("ts")
            last_ts = ts or last_ts
            d = e.get("data") or {}
            if kind == "phase.started":
                if e.get("phase_id") and e.get("message"):
                    labels.setdefault(e["phase_id"], str(e["message"]))
                continue
            if kind in ("gate.started", "gate.verdict"):
                gk = f"{e.get('phase_id') or ''}|{e.get('item') or ''}|{e.get('round') if e.get('round') is not None else ''}"
                if kind == "gate.started":
                    gate_open[gk] = ts
                else:
                    gates.append({"step": e.get("phase_id") or "", "item": e.get("item"), "round": e.get("round"), "start": gate_open.pop(gk, ts), "end": ts,
                                  "passed": bool(d.get("passed")), "reason": _brief(d.get("reason") or e.get("message"), 400)})
                continue
            if not e.get("agent_id") or not e.get("phase_id"):
                continue
            k = _skey(e)
            if kind == "agent.started":
                model = str(d.get("model") or "")
                s = {
                    "run_id": run_id, "index": len(sessions), "key": k, "role": e["agent_id"], "step": e["phase_id"], "item": e.get("item"), "round": e.get("round"),
                    "provider": d.get("provider") or "unknown", "provider_label": (e.get("message") or "").split(" · ")[0] or d.get("provider") or "",
                    "model": model, "started_at": ts, "finished_at": None, "duration_s": None, "status": "running",
                    "usd": 0.0, "input_tokens": 0, "output_tokens": 0, "premium_requests": 0, "tool_calls": 0, "tools": {}, "tool_errors": 0,
                    "retries": 0, "rate_limit_waits": 0, "last_tools": [], "last_at": ts, "error": None,
                }
                sessions.append(s)
                open_[k] = s
                continue
            s = open_.get(k)
            if s is None:
                continue
            s["last_at"] = ts or s["last_at"]
            if kind == "agent.tool_use":
                tool = str(d.get("tool") or "tool")
                s["tool_calls"] += 1
                s["tools"][tool] = s["tools"].get(tool, 0) + 1
                if d.get("tool_use_id"):
                    tool_names[str(d["tool_use_id"])] = tool
                s["last_tools"] = (s["last_tools"] + [{"ts": ts, "tool": tool, "text": _action(tool, d.get("input"), e.get("message") or "")}])[-8:]
            elif kind == "agent.tool_result":
                if d.get("is_error"):
                    tool = str(d.get("tool") or tool_names.get(str(d.get("tool_use_id") or ""), "") or "tool")
                    s["tool_errors"] += 1
                    errors.append({"ts": ts, "run_id": run_id, "role": s["role"], "step": s["step"], "session": s["index"], "provider": s["provider"], "tool": tool,
                                   "text": _brief(d.get("output") or e.get("message"), 300)})
                    for t in reversed(s["last_tools"]):
                        if t["tool"] == tool and not t.get("error"):
                            t["error"] = True
                            break
            elif kind == "cost.sample":
                s["usd"] += float(d.get("cost_usd") or 0)
                s["input_tokens"] += int(d.get("input_tokens") or 0) + int(d.get("cache_read_tokens") or 0) + int(d.get("cache_creation_tokens") or 0)
                s["output_tokens"] += int(d.get("output_tokens") or 0)
                s["premium_requests"] += int(d.get("premium_requests") or 0)
            elif kind == "agent.retry":
                s["retries"] += 1
            elif kind == "ratelimit.wait":
                s["status"] = "waiting_rate_limit"
                s["rate_limit_waits"] += 1
            elif kind == "ratelimit.resumed":
                s["status"] = "running"
            elif kind == "agent.finished":
                s["status"], s["finished_at"] = "passed", ts
                s["duration_s"] = d.get("duration_s")
                if not s["usd"] and d.get("cost_usd"):
                    s["usd"] = float(d.get("cost_usd") or 0)
                if not s["premium_requests"] and d.get("premium_requests"):
                    s["premium_requests"] = int(d.get("premium_requests") or 0)
            elif kind == "agent.failed":
                s["status"], s["finished_at"] = "failed", ts
                s["duration_s"] = d.get("duration_s")
                s["error"] = _brief(e.get("message") or d.get("error") or d.get("output"), 300)
    for s in sessions:
        if s["duration_s"] is None and s["finished_at"]:
            a, b = parse_ts(s["started_at"]), parse_ts(s["finished_at"])
            s["duration_s"] = (b - a).total_seconds() if a and b else None
        s["usd"] = round(s["usd"], 6)
    out = {"sessions": sessions, "gates": gates, "tool_errors": errors, "labels": labels, "last_ts": last_ts}
    with _lock:
        _digest_cache[str(f)] = (stt.st_mtime, stt.st_size, out)
    return out


def sessions_of(st: dict[str, Any], now: datetime | None = None) -> list[dict[str, Any]]:
    """The run's sessions, with sessions left open by a finished run closed the way the run ended
    and running ones timed until now."""
    now = now or datetime.now(timezone.utc)
    dg = digest(st["_dir"], st["run_id"])
    out = []
    active = st.get("status") in ACTIVE
    for s in dg["sessions"]:
        s = dict(s)
        s["step_label"] = dg["labels"].get(s["step"], s["step"])
        if s["status"] in ("running", "waiting_rate_limit") and not active:
            s["status"] = {"cancelled": "cancelled", "failed": "failed"}.get(str(st.get("status")), "passed")
            s["finished_at"] = s["finished_at"] or s["last_at"]
            a, b = parse_ts(s["started_at"]), parse_ts(s["finished_at"])
            s["duration_s"] = s["duration_s"] if s["duration_s"] is not None else ((b - a).total_seconds() if a and b else None)
        elif s["status"] in ("running", "waiting_rate_limit"):
            a = parse_ts(s["started_at"])
            s["elapsed_s"] = (now - a).total_seconds() if a else None
        out.append(s)
    return out


def questions_of(run_dir: str | Path) -> list[dict[str, Any]]:
    qdir = Path(run_dir) / "questions"
    if not qdir.is_dir():
        return []
    try:
        m = qdir.stat().st_mtime
    except OSError:
        return []
    files = sorted(qdir.glob("*.json"))
    key = str(qdir)
    stamp = m + sum(p.stat().st_mtime for p in files) if files else m
    with _lock:
        hit = _q_cache.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    out = []
    for p in files:
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    with _lock:
        _q_cache[key] = (stamp, out)
    return out


# ---------------------------------------------------------------------------
# Aggregates
# ---------------------------------------------------------------------------


def period_since(period: str, now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    m = re.fullmatch(r"(\d{1,4})([hd])", (period or "30d").strip())
    if not m:
        raise ValueError("period is like 24h, 7d, 30d or 90d")
    n = int(m.group(1))
    return now - (timedelta(hours=n) if m.group(2) == "h" else timedelta(days=n))


def _pct(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile."""
    if not values:
        return None
    v = sorted(values)
    i = max(0, min(len(v) - 1, math.ceil(q * len(v)) - 1))
    return v[i]


class _Agg:
    def __init__(self) -> None:
        self.sessions = self.passed = self.failed = self.running = self.cancelled = 0
        self.durations: list[float] = []
        self.usd = 0.0
        self.usd_sessions = self.tokens = self.premium = self.premium_sessions = 0
        self.tool_calls = self.tool_errors = self.retries = self.waits = self.questions = 0
        self.tools: Counter[str] = Counter()
        self.providers: Counter[str] = Counter()
        self.models: Counter[str] = Counter()
        self.last_at: str | None = None

    def add(self, s: dict[str, Any]) -> None:
        self.sessions += 1
        st = s["status"]
        if st == "passed":
            self.passed += 1
        elif st == "failed":
            self.failed += 1
        elif st == "cancelled":
            self.cancelled += 1
        else:
            self.running += 1
        if s.get("duration_s") is not None and st in ("passed", "failed"):
            self.durations.append(float(s["duration_s"]))
        if s["usd"] > 0:
            self.usd += s["usd"]
            self.usd_sessions += 1
        self.tokens += s["input_tokens"] + s["output_tokens"]
        if s["premium_requests"]:
            self.premium += s["premium_requests"]
            self.premium_sessions += 1
        self.tool_calls += s["tool_calls"]
        self.tool_errors += s["tool_errors"]
        self.retries += s["retries"]
        self.waits += s["rate_limit_waits"]
        self.tools.update(s["tools"])
        self.providers[s["provider"]] += 1
        self.models[s["model"] or ""] += 1
        self.last_at = max(filter(None, [self.last_at, s["started_at"]]), default=None)

    def out(self, key: str, **extra: Any) -> dict[str, Any]:
        done = self.passed + self.failed
        n = self.sessions or 1
        return {
            "key": key, **extra, "sessions": self.sessions, "passed": self.passed, "failed": self.failed, "running": self.running, "cancelled": self.cancelled,
            "success_rate": (self.passed / done) if done else None,
            "median_s": _pct(self.durations, 0.5), "p90_s": _pct(self.durations, 0.9),
            "usd": round(self.usd, 4), "usd_sessions": self.usd_sessions, "usd_per_session": (self.usd / self.usd_sessions) if self.usd_sessions else None,
            "tokens": self.tokens, "tokens_per_session": self.tokens / n if self.sessions else None,
            "premium_requests": self.premium, "premium_per_session": (self.premium / self.premium_sessions) if self.premium_sessions else None,
            "tool_calls": self.tool_calls, "tool_calls_per_session": self.tool_calls / n if self.sessions else None,
            "tool_errors": self.tool_errors, "tool_error_rate": (self.tool_errors / self.tool_calls) if self.tool_calls else None,
            "retries": self.retries, "rate_limit_waits": self.waits, "questions": self.questions,
            "top_tools": [{"tool": t, "calls": c} for t, c in self.tools.most_common(4)],
            "providers": [p for p, _ in self.providers.most_common()], "models": [m for m, _ in self.models.most_common()],
            "last_at": self.last_at,
        }


def _day(ts: str | None, tz) -> str | None:  # noqa: ANN001
    dt = parse_ts(ts)
    return dt.astimezone(tz).date().isoformat() if dt else None


def _days(since: datetime, now: datetime, tz) -> list[str]:  # noqa: ANN001
    out = []
    cur = since.astimezone(tz).date()
    end = now.astimezone(tz).date()
    while cur <= end and len(out) < 400:
        out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def _slim(s: dict[str, Any], st: dict[str, Any]) -> dict[str, Any]:
    keep = ("run_id", "index", "role", "step", "step_label", "item", "provider", "provider_label", "model", "started_at", "finished_at", "duration_s", "status",
            "usd", "input_tokens", "output_tokens", "premium_requests", "tool_calls", "tool_errors", "retries", "rate_limit_waits", "error")
    return {k: s.get(k) for k in keep} | {"run_title": run_title(st), "workflow": workflow_of(st)}


def collect(root: Path, since: datetime, now: datetime | None = None) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(session, run state) for every session that started in [since, now]."""
    now = now or datetime.now(timezone.utc)
    out = []
    for st in iter_runs(root):
        created = parse_ts(st.get("finished_at")) or now
        if created < since and st.get("status") not in ACTIVE:
            continue  # finished before the period: none of its sessions can be in it
        for s in sessions_of(st, now):
            t = parse_ts(s["started_at"])
            if t is not None and since <= t <= now:
                out.append((s, st))
    return out


def agents_stats(root: Path, since: datetime, now: datetime | None = None, *, top: int = 10) -> dict[str, Any]:
    """Every view of the Agents page for one period."""
    now = now or datetime.now(timezone.utc)
    tz = tz_of(root)
    rows = collect(root, since, now)
    total = _Agg()
    roles: dict[str, _Agg] = defaultdict(_Agg)
    providers: dict[str, _Agg] = defaultdict(_Agg)
    models: dict[str, _Agg] = defaultdict(_Agg)
    tools: Counter[str] = Counter()
    tool_err: Counter[str] = Counter()
    daily: dict[str, dict[str, Any]] = {d: {"sessions": 0, "failed": 0, "usd": 0.0, "tool_calls": 0, "tool_errors": 0} for d in _days(since, now, tz)}
    model_provider: dict[str, str] = {}
    errors: list[dict[str, Any]] = []
    states: dict[str, dict[str, Any]] = {}
    for s, st in rows:
        states[st["run_id"]] = st
        total.add(s)
        roles[s["role"]].add(s)
        providers[s["provider"]].add(s)
        mk = f"{s['provider']}:{s['model']}"
        models[mk].add(s)
        model_provider[mk] = s["provider"]
        tools.update(s["tools"])
        day = daily.get(_day(s["started_at"], tz) or "")
        if day is not None:
            day["sessions"] += 1
            day["failed"] += 1 if s["status"] == "failed" else 0
            day["usd"] += s["usd"]
            day["tool_calls"] += s["tool_calls"]
            day["tool_errors"] += s["tool_errors"]
    for st in states.values():
        for e in digest(st["_dir"], st["run_id"])["tool_errors"]:
            t = parse_ts(e["ts"])
            if t is not None and since <= t <= now:
                tool_err[e["tool"]] += 1
                errors.append({**e, "run_title": run_title(st)})
    # Questions to the person, by the role that asked (the factory's own budget pauses are not a role's).
    for st in iter_runs(root):
        for q in questions_of(st["_dir"]):
            t = parse_ts(q.get("asked_at"))
            who = str(q.get("asked_by") or "")
            if t is None or not (since <= t <= now) or not who or who == "factory":
                continue
            total.questions += 1
            if who in roles:
                roles[who].questions += 1
    errors.sort(key=lambda e: e["ts"] or "", reverse=True)
    finished = [(s, st) for s, st in rows if s.get("duration_s") is not None and s["status"] in ("passed", "failed")]
    slowest = sorted(finished, key=lambda x: -float(x[0]["duration_s"] or 0))[:top]
    priced = [(s, st) for s, st in rows if s["usd"] > 0 or s["premium_requests"] or s["input_tokens"] + s["output_tokens"]]
    expensive = sorted(priced, key=lambda x: (-x[0]["usd"], -x[0]["premium_requests"], -(x[0]["input_tokens"] + x[0]["output_tokens"])))[:top]
    by = lambda d, **kw: sorted((a.out(k, **kw.get(k, {})) for k, a in d.items()), key=lambda r: -r["sessions"])  # noqa: E731
    return {
        "since": since.isoformat(), "now": now.isoformat(), "runs": len(states),
        "total": total.out("all"),
        "by_role": by(roles),
        "by_provider": by(providers),
        "by_model": by(models, **{k: {"provider": p, "model": k.split(":", 1)[1]} for k, p in model_provider.items()}),
        "tools": [{"tool": t, "calls": c, "errors": tool_err.get(t, 0)} for t, c in tools.most_common()],
        "tool_errors": errors[:40],
        "slowest": [_slim(s, st) for s, st in slowest],
        "most_expensive": [_slim(s, st) for s, st in expensive],
        "daily": [{"day": k, **v, "usd": round(v["usd"], 4)} for k, v in daily.items()],
    }


def role_detail(root: Path, role: str, since: datetime, now: datetime | None = None, *, recent: int = 25) -> dict[str, Any]:
    """One role: its numbers, its trend per day and its latest sessions."""
    now = now or datetime.now(timezone.utc)
    tz = tz_of(root)
    rows = [(s, st) for s, st in collect(root, since, now) if s["role"] == role]
    agg = _Agg()
    daily: dict[str, dict[str, Any]] = {d: {"sessions": 0, "passed": 0, "failed": 0, "usd": 0.0, "durations": []} for d in _days(since, now, tz)}
    for s, _st in rows:
        agg.add(s)
        day = daily.get(_day(s["started_at"], tz) or "")
        if day is None:
            continue
        day["sessions"] += 1
        day["passed"] += 1 if s["status"] == "passed" else 0
        day["failed"] += 1 if s["status"] == "failed" else 0
        day["usd"] += s["usd"]
        if s.get("duration_s") is not None and s["status"] in ("passed", "failed"):
            day["durations"].append(float(s["duration_s"]))
    errors = []
    for st in {st["run_id"]: st for _s, st in rows}.values():
        for e in digest(st["_dir"], st["run_id"])["tool_errors"]:
            t = parse_ts(e["ts"])
            if e["role"] == role and t is not None and since <= t <= now:
                errors.append({**e, "run_title": run_title(st)})
    errors.sort(key=lambda e: e["ts"] or "", reverse=True)
    rows.sort(key=lambda x: x[0]["started_at"] or "", reverse=True)
    return {
        "role": role, "since": since.isoformat(), "stats": agg.out(role),
        "daily": [{"day": k, "sessions": v["sessions"], "passed": v["passed"], "failed": v["failed"], "usd": round(v["usd"], 4), "median_s": _pct(v["durations"], 0.5)}
                  for k, v in daily.items()],
        "tools": [{"tool": t, "calls": c} for t, c in agg.tools.most_common()],
        "sessions": [_slim(s, st) for s, st in rows[:recent]],
        "tool_errors": errors[:15],
    }


# ---------------------------------------------------------------------------
# One run: the timeline and the live sessions
# ---------------------------------------------------------------------------


def _pack(bars: list[dict[str, Any]]) -> int:
    """Gives each bar a row inside its lane so overlapping (parallel) bars do not cover each other.
    Returns the number of rows used."""
    ends: list[str] = []
    for b in sorted(bars, key=lambda b: (b["start"] or "", b["end"] or "")):
        for i, e in enumerate(ends):
            if e <= (b["start"] or ""):
                b["row"] = i
                ends[i] = b["end"] or b["start"] or ""
                break
        else:
            b["row"] = len(ends)
            ends.append(b["end"] or b["start"] or "")
    return max(1, len(ends))


def timeline(root: Path, run_id: str, now: datetime | None = None) -> dict[str, Any] | None:
    """A lane per role (in the order roles first worked) and one for checks; a bar per agent session
    and per check, parallel bars in their own row of the lane; questions to the person as marks."""
    now = now or datetime.now(timezone.utc)
    st = run_state(root, run_id)
    if st is None:
        return None
    dg = digest(st["_dir"], run_id)
    sessions = sessions_of(st, now)
    active = st.get("status") in ACTIVE
    lanes: list[dict[str, Any]] = []
    by_lane: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in sessions:
        if s["role"] not in by_lane:
            lanes.append({"id": s["role"], "kind": "role", "label": s["role"]})
        end = s["finished_at"] or (now.isoformat() if active else s["last_at"])
        by_lane[s["role"]].append({
            "id": f"s{s['index']}", "lane": s["role"], "kind": "session", "start": s["started_at"], "end": end, "open": s["finished_at"] is None,
            "status": s["status"], "index": s["index"], "step": s["step"], "step_label": s["step_label"], "item": s["item"], "round": s["round"],
            "provider": s["provider"], "model": s["model"], "duration_s": s.get("duration_s") if s.get("duration_s") is not None else s.get("elapsed_s"),
            "usd": s["usd"], "tokens": s["input_tokens"] + s["output_tokens"], "premium_requests": s["premium_requests"],
            "tool_calls": s["tool_calls"], "tool_errors": s["tool_errors"], "retries": s["retries"], "rate_limit_waits": s["rate_limit_waits"], "error": s.get("error"),
        })
    for i, g in enumerate(dg["gates"]):
        by_lane["checks"].append({
            "id": f"g{i}", "lane": "checks", "kind": "gate", "start": g["start"], "end": g["end"], "open": False, "status": "passed" if g["passed"] else "failed",
            "step": g["step"], "step_label": dg["labels"].get(g["step"], g["step"]), "item": g["item"], "round": g["round"], "reason": g["reason"],
            "duration_s": _secs(g["start"], g["end"]),
        })
    if by_lane.get("checks"):
        lanes.append({"id": "checks", "kind": "checks", "label": "Checks"})
    bars = []
    for lane in lanes:
        lane["rows"] = _pack(by_lane[lane["id"]])
        bars.extend(by_lane[lane["id"]])
    marks = []
    for q in questions_of(st["_dir"]):
        marks.append({"kind": "budget" if q.get("phase_id") == "_budget" else "question", "ts": q.get("asked_at"), "answered_at": q.get("answered_at"),
                      "status": q.get("status"), "decision": q.get("decision") or "", "by": q.get("asked_by") or "", "text": _brief(q.get("text"), 240)})
    marks.sort(key=lambda m: m["ts"] or "")
    starts = [b["start"] for b in bars if b["start"]] + [st.get("started_at") or st.get("created_at") or ""]
    ends = [b["end"] for b in bars if b["end"]] + [st.get("finished_at") or "", now.isoformat() if active else ""]
    return {
        "run_id": run_id, "title": run_title(st), "status": st.get("status"), "active": active, "now": now.isoformat(),
        "start": min(x for x in starts if x) if any(starts) else None, "end": max(x for x in ends if x) if any(ends) else None,
        "lanes": lanes, "bars": bars, "marks": marks,
    }


def _secs(a: Any, b: Any) -> float | None:
    x, y = parse_ts(a), parse_ts(b)
    return (y - x).total_seconds() if x and y else None


def live(root: Path, run_id: str, now: datetime | None = None, n: int = 5) -> dict[str, Any] | None:
    """The run's agent sessions working right now, each with its latest tool calls."""
    now = now or datetime.now(timezone.utc)
    st = run_state(root, run_id)
    if st is None:
        return None
    active = st.get("status") in ACTIVE
    out = []
    if active:
        for s in sessions_of(st, now):
            if s["status"] not in ("running", "waiting_rate_limit"):
                continue
            out.append({k: s.get(k) for k in ("index", "role", "step", "step_label", "item", "provider", "provider_label", "model", "started_at", "elapsed_s", "status",
                                                 "tool_calls", "tool_errors", "usd", "input_tokens", "output_tokens", "premium_requests", "last_at")}
                       | {"recent": list(reversed(s["last_tools"]))[:n]})
    return {"run_id": run_id, "status": st.get("status"), "active": active, "now": now.isoformat(), "sessions": out}


def live_all(root: Path, now: datetime | None = None) -> dict[str, Any]:
    out = []
    for st in iter_runs(root):
        if st.get("status") in ACTIVE:
            lv = live(root, st["run_id"], now, n=3)
            if lv and lv["sessions"]:
                out.append({**lv, "title": run_title(st)})
    return {"runs": out}
