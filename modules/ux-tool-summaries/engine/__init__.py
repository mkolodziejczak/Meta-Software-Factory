"""Tool summaries: readable sentences for tool calls, optional model narration per session."""

from __future__ import annotations

import json
import re
import os
import shutil
import subprocess
import threading
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

MODULE = "ux-tool-summaries"
_lock = threading.Lock()
_counts: dict[str, int] = defaultdict(int)
_recent: dict[str, list[str]] = defaultdict(list)


def _norm(p: Any) -> str:
    return str(p or "").replace("\\", "/")


def _rel(path: Any, root: str = "", n: int = 70) -> str:
    """A path as people read it: relative to the run's workspace when inside it, shortened from the left."""
    s = _norm(path)
    r = _norm(root).rstrip("/")
    if r and s.lower().startswith(r.lower() + "/"):
        s = s[len(r) + 1:]
    return s if len(s) <= n else "…" + s[-(n - 1):]


def _short(path: Any, n: int = 70) -> str:
    return _rel(path, "", n)


_CD = re.compile(r"""^\s*(?:cd|Set-Location|pushd)\s+(?:"[^"]*"|'[^']*'|\S+)\s*(?:&&|;|\|\||$)\s*""", re.I)
_ENV = re.compile(r"^\s*(?:[A-Za-z_][A-Za-z0-9_]*=(?:\"[^\"]*\"|'[^']*'|(?!\$\()\S*)\s+)+(?=\S)")
_SPLIT = re.compile(r"\s*(?:&&|\|\||;)\s*")
_HEREDOC = re.compile(r"""^cat\s*>{1,2}\s*("[^"]+"|'[^']+'|\S+)\s*<<""")
_SWARM = [
    (re.compile(r"^(?:swarm|factory) ask user\b"), "Asked you a question"),
    (re.compile(r"^(?:swarm|factory) msg board\b"), "Checked the team board"),
    (re.compile(r"^(?:swarm|factory) msg inbox\b"), "Read its messages"),
    (re.compile(r"^(?:swarm|factory) (?:msg|channel)\b"), "Messaged the team"),
    (re.compile(r"^(?:swarm|factory) board\b"), "Updated the task board"),
    (re.compile(r"^(?:swarm|factory) note\b"), "Wrote a note"),
]


def _strip_cd(c: str) -> str:
    """`cd "<workspace>" && uv run pytest -q` reads better as `uv run pytest -q`."""
    prev = None
    while prev != c:
        prev = c
        c = _CD.sub("", c)
        c = _ENV.sub("", c)
    return c.strip()


_HEREDOC_START = re.compile(r"""<<-?\s*['"]?([A-Za-z_][A-Za-z0-9_]*)['"]?""")
_KEYWORDS = re.compile(r"^(?:do|then|else|elif|\{|\()\s+")


def _segments(raw: str) -> list[str]:
    """The simple commands of a shell line, split on ; && || and newlines outside quotes,
    $( ) and heredoc bodies; loop and if keywords dropped."""
    lines: list[str] = []
    end_marker = None
    for line in str(raw or "").splitlines():
        if end_marker is not None:
            if line.strip() == end_marker:
                end_marker = None
            continue
        m = _HEREDOC_START.search(line)
        if m:
            end_marker = m.group(1)
        if line.strip().startswith("#"):
            continue
        lines.append(line)
    text = "\n".join(lines)
    out: list[str] = []
    cur: list[str] = []
    quote = ""
    depth = 0
    i = 0
    while i < len(text):
        ch = text[i]
        two = text[i:i + 2]
        if quote:
            if ch == quote:
                quote = ""
            elif ch == "\\" and quote == '"':
                cur.append(ch)
                i += 1
                if i < len(text):
                    cur.append(text[i])
                i += 1
                continue
            cur.append(ch)
        elif ch in ("'", '"'):
            quote = ch
            cur.append(ch)
        elif two == "$(":
            depth += 1
            cur.append(two)
            i += 2
            continue
        elif ch == ")" and depth:
            depth -= 1
            cur.append(ch)
        elif depth == 0 and (two in ("&&", "||") or ch in (";", "\n")):
            out.append("".join(cur))
            cur = []
            i += 2 if two in ("&&", "||") else 1
            continue
        else:
            cur.append(ch)
        i += 1
    out.append("".join(cur))
    segs = []
    for s in out:
        s = _KEYWORDS.sub("", " ".join(s.split()))
        if not s or s in ("done", "fi", "esac", "}", ")") or _CD.match(s + ";"):
            continue
        segs.append(s)
    return segs


def _command(raw: str, root: str = "") -> str:
    """One sentence for a shell command, compound ones included."""
    r = _norm(root).rstrip("/")
    parts = []
    for p in _segments(raw):
        p = _strip_cd(p)
        if r:
            p = re.sub(re.escape(r) + r"/?", "", p.replace("\\", "/"), flags=re.I)
        if p and not re.fullmatch(r"""(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*=(?:"[^"]*"|'[^']*'|[^\s$]*)""", p):
            parts.append(p)
    if not parts:
        return "Ran a command"
    said: list[str] = []
    plain: list[str] = []
    for p in parts:
        for rx, text in _SWARM:
            if rx.match(p):
                if text not in said:
                    said.append(text)
                break
        else:
            plain.append(p)
    if said and not plain:
        return ", ".join(said[:1] + [s[0].lower() + s[1:] for s in said[1:]])
    head = plain[0]
    more = len(plain) - 1
    tail = f" and {more} more command{'s' if more > 1 else ''}" if more > 0 else ""
    m = _HEREDOC.match(head)
    if m:
        return f"Wrote {_rel(m.group(1).strip(chr(34) + chr(39)), r)}" + (tail.replace(" and", ", then ran", 1) if tail else "")
    head = head if len(head) <= 80 else head[:79] + "…"
    return f"Ran `{head}`{tail}"


def sentence(tool: str, inp: dict[str, Any] | None, fallback: str = "", root: str = "") -> str:
    """One readable sentence for a tool call, from its name and input, whatever the CLI."""
    t = (tool or "").lower()
    i = inp if isinstance(inp, dict) else {}
    path = i.get("file_path") or i.get("path") or i.get("filePath") or i.get("file") or i.get("notebook_path")
    cmd = i.get("command") or i.get("cmd")
    if isinstance(cmd, list):
        cmd = " ".join(str(c) for c in cmd)
    if t in ("read", "view", "read_file", "readfile", "cat") or (t.endswith("read") and path):
        return f"Read {_rel(path, root)}" if path else "Read a file"
    if t in ("write", "create", "write_file", "create_file"):
        return f"Wrote {_rel(path, root)}" if path else "Wrote a file"
    if t in ("edit", "multiedit", "str_replace", "apply_patch", "edit_file", "replace", "str_replace_editor", "patch"):
        if not path and isinstance(i.get("patch") or i.get("input"), str):
            text = str(i.get("patch") or i.get("input"))
            files = [ln.split(":", 1)[1].strip() for ln in text.splitlines() if ln.startswith(("*** Update File:", "*** Add File:"))]
            if files:
                return "Edited " + ", ".join(_rel(f, root, 40) for f in files[:3]) + (f" (+{len(files) - 3})" if len(files) > 3 else "")
        return f"Edited {_rel(path, root)}" if path else "Edited code"
    if t in ("bash", "shell", "exec", "run", "terminal", "powershell", "local_shell", "exec_command") or cmd:
        return _command(str(cmd or ""), root)
    if t in ("grep", "search", "rg", "search_files"):
        pat = i.get("pattern") or i.get("query") or i.get("regex")
        return f"Searched the code for `{str(pat)[:60]}`" if pat else "Searched the code"
    if t in ("glob", "ls", "list", "list_files", "find"):
        pat = i.get("pattern") or path
        return f"Listed files `{_rel(pat, root, 60)}`" if pat else "Listed files"
    if t in ("websearch", "web_search", "search_web"):
        return f"Searched the web for “{str(i.get('query', ''))[:70]}”"
    if t in ("webfetch", "web_fetch", "fetch"):
        return f"Read the page {_short(i.get('url'), 80)}"
    if t in ("agent", "task", "subagent", "spawn_agent", "delegate"):
        who = i.get("subagent_type") or i.get("agent") or i.get("name") or "a teammate"
        what = i.get("description") or i.get("prompt") or ""
        return f"Handed work to {str(who).replace('_', ' ')}" + (f": {str(what)[:70]}" if what else "")
    if t in ("todowrite", "update_plan", "plan"):
        return "Updated its plan"
    if t.startswith("mcp__") or "__" in t:
        return f"Used the {t.split('__')[1] if t.count('__') >= 1 else t} connector ({t.split('__')[-1]})"
    return fallback or f"Used {tool}"


def _file(ctx, run_id: str) -> Path:
    safe = "".join(ch for ch in run_id if ch.isalnum() or ch in "-_")
    return ctx.data_dir / f"{safe}.jsonl"


def _append(ctx, run_id: str, row: dict[str, Any]) -> None:
    with _lock:
        with _file(ctx, run_id).open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read(ctx, run_id: str) -> list[dict[str, Any]]:
    p = _file(ctx, run_id)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


# --- optional narration through the factory's coding agent -------------------------------

ONE_SHOT = {
    "claude": lambda prompt, model: ["claude", "-p", prompt, *(["--model", model] if model else []), "--output-format", "text"],
    "codex": lambda prompt, model: ["codex", "exec", *(["-m", model] if model else []), "--skip-git-repo-check", prompt],
    "copilot": lambda prompt, model: ["copilot", "-p", prompt, *(["--model", model] if model else [])],
    "pi": lambda prompt, model: ["pi", "-p", prompt, *(["--model", model] if model else [])],
}
DEFAULT_SMALL = {"claude": "haiku", "codex": "", "copilot": "", "pi": ""}


def _provider() -> str:
    p = os.environ.get("SWARM_DEFAULT_PROVIDER", "").strip()
    if p in ONE_SHOT:
        return p
    for cand in ("claude", "codex", "copilot", "pi"):
        if shutil.which(cand):
            return cand
    return ""


def narrate(lines: list[str], agent: str, model: str) -> str | None:
    prov = _provider()
    if not prov or not lines:
        return None
    prompt = ("In at most two short sentences, in plain language for a busy engineer, say what this agent is doing and "
              f"why, judging only from its recent actions. Agent: {agent}. Actions, oldest first:\n- " + "\n- ".join(lines[-25:])
              + "\nAnswer with the two sentences only.")
    try:
        proc = subprocess.run(ONE_SHOT[prov](prompt, model or DEFAULT_SMALL.get(prov, "")), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120, check=False, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = " ".join((proc.stdout or "").split())
    return text[:500] if proc.returncode == 0 and text else None


# --- the run's readable timeline, from its event log --------------------------------------

TIMELINE_KINDS = [
    "run.started", "run.finished", "run.failed", "run.cancelled", "run.paused",
    "phase.started", "phase.failed", "phase.skipped",
    "agent.started", "agent.finished", "agent.failed", "agent.tool_use", "agent.message",
    "gate.verdict", "message.sent", "question.asked", "question.answered", "ratelimit.wait",
]


def _server_attr(name: str) -> Any:
    """The studio server's object when this runs inside it (the CLI reads files instead)."""
    import sys  # noqa: PLC0415

    mod = sys.modules.get("server.app")
    return getattr(mod, name, None) if mod is not None else None


def _events(run_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """(events of the timeline's kinds, run row) from the server's database, else from the run folder."""
    db = _server_attr("db")
    if db is not None:
        try:
            run = db.run(run_id) or {}
            out: list[dict[str, Any]] = []
            after = 0
            while len(out) < 40000:
                page = db.events(run_id, after_seq=after, limit=2000, kinds=TIMELINE_KINDS)
                out += page
                if len(page) < 2000:
                    break
                after = page[-1]["seq"]
            if out or run:
                return out, run
        except Exception:  # noqa: BLE001
            pass
    from swarm import factory  # noqa: PLC0415

    run_dir = factory.root() / "runs" / run_id
    run: dict[str, Any] = {}
    try:
        run = json.loads((run_dir / "run_state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    out = []
    f = run_dir / "events.jsonl"
    if f.exists():
        wanted = set(TIMELINE_KINDS)
        with f.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("kind") in wanted:
                    out.append(e)
    return out, run


def _first(text: Any, n: int = 600) -> str:
    s = str(text or "").strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def timeline(ctx, run_id: str) -> dict[str, Any]:
    """What each agent did, step by step, in sentences: steps, what the agents said, their tool
    calls as sentences, team messages, checks, questions and (when on) narrations."""
    events, run = _events(run_id)
    root = str(run.get("workspace") or "")
    items: list[dict[str, Any]] = []
    for e in events:
        k = e.get("kind")
        d = e.get("data") or {}
        base = {"seq": e.get("seq"), "ts": e.get("ts"), "agent": e.get("agent_id") or "", "phase": e.get("phase_id") or ""}
        msg = str(e.get("message") or "")
        if k == "phase.started":
            items.append({**base, "kind": "step", "text": msg or base["phase"], "type": d.get("type") or "agent"})
        elif k == "phase.skipped":
            items.append({**base, "kind": "skipped", "text": msg or "Skipped"})
        elif k == "phase.failed":
            items.append({**base, "kind": "failed", "text": _first(msg or d.get("error") or "The step failed")})
        elif k == "agent.started":
            items.append({**base, "kind": "started", "text": msg})
        elif k == "agent.tool_use":
            items.append({**base, "kind": "tool", "tool": d.get("tool"), "text": sentence(d.get("tool", ""), d.get("input"), msg, root)})
        elif k == "agent.message":
            text = d.get("text") or msg
            if str(text).strip():
                items.append({**base, "kind": "thought" if d.get("thinking") else "say", "text": _first(text, 4000)})
        elif k == "agent.finished":
            items.append({**base, "kind": "finished", "text": "", "duration_s": d.get("duration_s"), "cost_usd": d.get("cost_usd")})
        elif k == "agent.failed":
            items.append({**base, "kind": "failed", "text": _first(d.get("error") or msg or "The agent session failed")})
        elif k == "gate.verdict":
            items.append({**base, "kind": "gate", "ok": bool(d.get("passed")), "text": _first(d.get("reason") or msg, 400)})
        elif k == "message.sent":
            sender = d.get("sender") or ""
            to = d.get("to") or "*"
            items.append({**base, "kind": "team", "agent": sender or base["agent"], "to": "everyone" if to == "*" else to, "text": _first(d.get("text") or msg, 1200)})
        elif k == "question.asked":
            items.append({**base, "kind": "question", "text": _first(d.get("text") or msg, 1200)})
        elif k == "question.answered":
            items.append({**base, "kind": "answer", "text": _first(d.get("answer") or d.get("decision") or msg, 600)})
        elif k == "ratelimit.wait":
            items.append({**base, "kind": "wait", "text": "Waiting for the coding agent's usage limit"})
        elif k in ("run.finished", "run.failed", "run.cancelled", "run.paused"):
            items.append({**base, "kind": "run", "status": k.split(".")[1], "text": _first(msg or d.get("error"), 400)})
    # Narrations (optional, by a small model) sit next to the tool calls they describe.
    for row in read(ctx, run_id):
        if row.get("kind") == "narration":
            items.append({"seq": None, "ts": row.get("ts"), "agent": row.get("agent") or "", "phase": row.get("phase") or "", "kind": "narration", "text": row.get("text") or ""})
    items.sort(key=lambda r: (str(r.get("ts") or ""), r.get("seq") or 0))
    return {"run_id": run_id, "status": run.get("status"), "title": run.get("title"), "workspace": root, "items": items}


def now(ctx, run_id: str, n: int = 5) -> dict[str, Any]:
    """The latest of the timeline: the current step, the newest thing an agent said, the last tool calls."""
    t = timeline(ctx, run_id)
    items = t["items"]
    step = next((i for i in reversed(items) if i["kind"] == "step"), None)
    said = next((i for i in reversed(items) if i["kind"] in ("say", "narration", "thought")), None)
    tools = [i for i in items if i["kind"] == "tool"][-n:]
    return {"run_id": run_id, "status": t["status"], "title": t["title"], "step": step, "said": said, "recent": list(reversed(tools))}


def register(ctx) -> None:
    from swarm import modules as modules_mod  # noqa: PLC0415

    ctx.set_settings({
        "narrate": {"type": "bool", "default": False, "label": "Narrate sessions with a small model",
                    "help": "Uses the factory's coding agent in one-shot mode; costs a little per narration."},
        "every": {"type": "int", "default": 15, "label": "Narrate every N tool calls"},
        "model": {"type": "string", "default": "", "label": "Narration model", "help": "Empty: the coding agent's small default (haiku on Claude)."},
    })

    def _narrate_async(run_id: str, key: str, agent: str) -> None:
        lines = list(_recent[key])
        model = modules_mod.module_setting(MODULE, "model", "") or ""

        def work() -> None:
            text = narrate(lines, agent, model)
            if text:
                from datetime import datetime, timezone  # noqa: PLC0415

                _append(ctx, run_id, {"kind": "narration", "agent": agent, "text": text, "ts": datetime.now(timezone.utc).isoformat()})

        threading.Thread(target=work, daemon=True).start()

    def on_event(e: Any) -> None:
        kind = getattr(getattr(e, "kind", None), "value", None) or getattr(e, "kind", None)
        if kind == "agent.tool_use":
            data = e.data or {}
            s = sentence(data.get("tool", ""), data.get("input"), e.message)
            row = {"kind": "tool", "ts": e.ts, "agent": e.agent_id or "", "phase": e.phase_id or "", "item": e.item, "tool": data.get("tool"), "text": s}
            _append(ctx, e.run_id, row)
            key = f"{e.run_id}:{e.agent_session or e.agent_id}"
            _recent[key].append(s)
            _recent[key] = _recent[key][-40:]
            _counts[key] += 1
            every = int(modules_mod.module_setting(MODULE, "every", 15) or 15)
            if modules_mod.module_setting(MODULE, "narrate", False) and _counts[key] % max(every, 3) == 0:
                _narrate_async(e.run_id, key, e.agent_id or "agent")
        elif kind in ("agent.finished", "agent.failed"):
            key = f"{e.run_id}:{e.agent_session or e.agent_id}"
            if modules_mod.module_setting(MODULE, "narrate", False) and _recent.get(key):
                _narrate_async(e.run_id, key, e.agent_id or "agent")
            _recent.pop(key, None)
            _counts.pop(key, None)

    ctx.on_event(on_event)

    r = APIRouter()

    @r.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "narration_provider": _provider() or None}

    @r.get("/runs/{run_id}")
    def run_summaries(run_id: str, limit: int = 2000) -> dict[str, Any]:
        """The run's readable timeline (steps, what agents said and did, checks, narrations)."""
        t = timeline(ctx, run_id)
        if not t["items"] and not t["status"]:
            raise HTTPException(404, f"run {run_id} not found or has no events yet")
        t["items"] = t["items"][-limit:]
        return t

    @r.get("/runs/{run_id}/now")
    def run_now(run_id: str) -> dict[str, Any]:
        return now(ctx, run_id)

    @r.get("/now")
    def all_now() -> dict[str, Any]:
        """What every running piece of work is doing right now (for Home)."""
        sched = _server_attr("scheduler")
        active = list(sched.snapshot()["active"]) if sched is not None else []
        return {"runs": [now(ctx, rid, 3) for rid in active[:8]]}

    ctx.add_router(r)

    def setup(p):
        p.add_argument("run_id")
        p.add_argument("--last", type=int, default=80)

    def run(args) -> int:
        t = timeline(ctx, args.run_id)
        marks = {"step": "## ", "say": "", "thought": "", "narration": "» ", "tool": "  · ", "team": "  ✉ ", "gate": "  ◆ ",
                 "question": "  ? ", "answer": "  ↳ ", "failed": "  ✗ ", "run": "== "}
        for row in t["items"][-args.last:]:
            k = row.get("kind")
            if k in ("started", "finished", "skipped", "wait"):
                continue
            who = f"[{row.get('agent')}] " if row.get("agent") and k not in ("step", "gate", "run") else ""
            text = str(row.get("text") or row.get("status") or "")
            if k == "gate":
                text = ("passed: " if row.get("ok") else "failed: ") + text
            print(f"{marks.get(k, '')}{who}{text}")
        return 0

    ctx.add_command("summaries", "a run's readable timeline: steps, what agents said and did, checks (and narrations)", setup, run)
