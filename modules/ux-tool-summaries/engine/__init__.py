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


def _short(path: Any, n: int = 70) -> str:
    s = str(path or "").replace("\\", "/")
    return s if len(s) <= n else "…" + s[-(n - 1):]


_CD = re.compile(r"""^\s*(?:cd|Set-Location|pushd)\s+(?:"[^"]*"|'[^']*'|\S+)\s*(?:&&|;|\|\|)\s*""", re.I)
_ENV = re.compile(r"^\s*(?:[A-Z_][A-Z0-9_]*=\S*\s+)+")


def _strip_cd(c: str) -> str:
    """`cd "<workspace>" && uv run pytest -q` reads better as `uv run pytest -q`."""
    prev = None
    while prev != c:
        prev = c
        c = _CD.sub("", c)
        c = _ENV.sub("", c)
    return c.strip()


def sentence(tool: str, inp: dict[str, Any] | None, fallback: str = "") -> str:
    """One readable sentence for a tool call, from its name and input, whatever the CLI."""
    t = (tool or "").lower()
    i = inp if isinstance(inp, dict) else {}
    path = i.get("file_path") or i.get("path") or i.get("filePath") or i.get("file") or i.get("notebook_path")
    cmd = i.get("command") or i.get("cmd")
    if isinstance(cmd, list):
        cmd = " ".join(str(c) for c in cmd)
    if t in ("read", "view", "read_file", "readfile", "cat") or (t.endswith("read") and path):
        return f"Read {_short(path)}" if path else "Read a file"
    if t in ("write", "create", "write_file", "create_file"):
        return f"Wrote {_short(path)}" if path else "Wrote a file"
    if t in ("edit", "multiedit", "str_replace", "apply_patch", "edit_file", "replace", "str_replace_editor", "patch"):
        if not path and isinstance(i.get("patch") or i.get("input"), str):
            text = str(i.get("patch") or i.get("input"))
            files = [ln.split(":", 1)[1].strip() for ln in text.splitlines() if ln.startswith(("*** Update File:", "*** Add File:"))]
            if files:
                return "Edited " + ", ".join(_short(f, 40) for f in files[:3]) + (f" (+{len(files) - 3})" if len(files) > 3 else "")
        return f"Edited {_short(path)}" if path else "Edited code"
    if t in ("bash", "shell", "exec", "run", "terminal", "powershell", "local_shell", "exec_command") or cmd:
        c = _strip_cd(" ".join(str(cmd or "").split()))
        if c.startswith("swarm ask user") or c.startswith("factory ask user"):
            return "Asked you a question"
        if c.startswith(("swarm msg", "swarm channel")):
            return "Messaged the team"
        return f"Ran `{c[:90]}{'…' if len(c) > 90 else ''}`" if c else "Ran a command"
    if t in ("grep", "search", "rg", "search_files"):
        pat = i.get("pattern") or i.get("query") or i.get("regex")
        return f"Searched the code for `{str(pat)[:60]}`" if pat else "Searched the code"
    if t in ("glob", "ls", "list", "list_files", "find"):
        pat = i.get("pattern") or path
        return f"Listed files `{str(pat)[:60]}`" if pat else "Listed files"
    if t in ("websearch", "web_search", "search_web"):
        return f"Searched the web for “{str(i.get('query', ''))[:70]}”"
    if t in ("webfetch", "web_fetch", "fetch"):
        return f"Read the page {_short(i.get('url'), 80)}"
    if t in ("agent", "task", "subagent", "spawn_agent", "delegate"):
        who = i.get("subagent_type") or i.get("agent") or i.get("name") or "a teammate"
        what = i.get("description") or i.get("prompt") or ""
        return f"Handed work to {who}" + (f": {str(what)[:70]}" if what else "")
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
                _append(ctx, run_id, {"kind": "narration", "agent": agent, "text": text})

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
    def run_summaries(run_id: str, limit: int = 500) -> dict[str, Any]:
        rows = read(ctx, run_id)
        if not rows and not run_id:
            raise HTTPException(404, "no such run")
        return {"run_id": run_id, "items": rows[-limit:]}

    ctx.add_router(r)

    def setup(p):
        p.add_argument("run_id")
        p.add_argument("--last", type=int, default=40)

    def run(args) -> int:
        for row in read(ctx, args.run_id)[-args.last:]:
            who = row.get("agent") or "?"
            print(f"[{who}] {'» ' if row.get('kind') == 'narration' else ''}{row.get('text')}")
        return 0

    ctx.add_command("summaries", "readable summaries of a run's tool calls (and narrations)", setup, run)
