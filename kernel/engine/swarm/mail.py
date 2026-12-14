"""The message bus: direct role-to-role messages within a run, gated by channels.

    <run_dir>/mail/messages.jsonl   append-only log, one message per line
    <run_dir>/mail/channels.jsonl   the channels in force (seeded from the team,
                                    extended at runtime by the lead)
    <run_dir>/mail/read/<role>       ids this role has already read

Why files: every role, running or not, is a separate CLI process with the
``swarm`` shim on its PATH and nothing else in common. An append-only log with
per-reader cursors needs no server, survives a crash, and is trivially tailed
for the studio's Communication view. Concurrency is handled by appending whole
lines (atomic at the sizes involved) and never rewriting the log.

A message is accepted only if a channel exists from sender to recipient. The
lead may always message anyone and may open channels; a role's ``reports_to``
edge is a channel upward; everything else must be declared by the user on the
team or opened by the lead at run time. That is the whole permission model.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

MessageKind = Literal["message", "question", "answer", "task", "report", "broadcast", "notice"]
LEAD = "lead"
BOARD = "*"  # the run's notice board: a broadcast address every role can read


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Message:
    id: str
    ts: str
    sender: str
    to: str
    kind: MessageKind
    text: str
    reply_to: str | None = None
    thread: str | None = None
    data: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps({"id": self.id, "ts": self.ts, "from": self.sender, "to": self.to, "kind": self.kind, "text": self.text, "reply_to": self.reply_to, "thread": self.thread, "data": self.data}, ensure_ascii=False)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Message:
        return cls(id=d["id"], ts=d["ts"], sender=d["from"], to=d["to"], kind=d.get("kind", "message"), text=d.get("text", ""), reply_to=d.get("reply_to"), thread=d.get("thread"), data=d.get("data") or {})


@dataclass
class Channel:
    sender: str
    to: str
    kind: str = "consult"
    opened_by: str = "team"
    note: str = ""
    ts: str = ""

    def to_json(self) -> str:
        return json.dumps({"from": self.sender, "to": self.to, "kind": self.kind, "opened_by": self.opened_by, "note": self.note, "ts": self.ts}, ensure_ascii=False)


class NotAllowed(PermissionError):
    pass


class Mailbox:
    def __init__(self, run_dir: str | Path) -> None:
        self.dir = Path(run_dir) / "mail"
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "read").mkdir(exist_ok=True)
        self.log = self.dir / "messages.jsonl"
        self.chan = self.dir / "channels.jsonl"
        self.log.touch()
        self.chan.touch()

    # ------------------------------------------------------------------
    # Channels
    # ------------------------------------------------------------------

    def seed_channels(self, channels: list[Channel], roles: list[str]) -> None:
        """Called once by the engine at run start. Idempotent."""
        if self.chan.stat().st_size > 0:
            return
        with open(self.chan, "a", encoding="utf-8", newline="") as fh:
            fh.write(json.dumps({"_roles": roles, "ts": _now()}) + "\n")
            for c in channels:
                if not c.ts:
                    c.ts = _now()
                fh.write(c.to_json() + "\n")

    def channels(self) -> list[Channel]:
        out = []
        for line in self.chan.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "_roles" in d:
                continue
            out.append(Channel(sender=d["from"], to=d["to"], kind=d.get("kind", "consult"), opened_by=d.get("opened_by", "team"), note=d.get("note", ""), ts=d.get("ts", "")))
        return out

    def roles(self) -> list[str]:
        for line in self.chan.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "_roles" in d:
                return list(d["_roles"])
        return []

    def open_channel(self, opened_by: str, sender: str, to: str, kind: str = "consult", note: str = "") -> Channel:
        if opened_by != LEAD:
            raise NotAllowed(f"only the lead may open channels (you are {opened_by})")
        if sender == to:
            raise NotAllowed("a channel needs two different roles")
        c = Channel(sender=sender, to=to, kind=kind, opened_by=opened_by, note=note, ts=_now())
        with open(self.chan, "a", encoding="utf-8", newline="") as fh:
            fh.write(c.to_json() + "\n")
        return c

    def board_enabled(self) -> bool:
        return any(c.to == BOARD and c.sender == BOARD for c in self.channels())

    def allowed(self, sender: str, to: str, *, reply_to: Message | None = None) -> tuple[bool, str]:
        if to == BOARD:
            if self.board_enabled() or sender == LEAD:
                return True, "notice board"
            return False, "this run has no shared notice board (the team turned it off); message a role directly instead"
        if sender == LEAD:
            return True, "lead may message anyone"
        if to == LEAD:
            return True, "anyone may message the lead"
        if reply_to is not None and reply_to.sender == to and reply_to.to == sender:
            return True, "replying on an existing exchange"
        for c in self.channels():
            if c.sender == sender and c.to == to:
                return True, f"channel {c.kind} ({c.opened_by})"
            if c.kind == "broadcast" and c.sender == sender and c.to == "*":
                return True, "broadcast channel"
        return False, (
            f"no channel from {sender} to {to}. Put your question in what you return to whoever you report to "
            f"(the lead routes it), or the lead can open one: `swarm channel open {sender} {to}`."
        )

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------

    def _read_ids(self, role: str) -> set[str]:
        p = self.dir / "read" / role
        if not p.exists():
            return set()
        return {x for x in p.read_text(encoding="utf-8").split() if x}

    def _mark_read(self, role: str, ids: list[str]) -> None:
        if not ids:
            return
        with open(self.dir / "read" / role, "a", encoding="utf-8", newline="") as fh:
            fh.write("\n".join(ids) + "\n")

    def all(self) -> list[Message]:
        out = []
        for line in self.log.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(Message.from_dict(json.loads(line)))
            except (json.JSONDecodeError, KeyError):
                continue
        return out

    def get(self, msg_id: str) -> Message | None:
        return next((m for m in self.all() if m.id == msg_id), None)

    def send(self, sender: str, to: str, text: str, *, kind: MessageKind = "message", reply_to: str | None = None, thread: str | None = None, data: dict[str, Any] | None = None) -> Message:
        original = self.get(reply_to) if reply_to else None
        ok, why = self.allowed(sender, to, reply_to=original)
        if not ok:
            raise NotAllowed(why)
        m = Message(id=f"m-{uuid.uuid4().hex[:10]}", ts=_now(), sender=sender, to=to, kind=kind, text=text, reply_to=reply_to, thread=thread or (original.thread if original else None) or (reply_to or None), data=data or {})
        if m.thread is None:
            m.thread = m.id
        with open(self.log, "a", encoding="utf-8", newline="") as fh:
            fh.write(m.to_json() + "\n")
        return m

    def inbox(self, role: str, *, mark: bool = True, unread_only: bool = True) -> list[Message]:
        """Messages addressed to this role. Board posts are NOT included — read
        those with :meth:`board` — so a wait for an answer is never satisfied by
        an unrelated notice."""
        read = self._read_ids(role)
        msgs = [m for m in self.all() if m.to == role and (not unread_only or m.id not in read)]
        if mark:
            self._mark_read(role, [m.id for m in msgs if m.id not in read])
        return msgs

    # ------------------------------------------------------------------
    # The notice board
    # ------------------------------------------------------------------

    def post(self, sender: str, text: str, *, kind: MessageKind = "notice", data: dict[str, Any] | None = None) -> Message:
        """Post to the board: everyone can read it; nobody has to answer it."""
        return self.send(sender, BOARD, text, kind=kind, data=data)

    def board(self, role: str, *, mark: bool = True, unread_only: bool = True, last: int | None = None) -> list[Message]:
        read = self._read_ids(role)
        posts = [m for m in self.all() if m.to == BOARD and m.sender != role and (not unread_only or m.id not in read)]
        if last:
            posts = posts[-last:]
        if mark:
            self._mark_read(role, [m.id for m in posts if m.id not in read])
        return posts

    def wait(self, role: str, *, sender: str | None = None, reply_to: str | None = None, timeout_s: float = 110, poll_s: float = 1.0) -> Message | None:
        """Block until a new message for ``role`` arrives (optionally from ``sender``
        / in reply to a given message). Returns None on timeout. Marks it read."""
        deadline = time.monotonic() + timeout_s
        while True:
            for m in self.inbox(role, mark=False):
                if sender and m.sender != sender:
                    continue
                if reply_to and m.reply_to != reply_to and m.thread != reply_to:
                    continue
                self._mark_read(role, [m.id])
                return m
            if time.monotonic() >= deadline:
                return None
            time.sleep(poll_s)

    def ask(self, sender: str, to: str, text: str, *, timeout_s: float = 110) -> tuple[Message, Message | None]:
        q = self.send(sender, to, text, kind="question")
        return q, self.wait(sender, sender=to, reply_to=q.id, timeout_s=timeout_s)

    # ------------------------------------------------------------------
    # Tailing (engine side)
    # ------------------------------------------------------------------

    def tail(self, offset: int) -> tuple[list[Message], int]:
        """Messages appended since byte ``offset``; returns (messages, new_offset)."""
        out: list[Message] = []
        try:
            with open(self.log, encoding="utf-8", errors="replace", newline="") as fh:
                fh.seek(offset)
                for line in fh:
                    if not line.endswith("\n"):
                        break  # torn write in progress
                    offset += len(line.encode("utf-8"))
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        out.append(Message.from_dict(json.loads(line)))
                    except (json.JSONDecodeError, KeyError):
                        continue
        except OSError:
            pass
        return out, offset

    def tail_channels(self, offset: int) -> tuple[list[Channel], int]:
        out: list[Channel] = []
        try:
            with open(self.chan, encoding="utf-8", errors="replace", newline="") as fh:
                fh.seek(offset)
                for line in fh:
                    if not line.endswith("\n"):
                        break
                    offset += len(line.encode("utf-8"))
                    try:
                        d = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if "_roles" in d:
                        continue
                    out.append(Channel(sender=d["from"], to=d["to"], kind=d.get("kind", "consult"), opened_by=d.get("opened_by", "team"), note=d.get("note", ""), ts=d.get("ts", "")))
        except OSError:
            pass
        return out, offset


def run_dir_from_env() -> Path:
    """Where the calling agent's run lives — from the shim's environment."""
    run_id = os.environ.get("SWARM_RUN_ID")
    runs = os.environ.get("SWARM_RUNS")
    if not run_id or not runs:
        raise SystemExit("not inside a swarm run (SWARM_RUN_ID / SWARM_RUNS not set)")
    return Path(runs) / run_id


BOARD_PROTOCOL = """\
## The notice board (shared by every role in this run)
You are **{role}**. The board is where roles tell each other what others should know — nobody has
to answer a notice, and everyone can see it. Use it in your shell:
- `swarm msg board --as {role}` — read new notices. **Do this when you start**, and again before a decision that depends on what others are doing.
- `swarm msg post --as {role} "text"` — post a notice. Post the things a colleague would want to know: which files or areas you are changing, a fact you found that saves others the search, a blocker, a decision you made that touches others' work. Keep it short; one line is usually right.
Post to the board what others should know; ask over a channel (if you have one) what you need answered.
"""

BUS_PROTOCOL = """\
## Messaging other roles directly (the message bus)
You are **{role}**. Roles talk to each other with the `swarm msg` command in your shell; a message
is only accepted where a channel exists (the lead can open one).
- `swarm msg inbox --as {role}` — read what others sent you. **Do this first when you start, and again before you finish.**
- `swarm msg send --as {role} <role> "text"` — send a note; `--kind report` for a status report.
- `swarm msg ask --as {role} <role> "question"` — send a question and wait for the answer (up to ~100 s per call; run it again with `swarm msg wait --as {role} --from <role>` if it times out — the other side may be busy or not running yet).
- `swarm msg reply --as {role} <message-id> "answer"` — answer a question you received (from your inbox).
{channels}
If a send is refused for lack of a channel, do not work around it: put the question in what you return to whoever you report to.
"""
