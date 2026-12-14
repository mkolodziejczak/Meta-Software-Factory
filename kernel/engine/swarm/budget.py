"""Spending limits that are enforced, not just reported.

Limits live in the studio settings (``runs/settings.json``): per run, per day, per week, in
dollars (the unit Claude Code and Pi report; token- and request-counted coding agents are shown
in Spend but cannot be held to a dollar limit). The engine checks them before every agent
session. When one is reached:

- ``pause`` (default): the run parks on an approval question. Approve allows one more
  increment (the same size as the limit that was hit, for this run), reject stops the run.
- ``stop``: the run fails with the reason.
- ``alert``: a warning event, and the run continues.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

PHASE = "_budget"


@dataclass
class Limits:
    run_usd: float = 0.0
    day_usd: float = 0.0
    week_usd: float = 0.0
    action: str = "pause"
    timezone: str = "UTC"
    # Per-run limits for particular workflows (process or pipeline id -> dollars).
    workflows: dict[str, float] | None = None
    # Warn (an event the budget views turn into an Inbox notice) at this share of a limit; 0 = never.
    warn_pct: int = 80

    @property
    def any(self) -> bool:
        return bool(self.run_usd or self.day_usd or self.week_usd or any((self.workflows or {}).values()))


def load_limits(runs_root: Path) -> Limits:
    f = runs_root / "settings.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        data = {}
    return Limits(
        run_usd=float(data.get("budget_run_usd") or 0), day_usd=float(data.get("budget_day_usd") or 0),
        week_usd=float(data.get("budget_week_usd") or 0), action=str(data.get("budget_action") or "pause"),
        timezone=str(data.get("timezone") or "UTC"),
        workflows={k: float(v) for k, v in (data.get("budget_workflows") or {}).items() if v},
        warn_pct=int(data.get("budget_warn_pct") if data.get("budget_warn_pct") is not None else 80),
    )


def workflow_of(state: Any) -> str:
    """The workflow a run follows: its process, or its pipeline (harness) id."""
    if getattr(state, "process_id", None):
        return str(state.process_id)
    hid = str(getattr(state, "harness_id", "") or "")
    return hid.split("__", 1)[1] if "__" in hid else hid


def _candidates(state: Any, runs_root: Path, limits: Limits) -> list[tuple[str, str, float, float]]:
    from swarm import insights  # noqa: PLC0415

    day_start, week_start = period_starts(limits.timezone)
    out = []
    wf = workflow_of(state)
    wf_limit = float((limits.workflows or {}).get(wf) or 0)
    if wf_limit:
        out.append((f"workflow:{wf}", f"this run of {wf}", wf_limit, float(state.total_cost_usd or 0)))
    if limits.run_usd:
        out.append(("run", "this run", limits.run_usd, float(state.total_cost_usd or 0)))
    if limits.day_usd:
        out.append(("day", "today", limits.day_usd, insights.period_spend_usd(day_start, runs_root)))
    if limits.week_usd:
        out.append(("week", "this week", limits.week_usd, insights.period_spend_usd(week_start, runs_root)))
    return out


def warnings(state: Any, runs_root: Path) -> list[dict[str, Any]]:
    """Limits this run's spending has passed the warning share of, not yet warned about."""
    limits = load_limits(runs_root)
    if not limits.any or not limits.warn_pct:
        return []
    allow = dict((state.vars or {}).get("_budget_allow") or {})
    warned = set((state.vars or {}).get("_budget_warned") or [])
    out = []
    for scope, label, limit, spent in _candidates(state, runs_root, limits):
        ceiling = limit + float(allow.get(scope, 0))
        key = f"{scope}@{ceiling}"
        if key not in warned and spent >= ceiling * limits.warn_pct / 100 and spent < ceiling:
            out.append({"scope": scope, "label": label, "limit": limit, "ceiling": ceiling, "spent": spent, "pct": limits.warn_pct, "key": key})
    return out


def _tz(name: str):
    try:
        from zoneinfo import ZoneInfo  # noqa: PLC0415

        return ZoneInfo(name)
    except Exception:  # noqa: BLE001
        return timezone.utc


def period_starts(tz_name: str, now: datetime | None = None) -> tuple[datetime, datetime]:
    tz = _tz(tz_name)
    local = (now or datetime.now(timezone.utc)).astimezone(tz)
    day = local.replace(hour=0, minute=0, second=0, microsecond=0)
    week = day - timedelta(days=day.weekday())
    return day.astimezone(timezone.utc), week.astimezone(timezone.utc)


def check(state: Any, runs_root: Path) -> dict[str, Any] | None:
    """The first limit this run would now exceed, or None. Approved extensions are in
    state.vars['_budget_allow'] ({scope: extra_usd})."""
    limits = load_limits(runs_root)
    if not limits.any:
        return None
    allow = dict((state.vars or {}).get("_budget_allow") or {})
    for scope, label, limit, spent in _candidates(state, runs_root, limits):
        ceiling = limit + float(allow.get(scope, 0))
        if spent >= ceiling:
            return {"scope": scope, "label": label, "limit": limit, "ceiling": ceiling, "spent": spent, "action": limits.action}
    return None


def question_text(hit: dict[str, Any], title: str) -> str:
    return (f"[budget] Spending {hit['label']} has reached ${hit['spent']:.2f} (limit ${hit['ceiling']:.2f}). "
            f"Continue \"{title}\" and allow ${hit['limit']:.2f} more for {hit['label']}?")
