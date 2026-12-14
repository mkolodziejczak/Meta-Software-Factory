"""Persistent state for one run — the generic successor to ``BuilderState``.

Same atomic ``tmp.{pid}`` + ``os.replace()`` write, same unknown-key
passthrough so another tool's keys survive, same loud ``update()`` that rejects
typo'd names. What changed: the Builder carried thirty hand-named fields
(``setup_report_file``, ``mobile_test_summary_file``…) because its phases were
hardcoded. Here the harness spec names the phases and artifacts, so the state
stores *generic* ledgers keyed by those ids — a new phase in a spec needs no new
Python field.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, PrivateAttr

RunStatus = Literal[
    "pending",
    "running",
    "waiting_rate_limit",
    "paused",  # awaiting a human decision
    "completed",
    "failed",
    "cancelled",
]

PhaseStatus = Literal["pending", "running", "waiting", "passed", "failed", "skipped"]

_SAVE_LOCK = threading.RLock()
STATE_FILENAME = "run_state.json"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# Windows refuses to replace a file another handle has open — a studio request
# reading the state at the moment the runner saves it is enough. Both sides wait
# the reader out instead of failing (a failed save used to strand a run in
# `pending` with nothing in the log).
_RETRIES = 50
_RETRY_S = 0.02


def replace_retrying(src: Path, dst: Path) -> None:
    """``src.replace(dst)``, retried while another process holds ``dst`` open (Windows)."""
    for _ in range(_RETRIES):
        try:
            src.replace(dst)
            return
        except PermissionError:
            time.sleep(_RETRY_S)
    src.replace(dst)


def _read_retrying(path: Path) -> str:
    for _ in range(_RETRIES):
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:
            time.sleep(_RETRY_S)
    return path.read_text(encoding="utf-8")


class PhaseRecord(BaseModel):
    """What happened to one phase (or one item/round of one phase)."""

    phase_id: str
    status: PhaseStatus = "pending"
    started_at: str | None = None
    finished_at: str | None = None
    # For foreach items / until rounds — the record key includes them.
    item: str | None = None
    round: int | None = None
    attempts: int = 0
    error: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


class RunState(BaseModel):
    """Flat, atomic, forward-compatible run document."""

    run_id: str
    harness_id: str
    harness_dir: str
    workspace: str
    run_dir: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    parent_run_id: str | None = None
    # The user-facing composition this run came from (None for CLI-composed
    # pipelines and consult sessions).
    team_id: str | None = None
    process_id: str | None = None
    title: str | None = None
    # The run this one continues (same who/where, briefed with its outcome).
    continues: str | None = None
    # conversation key (a session owner, e.g. "lead", "qa_lead") -> the provider
    # session to resume for its next turn: {provider, session_id, workspace,
    # phase, at, inherited_from?}. A continuation copies the previous run's.
    sessions: dict[str, dict[str, Any]] = Field(default_factory=dict)

    status: RunStatus = "pending"
    current_phase: str | None = None
    created_at: str = Field(default_factory=utc_now)
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None

    # phase_id (or "phase_id[item]" / "phase_id#round") -> record
    phases: dict[str, PhaseRecord] = Field(default_factory=dict)
    # artifact id -> absolute path, once produced. Foreach items use "id[item]".
    artifacts: dict[str, str] = Field(default_factory=dict)
    # Free-form key/values gates and agents may set for `when`/`until` predicates.
    vars: dict[str, Any] = Field(default_factory=dict)
    # Documentation files discovered from a `docs`-kind input.
    doc_paths: list[str] = Field(default_factory=list)
    repos: list[str] = Field(default_factory=list)

    # Aggregate cost across every agent in the run.
    total_cost_usd: float = 0.0
    # Copilot CLI's measure instead of dollars.
    total_premium_requests: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    agent_invocations: int = 0

    # The question this run is parked on, if any (status == "paused").
    paused_on: str | None = None

    rate_limit_wait_until: str | None = None
    rate_limit_events: int = 0

    _passthrough: dict[str, Any] = PrivateAttr(default_factory=dict)

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    @staticmethod
    def state_path(run_dir: str | Path) -> Path:
        return Path(run_dir) / STATE_FILENAME

    @classmethod
    def load(cls, run_dir: str | Path) -> RunState:
        path = cls.state_path(run_dir)
        raw = json.loads(_read_retrying(path))
        known = set(cls.model_fields)
        state = cls.model_validate({k: v for k, v in raw.items() if k in known})
        state._passthrough = {k: v for k, v in raw.items() if k not in known}
        return state

    def save(self) -> Path:
        # Concurrent phases (for-each items) save from several threads; serialise the
        # write so the temp file and the replace never race (Windows refuses otherwise).
        with _SAVE_LOCK:
            path = self.state_path(self.run_dir)
            path.parent.mkdir(parents=True, exist_ok=True)
            merged = {**self._passthrough, **self.model_dump(mode="json")}
            tmp = path.parent / f"{path.name}.tmp.{os.getpid()}"
            tmp.write_text(json.dumps(merged, indent=2), encoding="utf-8")
            replace_retrying(tmp, path)
            return path

    def update(self, **kwargs: Any) -> RunState:
        unknown = set(kwargs) - set(type(self).model_fields)
        if unknown:
            raise KeyError(f"unknown run state key(s): {sorted(unknown)}")
        for k, v in kwargs.items():
            setattr(self, k, v)
        return self.save() and self

    # ------------------------------------------------------------------
    # Phase ledger
    # ------------------------------------------------------------------

    @staticmethod
    def record_key(phase_id: str, *, item: str | None = None, round: int | None = None) -> str:
        key = phase_id
        if item is not None:
            key += f"[{item}]"
        if round is not None:
            key += f"#{round}"
        return key

    def phase_record(
        self, phase_id: str, *, item: str | None = None, round: int | None = None
    ) -> PhaseRecord:
        key = self.record_key(phase_id, item=item, round=round)
        rec = self.phases.get(key)
        if rec is None:
            rec = PhaseRecord(phase_id=phase_id, item=item, round=round)
            self.phases[key] = rec
        return rec

    def phase_status(
        self, phase_id: str, *, item: str | None = None, round: int | None = None
    ) -> PhaseStatus:
        key = self.record_key(phase_id, item=item, round=round)
        rec = self.phases.get(key)
        return rec.status if rec else "pending"

    def mark_phase(
        self,
        phase_id: str,
        status: PhaseStatus,
        *,
        item: str | None = None,
        round: int | None = None,
        error: str | None = None,
        **detail: Any,
    ) -> PhaseRecord:
        rec = self.phase_record(phase_id, item=item, round=round)
        rec.status = status
        now = utc_now()
        if status == "running":
            rec.started_at = rec.started_at or now
            rec.attempts += 1
            self.current_phase = phase_id
        elif status in ("passed", "failed", "skipped"):
            rec.finished_at = now
        if error is not None:
            rec.error = error
        if detail:
            rec.detail.update(detail)
        self.save()
        return rec

    # ------------------------------------------------------------------
    # Artifacts / cost / waits
    # ------------------------------------------------------------------

    def set_artifact(self, artifact_id: str, path: str, *, item: str | None = None) -> None:
        key = artifact_id if item is None else f"{artifact_id}[{item}]"
        self.artifacts[key] = str(path)
        self.save()

    def artifact(self, artifact_id: str, *, item: str | None = None) -> str | None:
        if item is not None:
            hit = self.artifacts.get(f"{artifact_id}[{item}]")
            if hit:
                return hit
        return self.artifacts.get(artifact_id)

    def add_cost(self, *, cost_usd: float, input_tokens: int, output_tokens: int, premium_requests: int = 0) -> None:
        self.total_cost_usd += cost_usd
        self.total_premium_requests += premium_requests
        self.total_input_tokens += input_tokens
        self.total_output_tokens += output_tokens
        self.agent_invocations += 1
        self.save()

    def set_wait(self, until_iso: str | None) -> None:
        if until_iso:
            self.update(
                status="waiting_rate_limit",
                rate_limit_wait_until=until_iso,
                rate_limit_events=self.rate_limit_events + 1,
            )
        else:
            self.update(status="running", rate_limit_wait_until=None)

    def finish(self, status: RunStatus, error: str | None = None) -> RunState:
        return self.update(status=status, finished_at=utc_now(), error=error, current_phase=None)
