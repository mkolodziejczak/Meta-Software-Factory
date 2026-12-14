"""Continuation digests: what a follow-up run is told about the run it continues,
scoped to who is asking.

Built from what the engine already recorded for the previous run — its state,
handoff notes, the board (cards by owner), delegations and their results, the
message log — and sliced by organisational position:

    lead                 overall digest + the final note in full
    sub-team lead        overall brief + its own sub-team's section
    member of a sub-team nothing (its lead has it and briefs it)
    loose role           its own "last time you did…" section
    ad-hoc subagent      a pointer to the notes (the lead's digest is broken
                         down by role so it can pass the right part along)
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from swarm.board import Board
from swarm.events import load_jsonl_events
from swarm.state import RunState

OPEN_RE = re.compile(r"\b(not (yet )?(done|finished|implemented|complete)|todo|unfinished|remaining|left for|open question|blocked|needs a (human|person)|manual)\b", re.IGNORECASE)


def _clip(text: str, n: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[:n].rstrip() + f"\n… ({len(text) - n} more chars — read the file)"


@dataclass
class RoleWork:
    role: str
    cards: list[str] = field(default_factory=list)  # "title — status"
    results: list[str] = field(default_factory=list)  # excerpts of what it returned when delegated to
    messages_sent: int = 0
    notes: list[str] = field(default_factory=list)  # handoff files for steps this role owned

    def empty(self) -> bool:
        return not (self.cards or self.results or self.notes)


@dataclass
class RunDigest:
    run_id: str
    status: str
    task: str
    workspace: str
    steps: list[dict[str, Any]]  # {id, title, owner, path, head}
    final_note: str
    final_path: str | None
    open_items: list[str]
    by_role: dict[str, RoleWork]
    cost_usd: float

    @property
    def note_paths(self) -> list[str]:
        return [s["path"] for s in self.steps if s.get("path")]


def build_digest(prev_run_dir: str | Path, spec: Any | None = None) -> RunDigest | None:
    run_dir = Path(prev_run_dir)
    try:
        st = RunState.load(run_dir)
    except Exception:  # noqa: BLE001
        return None

    # --- steps and their notes ---------------------------------------------
    steps: list[dict[str, Any]] = []
    owners: dict[str, str] = {}
    if spec is not None and getattr(spec, "playbook", None):
        for s in spec.playbook.steps:
            owners[s.id] = s.owner
    final_note, final_path = "", None
    for key, path in st.artifacts.items():
        if not key.startswith("handoff_"):
            continue
        step_id = key[len("handoff_"):]
        p = Path(path)
        text = p.read_text(encoding="utf-8", errors="replace").strip() if p.exists() else ""
        title = step_id
        if spec is not None and getattr(spec, "playbook", None):
            s = next((x for x in spec.playbook.steps if x.id == step_id), None)
            if s:
                title = s.title
        steps.append({"id": step_id, "title": title, "owner": owners.get(step_id, "lead"), "path": str(p), "head": _clip(text, 600)})
        final_note, final_path = text, str(p)  # artifacts are insertion-ordered: last handoff is the final one
    if "handoff_final" in st.artifacts:
        p = Path(st.artifacts["handoff_final"])
        if p.exists():
            final_note, final_path = p.read_text(encoding="utf-8", errors="replace").strip(), str(p)

    open_items = [ln.strip("-*• ").strip() for ln in final_note.splitlines() if OPEN_RE.search(ln) and 8 < len(ln.strip()) < 300][:12]

    # --- who did what --------------------------------------------------------
    by_role: dict[str, RoleWork] = {}

    def rw(role: str) -> RoleWork:
        return by_role.setdefault(role, RoleWork(role=role))

    board = run_dir / "board.json"
    if board.exists():
        try:
            for t in json.loads(board.read_text(encoding="utf-8")).get("tasks", []):
                owner = t.get("owner") or "unassigned"
                rw(owner).cards.append(f"{t.get('title', '?')} — {t.get('status', '?')}")
        except (OSError, json.JSONDecodeError):
            pass

    open_calls: dict[str, str] = {}
    for e in load_jsonl_events(str(run_dir / "events.jsonl")):
        d = e.data
        if e.kind.value == "agent.tool_use" and d.get("tool") in Board.SUBAGENT_TOOLS:
            inp = d.get("input") or {}
            role = str(inp.get("subagent_type") or inp.get("agent") or "subagent")
            if d.get("tool_use_id"):
                open_calls[str(d["tool_use_id"])] = role
        elif e.kind.value == "agent.tool_result" and d.get("tool_use_id") in open_calls:
            role = open_calls.pop(str(d["tool_use_id"]))
            out = str(d.get("output") or "").strip()
            if out:
                rw(role).results.append(_clip(out, 500))
        elif e.kind.value == "message.sent":
            rw(str(d.get("sender") or "?")).messages_sent += 1
    for s in steps:
        rw(s["owner"]).notes.append(s["path"])

    return RunDigest(
        run_id=st.run_id, status=st.status, task=str(st.inputs.get("task") or ""), workspace=st.workspace,
        steps=steps, final_note=final_note, final_path=final_path, open_items=open_items, by_role=by_role,
        cost_usd=st.total_cost_usd,
    )


# ---------------------------------------------------------------------------
# Renderings, one per audience
# ---------------------------------------------------------------------------


def _overview(d: RunDigest, *, brief: bool) -> str:
    out = [
        f"This run continues run `{d.run_id}` ({d.status}) in the same workspace `{d.workspace}`.",
        f"**What it was asked:** {_clip(d.task, 1500 if not brief else 400)}",
    ]
    if d.steps:
        out.append("**What happened, step by step:**")
        for s in d.steps:
            out.append(f"- {s['title']} (run by {s['owner']}) — note: `{s['path']}`" + ("" if brief else f"\n  {s['head']}"))
    if d.open_items:
        out.append("**Left open last time:**\n" + "\n".join(f"- {x}" for x in d.open_items))
    return "\n".join(out)


def _role_section(w: RoleWork, *, heading: str) -> str:
    if w.empty():
        return ""
    out = [heading]
    if w.cards:
        out.append("Tasks on the board:\n" + "\n".join(f"- {c}" for c in w.cards[:20]))
    if w.results:
        out.append("What was returned when delegated:\n" + "\n".join(f"- {r}" for r in w.results[:6]))
    if w.notes:
        out.append("Handoff notes written: " + ", ".join(f"`{n}`" for n in w.notes))
    if w.messages_sent:
        out.append(f"Messages sent on the bus: {w.messages_sent}")
    return "\n".join(out)


def for_lead(d: RunDigest) -> str:
    parts = [_overview(d, brief=False)]
    if d.final_note:
        parts.append(f"**The final note of that run (read it — this is the contract you continue):**\n{_clip(d.final_note, 10000)}")
    roles = [w for r, w in d.by_role.items() if r != "lead" and not w.empty()]
    if roles:
        parts.append("**Who did what (so you can brief the right people; sub-team leads get their own section automatically):**\n" + "\n\n".join(_role_section(w, heading=f"*{w.role}*") for w in roles))
    parts.append("Build on that work; do not redo it. Verify the parts you rely on before extending them. If something this task depends on was left unfinished, finish it first and say so in your note.")
    return "\n\n".join(parts)


def for_subteam_lead(d: RunDigest, team_id: str, lead: str, members: list[str]) -> str:
    parts = [_overview(d, brief=True)]
    own = [d.by_role[r] for r in [lead, *members] if r in d.by_role and not d.by_role[r].empty()]
    if own:
        parts.append(f"**Your sub-team ({team_id}) last time:**\n" + "\n\n".join(_role_section(w, heading=f"*{w.role}*") for w in own))
    else:
        parts.append(f"Your sub-team ({team_id}) has no recorded work in that run.")
    if d.final_path:
        parts.append(f"The run's final note is at `{d.final_path}`; read it for the whole picture. Brief your members with what concerns them — they are not given this digest.")
    return "\n\n".join(parts)


def for_loose_role(d: RunDigest, role: str) -> str:
    w = d.by_role.get(role)
    head = f"This run continues run `{d.run_id}`. "
    if w is None or w.empty():
        return head + f"You ({role}) have no recorded work in that run. Notes: {', '.join(f'`{p}`' for p in d.note_paths) or 'none'} — read what your task builds on."
    return head + _role_section(w, heading=f"**Last time you ({role}) did:**") + f"\n\nNotes for the whole run: {', '.join(f'`{p}`' for p in d.note_paths) or 'none'}. Do not redo what is already done; build on it."


def pointer(d: RunDigest) -> str:
    return (
        f"This run continues run `{d.run_id}`. Its handoff notes are at: {', '.join(f'`{p}`' for p in d.note_paths) or 'none'}"
        + (f"; the final one is `{d.final_path}`" if d.final_path else "")
        + ". If your task builds on that work, read them first; do not redo what they say was done."
    )
