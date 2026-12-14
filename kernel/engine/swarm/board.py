"""The task board — every unit of work in a run, from three sources.

1. **Structural**: a ``foreach`` item is a task. The engine knows it, its owner
   (the agent that runs the body) and its status, with no help from anyone.
2. **Observed**: an agent that delegates by spawning a subagent shows up in its
   own tool stream (Claude Code's ``Agent``/``Task`` tool, Codex's todo list).
   The runner lifts those into cards — opened by the tool call, closed by the
   matching result — so dynamic decomposition is visible without the agent
   cooperating at all.
3. **Declared**: agents are told, in every ``<inputs>`` block, that they may
   append JSON lines to ``{run_dir}/board.events.jsonl``. Append-only so four
   parallel agents never race on one file; the runner tails it and merges.

The board is a snapshot document (``board.json``) rebuilt from these, and every
change is emitted as a ``board.updated`` event carrying the full snapshot. The
UI renders the latest snapshot; it never has to replay deltas.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

TaskStatus = Literal["todo", "in_progress", "blocked", "review", "done", "failed", "cancelled"]
TaskSource = Literal["foreach", "subagent", "declared", "todo"]

_STATUS_ALIASES: dict[str, TaskStatus] = {
    "pending": "todo", "open": "todo", "new": "todo", "backlog": "todo",
    "running": "in_progress", "active": "in_progress", "started": "in_progress", "doing": "in_progress", "wip": "in_progress",
    "waiting": "blocked", "stuck": "blocked",
    "in_review": "review", "reviewing": "review",
    "completed": "done", "complete": "done", "finished": "done", "passed": "done", "closed": "done", "success": "done",
    "error": "failed", "errored": "failed", "fail": "failed",
    "canceled": "cancelled", "skipped": "cancelled", "dropped": "cancelled",
}


def _norm_status(raw: Any) -> TaskStatus:
    s = str(raw or "todo").strip().lower().replace("-", "_").replace(" ", "_")
    if s in ("todo", "in_progress", "blocked", "review", "done", "failed", "cancelled"):
        return s  # type: ignore[return-value]
    return _STATUS_ALIASES.get(s, "todo")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Task(BaseModel):
    id: str
    title: str
    status: TaskStatus = "todo"
    source: TaskSource = "declared"
    owner: str | None = None  # agent id, subagent type, or free text
    parent: str | None = None  # another task id
    phase_id: str | None = None
    item: str | None = None
    round: int | None = None
    detail: str = ""
    tags: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=_now)
    updated_at: str = Field(default_factory=_now)
    started_at: str | None = None
    finished_at: str | None = None
    # Free-form: a subagent's prompt excerpt, a foreach item's data, a result.
    data: dict[str, Any] = Field(default_factory=dict)


class BoardSnapshot(BaseModel):
    run_id: str
    updated_at: str = Field(default_factory=_now)
    tasks: list[Task] = Field(default_factory=list)

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for t in self.tasks:
            out[t.status] = out.get(t.status, 0) + 1
        return out


class Board:
    """Thread-safe mutable board with an on-disk snapshot and a change callback."""

    EVENTS_FILE = "board.events.jsonl"
    SNAPSHOT_FILE = "board.json"

    def __init__(self, run_id: str, run_dir: str | Path, on_change: Any | None = None) -> None:
        self.run_id = run_id
        self.run_dir = Path(run_dir)
        self._tasks: dict[str, Task] = {}
        self._lock = threading.Lock()
        self._on_change = on_change
        self._events_offset = 0
        self._open_tool_ids: dict[str, str] = {}  # tool_use id -> task id
        snap = self.run_dir / self.SNAPSHOT_FILE
        if snap.exists():
            try:
                loaded = BoardSnapshot.model_validate_json(snap.read_text(encoding="utf-8"))
                self._tasks = {t.id: t for t in loaded.tasks}
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------

    @property
    def events_path(self) -> Path:
        return self.run_dir / self.EVENTS_FILE

    def snapshot(self) -> BoardSnapshot:
        with self._lock:
            return BoardSnapshot(run_id=self.run_id, tasks=sorted(self._tasks.values(), key=lambda t: t.created_at))

    def _changed(self, reason: str) -> None:
        snap = self.snapshot()
        tmp = self.run_dir / f"{self.SNAPSHOT_FILE}.tmp"
        try:
            tmp.write_text(snap.model_dump_json(indent=2), encoding="utf-8")
            tmp.replace(self.run_dir / self.SNAPSHOT_FILE)
        except OSError:
            pass
        if self._on_change is not None:
            try:
                self._on_change(snap, reason)
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------
    # Mutations
    # ------------------------------------------------------------------

    def upsert(self, task_id: str, **fields: Any) -> Task:
        with self._lock:
            t = self._tasks.get(task_id)
            if t is None:
                title = fields.pop("title", None) or task_id
                t = Task(id=task_id, title=str(title))
                self._tasks[task_id] = t
            if "status" in fields:
                fields["status"] = _norm_status(fields["status"])
            for k, v in fields.items():
                if v is None and k != "owner":
                    continue
                if k == "data" and isinstance(v, dict):
                    t.data.update(v)
                elif k in Task.model_fields:
                    setattr(t, k, v)
            now = _now()
            t.updated_at = now
            if t.status == "in_progress" and not t.started_at:
                t.started_at = now
            if t.status in ("done", "failed", "cancelled") and not t.finished_at:
                t.finished_at = now
        self._changed(f"upsert {task_id}")
        return t

    def set_status(self, task_id: str, status: str, **fields: Any) -> Task | None:
        with self._lock:
            if task_id not in self._tasks:
                return None
        return self.upsert(task_id, status=status, **fields)

    # --- structural: foreach items ------------------------------------

    def foreach_item(self, phase_id: str, item_id: str, item: dict[str, Any], status: str, *, owner: str | None = None, error: str | None = None) -> Task:
        title = str(item.get("title") or item.get("name") or item.get("summary") or item_id)
        return self.upsert(
            f"{phase_id}:{item_id}",
            title=title,
            status=status,
            source="foreach",
            owner=owner,
            phase_id=phase_id,
            item=item_id,
            detail=str(item.get("intent") or item.get("description") or error or ""),
            data={"item": item} | ({"error": error} if error else {}),
        )

    # --- observed: subagent spawns in the tool stream -----------------

    SUBAGENT_TOOLS = {"Agent", "Task", "dispatch_agent", "spawn_agent", "delegate", "subagent"}  # subagent: Pi's extension

    def observe_tool_use(self, *, tool: str, tool_id: str | None, input: Any, agent_id: str, phase_id: str | None, item: str | None, round: int | None) -> Task | None:
        if tool not in self.SUBAGENT_TOOLS or not isinstance(input, dict):
            return None
        batch = next((input[k] for k in ("tasks", "chain") if isinstance(input.get(k), list) and input[k]), None)
        if batch:
            # One call, several subagents (Pi's parallel `tasks` or sequential `chain`): a card each.
            cards: list[Task] = []
            for i, it in enumerate(x for x in batch if isinstance(x, dict)):
                one = self.observe_tool_use(tool=tool, tool_id=f"{tool_id}#{i}" if tool_id else None, input=it,
                                            agent_id=agent_id, phase_id=phase_id, item=item, round=round)
                if one is not None:
                    cards.append(one)
            if tool_id:
                with self._lock:
                    self._open_tool_ids[tool_id] = [f"sub:{tool_id}#{i}" for i in range(len(cards))]  # type: ignore[assignment]
                    for i in range(len(cards)):
                        self._open_tool_ids.pop(f"{tool_id}#{i}", None)
            return cards[0] if cards else None
        desc = str(input.get("description") or input.get("title") or input.get("task") or "")
        prompt = str(input.get("prompt") or input.get("instructions") or "")
        title = desc or (prompt.strip().splitlines()[0][:80] if prompt.strip() else "subagent")
        sub = str(input.get("subagent_type") or input.get("agent") or input.get("type") or "subagent")
        tid = f"sub:{tool_id or len(self._tasks) + 1}"
        with self._lock:
            if tool_id:
                self._open_tool_ids[tool_id] = tid
        parent = f"{phase_id}:{item}" if phase_id and item else None
        return self.upsert(
            tid,
            title=title,
            status="in_progress",
            source="subagent",
            owner=sub,
            parent=parent if parent in self._tasks else None,
            phase_id=phase_id,
            item=item,
            round=round,
            detail=prompt[:2000],
            data={"spawned_by": agent_id, "subagent_type": sub},
        )

    def observe_tool_result(self, *, tool_id: str | None, output: str, is_error: bool) -> Task | None:
        if not tool_id:
            return None
        with self._lock:
            tid = self._open_tool_ids.pop(tool_id, None)
        if tid is None:
            return None
        status = "failed" if is_error else "done"
        if isinstance(tid, list):  # a batch: the one result closes every card of the call
            last = None
            for t in tid:
                last = self.upsert(t, status=status, data={"result": (output or "")[:2000]})
            return last
        return self.upsert(tid, status=status, data={"result": (output or "")[:2000]})

    def observe_todos(self, todos: list[Any], *, agent_id: str, phase_id: str | None, item: str | None) -> None:
        """A provider-native plan (Codex todo_list, Claude TodoWrite) mirrored as cards."""
        for i, raw in enumerate(todos):
            if isinstance(raw, dict):
                text = str(raw.get("text") or raw.get("content") or raw.get("title") or f"todo {i + 1}")
                status = raw.get("status") or ("done" if raw.get("completed") else "todo")
            else:
                text, status = str(raw), "todo"
            tid = f"todo:{agent_id}:{phase_id or ''}:{item or ''}:{i}"
            self.upsert(tid, title=text, status=status, source="todo", owner=agent_id, phase_id=phase_id, item=item)

    # --- declared: the append-only protocol file ----------------------

    def poll_declared(self) -> int:
        """Read new lines from board.events.jsonl; returns how many applied."""
        path = self.events_path
        if not path.exists():
            return 0
        applied = 0
        try:
            with open(path, encoding="utf-8", errors="replace", newline="") as fh:
                fh.seek(self._events_offset)
                for line in fh:
                    if not line.endswith("\n"):
                        break  # torn write in progress; pick it up next poll
                    self._events_offset += len(line.encode("utf-8"))
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(data, dict):
                        continue
                    tid = str(data.get("id") or data.get("task") or "").strip()
                    if not tid:
                        continue
                    self.upsert(
                        f"decl:{tid}",
                        title=data.get("title"),
                        status=data.get("status"),
                        owner=data.get("owner"),
                        parent=(f"decl:{data['parent']}" if data.get("parent") else None),
                        detail=str(data.get("detail") or data.get("note") or ""),
                        tags=list(data.get("tags") or []) or None,
                        source="declared",
                        data={k: v for k, v in data.items() if k not in ("id", "task", "title", "status", "owner", "parent", "detail", "note", "tags")} or None,
                    )
                    applied += 1
        except OSError:
            return applied
        return applied


BOARD_PROTOCOL = """\
## Task board (how to show your sub-tasks in the run dashboard)
If you split this work into smaller tasks — for yourself or for subagents — declare them so the
run's board shows them. Add ONE JSON object per line to `{events_path}`, appending with your
file-writing tool (append only; never rewrite the file — others may be appending too):
  {{"id": "auth-1", "title": "Add login endpoint", "status": "in_progress", "owner": "me", "parent": null}}
Statuses: todo | in_progress | blocked | review | done | failed. Re-append the same id with a new
status to move the card. Subagents you spawn with an Agent/Task tool are tracked automatically.
"""
