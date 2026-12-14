"""Budgets: where spending stands against every limit, where it is heading, and what happened at
the limits. Computed by ``budgets.py`` from the run folders and the studio settings.

Routes under ``/api/m/ux-budgets``:

    GET /status               every limit against its spend (with what remains), the week's forecast
    GET /history?days=90      warnings, pauses with their decision, stops, over-limit alerts
    GET /runs/{run_id}/burn   one run's cumulative cost over time against its limits, with marks
    GET /limits               the budget settings
    PUT /limits               change some of them (run_usd, day_usd, week_usd, action, warn_pct,
                              workflows); every other studio setting is kept as it is

When a run passes the warning share of a limit (a ``log`` event with ``budget_warning``), one
Inbox notice is written per warning (kind ``spend``).

CLI: ``factory budgets [--json] [--day USD] [--week USD] [--run USD] [--warn PCT]
[--action pause|stop|alert] [--workflow ID=USD ...] [--history]``.
"""

from __future__ import annotations

import json
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import budgets

MID = "ux-budgets"
ACTIONS = ("pause", "stop", "alert")
FIELDS = {"run_usd": "budget_run_usd", "day_usd": "budget_day_usd", "week_usd": "budget_week_usd", "action": "budget_action",
          "warn_pct": "budget_warn_pct", "workflows": "budget_workflows"}


def _server_attr(name: str) -> Any:
    """The studio server's object, when the engine runs inside it (never imported from here)."""
    mod = sys.modules.get("server.app")
    return getattr(mod, name, None) if mod is not None else None


# ---------------------------------------------------------------------------
# Settings: the budget fields of the studio settings, every other field kept
# ---------------------------------------------------------------------------


def validate(changes: dict[str, Any]) -> dict[str, Any]:
    """The studio settings fields for these changes; ValueError when one is not acceptable."""
    out: dict[str, Any] = {}
    for k, v in changes.items():
        if v is None:
            continue
        if k not in FIELDS:
            raise ValueError(f"unknown budget field {k!r}; known: {', '.join(FIELDS)}")
        if k in ("run_usd", "day_usd", "week_usd"):
            try:
                v = float(v)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{k} is an amount in dollars") from exc
            if v < 0:
                raise ValueError(f"{k} cannot be negative (0 means no limit)")
            out[FIELDS[k]] = round(v, 2)
        elif k == "action":
            if v not in ACTIONS:
                raise ValueError(f"action is one of {', '.join(ACTIONS)}")
            out[FIELDS[k]] = v
        elif k == "warn_pct":
            try:
                v = int(v)
            except (TypeError, ValueError) as exc:
                raise ValueError("warn_pct is a whole percentage") from exc
            if not 0 <= v <= 100:
                raise ValueError("warn_pct is between 0 (never warn) and 100")
            out[FIELDS[k]] = v
        elif k == "workflows":
            if not isinstance(v, dict):
                raise ValueError("workflows maps a workflow id to dollars")
            wf: dict[str, float] = {}
            for wid, amount in v.items():
                wid = str(wid).strip()
                try:
                    a = float(amount or 0)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"the limit for {wid} is an amount in dollars") from exc
                if a < 0:
                    raise ValueError(f"the limit for {wid} cannot be negative")
                if wid and a > 0:
                    wf[wid] = round(a, 2)
            out[FIELDS[k]] = wf
    return out


def current(root: Path) -> dict[str, Any]:
    app_settings = _server_attr("settings")
    s = app_settings.model_dump() if app_settings is not None else budgets.load_settings(root)
    return {k: s.get(f, {} if k == "workflows" else "pause" if k == "action" else 80 if k == "warn_pct" else 0) for k, f in FIELDS.items()} | {
        "timezone": s.get("timezone") or "UTC"}


def save(root: Path, changes: dict[str, Any]) -> dict[str, Any]:
    """Apply budget changes to the studio settings (through the server when it runs, so it takes
    effect at once), keeping every other setting."""
    fields = validate(changes)
    if not fields:
        return current(root)
    put = _server_attr("put_settings")
    app_settings = _server_attr("settings")
    if callable(put) and app_settings is not None:
        put({**app_settings.model_dump(), **fields})
    else:
        from server import settings as settings_mod  # noqa: PLC0415

        path = root / "settings.json"
        raw = budgets.load_settings(root)
        settings_mod.save(path, settings_mod.Settings.model_validate({**raw, **fields}))
    return current(root)


# ---------------------------------------------------------------------------
# Inbox notices
# ---------------------------------------------------------------------------


class Notices:
    def __init__(self, ctx: Any) -> None:
        self.ctx = ctx
        self.lock = threading.Lock()
        self.seen: set[str] = set()
        try:
            self.seen = set(json.loads((ctx.data_dir / "notices.json").read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            self.seen = set()

    def _save(self) -> None:
        try:
            (self.ctx.data_dir / "notices.json").write_text(json.dumps(sorted(self.seen)[-2000:]), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    def on_event(self, e: Any) -> None:
        kind = getattr(getattr(e, "kind", None), "value", getattr(e, "kind", None))
        if kind != "log":
            return
        w = (getattr(e, "data", None) or {}).get("budget_warning")
        if not isinstance(w, dict):
            return
        run_id = getattr(e, "parent_run_id", None) or e.run_id
        at = budgets.parse_ts(getattr(e, "ts", None)) or datetime.now(timezone.utc)
        root = budgets.runs_root()
        key = budgets.notice_key(run_id, w, budgets.limits(root).timezone, at)
        with self.lock:
            if key in self.seen:
                return
            self.seen.add(key)
            self._save()
        self.write(key, run_id, w, at)

    def write(self, key: str, run_id: str, w: dict[str, Any], at: datetime) -> None:
        db = _server_attr("db")
        row: dict[str, Any] = {}
        try:
            row = (db.run(run_id) if db is not None else None) or {}
        except Exception:  # noqa: BLE001
            row = {}
        st = budgets.run_state(budgets.runs_root(), run_id) or {}
        title = row.get("title") or (budgets.run_title(st) if st else run_id)
        n = budgets.notice(run_id, str(title or run_id), w)
        item = {"key": key, "kind": "spend", "title": n["title"], "body": n["body"], "who": row.get("team_id") or st.get("team_id") or "",
                "run_id": run_id, "created_at": at.isoformat()}
        if db is None:
            print(f"[{MID}] {n['title']}", file=sys.stderr)
            return
        try:
            db.upsert_inbox(item)
        except Exception as exc:  # noqa: BLE001
            print(f"[{MID}] inbox notice failed: {exc}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def register(ctx: Any) -> None:
    from fastapi import APIRouter, HTTPException  # noqa: PLC0415

    notices = Notices(ctx)
    ctx.on_event(notices.on_event)
    r = APIRouter()

    @r.get("/status")
    def _status() -> dict[str, Any]:
        return budgets.status(budgets.runs_root())

    @r.get("/history")
    def _history(days: int = 90, limit: int = 200) -> dict[str, Any]:
        since = datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 3650)))
        return {"since": since.isoformat(), "items": budgets.history(budgets.runs_root(), since, max(1, min(limit, 1000)))}

    @r.get("/runs/{run_id}/burn")
    def _burn(run_id: str) -> dict[str, Any]:
        b = budgets.run_burn(budgets.runs_root(), run_id)
        if b is None:
            raise HTTPException(404, f"run {run_id} not found")
        return b

    @r.get("/limits")
    def _limits() -> dict[str, Any]:
        return current(budgets.runs_root())

    @r.put("/limits")
    def _put_limits(body: dict[str, Any]) -> dict[str, Any]:
        try:
            return save(budgets.runs_root(), body)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    ctx.add_router(r)

    def setup(p: Any) -> None:
        p.add_argument("--json", action="store_true", help="the same data as the API, as JSON")
        p.add_argument("--history", action="store_true", help="list warnings, pauses and stops")
        p.add_argument("--run", dest="run_usd", type=float, help="limit per run in dollars (0 = none)")
        p.add_argument("--day", dest="day_usd", type=float, help="limit per day in dollars (0 = none)")
        p.add_argument("--week", dest="week_usd", type=float, help="limit per week in dollars (0 = none)")
        p.add_argument("--warn", dest="warn_pct", type=int, help="warn at this share of a limit, in percent (0 = never)")
        p.add_argument("--action", choices=ACTIONS, help="at a limit: pause and ask, stop, or only alert")
        p.add_argument("--workflow", action="append", default=[], metavar="ID=USD", help="per-run limit for a workflow (0 removes it); repeatable")

    def run(args: Any) -> int:
        root = budgets.runs_root()
        changes: dict[str, Any] = {k: getattr(args, k) for k in ("run_usd", "day_usd", "week_usd", "warn_pct", "action") if getattr(args, k) is not None}
        if args.workflow:
            wf = dict(current(root)["workflows"] or {})
            for spec in args.workflow:
                wid, sep, amount = spec.partition("=")
                if not sep or not wid.strip():
                    print(f"error: --workflow takes ID=USD, got {spec!r}")
                    return 2
                try:
                    wf[wid.strip()] = float(amount)
                except ValueError:
                    print(f"error: {amount!r} is not an amount in dollars")
                    return 2
            changes["workflows"] = wf
        if changes:
            try:
                save(root, changes)
            except ValueError as exc:
                print(f"error: {exc}")
                return 2
        if args.history:
            items = budgets.history(root, datetime.now(timezone.utc) - timedelta(days=90))
            if args.json:
                print(json.dumps(items, indent=2))
                return 0
            if not items:
                print("no budget warnings, pauses or stops in the last 90 days")
            for h in items:
                what = {"warning": "warned", "pause": f"paused ({h.get('decision') or h.get('status')})", "stop": "stopped", "over": "over the limit"}[h["kind"]]
                print(f"{str(h['ts'])[:16]}  {what:<20} {h['run_id']}  {h['title'][:60]}")
            return 0
        s = budgets.status(root)
        if args.json:
            print(json.dumps(s, indent=2))
            return 0
        lim = s["limits"]
        print(f"limits: run ${lim['run_usd']:g}, day ${lim['day_usd']:g}, week ${lim['week_usd']:g} (0 = none); at a limit: {lim['action']}; warn at {lim['warn_pct']}%")
        for p in s["periods"]:
            if p["limit"]:
                when = "reached" if p["reached"] else f"reached at this pace {datetime.fromisoformat(p['hit_at']).astimezone():%a %d %b %H:%M}" if p["hit_at"] else "not reached at this pace"
                print(f"{p['label']:<10} ${p['spent']:.2f} of ${p['limit']:.2f}, ${p['remaining']:.2f} left; projected ${p['projected']:.2f}; {when}")
            else:
                print(f"{p['label']:<10} ${p['spent']:.2f} (no limit)")
        for w in s["workflows"]:
            print(f"workflow {w['workflow']}: ${w['limit']:.2f} per run; {len(w['active'])} running; {w['over']} of {w['recent_runs']} recent runs reached it")
        f = s["forecast"]
        print(f"pace: ${f['rate_usd_per_hour']:.2f}/hour over the last {f['rate_window_h']:g} h; this week projected ${f['projected_week_usd']:.2f}")
        for o in s["other_units"]:
            print(f"not counted toward dollar limits: {o['provider']} {o['tokens']} tokens, {o['premium_requests']} premium requests this week")
        return 0

    ctx.add_command("budgets", "spending against the limits, the week's forecast and budget history; set limits", setup, run)
