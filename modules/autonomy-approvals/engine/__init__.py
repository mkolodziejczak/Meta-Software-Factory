"""Approvals: the spend-over approval point.

Listens to engine events, adds up each run's cost from ``agent.finished`` events (a sub-run's
cost counts towards its parent), and when a run crosses the spend limit it

- puts one item in the studio's Inbox (``spend:<run id>``), and
- writes a warning on the run's event log,

once per run. The limit and the on/off switch are module settings (Settings → Modules, or
``PUT /api/modules/autonomy-approvals/settings``), seeded from the profile's answers.

Routes (``/api/m/autonomy-approvals``): ``GET /status``, ``PUT /settings`` (points, alert, limit).
CLI: ``factory approvals [--points plan,before-merge] [--limit 30] [--alert on|off]``.
The other approval points (plan, before-merge, before-deploy) are prose in
``rules/approvals.md`` and the ``approve_plan`` process step; agents ask with
``swarm ask user … --kind approval``. When the points or the limit are changed at runtime, the
factory's ``rules/approvals.md`` is rewritten so every agent reads the points in force.
"""

from __future__ import annotations

import json
import sys
import threading
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel

MID = "autonomy-approvals"
POINTS: dict[str, dict[str, str]] = {
    "plan": {"label": "After the plan", "help": "The lead shows the plan and waits for approval before anything is built."},
    "before-merge": {"label": "Before merging or pushing", "help": "Nothing is merged, pushed to a shared branch or marked ready for review without approval."},
    "before-deploy": {"label": "Before deploying", "help": "Nothing is deployed, released or migrated on a shared environment without approval."},
    "spend-over": {"label": "When a run spends over the limit", "help": "An Inbox alert and a warning on the run; the agent finishes its step and asks whether to go on."},
}

RULE_HEAD = """# Approvals: where the factory stops for the person

This factory works on its own between these points and stops at each of them. Ask with
`swarm ask user "<what you want approved, self-contained>" --kind approval` and wait for the
answer. Only the lead (or a pipeline's agent for its own phase) asks; team members raise it with
the lead.

- **approve**: continue as proposed.
- **revise**: rework as the note says, then ask again.
- **reject**: stop that line of work, write what was done and why it stopped, and end the run.

An approval covers what was shown. If the work changes materially afterwards, ask again.

## Active approval points

"""
RULE_POINTS = {
    "plan": """- **plan**: after the plan is written and before any implementation starts. Summarise the goal,
  the approach, the files and interfaces it changes, the decisions taken (with the alternatives),
  the risks and what will not be done. In a process this is the `approve_plan` step; in a
  pipeline, the agent that writes the plan asks before it finishes its phase.
""",
    "before-merge": """- **before-merge**: nothing is merged, pushed to a shared branch, rebased onto one, or marked
  ready for review without approval. Show the branch, the summary of changes, how they were
  verified and what is still open. Local commits on a work branch need no approval.
""",
    "before-deploy": """- **before-deploy**: nothing is deployed, released, published, or migrated on a shared
  environment (staging, production, a shared database) without approval. Show what goes where,
  how to roll back, and what was verified.
""",
    "spend-over": """- **spend-over**: when one run has spent more than **${limit}** (the limit can be changed in
  Settings), the factory puts an alert in the Inbox. If you are told the run is over its limit,
  finish the current step, write where you are, and ask whether to continue.
""",
}
RULE_TAIL = """
## Always, whatever the points above

Irreversible or outward-facing actions are never taken without an explicit instruction in the
task or an approval: deleting data, force-pushing, closing other people's issues, sending
messages to people outside the factory, spending money.
"""


def render_rule(points: list[str], limit: float) -> str:
    """rules/approvals.md for these points (the same text the module's template renders)."""
    body = "".join(RULE_POINTS.get(p, f"- **{p}**: stop and ask for approval at this point.\n").replace("{limit}", f"{limit:g}") for p in points)
    if not points:
        body = "None. Ask only when a decision is genuinely the person's to make.\n"
    return RULE_HEAD + body + RULE_TAIL


def parse_points(value: Any) -> list[str]:
    items = value if isinstance(value, list) else str(value or "").replace(";", ",").split(",")
    out: list[str] = []
    for p in items:
        p = str(p).strip().lower()
        if p and p not in out:
            out.append(p)
    return out


class SpendWatch:
    def __init__(self, ctx: Any) -> None:
        self.ctx = ctx
        self.lock = threading.Lock()
        self.totals: dict[str, float] = {}
        self.harness: dict[str, str] = {}
        self.alerted: dict[str, float] = {}  # run id -> total when alerted
        self._load()

    # --- settings ---------------------------------------------------------
    def answered_points(self) -> list[str]:
        pts = self.ctx.answer("points", None)
        return parse_points(pts) if isinstance(pts, list) else []

    def points(self) -> list[str]:
        """The points in force: the runtime setting when one was saved, else the profile's answer."""
        stored = self.stored()
        if "points" in stored:
            return parse_points(stored["points"])
        return self.answered_points()

    def stored(self) -> dict[str, Any]:
        """This module's settings as saved (not the defaults)."""
        try:
            from swarm.modules import module_settings_path  # noqa: PLC0415

            p = module_settings_path()
            return dict((json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}).get(MID) or {})
        except Exception:  # noqa: BLE001
            return {}

    def setting(self, key: str, default: Any) -> Any:
        try:
            from swarm.modules import module_setting  # noqa: PLC0415

            v = module_setting(MID, key, None)
        except Exception:  # noqa: BLE001
            v = None
        return default if v is None else v

    def enabled(self) -> bool:
        return bool(self.setting("spend_alert", "spend-over" in self.points()))

    def limit(self) -> float:
        try:
            return float(self.setting("spend_limit_usd", self.ctx.answer("spend_limit_usd", 20) or 20))
        except (TypeError, ValueError):
            return 20.0

    # --- persistence (alerts survive a restart; totals are re-seeded from the run table) ---
    def _path(self):  # noqa: ANN202
        return self.ctx.data_dir / "spend_alerts.json"

    def _load(self) -> None:
        try:
            self.alerted = {k: float(v) for k, v in json.loads(self._path().read_text(encoding="utf-8")).items()}
        except Exception:  # noqa: BLE001
            self.alerted = {}

    def _save(self) -> None:
        try:
            self._path().write_text(json.dumps(self.alerted, indent=1), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    # --- the listener -------------------------------------------------------
    def on_event(self, e: Any) -> None:
        kind = getattr(getattr(e, "kind", None), "value", getattr(e, "kind", None))
        if kind != "agent.finished":
            return
        cost = (getattr(e, "data", None) or {}).get("cost_usd")
        if not isinstance(cost, (int, float)) or cost <= 0:
            return
        run_id = getattr(e, "parent_run_id", None) or e.run_id
        with self.lock:
            if run_id not in self.totals:
                self.totals[run_id] = self._seed(run_id)
            self.totals[run_id] += float(cost)
            self.harness.setdefault(run_id, getattr(e, "harness_id", "") or "")
            total = self.totals[run_id]
            if not self.enabled() or run_id in self.alerted:
                return
            limit = self.limit()
            if limit <= 0 or total <= limit:
                return
            self.alerted[run_id] = total
            self._save()
        # Outside the lock: these emit events that come back through on_event.
        threading.Thread(target=self._alert, args=(run_id, total, limit), daemon=True).start()

    def _seed(self, run_id: str) -> float:
        """A run seen for the first time (e.g. resumed after a restart): start from its recorded cost."""
        db = _server_attr("db")
        try:
            row = db.run(run_id) if db is not None else None
            return float((row or {}).get("cost_usd") or 0.0)
        except Exception:  # noqa: BLE001
            return 0.0

    def _alert(self, run_id: str, total: float, limit: float) -> None:
        msg = f"Run {run_id} has spent ${total:.2f}, over the ${limit:.2f} approval limit."
        body = (msg + " It keeps running. Open it to watch or cancel it; to change the limit, "
                "Factory → Modules → Approvals.")
        db = _server_attr("db")
        if db is not None:
            try:
                row = db.run(run_id) or {}
                db.upsert_inbox({
                    "key": f"spend:{run_id}", "kind": "spend", "title": f"Spend over ${limit:.0f}: {row.get('title') or row.get('harness_id') or run_id}",
                    "body": body, "who": row.get("team_id") or row.get("harness_id") or "", "run_id": run_id,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                })
            except Exception as exc:  # noqa: BLE001
                print(f"[{MID}] inbox item failed: {exc}", file=sys.stderr)
        note = _server_attr("_note")
        if callable(note):
            try:
                note(run_id, self.harness.get(run_id, ""), msg, level="warn", module=MID, total_usd=round(total, 4), limit_usd=limit)
            except Exception as exc:  # noqa: BLE001
                print(f"[{MID}] run note failed: {exc}", file=sys.stderr)
        if db is None and not callable(note):
            print(f"[{MID}] {msg}", file=sys.stderr)

    # --- the rule file every agent reads ----------------------------------------
    def rule_path(self):  # noqa: ANN202
        from swarm import factory  # noqa: PLC0415

        return factory.root() / "rules" / "approvals.md"

    def sync_rule(self, force: bool = False) -> bool:
        """Rewrite rules/approvals.md when the points or the limit were changed at runtime."""
        stored = self.stored()
        if not force and not ({"points", "spend_limit_usd"} & set(stored)):
            return False  # nothing changed since generation: the generated file stands
        text = render_rule(self.points(), self.limit())
        try:
            p = self.rule_path()
            if p.exists() and p.read_text(encoding="utf-8") == text:
                return False
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            return True
        except OSError as exc:
            print(f"[{MID}] could not write rules/approvals.md: {exc}", file=sys.stderr)
            return False

    def save(self, points: list[str] | None = None, spend_alert: bool | None = None, limit: float | None = None) -> dict[str, Any]:
        from swarm.modules import save_module_settings  # noqa: PLC0415

        values: dict[str, Any] = {}
        if points is not None:
            unknown = [p for p in points if p not in POINTS]
            if unknown:
                raise ValueError(f"unknown approval point(s): {', '.join(unknown)}; known: {', '.join(POINTS)}")
            values["points"] = ",".join(points)
            if spend_alert is None:
                spend_alert = "spend-over" in points
        if spend_alert is not None:
            values["spend_alert"] = bool(spend_alert)
        if limit is not None:
            if limit < 0:
                raise ValueError("the spend limit cannot be negative")
            values["spend_limit_usd"] = int(round(limit))
        if values:
            save_module_settings(MID, values)
            self.sync_rule(force=True)
        return self.status()

    def status(self) -> dict[str, Any]:
        self.sync_rule()  # settings may have been changed through the generic settings API
        limit = self.limit()
        with self.lock:
            runs = sorted(({"run_id": k, "cost_usd": round(v, 4), "over": v > limit, "alerted": k in self.alerted}
                           for k, v in self.totals.items()), key=lambda r: -r["cost_usd"])
            alerted = dict(self.alerted)
        db = _server_attr("db")
        alerts = []
        for rid, total in alerted.items():
            row: dict[str, Any] = {}
            try:
                row = (db.run(rid) if db is not None else None) or {}
            except Exception:  # noqa: BLE001
                row = {}
            alerts.append({"run_id": rid, "title": row.get("title") or row.get("harness_id") or rid, "status": row.get("status"),
                           "cost_usd": round(float(row.get("cost_usd") or total), 4), "alerted_at_usd": round(total, 4),
                           "at": row.get("finished_at") or row.get("started_at") or row.get("created_at")})
        alerts.sort(key=lambda a: str(a.get("at") or ""), reverse=True)
        running = []
        sched = _server_attr("scheduler")
        if sched is not None and db is not None:
            try:
                for rid in sched.snapshot()["active"]:
                    row = db.run(rid) or {}
                    cost = max(float(row.get("cost_usd") or 0), self.totals.get(rid, 0.0))
                    running.append({"run_id": rid, "title": row.get("title") or rid, "cost_usd": round(cost, 4), "over": limit > 0 and cost > limit})
            except Exception:  # noqa: BLE001
                running = []
        points = self.points()
        return {"points": points, "spend_alert": self.enabled(), "spend_limit_usd": limit,
                "points_from": "settings" if "points" in self.stored() else "profile",
                "known_points": [{"id": k, **v, "on": k in points} for k, v in POINTS.items()],
                "runs": runs[:50], "alerted": alerted, "alerts": alerts[:20], "running": running}


class Settings(BaseModel):
    points: list[str] | None = None
    spend_alert: bool | None = None
    spend_limit_usd: float | None = None


def _server_attr(name: str) -> Any:
    """The studio server's object, when the engine runs inside it (never imported from here)."""
    mod = sys.modules.get("server.app")
    return getattr(mod, name, None) if mod is not None else None


def register(ctx: Any) -> None:
    from fastapi import APIRouter, HTTPException  # noqa: PLC0415

    watch = SpendWatch(ctx)
    points = watch.points()
    ctx.set_settings({
        "points": {"type": "string", "default": ",".join(points), "label": "Approval points",
                   "help": "Comma-separated: " + ", ".join(POINTS) + ". Changing them rewrites rules/approvals.md."},
        "spend_alert": {"type": "bool", "default": "spend-over" in points, "label": "Alert when a run spends over the limit",
                        "help": "Puts an item in the Inbox and a warning on the run, once per run."},
        "spend_limit_usd": {"type": "int", "default": int(ctx.answer("spend_limit_usd", 20) or 20), "label": "Spend limit per run (USD)",
                            "help": "A run's cost includes its sub-runs."},
    })
    ctx.on_event(watch.on_event)
    ctx.on_startup(lambda: watch.sync_rule())

    r = APIRouter()

    @r.get("/status")
    def _status() -> dict[str, Any]:
        return watch.status()

    @r.put("/settings")
    def _settings(body: Settings) -> dict[str, Any]:
        try:
            return watch.save(body.points, body.spend_alert, body.spend_limit_usd)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    ctx.add_router(r)

    def setup(p: Any) -> None:
        p.add_argument("--json", action="store_true")
        p.add_argument("--points", help="the approval points in force, comma-separated (" + ", ".join(POINTS) + "; empty for none)")
        p.add_argument("--limit", type=float, help="spend limit per run, USD")
        p.add_argument("--alert", choices=["on", "off"], help="the spend alert")

    def run(args: Any) -> int:
        if args.points is not None or args.limit is not None or args.alert is not None:
            try:
                watch.save(parse_points(args.points) if args.points is not None else None,
                           None if args.alert is None else args.alert == "on", args.limit)
            except ValueError as exc:
                print(f"error: {exc}")
                return 2
        s = watch.status()
        if args.json:
            print(json.dumps(s, indent=2))
            return 0
        print(f"approval points: {', '.join(s['points']) or 'none'}")
        print(f"spend alert: {'on' if s['spend_alert'] else 'off'}, limit ${s['spend_limit_usd']:.2f} per run")
        print("change them with --points/--limit/--alert, on Factory > Modules > Approvals, or PUT /api/m/autonomy-approvals/settings")
        return 0

    ctx.add_command("approvals", "approval points and the spend limit of this factory", setup, run)
