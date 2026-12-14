"""Studio settings — a small JSON file next to the runs, editable from the UI.

Retention is the one that matters: runs are kept for ``retention_days`` (30 by
default) and then removed — directory and database rows — unless pinned. A
pinned run is kept forever. Cleanup runs at startup and hourly.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from swarm.state import replace_retrying


def local_timezone() -> str:
    """This machine's IANA zone (e.g. "America/New_York"), or UTC if it cannot be told."""
    try:
        from tzlocal import get_localzone_name

        return get_localzone_name() or "UTC"
    except Exception:  # noqa: BLE001
        return "UTC"


class Settings(BaseModel):
    # The coding agent for everything that does not name its own; empty = picked from what is installed.
    default_provider: str = Field(default="", description="Coding agent for every team, role and standing agent that names none")
    default_model: str = Field(default="", description="Its model; empty = that coding agent's own default")
    retention_days: int = Field(default=30, ge=1, le=3650, description="Keep finished runs this long; pinned runs are kept forever")
    keep_failed_days: int | None = Field(default=None, ge=1, le=3650, description="Optional shorter retention for failed/cancelled runs")
    max_concurrent_runs: int = Field(default=4, ge=1, le=64, description="Applies after a server restart")
    cleanup_enabled: bool = True
    # Notifications and schedules.
    slack_webhook_url: str = Field(default="", description="Slack incoming webhook; `swarm notify` and scheduled deliveries post here")
    timezone: str = Field(default_factory=local_timezone, description="IANA zone the recipe schedules are read in; defaults to this machine's")
    schedules_enabled: bool = True
    default_chat_agent: str = Field(default="", description="The standing agent a Slack DM or @mention talks to when it names none")
    budget_run_usd: float = Field(default=0, ge=0, description="Spending limit per run in dollars; 0 = none")
    budget_day_usd: float = Field(default=0, ge=0, description="Spending limit per day (studio timezone); 0 = none")
    budget_week_usd: float = Field(default=0, ge=0, description="Spending limit per week, Monday to Sunday; 0 = none")
    budget_action: str = Field(default="pause", description="At a limit: pause (ask to continue), stop, or alert")
    budget_workflows: dict[str, float] = Field(default_factory=dict, description="Per-run limits for particular workflows (id -> dollars)")
    budget_warn_pct: int = Field(default=80, ge=0, le=100, description="Warn at this share of a limit; 0 = never")
    question_timeout_h: int = Field(default=24, ge=0, le=720, description="Fail a run parked on an unanswered question after this long; 0 = wait forever")


def load(path: Path) -> Settings:
    if path.exists():
        try:
            return Settings.model_validate(json.loads(path.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            pass
    return Settings()


def save(path: Path, s: Settings) -> Settings:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(s.model_dump_json(indent=2), encoding="utf-8")
    replace_retrying(tmp, path)  # Windows: a reader holding the file makes a bare replace fail
    return s


def select_expired(rows: list[dict[str, Any]], s: Settings, now: datetime | None = None) -> list[dict[str, Any]]:
    """Which runs are past retention. Pure, so it is testable without a database.

    A run's age is measured from when it finished (or was created, if it never
    ran). Live and pending runs are never selected; pinned runs never are.
    """
    now = now or datetime.now(timezone.utc)
    out = []
    for r in rows:
        if r.get("pinned"):
            continue
        status = r.get("status")
        if status in ("running", "pending", "waiting_rate_limit", "paused"):
            continue
        days = s.retention_days
        if status in ("failed", "cancelled") and s.keep_failed_days:
            days = min(days, s.keep_failed_days)
        stamp = r.get("finished_at") or r.get("created_at")
        if not stamp:
            continue
        try:
            when = datetime.fromisoformat(str(stamp))
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if when < now - timedelta(days=days):
            out.append(r)
    return out


def remove_run_files(run_dir: str | None) -> None:
    if not run_dir:
        return
    p = Path(run_dir)
    if p.exists() and p.is_dir():
        shutil.rmtree(p, ignore_errors=True)
