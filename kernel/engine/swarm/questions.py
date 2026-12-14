"""Questions for the person the swarm works for.

Some decisions are not the agent's: what we offer a customer, which way to spend a
day, a credential it cannot see, a step that is hard to undo. An agent that hits one
writes a question and stops. The engine parks the run as ``paused`` — costing nothing
while it waits — and when the answer arrives it resumes the *same* conversation with
the answer as the next message, so the agent picks up mid-thought.

Files are the source of truth (``<run_dir>/questions/<qid>.json``), exactly like the
mailbox and the board: the CLI works with no server running, and the studio's database
is a projection it can rebuild.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from swarm.state import _read_retrying, replace_retrying, utc_now

DIRNAME = "questions"
LOG_NAME = "log.md"

Kind = Literal["question", "approval"]
Status = Literal["open", "answered", "expired", "cancelled"]


class Question(BaseModel):
    """One thing an agent needs from the person, and the answer when it comes."""

    id: str
    run_id: str = ""
    phase_id: str = ""
    asked_by: str = "lead"
    kind: Kind = "question"
    text: str
    options: list[str] = Field(default_factory=list)
    status: Status = "open"
    asked_at: str = Field(default_factory=utc_now)
    answer: str = ""
    decision: str = ""  # approvals: approve | reject | revise
    answered_at: str | None = None
    answered_by: str = ""
    # Set when the question was posted to Slack, so a threaded reply can answer it.
    slack_ts: str | None = None
    # The asking session has been shown the answer (its `--wait` returned it, or a
    # turn carried it). An answer is delivered exactly once.
    delivered: bool = False
    # Until when the asker waits for the answer (`--wait`); None = it stops at once.
    wait_until: str | None = None

    @property
    def one_line(self) -> str:
        return " ".join(self.text.split())[:300]

    @property
    def open(self) -> bool:
        return self.status == "open"


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------


def dir_for(run_dir: str | Path) -> Path:
    d = Path(run_dir) / DIRNAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def path_for(run_dir: str | Path, qid: str) -> Path:
    return dir_for(run_dir) / f"{qid}.json"


def new_id() -> str:
    return "q-" + uuid.uuid4().hex[:6]


def save(run_dir: str | Path, q: Question) -> Question:
    p = path_for(run_dir, q.id)
    # Unique per writer: the server (answering) and an agent's `swarm` (asking,
    # --wait) can save the same question.
    tmp = p.with_name(f"{p.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(q.model_dump_json(indent=2), encoding="utf-8")
    replace_retrying(tmp, p)
    return q


def ask(
    run_dir: str | Path,
    text: str,
    *,
    run_id: str = "",
    phase_id: str = "",
    asked_by: str = "lead",
    kind: Kind = "question",
    options: list[str] | None = None,
) -> Question:
    q = Question(
        id=new_id(), run_id=run_id, phase_id=phase_id, asked_by=asked_by, kind=kind,
        text=text.strip(), options=[o.strip() for o in (options or []) if o.strip()],
    )
    return save(run_dir, q)


def get(run_dir: str | Path, qid: str) -> Question | None:
    p = path_for(run_dir, qid)
    if not p.exists():
        return None
    try:
        return Question.model_validate_json(_read_retrying(p))
    except Exception:  # noqa: BLE001 — a half-written file is not fatal
        return None


def all_questions(run_dir: str | Path) -> list[Question]:
    out: list[Question] = []
    d = Path(run_dir) / DIRNAME
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        try:
            out.append(Question.model_validate_json(_read_retrying(p)))
        except Exception:  # noqa: BLE001
            continue
    return sorted(out, key=lambda q: q.asked_at)


def open_questions(run_dir: str | Path, phase_id: str | None = None) -> list[Question]:
    return [q for q in all_questions(run_dir) if q.open and (phase_id is None or q.phase_id == phase_id)]


def answered_questions(run_dir: str | Path, phase_id: str | None = None) -> list[Question]:
    return [
        q for q in all_questions(run_dir)
        if q.status == "answered" and (phase_id is None or q.phase_id == phase_id)
    ]


def answer(run_dir: str | Path, qid: str, text: str, *, decision: str = "", by: str = "user") -> Question | None:
    q = get(run_dir, qid)
    if q is None or not q.open:
        return q
    q.answer = text.strip()
    q.decision = decision.strip()
    q.status = "answered"
    q.answered_at = utc_now()
    q.answered_by = by
    save(run_dir, q)
    append_log(run_dir, q)
    return q


def set_status(run_dir: str | Path, qid: str, status: Status) -> Question | None:
    q = get(run_dir, qid)
    if q is None:
        return None
    q.status = status
    save(run_dir, q)
    return q


def mark_delivered(run_dir: str | Path, qid: str) -> Question | None:
    q = get(run_dir, qid)
    if q is None or q.delivered:
        return q
    q.delivered = True
    return save(run_dir, q)


def close_open(run_dir: str | Path, status: Status = "cancelled") -> list[Question]:
    return [x for x in (set_status(run_dir, q.id, status) for q in open_questions(run_dir)) if x]


def append_log(run_dir: str | Path, q: Question) -> Path:
    """A human-readable trail of what was decided, readable by later phases."""
    p = dir_for(run_dir) / LOG_NAME
    body = (
        f"## {q.asked_at[:19]} — {q.asked_by} asked\n{q.text.strip()}\n\n"
        f"**{'Decision' if q.kind == 'approval' else 'Answer'}** ({q.answered_at or ''}): "
        f"{(q.decision + ' — ' if q.decision else '')}{q.answer or '(no text)'}\n\n"
    )
    with open(p, "a", encoding="utf-8", newline="") as fh:
        fh.write(body)
    return p


def wait_for_answer(run_dir: str | Path, qid: str, timeout_s: float, poll_s: float = 2.0) -> Question | None:
    """Block until answered or the timeout runs out. Used by `--wait`."""
    deadline = time.monotonic() + max(0.0, timeout_s)
    while True:
        q = get(run_dir, qid)
        if q is None or q.status != "open":
            return q
        if time.monotonic() >= deadline:
            return q
        time.sleep(min(poll_s, max(0.1, deadline - time.monotonic())))


# ---------------------------------------------------------------------------
# Prose: what the agent is told, and what it is told on resume
# ---------------------------------------------------------------------------

ASK_PROTOCOL = """\
## Asking me
Some decisions are mine, not yours. When you reach one, ask instead of guessing:

    swarm ask user "Offer the pilot customer a monthly or an annual plan?" --option "monthly" --option "annual" --option "ask them first"
    swarm ask user "Re-authorise the Google connector? It expired and I cannot read mail." --kind approval

Ask when the call is mine (money, priorities, what we offer, who we contact), when something you need
is missing or broken, or when the next step is hard to undo. Do not ask what you could look up, and do
not ask me to rubber-stamp something you are already sure about. One question at a time, with enough
context that I can answer it in one line — and give me options when there are obvious ones.

Then write your note — what you did, what you are waiting on — and stop. The run pauses and costs
nothing while it waits; I will resume you in this same conversation with my answer. If I am likely
watching this run right now, add `--wait 120` and you may get the answer straight back without
pausing at all."""


# A session that asked should stop soon after: when it has not, the engine stops it.
STOP_GRACE_S = 60.0


def overdue(run_dir: str | Path, phase_id: str | None, *, now: float | None = None, grace_s: float | None = None) -> list[Question]:
    """Open questions of this step whose asker should have stopped by now.

    An agent that asks is told to stop and write its note. It may not get the message: a
    consult that waited on the person runs long, and coding agents move a long shell
    command to the background (Claude Code after two minutes, Copilot CLI after half of
    one), so the agent never reads "stop now" and keeps working. A question that is still
    open ``grace_s`` after it was asked (or after its ``--wait`` ran out) means the session
    should be parked, and the engine does it, the same way whatever the coding agent.
    """
    from datetime import datetime

    t = now if now is not None else time.time()
    grace = STOP_GRACE_S if grace_s is None else grace_s
    out = []
    for q in all_questions(run_dir):
        if not q.open or (phase_id is not None and q.phase_id not in (phase_id, "")):
            continue
        try:
            start = datetime.fromisoformat(q.wait_until or q.asked_at).timestamp()
        except ValueError:
            continue
        if t - start > grace:
            out.append(q)
    return out


def _norm(text: str) -> str:
    return " ".join(str(text).casefold().split()).rstrip("?.! ")


def same_question(run_dir: str | Path, text: str, *, phase_id: str, kind: str) -> Question | None:
    """An earlier question of this step with the same wording: answered first, else still open.

    A CLI that cannot resume a session starts a fresh one with my answer, and that
    session reads the task again; when the task says "ask the user first" it asks the
    same thing twice. The second ask gets the first answer instead of a new question.
    """
    same = [q for q in all_questions(run_dir) if q.phase_id == phase_id and q.kind == kind and _norm(q.text) == _norm(text)]
    answered = [q for q in same if q.status == "answered"]
    if answered:
        return answered[-1]
    return next((q for q in same if q.status == "open"), None)


def answer_section(questions: list[Question]) -> str:
    """The section a resumed session is given: what I asked, what I was told."""
    parts: list[str] = []
    for q in questions:
        head = f'You asked me: "{q.one_line}"'
        if q.kind == "approval":
            verdict = q.decision or ("approved" if q.answer.lower().startswith("approve") else q.answer)
            parts.append(f"{head}\n\n**My decision: {verdict}**" + (f"\n\n{q.answer}" if q.answer else ""))
        else:
            parts.append(f"{head}\n\n**My answer:** {q.answer or '(no answer given)'}")
    if not parts:
        return ""
    return (
        "\n\n".join(parts)
        + "\n\nThese answer questions you already asked: do not ask them again. Carry on from where you "
        "stopped — you do not need to redo what you had already done."
    )
