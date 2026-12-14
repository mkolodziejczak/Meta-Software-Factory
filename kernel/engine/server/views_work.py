"""Work, a run's agents and conversation, and the Inbox, for the factory app (/api/v/...).

Everything is read from the run's own files (``run_state.json``, ``events.jsonl``, its prompts and
hand-off notes), so a finished run reads the same whether or not this server watched it, and an
agent can call the same endpoints a screen does.
"""

from __future__ import annotations

import json
import re
import textwrap
import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

router = APIRouter()

ACTIVE = ("running", "pending", "paused", "waiting_rate_limit")


def _app():
    from server import app as app_mod  # noqa: PLC0415 — the router lives inside the app

    return app_mod


def _views():
    from server import views  # noqa: PLC0415

    return views


def _root() -> Path:
    return Path(_app().RUNS_DIR)


def _state(run_id: str) -> dict[str, Any]:
    sf = _root() / run_id / "run_state.json"
    if not sf.exists():
        row = _app().db.run(run_id)
        if row and row.get("run_dir") and (Path(row["run_dir"]) / "run_state.json").exists():
            sf = Path(row["run_dir"]) / "run_state.json"
        else:
            raise HTTPException(404, f"run {run_id} not found")
    try:
        return json.loads(sf.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise HTTPException(500, f"run {run_id} has an unreadable state file") from exc


# ---------------------------------------------------------------------------
# Events, read once per change of the file
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_cache: dict[str, tuple[float, int, list[dict[str, Any]]]] = {}


def run_events(run_dir: str | Path) -> list[dict[str, Any]]:
    """Every event of a run, in order (the run's ``events.jsonl``)."""
    f = Path(run_dir) / "events.jsonl"
    if not f.exists():
        return []
    try:
        st = f.stat()
    except OSError:
        return []
    key = str(f)
    with _lock:
        hit = _cache.get(key)
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    out: list[dict[str, Any]] = []
    try:
        with f.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return out
    out.sort(key=lambda e: (e.get("seq") or 0, e.get("ts") or ""))
    with _lock:
        _cache[key] = (st.st_mtime, st.st_size, out)
    return out


# ---------------------------------------------------------------------------
# Workflow names and step labels
# ---------------------------------------------------------------------------


def workflow_names() -> dict[str, str]:
    app = _app()
    names: dict[str, str] = {}
    try:
        for p in app.procs_lib.list():
            names[p.id] = p.name
    except Exception:  # noqa: BLE001
        pass
    try:
        for e in app.library.list():
            names.setdefault(e.id, e.spec.name)
    except Exception:  # noqa: BLE001
        pass
    return names


_labels: dict[str, tuple[float, dict[str, str]]] = {}


def step_labels(run_id: str, run_dir: str | Path) -> dict[str, str]:
    """Step id -> the words people read, from the compiled spec the run ran against."""
    sf = Path(run_dir) / "run_state.json"
    mtime = sf.stat().st_mtime if sf.exists() else 0.0
    hit = _labels.get(run_id)
    if hit and hit[0] == mtime:
        return hit[1]
    labels: dict[str, str] = {}
    try:
        spec = _app()._run_detail(run_id).get("spec") or {}  # noqa: SLF001

        def walk(phases: list[dict[str, Any]]) -> None:
            for p in phases or []:
                if p.get("id"):
                    labels[p["id"]] = p.get("label") or p["id"]
                walk(p.get("body") or [])

        walk(spec.get("phases") or [])
    except Exception:  # noqa: BLE001
        pass
    _labels[run_id] = (mtime, labels)
    return labels


# ---------------------------------------------------------------------------
# Work: every work item, with what it changed and what it cost
# ---------------------------------------------------------------------------


def _bucket(status: str | None) -> str:
    if status in ACTIVE:
        return "active"
    if status == "completed":
        return "done"
    if status in ("failed", "cancelled"):
        return "failed"
    return "other"


@router.get("/work/items")
def work_items(status: str = "all", q: str = "", workflow: str = "", limit: int = 300) -> dict[str, Any]:
    """Work items for the Work screen: filters, counts per status, files changed, pinned."""
    v = _views()
    app = _app()
    names = workflow_names()
    states = v._work_states()  # noqa: SLF001
    counts = {"all": 0, "active": 0, "done": 0, "failed": 0}
    workflows: dict[str, str] = {}
    items: list[dict[str, Any]] = []
    needle = q.strip().lower()
    for s in states:
        b = _bucket(s.get("status"))
        wf = v.insights.workflow_of(s)
        workflows[wf] = names.get(wf) or names.get(s.get("harness_id") or "") or ""
        counts["all"] += 1
        if b in counts:
            counts[b] += 1
        if status != "all" and b != status:
            continue
        if workflow and wf != workflow:
            continue
        item = v._work_item(s)  # noqa: SLF001
        if needle and needle not in f"{item['title']} {item['task'] or ''} {item['run_id']}".lower():
            continue
        if len(items) >= limit:
            continue
        item["changes"] = v._changes_summary(s)  # noqa: SLF001
        item["workflow_name"] = workflows[wf] or None
        row = app.db.run(s["run_id"]) or {}
        item["pinned"] = bool(row.get("pinned"))
        items.append(item)
    return {
        "items": items, "counts": counts,
        "workflows": sorted(({"id": k, "name": n or None} for k, n in workflows.items()), key=lambda w: (w["name"] or w["id"]).lower()),
    }


# ---------------------------------------------------------------------------
# A run's agent sessions: who worked, how long, what it cost, its prompt and transcript
# ---------------------------------------------------------------------------

_SESSION_KINDS = ("agent.message", "agent.tool_use", "agent.tool_result", "agent.retry", "ratelimit.wait", "ratelimit.resumed", "agent.finished", "agent.failed")


def _skey(e: dict[str, Any]) -> str:
    return f"{e.get('phase_id') or ''}|{e.get('item') or ''}|{e.get('round') if e.get('round') is not None else ''}|{e.get('agent_id') or ''}"


def sessions_of(run_id: str, st: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The run's agent sessions in the order they started, and the events (for transcripts)."""
    events = [e for e in run_events(st["run_dir"]) if not e.get("run_id") or e.get("run_id") == run_id]
    labels = step_labels(run_id, st["run_dir"])
    sessions: list[dict[str, Any]] = []
    open_: dict[str, dict[str, Any]] = {}
    for e in events:
        if not e.get("agent_id") or not e.get("phase_id"):
            continue
        k = _skey(e)
        kind = e.get("kind")
        d = e.get("data") or {}
        if kind == "agent.started":
            s = {
                "index": len(sessions), "key": k, "role": e["agent_id"], "step": e["phase_id"], "step_label": labels.get(e["phase_id"], e["phase_id"]),
                "item": e.get("item"), "round": e.get("round"), "provider": d.get("provider") or "", "provider_label": (e.get("message") or "").split(" · ")[0] or d.get("provider") or "",
                "model": d.get("model") or "", "started_at": e.get("ts"), "finished_at": None, "duration_s": None, "status": "running",
                "usd": 0.0, "input_tokens": 0, "output_tokens": 0, "premium_requests": 0, "turns": 0, "tool_calls": 0, "rate_limit_waits": 0,
                "transcript": d.get("transcript"), "has_prompt": bool(d.get("transcript") and Path(str(d["transcript"])).with_suffix(".prompt.md").exists()),
                "output": "", "error": None,
            }
            sessions.append(s)
            open_[k] = s
            continue
        s = open_.get(k)
        if s is None:
            continue
        if kind == "agent.tool_use":
            s["tool_calls"] += 1
        elif kind == "cost.sample":
            s["usd"] += float(d.get("cost_usd") or 0)
            s["input_tokens"] += int(d.get("input_tokens") or 0) + int(d.get("cache_read_tokens") or 0) + int(d.get("cache_creation_tokens") or 0)
            s["output_tokens"] += int(d.get("output_tokens") or 0)
            s["premium_requests"] += int(d.get("premium_requests") or 0)
            s["turns"] += int(d.get("turns") or 0)
        elif kind == "ratelimit.wait":
            s["status"] = "waiting_rate_limit"
            s["rate_limit_waits"] += 1
        elif kind == "ratelimit.resumed":
            s["status"] = "running"
        elif kind == "agent.finished":
            s["status"], s["finished_at"] = "passed", e.get("ts")
            s["duration_s"] = d.get("duration_s")
            s["output"] = str(d.get("output") or "")[:600]
            if not s["usd"] and d.get("cost_usd"):
                s["usd"] = float(d.get("cost_usd") or 0)
            if not s["premium_requests"] and d.get("premium_requests"):
                s["premium_requests"] = int(d.get("premium_requests") or 0)
        elif kind == "agent.failed":
            s["status"], s["finished_at"] = "failed", e.get("ts")
            s["error"] = e.get("message") or d.get("error")
    if st.get("status") not in ACTIVE:
        for s in sessions:
            if s["status"] in ("running", "waiting_rate_limit"):
                s["status"] = "cancelled" if st.get("status") == "cancelled" else "failed" if st.get("status") == "failed" else "passed"
    return sessions, events


@router.get("/runs/{run_id}/sessions")
def run_sessions(run_id: str) -> list[dict[str, Any]]:
    st = _state(run_id)
    return sessions_of(run_id, st)[0]


@router.get("/runs/{run_id}/sessions/{index}")
def run_session(run_id: str, index: int) -> dict[str, Any]:
    """One session: its exact prompt and its transcript (messages, tool calls with their results)."""
    st = _state(run_id)
    sessions, events = sessions_of(run_id, st)
    if index < 0 or index >= len(sessions):
        raise HTTPException(404, "no such agent session")
    s = sessions[index]
    # A second session of the same role in the same step (a retry) shares the key: take the
    # events between this session's start and the next one's.
    nxt = next((o["started_at"] for o in sessions[index + 1:] if o["key"] == s["key"]), None)
    entries: list[dict[str, Any]] = []
    by_tool: dict[str, dict[str, Any]] = {}
    for e in events:
        if _skey(e) != s["key"] or e.get("kind") not in _SESSION_KINDS:
            continue
        ts = e.get("ts") or ""
        if ts < (s["started_at"] or "") or (nxt and ts >= nxt):
            continue
        d = e.get("data") or {}
        kind = e["kind"]
        if kind == "agent.message":
            entries.append({"ts": ts, "kind": "thinking" if d.get("thinking") else "text", "text": str(d.get("text") or e.get("message") or "")})
        elif kind == "agent.tool_use":
            ent = {"ts": ts, "kind": "tool", "tool": d.get("tool") or "tool", "text": e.get("message") or "", "input": d.get("input"), "output": None, "is_error": False}
            entries.append(ent)
            if d.get("tool_use_id"):
                by_tool[str(d["tool_use_id"])] = ent
        elif kind == "agent.tool_result":
            ent = by_tool.get(str(d.get("tool_use_id") or ""))
            out = str(d.get("output") if d.get("output") is not None else e.get("message") or "")
            if ent is not None:
                ent["output"], ent["is_error"] = out, bool(d.get("is_error"))
            else:
                entries.append({"ts": ts, "kind": "result", "text": out, "is_error": bool(d.get("is_error"))})
        elif kind == "agent.retry":
            entries.append({"ts": ts, "kind": "notice", "text": e.get("message") or "Retrying"})
        elif kind == "ratelimit.wait":
            entries.append({"ts": ts, "kind": "notice", "text": e.get("message") or "Waiting for the usage limit to reset"})
        elif kind == "ratelimit.resumed":
            entries.append({"ts": ts, "kind": "notice", "text": e.get("message") or "Resumed"})
        elif kind == "agent.failed":
            entries.append({"ts": ts, "kind": "error", "text": e.get("message") or "The session failed"})
    prompt = None
    if s.get("transcript"):
        p = Path(str(s["transcript"])).with_suffix(".prompt.md")
        if p.exists():
            prompt = p.read_text(encoding="utf-8", errors="replace")[:400_000]
    return {"session": s, "prompt": prompt, "entries": entries}


# ---------------------------------------------------------------------------
# A run's conversation: delegations and replies, direct messages, board notices, hand-offs,
# questions to standing agents
# ---------------------------------------------------------------------------


_TOOLS_USED = re.compile(r"<tools-used-before-summary>.*?</tools-used-before-summary>", re.S)
_TRAILER = re.compile(r"\n\s*(agentId|<usage>|total_tokens:).*$", re.S)


def first_line(text: str, n: int = 160) -> str:
    """The first line of a message, cut at a word if long."""
    line = (text or "").strip().split("\n")[0].strip()
    if len(line) <= n:
        return line
    cut = line[:n].rsplit(" ", 1)[0]
    return cut.rstrip(",;:") + "…"


def clean_reply(text: str) -> str:
    """A helper's reply as it wrote it: without the coding agent's framing around a subagent's report."""
    t = _TOOLS_USED.sub("", text or "")
    i = t.find("The report follows:")
    if i >= 0:
        t = t[i + len("The report follows:"):]
    t = _TRAILER.sub("", t)
    return textwrap.dedent(t.strip("\n")).strip()


@router.get("/runs/{run_id}/conversation")
def run_conversation(run_id: str) -> dict[str, Any]:
    st = _state(run_id)
    labels = step_labels(run_id, st["run_dir"])
    msgs: list[dict[str, Any]] = []
    pending: dict[str, dict[str, Any]] = {}
    for e in run_events(st["run_dir"]):
        if e.get("run_id") and e.get("run_id") != run_id:
            continue
        kind = e.get("kind")
        d = e.get("data") or {}
        base = {"id": e.get("id"), "ts": e.get("ts"), "step": e.get("phase_id"), "step_label": labels.get(e.get("phase_id") or "", e.get("phase_id")), "item": e.get("item")}
        if kind == "agent.tool_use" and d.get("tool") in ("Agent", "Task"):
            inp = d.get("input") or {}
            prompt = str(inp.get("prompt") or inp.get("description") or "")
            m = {**base, "kind": "delegate", "from": e.get("agent_id") or "lead", "to": str(inp.get("subagent_type") or inp.get("agent") or "helper"),
                 "title": first_line(str(inp.get("description") or prompt or "A task")), "body": prompt, "pending": True}
            msgs.append(m)
            if d.get("tool_use_id"):
                pending[str(d["tool_use_id"])] = m
        elif kind == "agent.tool_result" and str(d.get("tool_use_id") or "") in pending:
            m = pending.pop(str(d["tool_use_id"]))
            m["pending"] = False
            out = clean_reply(str(d.get("output") or ""))
            msgs.append({**base, "kind": "reply", "from": m["to"], "to": m["from"], "title": first_line(out) or "Replied",
                         "body": out, "is_error": bool(d.get("is_error"))})
        elif kind == "message.sent":
            to = str(d.get("to") or "")
            text = str(d.get("text") or "")
            mk = str(d.get("msg_kind") or "message")
            msgs.append({**base, "kind": "notice" if to == "*" else ("answer" if mk == "answer" else "message"), "from": str(d.get("sender") or "?"),
                         "to": "everyone" if to == "*" else to, "title": first_line(text, 200), "body": text, "msg_kind": mk})
        elif kind == "channel.opened":
            msgs.append({**base, "kind": "channel", "from": str(d.get("opened_by") or "lead"), "to": str(d.get("to") or ""),
                         "title": f"{d.get('sender')} may now {'hand tasks to' if d.get('chan_kind') == 'delegate' else 'talk to'} {d.get('to')}" + (f": {d.get('note')}" if d.get("note") else ""), "body": ""})
        elif kind == "artifact.written" and str(d.get("artifact") or "").startswith("handoff_"):
            step = str(d["artifact"]).removeprefix("handoff_")
            msgs.append({**base, "kind": "handoff", "from": e.get("agent_id") or "lead", "to": "next step", "title": f"Hand-off note: {labels.get(step, step)}",
                         "body": "", "artifact": d["artifact"]})
        elif kind == "question.asked" or (kind == "question.answered"):
            q = d.get("question") or {}
            if not q:
                continue
            if kind == "question.asked":
                msgs.append({**base, "kind": "question", "from": q.get("asked_by") or "lead", "to": "you", "title": str(q.get("text") or "")[:200], "body": str(q.get("text") or "")})
            else:
                msgs.append({**base, "kind": "your_answer", "from": "you", "to": q.get("asked_by") or "lead",
                             "title": (f"{q.get('decision')}: " if q.get("decision") else "") + str(q.get("answer") or "")[:200], "body": str(q.get("answer") or "")})
    try:
        children = _app()._run_detail(run_id).get("children") or []  # noqa: SLF001
    except Exception:  # noqa: BLE001
        children = []
    for c in children:
        agent = str(c.get("harness_id") or "").removeprefix("ask_").removeprefix("tell_") or "agent"
        tell = c.get("kind") == "delegate"
        msgs.append({"id": f"q-{c['run_id']}", "ts": c.get("created_at"), "kind": "tell" if tell else "consult", "from": "lead", "to": agent,
                     "title": str(c.get("question") or "")[:200] or ("A task" if tell else "A question"), "body": str(c.get("question") or ""),
                     "child_run": c["run_id"], "pending": not c.get("finished_at"), "step": None, "step_label": None, "item": None})
        if c.get("answer"):
            msgs.append({"id": f"a-{c['run_id']}", "ts": c.get("finished_at") or c.get("created_at"), "kind": "answer", "from": agent, "to": "lead",
                         "title": str(c["answer"]).strip().split("\n")[0][:200], "body": str(c["answer"]), "child_run": c["run_id"], "step": None, "step_label": None, "item": None})
    msgs.sort(key=lambda m: m.get("ts") or "")
    people: dict[str, int] = {}
    for m in msgs:
        for who in (m["from"], m["to"]):
            if who and who not in ("next step", "everyone"):
                people[who] = people.get(who, 0) + 1
    return {"messages": msgs, "participants": [{"id": k, "count": n} for k, n in sorted(people.items(), key=lambda x: -x[1])]}


# ---------------------------------------------------------------------------
# Inbox: what needs the person, with the context to decide in place
# ---------------------------------------------------------------------------


def _latest_note(st: dict[str, Any], labels: dict[str, str], step: str | None = None) -> dict[str, Any] | None:
    """The note an approval is about: the asking step's own hand-off note, else the newest one."""
    arts = st.get("artifacts") or {}
    best: tuple[float, str, Path] | None = None
    own = arts.get(f"handoff_{step}") if step else None
    if own and Path(own).exists():
        best = (float("inf"), f"handoff_{step}", Path(own))
    for k, p in arts.items():
        if best is not None and best[0] == float("inf"):
            break
        if not (k.startswith("handoff_") or k == "final_report") or not p:
            continue
        path = Path(p)
        if path.exists():
            m = path.stat().st_mtime
            if best is None or m > best[0]:
                best = (m, k, path)
    if best is None:
        return None
    step = best[1].removeprefix("handoff_")
    try:
        text = best[2].read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return {"artifact": best[1], "step": step, "step_label": labels.get(step, step), "excerpt": text[:3000], "truncated": len(text) > 3000}


@router.get("/inbox/items")
def inbox_items(state: str = "open", limit: int = 200) -> dict[str, Any]:
    """Inbox entries with their run (title, status, workflow), the step that asked, and for an
    approval the latest hand-off note it is about."""
    if state not in ("open", "unread", "all"):
        raise HTTPException(422, "state is open, unread or all")
    app = _app()
    v = _views()
    names = workflow_names()
    items = app.db.inbox(state=state, limit=limit)
    questions = {f"q:{q['id']}": q for q in app.db.questions(limit=500)}
    runs: dict[str, dict[str, Any] | None] = {}
    for it in items:
        q = questions.get(it["key"])
        if q is not None:
            it["question"] = q
        rid = it.get("run_id") or (q or {}).get("run_id") or ""
        if rid and rid not in runs:
            try:
                st = _state(rid)
                labels = step_labels(rid, st["run_dir"])
                wi = v._work_item(st)  # noqa: SLF001
                runs[rid] = {"run_id": rid, "title": wi["title"], "task": wi["task"], "status": st.get("status"), "workflow": wi["workflow"],
                             "workflow_name": names.get(wi["workflow"]) or names.get(st.get("harness_id") or ""), "labels": labels, "state": st}
            except HTTPException:
                runs[rid] = None
        r = runs.get(rid) if rid else None
        it["run"] = {k: r[k] for k in ("run_id", "title", "task", "status", "workflow", "workflow_name")} if r else None
        it["step_label"] = None
        it["context"] = None
        if q and r:
            it["step_label"] = r["labels"].get(q.get("phase_id") or "", q.get("phase_id") or None)
            if q.get("kind") == "approval":
                it["context"] = _latest_note(r["state"], r["labels"], q.get("phase_id"))
        it["needs_you"] = it.get("kind") in ("question", "approval") and not it.get("resolved_at") and (q is None or q.get("status") == "open")
    return {"items": items, **app.db.inbox_counts()}
