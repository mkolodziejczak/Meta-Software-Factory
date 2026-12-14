"""Agent observability: what the agents do and how well, per role, coding agent and model.

Computed from the run folders by ``stats.py`` (cached per file version). Routes under
``/api/m/ux-agent-observability``:

    GET /stats?period=30d          headline numbers, per role / coding agent / model, tool mix,
                                   tool errors, slowest and most expensive sessions, per day
    GET /roles/{role}?period=30d   one role: numbers, daily trend, recent sessions, its tool errors
    GET /runs/{run_id}/timeline    lanes per role + checks, a bar per session and check
    GET /runs/{run_id}/live        the run's sessions working now, with their latest tool calls
    GET /live                      the same for every running piece of work

CLI: ``factory agents-stats [--period 30d] [--role ROLE] [--run RUN_ID] [--json]``.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from . import stats

MID = "ux-agent-observability"


def _since(period: str) -> datetime:
    return stats.period_since(period)


def register(ctx: Any) -> None:
    from fastapi import APIRouter, HTTPException  # noqa: PLC0415

    r = APIRouter()

    def since_or_422(period: str) -> datetime:
        try:
            return _since(period)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @r.get("/stats")
    def _stats(period: str = "30d", top: int = 10) -> dict[str, Any]:
        return stats.agents_stats(stats.runs_root(), since_or_422(period), top=max(1, min(top, 50)))

    @r.get("/roles/{role}")
    def _role(role: str, period: str = "30d") -> dict[str, Any]:
        return stats.role_detail(stats.runs_root(), role, since_or_422(period))

    @r.get("/runs/{run_id}/timeline")
    def _timeline(run_id: str) -> dict[str, Any]:
        t = stats.timeline(stats.runs_root(), run_id)
        if t is None:
            raise HTTPException(404, f"run {run_id} not found")
        return t

    @r.get("/runs/{run_id}/live")
    def _live(run_id: str) -> dict[str, Any]:
        lv = stats.live(stats.runs_root(), run_id)
        if lv is None:
            raise HTTPException(404, f"run {run_id} not found")
        return lv

    @r.get("/live")
    def _live_all() -> dict[str, Any]:
        return stats.live_all(stats.runs_root())

    ctx.add_router(r)

    def setup(p: Any) -> None:
        p.add_argument("--period", default="30d", help="how far back: 24h, 7d, 30d, 90d (default 30d)")
        p.add_argument("--role", help="one role in detail")
        p.add_argument("--run", help="one run's timeline (sessions and checks in order)")
        p.add_argument("--json", action="store_true", help="the same data as the API, as JSON")

    def run(args: Any) -> int:
        root = stats.runs_root()
        try:
            since = _since(args.period)
        except ValueError as exc:
            print(f"error: {exc}")
            return 2
        if args.run:
            data = stats.timeline(root, args.run)
            if data is None:
                print(f"error: run {args.run} not found")
                return 1
            if args.json:
                print(json.dumps(data, indent=2))
                return 0
            print(f"{data['title']} ({data['status']})")
            for b in sorted(data["bars"], key=lambda b: b["start"] or ""):
                who = "check" if b["kind"] == "gate" else b["lane"]
                print(f"  {_clock(b['start'])}-{_clock(b['end'])}  {who:<16} {b['step_label'][:40]:<40} {b['status']:<9} {_dur(b.get('duration_s'))}")
            return 0
        if args.role:
            data = stats.role_detail(root, args.role, since)
            if args.json:
                print(json.dumps(data, indent=2))
                return 0
            _print_row(data["stats"], header=True)
            for s in data["sessions"]:
                print(f"  {s['started_at'][:16]}  {s['run_id']:<18} {s['step_label'][:32]:<32} {s['status']:<9} {_dur(s['duration_s']):>8} {_unit(s):>14}  {s['tool_calls']} tools")
            return 0
        data = stats.agents_stats(root, since)
        if args.json:
            print(json.dumps(data, indent=2))
            return 0
        t = data["total"]
        print(f"{t['sessions']} agent sessions in {data['runs']} runs since {data['since'][:10]}; "
              f"{_rate(t['success_rate'])} succeeded, {t['tool_calls']} tool calls, {t['tool_errors']} tool errors, {t['retries']} retries")
        print("\nper role")
        _print_row(None, header=True)
        for row in data["by_role"]:
            _print_row(row)
        print("\nper coding agent")
        for row in data["by_provider"]:
            _print_row(row)
        if data["tools"]:
            print("\ntools: " + ", ".join(f"{x['tool']} {x['calls']}" + (f" ({x['errors']} failed)" if x["errors"] else "") for x in data["tools"][:10]))
        if data["tool_errors"]:
            print("\nlatest tool errors")
            for e in data["tool_errors"][:5]:
                print(f"  {e['ts'][:16]}  {e['run_id']}  {e['role']}  {e['tool']}: {e['text'][:100]}")
        return 0

    ctx.add_command("agents-stats", "how the agents work: sessions, success, duration, cost, tools and errors per role and coding agent", setup, run)


def _rate(r: float | None) -> str:
    return "–" if r is None else f"{round(r * 100)}%"


def _dur(s: float | None) -> str:
    if s is None:
        return "–"
    s = int(round(s))
    return f"{s}s" if s < 60 else f"{s // 60}m{s % 60:02d}s" if s < 3600 else f"{s // 3600}h{(s % 3600) // 60:02d}m"


def _clock(ts: str | None) -> str:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone().strftime("%H:%M:%S")
    except ValueError:
        return "--:--:--"


def _unit(r: dict[str, Any]) -> str:
    if r.get("usd"):
        return f"${r['usd']:.2f}"
    if r.get("premium_requests"):
        return f"{r['premium_requests']} premium req."
    tok = int(r.get("input_tokens") or 0) + int(r.get("output_tokens") or 0)
    return f"{tok} tokens" if tok else "$0"


def _per_session(r: dict[str, Any]) -> str:
    if r.get("usd_per_session"):
        return f"${r['usd_per_session']:.2f}"
    if r.get("premium_per_session"):
        return f"{r['premium_per_session']:.1f} req."
    if r.get("tokens_per_session"):
        return f"{int(r['tokens_per_session'])} tok"
    return "–"


def _print_row(r: dict[str, Any] | None, header: bool = False) -> None:
    if header and r is None:
        print(f"  {'':<22}{'sessions':>9}{'success':>9}{'median':>9}{'p90':>9}{'cost/sess':>11}{'tools/sess':>11}{'errors':>8}{'retries':>8}")
        return
    if r is None:
        return
    if header:
        _print_row(None, header=True)
    tps = "–" if r["tool_calls_per_session"] is None else f"{r['tool_calls_per_session']:.1f}"
    print(f"  {r['key'][:22]:<22}{r['sessions']:>9}{_rate(r['success_rate']):>9}{_dur(r['median_s']):>9}{_dur(r['p90_s']):>9}{_per_session(r):>11}{tps:>11}{r['tool_errors']:>8}{r['retries']:>8}")

