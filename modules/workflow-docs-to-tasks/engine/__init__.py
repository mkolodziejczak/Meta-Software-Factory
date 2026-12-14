"""Docs to tasks: the factory's Kanban board, its API, CLI, run listener and autopilot.

Routes (mounted at /api/m/workflow-docs-to-tasks):

    GET    /board                       columns, cards (with dependency and run state), epics, imports, autopilot
    POST   /cards                       add a card {title, description, …, column?}
    GET    /cards/{id}                  one card, with the task text it would start with
    PATCH  /cards/{id}                  change fields
    POST   /cards/{id}/move             {column, index?}
    DELETE /cards/{id}
    POST   /cards/{id}/start            {workflow?, team?, force?}: launch its work, link the run, move it to In progress
    POST   /import                      {docs_path, granularity?, notes?}: launch the Docs to tasks pipeline
    GET    /doc?path=&section=          a documentation file under the workspace (text), and the section asked for
    GET    /autopilot, PUT /autopilot   {enabled?, max_parallel?, auto_done?}

CLI (agentic access parity): ``factory board list | show <id> | add | move <id> <column> | start <id>
| delete <id> | import <docs_path> | autopilot [on|off] [--max N]``. ``start`` and ``import``
go through the running factory server (runs live there); the rest work on the board directly.

Runs are launched in-process through the kernel server's own launch function, so they are
ordinary factory runs (Work, Inbox, budgets, branches). The listener moves a card when its
latest run ends; the autopilot loop starts Ready cards whose dependencies are done.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from pathlib import Path
from typing import Any

from . import board as B

MID = "workflow-docs-to-tasks"
PIPELINE = "docs_to_tasks"
TICK_S = 5.0
DOC_SUFFIXES = {".md", ".markdown", ".txt", ".rst", ".adoc", ".yaml", ".yml", ".json"}
MAX_DOC_BYTES = 2_000_000
SKIP_PIPELINES = {PIPELINE, "configure", "explore", "scaffold", "retro"}


class Refused(Exception):
    """A card cannot start (dependencies, blocked, already running): the reasons, for the person."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


class LaunchError(Exception):
    def __init__(self, status: int, detail: Any) -> None:
        super().__init__(_detail_text(detail))
        self.status = status
        self.detail = detail


def _detail_text(detail: Any) -> str:
    if isinstance(detail, dict) and detail.get("problems"):
        return "; ".join(str(p) for p in detail["problems"])
    return str(detail)


# ---------------------------------------------------------------------------
# Where things are
# ---------------------------------------------------------------------------


def root() -> Path:
    from swarm import factory  # noqa: PLC0415

    return factory.root()


def runs_dir() -> Path:
    return Path(os.getenv("SWARM_RUNS", str(root() / "runs")))


def run_state(run_id: str) -> dict[str, Any] | None:
    p = runs_dir() / run_id / "run_state.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


SETTINGS_SCHEMA: dict[str, dict[str, Any]] = {
    "autopilot": {"type": "bool", "default": False, "label": "Autopilot",
                  "help": "Start Ready cards whose dependencies are done, in board order. Stops itself when a card fails twice or a start is refused."},
    "max_parallel": {"type": "int", "default": 2, "label": "Cards worked on at once (autopilot)",
                     "help": "How many cards the autopilot keeps in progress at the same time."},
    "auto_done": {"type": "bool", "default": False, "label": "Done when the work completes",
                  "help": "Off: finished work waits in Review until you move it to Done."},
}


def setting(key: str) -> Any:
    from swarm import modules as modules_mod  # noqa: PLC0415

    default = SETTINGS_SCHEMA[key]["default"]
    m = modules_mod.REGISTRY.modules.get(MID)
    if m is None:
        return default
    return (modules_mod.module_settings().get(MID) or {}).get(key, default)


def save_settings(values: dict[str, Any]) -> dict[str, Any]:
    from swarm import modules as modules_mod  # noqa: PLC0415

    clean: dict[str, Any] = {}
    if "enabled" in values or "autopilot" in values:
        clean["autopilot"] = bool(values.get("enabled", values.get("autopilot")))
    if values.get("max_parallel") is not None:
        n = int(values["max_parallel"])
        if not 1 <= n <= 10:
            raise ValueError("cards at once: between 1 and 10")
        clean["max_parallel"] = n
    if "auto_done" in values:
        clean["auto_done"] = bool(values["auto_done"])
    modules_mod.save_module_settings(MID, clean)
    if clean.get("autopilot"):
        B.update(root(), lambda b: b["autopilot"].update({"stopped_reason": None, "stopped_at": None, "enabled_at": B.utc_now()}))
    return autopilot_state()


def autopilot_state(board: dict[str, Any] | None = None) -> dict[str, Any]:
    b = board if board is not None else B.load(root())
    return {"enabled": bool(setting("autopilot")), "max_parallel": int(setting("max_parallel") or 1),
            "auto_done": bool(setting("auto_done")), "stopped_reason": b["autopilot"].get("stopped_reason"),
            "stopped_at": b["autopilot"].get("stopped_at")}


def stop_autopilot(reason: str) -> None:
    from swarm import modules as modules_mod  # noqa: PLC0415

    try:
        modules_mod.save_module_settings(MID, {"autopilot": False})
    except KeyError:
        pass
    B.update(root(), lambda b: b["autopilot"].update({"stopped_reason": reason, "stopped_at": B.utc_now()}))


# ---------------------------------------------------------------------------
# Workflows
# ---------------------------------------------------------------------------


def workflows() -> list[dict[str, Any]]:
    """What a card can be started with: the factory's processes, then its pipelines (not setup ones)."""
    import yaml  # noqa: PLC0415

    out: list[dict[str, Any]] = []
    for kind, folder, fname in (("process", "processes", "process.yaml"), ("pipeline", "harnesses", "harness.yaml")):
        base = root() / folder
        if not base.is_dir():
            continue
        for d in sorted(base.iterdir()):
            f = d / fname
            if not f.is_file():
                continue
            try:
                data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            except Exception:  # noqa: BLE001
                continue
            wid = str(data.get("id") or d.name)
            if kind == "pipeline" and wid in SKIP_PIPELINES:
                continue
            out.append({
                "id": wid, "kind": kind, "name": str(data.get("name") or wid),
                "description": " ".join(str(data.get("description") or "").split())[:300],
                "default_team": data.get("default_team"),
                "inputs": [{"name": i.get("name"), "kind": i.get("kind", "string"), "required": bool(i.get("required"))}
                           for i in (data.get("inputs") or []) if isinstance(i, dict)],
            })
    return out


def pick_workflow(card: dict[str, Any], wfs: list[dict[str, Any]], asked: str | None = None) -> dict[str, Any]:
    by_id = {w["id"]: w for w in wfs}
    for cand in (asked, card.get("workflow"), card.get("suggested_workflow")):
        if cand and cand in by_id:
            return by_id[cand]
    if asked:
        raise LaunchError(422, f"this factory has no workflow {asked!r}")
    procs = [w for w in wfs if w["kind"] == "process"]
    if procs:
        return procs[0]
    if wfs:
        return wfs[0]
    raise LaunchError(422, "this factory has no workflow a card can be started with")


def launch_body(board: dict[str, Any], card: dict[str, Any], wf: dict[str, Any], team: str | None = None) -> dict[str, Any]:
    task = B.task_text(board, card)
    title = f"{card['id']}: {card['title']}"[:120]
    if wf["kind"] == "process":
        team_id = team or wf.get("default_team")
        if not team_id:
            raise LaunchError(422, f"workflow {wf['name']} has no default team; choose a team")
        return {"team_id": team_id, "process_id": wf["id"], "inputs": {"task": task}, "title": title, "workspace": ""}
    inputs: dict[str, Any] = {}
    names = {i["name"]: i for i in wf.get("inputs", [])}
    for n in ("task", "notes", "description"):
        if n in names:
            inputs[n] = task
            break
    for n in ("docs_path", "docs", "spec", "spec_path"):
        if n in names and card["doc_refs"]:
            inputs[n] = card["doc_refs"][0]["path"]
            break
    missing = [n for n, i in names.items() if i.get("required") and n not in inputs]
    if missing:
        raise LaunchError(422, f"workflow {wf['name']} needs {', '.join(missing)}, which a card cannot fill; choose another workflow")
    return {"harness_id": wf["id"], "inputs": inputs, "title": title, "workspace": ""}


def _server_launch(body: dict[str, Any]) -> dict[str, Any]:
    """The kernel server's own launch, in-process: the run is an ordinary factory run.
    Returns ``{run_id, status}`` (the server answers with the run's detail: its state, spec, …)."""
    from server import app as srv  # noqa: PLC0415

    try:
        detail = srv._launch(srv.LaunchRun(**body))  # noqa: SLF001
    except Exception as exc:
        status = getattr(exc, "status_code", None)  # fastapi's HTTPException: a refusal, with its reason
        if status is None:
            raise
        raise LaunchError(int(status), getattr(exc, "detail", str(exc))) from exc
    state = detail.get("state") or {}
    run_id = state.get("run_id") or detail.get("run_id")
    if not run_id:
        raise LaunchError(500, "the server started a run but did not say which")
    return {"run_id": run_id, "status": state.get("status") or detail.get("status") or "pending"}


# Tests replace this: no agent ever runs from a test.
launch_run = _server_launch

_starting: set[str] = set()
_starting_lock = threading.Lock()
_linked: set[str] = set()


def _remember(board: dict[str, Any]) -> None:
    _linked.update(r["run_id"] for c in board["cards"] for r in c["runs"])
    _linked.update(i["run_id"] for i in board["imports"] if i.get("run_id"))


def start_card(card_id: str, workflow: str | None = None, team: str | None = None, force: bool = False, by: str = "person") -> dict[str, Any]:
    with _starting_lock:
        if card_id in _starting:
            raise Refused([f"{card_id} is being started already"])
        _starting.add(card_id)
    try:
        board = B.load(root())
        card = B.find(board, card_id)
        if card is None:
            raise KeyError(card_id)
        problems = B.start_problems(board, card, force=force)
        if problems:
            raise Refused(problems)
        wf = pick_workflow(card, workflows(), workflow)
        body = launch_body(board, card, wf, team)
        run = launch_run(body)

        def link(b: dict[str, Any]) -> dict[str, Any]:
            c = B.find(b, card_id)
            if c is None:  # deleted while launching: the run goes on, unlinked
                return {}
            B.record_start(b, c, run, wf["id"], by=by)
            _remember(b)
            return c

        card = B.update(root(), link)
        return {"card": card, "run": {"run_id": run["run_id"], "status": run.get("status"), "workflow": wf["id"], "workflow_name": wf["name"]}}
    finally:
        with _starting_lock:
            _starting.discard(card_id)


def start_import(docs_path: str, granularity: str | None = None, notes: str = "") -> dict[str, Any]:
    from swarm import factory  # noqa: PLC0415

    docs_path = (docs_path or "").strip()
    if not docs_path:
        raise LaunchError(422, "say where the documentation is (a file or a folder)")
    gran = granularity or factory.config().answer(MID, "granularity", "normal") or "normal"
    if gran not in B.GRANULARITIES:
        raise LaunchError(422, f"granularity is one of {', '.join(B.GRANULARITIES)}")
    ws = factory.config().default_workspace()
    p = Path(docs_path).expanduser()
    full = p if p.is_absolute() else (ws / p if ws else p)
    if not full.exists():
        raise LaunchError(422, f"no file or folder at {docs_path} (paths are relative to the workspace {ws})")
    inputs = {"docs_path": docs_path, "granularity": gran}
    if notes.strip():
        inputs["notes"] = notes.strip()
    run = launch_run({"harness_id": PIPELINE, "inputs": inputs, "title": f"Split {docs_path} into tasks", "workspace": "", "isolation": "none"})

    def note(b: dict[str, Any]) -> None:
        b["imports"].append({"run_id": run["run_id"], "docs_path": docs_path, "granularity": gran, "started_at": B.utc_now(),
                             "status": run.get("status") or "pending"})
        b["imports"] = b["imports"][-20:]
        _remember(b)

    B.update(root(), note)
    return {"run_id": run["run_id"], "status": run.get("status"), "docs_path": docs_path, "granularity": gran}


# ---------------------------------------------------------------------------
# Runs ending, and the autopilot
# ---------------------------------------------------------------------------


ENDS = {"run.finished", "run.failed", "run.cancelled"}


def handle_event(kind: str, run_id: str, message: str = "") -> dict[str, Any] | None:
    if kind not in B.FINISH_KINDS or (run_id not in _linked and kind not in ENDS):
        return None
    error = ""
    if kind in ("run.failed", "run.cancelled"):
        st = run_state(run_id) or {}
        error = st.get("error") or message or ""
    if run_id not in _linked:
        board = B.load(root())
        _remember(board)
        if run_id not in _linked:
            return None
    auto_done = bool(setting("auto_done"))
    result = B.update(root(), lambda b: B.apply_run_event(b, run_id, kind, error, auto_done))
    if result and result["status"] == "failed" and setting("autopilot"):
        card = B.find(B.load(root()), result["card"])
        if card and card["failures"] >= B.FAILURE_LIMIT:
            stop_autopilot(f"{card['id']} failed {card['failures']} times; look at it before the autopilot goes on")
    return result


def on_event(e: Any) -> None:
    """Runs that end are rare: each one is checked against the board (a run linked by another
    process, or before this server started, still moves its card). Other changes only for linked runs."""
    kind = str(getattr(e.kind, "value", e.kind))
    if kind in ENDS or (kind in B.FINISH_KINDS and e.run_id in _linked):
        handle_event(kind, e.run_id, e.message or "")


FINAL = {"completed": "run.finished", "failed": "run.failed", "cancelled": "run.cancelled"}


def reconcile() -> int:
    """Catch up on runs whose end the listener missed (the server restarted, a run failed while it was linked)."""
    board = B.load(root())
    _remember(board)
    changed = 0
    for c in board["cards"]:
        r = B.latest_run(c)
        if r and r.get("status") in B.ACTIVE_RUN:
            st = run_state(r["run_id"])
            if st is None:
                continue
            if st.get("status") in FINAL:
                handle_event(FINAL[st["status"]], r["run_id"], st.get("error") or "")
                changed += 1
            elif st.get("status") != r.get("status") and st.get("status") in B.ACTIVE_RUN:
                rid, new = r["run_id"], st["status"]
                B.update(root(), lambda b: _set_run_status(b, rid, new))
    for i in board["imports"]:
        if i.get("status") in B.ACTIVE_RUN:
            st = run_state(i["run_id"])
            if st and st.get("status") in FINAL:
                handle_event(FINAL[st["status"]], i["run_id"], st.get("error") or "")
                changed += 1
    return changed


def _set_run_status(b: dict[str, Any], run_id: str, status: str) -> None:
    c = B.card_for_run(b, run_id)
    if c:
        next(r for r in c["runs"] if r["run_id"] == run_id)["status"] = status


def autopilot_tick() -> list[str]:
    """One pass: catch up on finished runs, then (autopilot on) start what may start. Returns started card ids."""
    reconcile()
    if not setting("autopilot"):
        return []
    board = B.load(root())
    started: list[str] = []
    for card in B.autopilot_candidates(board, int(setting("max_parallel") or 1)):
        try:
            start_card(card["id"], by="autopilot")
            started.append(card["id"])
        except Refused:
            continue
        except LaunchError as exc:
            stop_autopilot(f"could not start {card['id']}: {exc}")
            break
    return started


async def _loop() -> None:
    while True:
        await asyncio.sleep(TICK_S)
        try:
            await asyncio.to_thread(autopilot_tick)
        except Exception as exc:  # noqa: BLE001 — the loop never dies; the next tick tries again
            print(f"board autopilot: {exc}", flush=True)


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


def card_view(board: dict[str, Any], card: dict[str, Any]) -> dict[str, Any]:
    run = B.latest_run(card)
    return {**card, "unmet": B.unmet_dependencies(board, card), "running": B.is_running(card), "run": run,
            "started": B.is_started(card)}


def board_view() -> dict[str, Any]:
    from swarm import factory  # noqa: PLC0415

    board = B.load(root())
    _remember(board)
    labels = sorted({lb for c in board["cards"] for lb in c["labels"]}, key=str.lower)
    return {
        "columns": [{"id": cid, "name": name} for cid, name in B.COLUMNS],
        "cards": [card_view(board, c) for c in board["cards"]],
        "epics": board["epics"], "labels": labels, "open_questions": board["open_questions"],
        "imports": list(reversed(board["imports"]))[:10], "counts": B.counts(board),
        "autopilot": autopilot_state(board), "updated_at": board.get("updated_at"),
        "defaults": {"granularity": factory.config().answer(MID, "granularity", "normal") or "normal"},
    }


def _workspaces() -> list[Path]:
    from swarm import factory  # noqa: PLC0415

    cfg = factory.config()
    out = [p for _, p in cfg.workspace_paths()]
    out.append(cfg.project_dir())
    return out


def read_doc(path: str, section: str = "") -> dict[str, Any]:
    """A documentation file under a workspace (or the folder holding the factory), never the factory's own files."""
    if not path:
        raise ValueError("which file?")
    from swarm import factory  # noqa: PLC0415

    bases = [p for _, p in factory.config().workspace_paths()] + [factory.config().project_dir()]
    p = Path(path)
    cands = [p] if p.is_absolute() else [b / p for b in bases]
    f = next((c.resolve() for c in cands if c.is_file()), None)
    if f is None:
        raise FileNotFoundError(path)
    allowed = [b.resolve() for b in _workspaces()]
    if not any(f == a or a in f.parents for a in allowed):
        raise PermissionError("only files in the project's workspaces can be read here")
    fr = root().resolve()
    if f == fr or fr in f.parents:
        raise PermissionError("the factory's own files are not served here")
    if f.suffix.lower() not in DOC_SUFFIXES:
        raise PermissionError(f"{f.suffix or 'this'} files are not shown here; documentation is Markdown or text")
    size = f.stat().st_size
    text = f.read_bytes()[:MAX_DOC_BYTES].decode("utf-8", errors="replace")
    return {"path": path, "size": size, "truncated": size > MAX_DOC_BYTES, "text": text, "section": section,
            "section_text": section_of(text, section) if section else None}


def section_of(text: str, section: str) -> str | None:
    """The part of a Markdown document under the heading ``section`` (to the next heading of the same or higher level)."""
    import re  # noqa: PLC0415

    want = re.sub(r"\s+", " ", section.strip().lstrip("#").strip()).lower()
    lines = text.splitlines()
    start = level = None
    for i, line in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if not m:
            continue
        title = re.sub(r"\s+", " ", m.group(2)).lower()
        if start is None and (title == want or (want and want in title)):
            start, level = i, len(m.group(1))
        elif start is not None and len(m.group(1)) <= (level or 6):
            return "\n".join(lines[start:i]).strip()
    return "\n".join(lines[start:]).strip() if start is not None else None


# ---------------------------------------------------------------------------
# Registration: API, CLI, listener, autopilot loop, settings
# ---------------------------------------------------------------------------


def register(ctx: Any) -> None:
    SETTINGS_SCHEMA["auto_done"]["default"] = bool(ctx.answer("auto_done", False))
    ctx.set_settings({k: dict(v) for k, v in SETTINGS_SCHEMA.items()})
    ctx.on_event(on_event)
    ctx.on_startup(_loop)
    ctx.add_command("board", "the project's task board: list, show, add, move, start, delete, import, autopilot", _cli_setup, _cli_run)

    from fastapi import APIRouter, Body, HTTPException  # noqa: PLC0415

    r = APIRouter()

    def guard(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except KeyError as exc:
            raise HTTPException(404, f"no card {exc.args[0]} on the board") from exc
        except Refused as exc:
            raise HTTPException(409, {"problems": exc.problems}) from exc
        except LaunchError as exc:
            raise HTTPException(exc.status if exc.status in (404, 409, 422) else 422, _detail_text(exc.detail)) from exc
        except (ValueError, TimeoutError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @r.get("/board")
    def _board() -> dict[str, Any]:
        return board_view()

    @r.post("/cards")
    def _add(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        column = body.pop("column", "backlog") or "backlog"
        card = guard(B.update, root(), lambda b: B.add_card(b, body, column))
        return card

    @r.get("/cards/{card_id}")
    def _card(card_id: str) -> dict[str, Any]:
        board = B.load(root())
        card = B.find(board, card_id)
        if card is None:
            raise HTTPException(404, f"no card {card_id} on the board")
        wfs = workflows()
        try:
            wf = pick_workflow(card, wfs)
        except LaunchError:
            wf = None
        return {**card_view(board, card), "task": B.task_text(board, card), "default_workflow": wf["id"] if wf else None}

    @r.patch("/cards/{card_id}")
    def _edit(card_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return guard(B.update, root(), lambda b: B.edit_card(b, card_id, body))

    @r.post("/cards/{card_id}/move")
    def _move(card_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        idx = body.get("index")
        return guard(B.update, root(), lambda b: B.move_card(b, card_id, str(body.get("column")), int(idx) if idx is not None else None))

    @r.delete("/cards/{card_id}")
    def _delete(card_id: str) -> dict[str, str]:
        guard(B.update, root(), lambda b: B.delete_card(b, card_id))
        return {"deleted": card_id}

    @r.post("/cards/{card_id}/start")
    def _start(card_id: str, body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return guard(start_card, card_id, body.get("workflow") or None, body.get("team") or None, bool(body.get("force")))

    @r.post("/import")
    def _import(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return guard(start_import, str(body.get("docs_path") or ""), body.get("granularity") or None, str(body.get("notes") or ""))

    @r.get("/workflows")
    def _workflows() -> list[dict[str, Any]]:
        return workflows()

    @r.get("/doc")
    def _doc(path: str, section: str = "") -> dict[str, Any]:
        try:
            return read_doc(path, section)
        except FileNotFoundError as exc:
            raise HTTPException(404, f"no file {path} in the workspace") from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @r.get("/autopilot")
    def _autopilot() -> dict[str, Any]:
        return autopilot_state()

    @r.put("/autopilot")
    def _set_autopilot(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return guard(save_settings, body)

    ctx.add_router(r)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _cli_setup(p: Any) -> None:
    sub = p.add_subparsers(dest="action", required=True)
    ls = sub.add_parser("list", help="cards per column")
    ls.add_argument("--column", help="only this column")
    ls.add_argument("--json", action="store_true")
    sh = sub.add_parser("show", help="one card, with the task it starts with")
    sh.add_argument("id")
    sh.add_argument("--json", action="store_true")
    ad = sub.add_parser("add", help="add a card")
    ad.add_argument("--title", required=True)
    ad.add_argument("--id")
    ad.add_argument("--description", default="")
    ad.add_argument("--criterion", action="append", default=[], help="an acceptance criterion (repeat)")
    ad.add_argument("--doc", action="append", default=[], help="a doc reference path[#section] (repeat)")
    ad.add_argument("--depends", action="append", default=[], help="a card id this depends on (repeat)")
    ad.add_argument("--estimate", choices=list(B.ESTIMATES))
    ad.add_argument("--label", action="append", default=[])
    ad.add_argument("--epic")
    ad.add_argument("--workflow")
    ad.add_argument("--column", default="backlog")
    mv = sub.add_parser("move", help="move a card to a column")
    mv.add_argument("id")
    mv.add_argument("column", help="backlog, ready, in_progress, review or done")
    mv.add_argument("--index", type=int)
    st = sub.add_parser("start", help="start a card's work (needs the factory server running)")
    st.add_argument("id")
    st.add_argument("--workflow")
    st.add_argument("--team")
    st.add_argument("--force", action="store_true", help="start even if dependencies are not done")
    de = sub.add_parser("delete", help="remove a card")
    de.add_argument("id")
    im = sub.add_parser("import", help="split documentation into cards (runs the Docs to tasks pipeline on the server)")
    im.add_argument("docs_path")
    im.add_argument("--granularity", choices=list(B.GRANULARITIES))
    im.add_argument("--notes", default="")
    ap = sub.add_parser("autopilot", help="show, or switch the autopilot on or off")
    ap.add_argument("state", nargs="?", choices=["on", "off"])
    ap.add_argument("--max", type=int, help="cards worked on at once")


def _column(raw: str) -> str:
    key = raw.strip().lower().replace(" ", "_").replace("-", "_")
    for cid, name in B.COLUMNS:
        if key in (cid, name.lower().replace(" ", "_")):
            return cid
    raise ValueError(f"unknown column {raw!r}; one of {', '.join(B.COLUMN_IDS)}")


def _server() -> str:
    from swarm import factory  # noqa: PLC0415

    return (os.environ.get("SWARM_SERVER_URL") or f"http://127.0.0.1:{factory.config().port}").rstrip("/")


def _post(path: str, body: dict[str, Any]) -> tuple[int, Any]:
    import urllib.error  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415

    req = urllib.request.Request(f"{_server()}/api/m/{MID}{path}", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw).get("detail")
        except (json.JSONDecodeError, AttributeError):
            return exc.code, raw
    except OSError as exc:
        return 0, f"the factory server is not reachable at {_server()} ({exc}); start it with `factory serve`"


def _print_card(board: dict[str, Any], c: dict[str, Any]) -> None:
    unmet = B.unmet_dependencies(board, c)
    run = B.latest_run(c)
    flags = [x for x in (c["estimate"], "blocked" if c["blocked"] else "", f"waits for {', '.join(unmet)}" if unmet else "",
                         f"run {run['run_id']} {run['status']}" if run else "", "failed" if c["failed"] else "") if x]
    print(f"  {c['id']:<12} {c['title']}" + (f"  ({'; '.join(flags)})" if flags else ""))


def _cli_run(args: Any) -> int:
    rt = root()
    try:
        if args.action == "list":
            board = B.load(rt)
            cols = [_column(args.column)] if args.column else B.COLUMN_IDS
            if args.json:
                print(json.dumps([card_view(board, c) for c in board["cards"] if c["column"] in cols], indent=2))
                return 0
            for col in cols:
                cards = [c for c in board["cards"] if c["column"] == col]
                print(f"{B.COLUMN_NAMES[col]} ({len(cards)})")
                for c in cards:
                    _print_card(board, c)
            return 0
        if args.action == "show":
            board = B.load(rt)
            c = B.find(board, args.id)
            if c is None:
                raise KeyError(args.id)
            if args.json:
                print(json.dumps({**card_view(board, c), "task": B.task_text(board, c)}, indent=2))
                return 0
            print(f"{c['id']} [{B.COLUMN_NAMES[c['column']]}]" + (" blocked" if c["blocked"] else ""))
            print(B.task_text(board, c))
            for r in c["runs"]:
                print(f"  run {r['run_id']} {r['workflow']} {r['status']} {r.get('started_at') or ''}" + (f" {r['error']}" if r.get("error") else ""))
            return 0
        if args.action == "add":
            refs = [{"path": d.split("#", 1)[0], "section": d.split("#", 1)[1] if "#" in d else ""} for d in args.doc]
            fields = {"id": args.id, "title": args.title, "description": args.description, "acceptance_criteria": args.criterion,
                      "doc_refs": refs, "depends_on": args.depends, "estimate": args.estimate, "labels": args.label,
                      "epic": args.epic, "workflow": args.workflow}
            card = B.update(rt, lambda b: B.add_card(b, fields, _column(args.column)))
            print(f"added {card['id']} to {B.COLUMN_NAMES[card['column']]}")
            return 0
        if args.action == "move":
            col = _column(args.column)
            B.update(rt, lambda b: B.move_card(b, args.id, col, args.index))
            print(f"moved {args.id} to {B.COLUMN_NAMES[col]}")
            return 0
        if args.action == "delete":
            B.update(rt, lambda b: B.delete_card(b, args.id))
            print(f"deleted {args.id}")
            return 0
        if args.action == "start":
            code, out = _post(f"/cards/{args.id}/start", {"workflow": args.workflow, "team": args.team, "force": args.force})
            if code != 200:
                print(f"not started: {_detail_text(out)}")
                return 1
            print(f"started {args.id}: run {out['run']['run_id']} ({out['run']['workflow_name']})")
            return 0
        if args.action == "import":
            code, out = _post("/import", {"docs_path": args.docs_path, "granularity": args.granularity, "notes": args.notes})
            if code != 200:
                print(f"not started: {_detail_text(out)}")
                return 1
            print(f"splitting {out['docs_path']} into tasks ({out['granularity']}): run {out['run_id']}")
            return 0
        if args.action == "autopilot":
            if args.state or args.max is not None:
                values: dict[str, Any] = {}
                if args.state:
                    values["enabled"] = args.state == "on"
                if args.max is not None:
                    values["max_parallel"] = args.max
                save_settings(values)
            s = autopilot_state()
            print(f"autopilot {'on' if s['enabled'] else 'off'}, up to {s['max_parallel']} card(s) at once"
                  + (f"; stopped: {s['stopped_reason']}" if s["stopped_reason"] and not s["enabled"] else ""))
            return 0
    except KeyError as exc:
        print(f"no card {exc.args[0]} on the board")
        return 2
    except (ValueError, TimeoutError) as exc:
        print(f"error: {exc}")
        return 1
    return 1
