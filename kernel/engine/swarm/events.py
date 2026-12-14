"""Typed events — the engine's only output channel and the monitor's only input.

Every observable thing the engine does is one ``Event``: a phase starting, an
agent calling a tool, a gate returning a verdict, a rate-limit wait beginning.
The engine never prints for a human directly; it emits, and sinks decide whether
that means a SQLite row, a WebSocket frame, or a line on stdout. That is what
makes observability uniform across every harness in the library instead of a
per-harness afterthought.

The ``EventKind`` enum is closed on purpose. A free-form string would let a new
step type invent ``"agent_done"`` next to the existing ``agent.finished`` and the
dashboard would silently show nothing for it.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class EventKind(str, Enum):
    # --- run lifecycle ----------------------------------------------------
    RUN_STARTED = "run.started"
    RUN_RESUMED = "run.resumed"
    RUN_FINISHED = "run.finished"
    RUN_FAILED = "run.failed"
    RUN_CANCELLED = "run.cancelled"
    RUN_PAUSED = "run.paused"  # waiting on a human decision

    # --- phase lifecycle --------------------------------------------------
    PHASE_STARTED = "phase.started"
    PHASE_FINISHED = "phase.finished"
    PHASE_SKIPPED = "phase.skipped"  # `when` was false, or resume said done
    PHASE_FAILED = "phase.failed"

    # --- loops / fan-out --------------------------------------------------
    ROUND_STARTED = "round.started"
    ROUND_FINISHED = "round.finished"
    ITEM_STARTED = "item.started"
    ITEM_FINISHED = "item.finished"
    ITEM_FAILED = "item.failed"

    # --- agents -----------------------------------------------------------
    AGENT_STARTED = "agent.started"
    AGENT_MESSAGE = "agent.message"  # an assistant text block
    AGENT_TOOL_USE = "agent.tool_use"
    AGENT_TOOL_RESULT = "agent.tool_result"
    AGENT_HEARTBEAT = "agent.heartbeat"  # periodic "still alive, last did X"
    AGENT_FINISHED = "agent.finished"
    AGENT_FAILED = "agent.failed"
    AGENT_RETRY = "agent.retry"  # transport retry, NOT a rate limit

    # --- gates ------------------------------------------------------------
    GATE_STARTED = "gate.started"
    GATE_VERDICT = "gate.verdict"

    # --- debate -----------------------------------------------------------
    DEBATE_ENTRY_FINISHED = "debate.entry_finished"
    DEBATE_VERDICT = "debate.verdict"

    # --- subscription / cost ------------------------------------------------
    RATE_LIMIT_WAIT = "ratelimit.wait"
    RATE_LIMIT_RESUMED = "ratelimit.resumed"
    RATE_LIMIT_EXIT = "ratelimit.exit"
    COST_SAMPLE = "cost.sample"  # tokens + usd for one agent turn/session

    # --- task board -------------------------------------------------------
    BOARD_UPDATED = "board.updated"  # data carries the full snapshot

    # --- message bus ------------------------------------------------------
    MESSAGE_SENT = "message.sent"  # a role-to-role message on the bus
    CHANNEL_OPENED = "channel.opened"  # the lead opened a channel at runtime
    QUESTION_ASKED = "question.asked"  # an agent needs a decision only the person can make
    QUESTION_ANSWERED = "question.answered"
    QUESTION_CLOSED = "question.closed"  # cancelled, expired, or handed to a caller

    # --- artifacts / misc -------------------------------------------------
    ARTIFACT_WRITTEN = "artifact.written"
    ARTIFACT_MISSING = "artifact.missing"
    WORKTREE_CREATED = "worktree.created"
    WORKTREE_MERGED = "worktree.merged"
    LOG = "log"


Level = str  # "debug" | "info" | "warn" | "error"


class Event(BaseModel):
    """One observable fact about a run.

    ``phase_path`` is the ancestor chain (``["implement", "implement_task"]``) so
    a nested phase inside a foreach inside a group can be located in the graph;
    ``item`` and ``round`` disambiguate the same phase running many times.
    ``agent_session`` ties a stream of tool events to one CLI process.
    """

    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    ts: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    seq: int = 0  # monotonic within a run; assigned by the bus
    kind: EventKind
    run_id: str
    harness_id: str
    level: Level = "info"

    phase_id: str | None = None
    phase_path: list[str] = Field(default_factory=list)
    round: int | None = None
    item: str | None = None
    agent_id: str | None = None
    agent_session: str | None = None
    # Child run this event belongs to when emitted by a subharness.
    parent_run_id: str | None = None

    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)

    def to_json(self) -> str:
        return self.model_dump_json()


# Sinks receive every event synchronously on the emitting thread. Keep them fast;
# anything slow (network) belongs behind a queue inside the sink.
Sink = Callable[[Event], None]


class EventBus:
    """Fan-out from one emitter to many sinks, with per-run sequencing.

    The sequence number is assigned here under a lock so the SQLite sink and the
    WebSocket sink never disagree about ordering, and so the monitor can detect a
    gap after a reconnect and backfill from the database.
    """

    def __init__(self) -> None:
        self._sinks: list[Sink] = []
        self._seq: dict[str, int] = {}
        self._lock = threading.Lock()

    def subscribe(self, sink: Sink) -> Callable[[], None]:
        with self._lock:
            self._sinks.append(sink)

        def unsubscribe() -> None:
            with self._lock:
                if sink in self._sinks:
                    self._sinks.remove(sink)

        return unsubscribe

    def emit(self, event: Event) -> Event:
        with self._lock:
            self._seq[event.run_id] = self._seq.get(event.run_id, 0) + 1
            event.seq = self._seq[event.run_id]
            sinks = list(self._sinks)
        for sink in sinks:
            try:
                sink(event)
            except Exception as exc:  # noqa: BLE001 — a broken sink must not kill a run
                # Last-resort channel; a sink that raises has already lost this
                # event and there is nowhere else to report that but stderr.
                import sys

                print(f"[swarm:events] sink {sink!r} raised: {exc!r}", file=sys.stderr)
        return event

    def seed_sequence(self, run_id: str, last_seq: int) -> None:
        """On resume, continue numbering after the last persisted event."""
        with self._lock:
            self._seq[run_id] = max(self._seq.get(run_id, 0), last_seq)


# ---------------------------------------------------------------------------
# Built-in sinks
# ---------------------------------------------------------------------------


def stdout_sink(event: Event) -> None:
    """Human-readable line per event, for running the engine from a terminal."""
    import sys

    where = "/".join(event.phase_path + ([event.phase_id] if event.phase_id else []))
    bits = [event.ts[11:19], f"{event.kind.value:<22}", where]
    if event.item:
        bits.append(f"[{event.item}]")
    if event.round is not None:
        bits.append(f"r{event.round}")
    if event.agent_id:
        bits.append(f"@{event.agent_id}")
    if event.message:
        bits.append(event.message)
    line = " ".join(b for b in bits if b)
    stream = sys.stderr if event.level in ("warn", "error") else sys.stdout
    try:
        print(line, file=stream, flush=True)
    except UnicodeEncodeError:
        print(line.encode("ascii", "replace").decode(), file=stream, flush=True)


class JsonlFileSink:
    """Append every event to ``events.jsonl`` under the run directory.

    The durable fallback when the server is not running: the engine can be
    launched from a shell, and the studio later imports the file.
    """

    def __init__(self, path: str) -> None:
        self._path = path
        self._lock = threading.Lock()

    def __call__(self, event: Event) -> None:
        with self._lock, open(self._path, "a", encoding="utf-8") as fh:
            fh.write(event.to_json() + "\n")


def load_jsonl_events(path: str) -> list[Event]:
    out: list[Event] = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(Event.model_validate(json.loads(line)))
                except Exception:  # noqa: BLE001 — a torn final line is normal
                    continue
    except OSError:
        pass
    return out
