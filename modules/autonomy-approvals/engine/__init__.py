"""Approvals: the spend-over approval point.

Listens to engine events, adds up each run's cost from ``agent.finished`` events (a sub-run's
cost counts towards its parent), and when a run crosses the spend limit it

- puts one item in the studio's Inbox (``spend:<run id>``), and
- writes a warning on the run's event log,

once per run. The limit and the on/off switch are module settings (Settings → Modules, or
``PUT /api/modules/autonomy-approvals/settings``), seeded from the profile's answers.

Routes (``/api/m/autonomy-approvals``): ``GET /status``. CLI: ``factory approvals``.
The other approval points (plan, before-merge, before-deploy) are prose in
``rules/approvals.md`` and the ``approve_plan`` process step; agents ask with
``swarm ask user … --kind approval``.
"""

from __future__ import annotations

import json
import sys
import threading
from datetime import datetime, timezone
from typing import Any

MID = "autonomy-approvals"


class SpendWatch:
    def __init__(self, ctx: Any) -> None:
        self.ctx = ctx
        self.lock = threading.Lock()
        self.totals: dict[str, float] = {}
        self.harness: dict[str, str] = {}
        self.alerted: dict[str, float] = {}  # run id -> total when alerted
        self._load()

    # --- settings ---------------------------------------------------------
    def points(self) -> list[str]:
        pts = self.ctx.answer("points", None)
        return list(pts) if isinstance(pts, list) else []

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
                "Settings → Modules → autonomy-approvals.")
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

    def status(self) -> dict[str, Any]:
        limit = self.limit()
        with self.lock:
            runs = sorted(({"run_id": k, "cost_usd": round(v, 4), "over": v > limit, "alerted": k in self.alerted}
                           for k, v in self.totals.items()), key=lambda r: -r["cost_usd"])
            alerted = dict(self.alerted)
        return {"points": self.points(), "spend_alert": self.enabled(), "spend_limit_usd": limit,
                "runs": runs[:50], "alerted": alerted}


def _server_attr(name: str) -> Any:
    """The studio server's object, when the engine runs inside it (never imported from here)."""
    mod = sys.modules.get("server.app")
    return getattr(mod, name, None) if mod is not None else None


def register(ctx: Any) -> None:
    from fastapi import APIRouter  # noqa: PLC0415

    watch = SpendWatch(ctx)
    points = watch.points()
    ctx.set_settings({
        "spend_alert": {"type": "bool", "default": "spend-over" in points, "label": "Alert when a run spends over the limit",
                        "help": "Puts an item in the Inbox and a warning on the run, once per run."},
        "spend_limit_usd": {"type": "int", "default": int(ctx.answer("spend_limit_usd", 20) or 20), "label": "Spend limit per run (USD)",
                            "help": "A run's cost includes its sub-runs."},
    })
    ctx.on_event(watch.on_event)

    r = APIRouter()

    @r.get("/status")
    def _status() -> dict[str, Any]:
        return watch.status()

    ctx.add_router(r)

    def setup(p: Any) -> None:
        p.add_argument("--json", action="store_true")

    def run(args: Any) -> int:
        s = watch.status()
        if args.json:
            print(json.dumps(s, indent=2))
            return 0
        print(f"approval points: {', '.join(s['points']) or 'none'}")
        print(f"spend alert: {'on' if s['spend_alert'] else 'off'}, limit ${s['spend_limit_usd']:.2f} per run")
        print("change them in Settings > Modules, or PUT /api/modules/autonomy-approvals/settings")
        return 0

    ctx.add_command("approvals", "approval points and the spend limit of this factory", setup, run)
