"""The backlog — work that outlives a run.

A standing agent's home, and the home of a team that keeps a memory, can hold a
backlog: items with a status, an owner, blockers and a due date. Runs of that
agent or team are shown the open items, pick up what the run is for, update what
they touch and add what they discover. Only the person sets a due date.

    <home>/backlog.jsonl   append-only operations (the source of truth)
    <home>/backlog.json    the projection, rewritten after every write

Append-only for the same reason as the run board: an agent's CLI call and the
studio can write at the same moment without racing on one file.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

EVENTS = "backlog.jsonl"
SNAPSHOT = "backlog.json"

Status = Literal["todo", "doing", "blocked", "done", "dropped"]
STATUSES: tuple[str, ...] = ("todo", "doing", "blocked", "done", "dropped")
OPEN: tuple[str, ...] = ("todo", "doing", "blocked")
EDITABLE = ("title", "detail", "owner", "status", "blocked_by", "due")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Item(BaseModel):
    id: str
    title: str
    detail: str = ""
    owner: str = ""  # a role or agent id; empty = whoever leads
    status: Status = "todo"
    blocked_by: list[str] = Field(default_factory=list)
    due: str | None = None  # YYYY-MM-DD, set by the person only
    created_by: str = ""
    created_at: str = Field(default_factory=_now)
    updated_at: str = Field(default_factory=_now)
    last_run: str | None = None
    notes: list[str] = Field(default_factory=list)  # "<when> <who>: <text>"

    @property
    def open(self) -> bool:
        return self.status in OPEN

    def overdue(self, today: date | None = None) -> bool:
        if not self.due or not self.open:
            return False
        try:
            return date.fromisoformat(self.due) <= (today or date.today())
        except ValueError:
            return False


class BacklogError(ValueError):
    pass


def _check_due(due: str | None) -> str | None:
    if not due:
        return None
    try:
        return date.fromisoformat(due.strip()).isoformat()
    except ValueError as exc:
        raise BacklogError(f"due must be a date like 2026-11-30, not {due!r}") from exc


class Backlog:
    def __init__(self, home: str | Path) -> None:
        self.home = Path(home)

    @property
    def events_path(self) -> Path:
        return self.home / EVENTS

    # ------------------------------------------------------------------ reading

    def items(self) -> list[Item]:
        out: dict[str, Item] = {}
        if not self.events_path.exists():
            return []
        for line in self.events_path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                op = json.loads(line)
            except json.JSONDecodeError:
                continue  # a torn last line from a crash is skipped, not fatal
            try:
                if op.get("op") == "add":
                    it = Item.model_validate(op["item"])
                    out[it.id] = it
                elif op.get("op") == "update" and op.get("id") in out:
                    cur = out[op["id"]]
                    fields = {k: v for k, v in (op.get("fields") or {}).items() if k in EDITABLE}
                    notes = cur.notes + ([f"{op.get('at', '')[:16]} {op.get('by', '')}: {op['note']}"] if op.get("note") else [])
                    out[op["id"]] = cur.model_copy(update={**fields, "notes": notes, "updated_at": op.get("at") or cur.updated_at, "last_run": op.get("run") or cur.last_run})
            except Exception:  # noqa: BLE001 — one bad operation must not hide the rest
                continue
        return sorted(out.values(), key=lambda i: (STATUSES.index(i.status), i.due or "9999", i.created_at))

    def open_items(self) -> list[Item]:
        return [i for i in self.items() if i.open]

    def get(self, ref: str) -> Item:
        """By id, or by a unique id prefix."""
        items = self.items()
        exact = [i for i in items if i.id == ref]
        if exact:
            return exact[0]
        hits = [i for i in items if i.id.startswith(ref)]
        if len(hits) == 1:
            return hits[0]
        raise BacklogError(f"no backlog item {ref!r}" if not hits else f"{ref!r} matches {len(hits)} items; give more of the id")

    # ------------------------------------------------------------------ writing

    def _append(self, op: dict[str, Any]) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        with open(self.events_path, "a", encoding="utf-8", newline="") as fh:
            fh.write(json.dumps(op, ensure_ascii=False) + "\n")
        self._project()

    def _project(self) -> None:
        tmp = self.home / f"{SNAPSHOT}.{uuid.uuid4().hex[:6]}.tmp"
        tmp.write_text(json.dumps([i.model_dump(mode="json") for i in self.items()], indent=2, ensure_ascii=False), encoding="utf-8")
        try:
            tmp.replace(self.home / SNAPSHOT)
        except OSError:
            tmp.unlink(missing_ok=True)  # another writer's projection won; it is just as fresh

    def add(self, title: str, *, detail: str = "", owner: str = "", by: str = "", run: str | None = None, due: str | None = None, blocked_by: list[str] | None = None) -> Item:
        title = (title or "").strip()
        if not title:
            raise BacklogError("an item needs a title")
        it = Item(id=f"b-{uuid.uuid4().hex[:6]}", title=title, detail=detail.strip(), owner=owner.strip(), created_by=by,
                  due=_check_due(due), blocked_by=list(blocked_by or []), last_run=run,
                  status="blocked" if blocked_by else "todo")
        self._append({"op": "add", "at": it.created_at, "by": by, "run": run, "item": it.model_dump(mode="json")})
        return it

    def update(self, ref: str, *, by: str = "", run: str | None = None, note: str = "", **fields: Any) -> Item:
        it = self.get(ref)
        clean: dict[str, Any] = {}
        for k, v in fields.items():
            if v is None or k not in EDITABLE:
                continue
            if k == "status" and v not in STATUSES:
                raise BacklogError(f"status must be one of {', '.join(STATUSES)}")
            if k == "due":
                v = _check_due(v) if v else None
            clean[k] = v
        if not clean and not note:
            raise BacklogError("nothing to change")
        self._append({"op": "update", "at": _now(), "by": by, "run": run, "id": it.id, "fields": clean, "note": note.strip()})
        return self.get(it.id)


# ---------------------------------------------------------------------- prose

PROTOCOL = """\
These items outlive this run. Pick up what this run is for, update what you touch, and add what you
discover that should not be forgotten:

    swarm backlog list                                  # open items (--all for everything)
    swarm backlog add "Export the report as CSV" --detail "asked for on the 3rd" [--owner <role>]
    swarm backlog update b-1a2b3c --status doing        # todo | doing | blocked | done | dropped
    swarm backlog update b-1a2b3c --blocked-by b-4d5e6f --note "needs the API key first"
    swarm backlog done b-1a2b3c --note "shipped in the parser"

Only I set due dates. If this run was started by a schedule, start from the open items that are yours."""


def section(items: list[Item]) -> str:
    """The prompt section an owner's session gets."""
    if not items:
        return "The backlog is empty.\n\n" + PROTOCOL
    lines = []
    for i in items:
        bits = [i.status]
        if i.owner:
            bits.append(f"owner {i.owner}")
        if i.due:
            bits.append(f"due {i.due}" + (" — OVERDUE" if i.overdue() else ""))
        if i.blocked_by:
            bits.append("blocked by " + ", ".join(i.blocked_by))
        lines.append(f"- `{i.id}` **{i.title}** ({'; '.join(bits)})" + (f"\n  {i.detail[:300]}" if i.detail else ""))
    return f"{len(items)} open item{'s' if len(items) != 1 else ''}:\n" + "\n".join(lines) + "\n\n" + PROTOCOL
