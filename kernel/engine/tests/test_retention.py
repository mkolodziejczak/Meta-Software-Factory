"""Retention selection and run continuation briefs."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from server.settings import Settings, select_expired


def _row(run_id: str, status: str, days_ago: float, **extra):
    when = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
    return {"run_id": run_id, "status": status, "created_at": when, "finished_at": when if status not in ("running", "pending") else None, "pinned": 0, **extra}


def test_select_expired_respects_retention_pins_and_live_runs():
    s = Settings(retention_days=30, keep_failed_days=7)
    rows = [
        _row("old_done", "completed", 31),
        _row("fresh_done", "completed", 29),
        _row("old_pinned", "completed", 400, pinned=1),
        _row("old_running", "running", 60),
        _row("failed_8d", "failed", 8),
        _row("failed_6d", "failed", 6),
        _row("cancelled_40d", "cancelled", 40),
        _row("no_dates", "completed", 100, created_at=None, finished_at=None),
    ]
    got = {r["run_id"] for r in select_expired(rows, s)}
    assert got == {"old_done", "failed_8d", "cancelled_40d"}


def test_continuation_inputs_carry_the_task_only(tmp_path: Path, monkeypatch):
    """The previous run's content is NOT copied into inputs; the engine digests it per position at run time."""
    monkeypatch.setenv("SWARM_RUNS", str(tmp_path / "runs"))
    monkeypatch.setenv("SWARM_DB", str(tmp_path / "runs" / "swarm.db"))
    from server.app import continuation_inputs
    from swarm.state import RunState

    prev = RunState(run_id="R1", harness_id="solo", harness_dir=str(tmp_path), workspace=str(tmp_path), run_dir=str(tmp_path / "runs" / "R1"), inputs={"task": "Add a /health endpoint", "docs_path": "docs", "conversation_so_far": "old thread"}, team_id="solo", status="completed")
    inputs = continuation_inputs(prev, "Now document it in the README")
    assert inputs == {"task": "Now document it in the README", "docs_path": "docs"}
