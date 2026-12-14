"""Architecture decision records: list, read, create and change them (module extra-adr).

The records are files (``docs/adr`` of the workspace, or the factory's ``knowledge/adr``); this
module keeps no state of its own. Parsing and changing them is ``gates/_adr_lib.py``, shared with the
``adr_check.py`` gate.

Routes (``/api/m/extra-adr``):

- ``GET /adrs``: ``{folder, location, template, adrs: [{number, title, status, date, supersedes,
  superseded_by, file, path}], problems}``
- ``GET /adrs/{n}``: one record with its ``content``
- ``POST /adrs`` ``{title}``: a new Proposed record from the template, with the next number
- ``PUT /adrs/{n}`` ``{content}``: replace a Proposed record's text
- ``POST /adrs/{n}/status`` ``{status, by?}``: Accepted / Rejected / Deprecated / Proposed, or
  Superseded ``by`` another record (both records get their link)

CLI: ``factory adr list | show <n> | new "<title>" | accept <n> | reject <n> | deprecate <n> |
supersede <old> --by <new>`` (``swarm adr …`` inside agent sessions, where it works on the run's
branch when the run has one).

Every agent session gets a *Decisions in force* section: the folder and the records with status.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

from pydantic import BaseModel

MID = "extra-adr"


class NewAdr(BaseModel):
    title: str


class StatusChange(BaseModel):
    status: str
    by: int | None = None


class AdrText(BaseModel):
    content: str


def _lib() -> Any:
    """gates/_adr_lib.py of the factory (or of the catalog module, when run from it)."""
    if "extra_adr_lib" in sys.modules:
        return sys.modules["extra_adr_lib"]
    from swarm import factory  # noqa: PLC0415

    for cand in (factory.gates_dir() / "_adr_lib.py", Path(__file__).resolve().parents[1] / "gates" / "_adr_lib.py"):
        if cand.is_file():
            spec = importlib.util.spec_from_file_location("extra_adr_lib", cand)
            mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
            sys.modules["extra_adr_lib"] = mod
            spec.loader.exec_module(mod)  # type: ignore[union-attr]
            return mod
    raise RuntimeError("gates/_adr_lib.py is missing from this factory")


def settings(ctx: Any) -> dict[str, str]:
    return {"location": str(ctx.answer("location", "project") or "project"),
            "template": str(ctx.answer("template", "nygard") or "nygard"),
            "workspace": str(ctx.answer("workspace", "") or "")}


def adr_folder(ctx: Any, run_dir: str | Path | None = None) -> Path:
    """The ADR folder; inside a run that works on its own branch, the same folder in its worktree."""
    from swarm import factory  # noqa: PLC0415

    s = settings(ctx)
    if s["location"] == "factory":
        return factory.root() / "knowledge" / "adr"
    paths = factory.config().workspace_paths()
    chosen = next((p for w, p in paths if w.id == s["workspace"]), None) if s["workspace"] else None
    base = chosen or (paths[0][1] if paths else factory.config().project_dir())
    folder = (base / "docs" / "adr").resolve()
    if run_dir:
        from swarm import branches  # noqa: PLC0415

        folder = Path(branches.remap(str(folder), run_dir))
    return folder


def where(ctx: Any) -> str:
    """The folder as a person names it: knowledge/adr (in the factory), or <workspace>/docs/adr."""
    from swarm import factory  # noqa: PLC0415

    s = settings(ctx)
    if s["location"] == "factory":
        return "knowledge/adr"
    ws = [w.id for w in factory.config().workspaces]
    wid = s["workspace"] if s["workspace"] in ws else (ws[0] if ws else "")
    return f"{wid}/docs/adr" if wid else "docs/adr"


def _session_run_dir() -> Path | None:
    rid, runs = os.getenv("SWARM_RUN_ID"), os.getenv("SWARM_RUNS")
    if rid and runs and (Path(runs) / rid).is_dir():
        return Path(runs) / rid
    return None


def template_file() -> Path:
    from swarm import factory  # noqa: PLC0415

    return factory.knowledge_dir() / "decision-record-template.md"


def public(a: dict[str, Any]) -> dict[str, Any]:
    return {k: a.get(k) for k in ("number", "title", "status", "status_raw", "date", "supersedes", "superseded_by", "file", "path", "template")}


def listing(ctx: Any, run_dir: Path | None = None) -> dict[str, Any]:
    lib = _lib()
    folder = adr_folder(ctx, run_dir)
    s = settings(ctx)
    from swarm import factory  # noqa: PLC0415

    try:
        snap = json.loads((factory.root() / "runs" / "modules" / MID / "adr_snapshot.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        snap = {}
    problems, adrs = lib.check(folder, s["template"], snap) if folder.is_dir() else ([], [])
    return {"folder": str(folder), "where": where(ctx), "exists": folder.is_dir(), "location": s["location"], "template": s["template"],
            "adrs": [public(a) for a in sorted(adrs, key=lambda a: a["number"] or 0)], "problems": problems}


def one(ctx: Any, n: int, run_dir: Path | None = None) -> dict[str, Any] | None:
    lib = _lib()
    p = lib.find(adr_folder(ctx, run_dir), n)
    if p is None:
        return None
    text = p.read_text(encoding="utf-8", errors="replace")
    return {**public(lib.parse(p)), "content": text, "unfilled": lib.placeholders_left(text)}


def create(ctx: Any, title: str, run_dir: Path | None = None) -> dict[str, Any]:
    lib = _lib()
    folder = adr_folder(ctx, run_dir)
    p = lib.new_adr(folder, title, settings(ctx)["template"], template_file())
    lib.update_index(folder, create=True)
    return {**public(lib.parse(p)), "content": p.read_text(encoding="utf-8")}


def change_status(ctx: Any, n: int, status: str, by: int | None = None, run_dir: Path | None = None) -> dict[str, Any]:
    lib = _lib()
    folder = adr_folder(ctx, run_dir)
    status = status.strip().capitalize()
    if status not in lib.STATUSES:
        raise ValueError(f"status must be one of {', '.join(lib.STATUSES)}")
    p = lib.find(folder, n)
    if p is None:
        raise LookupError(f"no ADR {n:04d} in {folder}")
    current = lib.parse(p)["status"]
    if current in lib.FROZEN and status not in lib.FROZEN:
        raise ValueError(f"ADR {n:04d} is {current}; an accepted decision is superseded or deprecated, never reopened")
    if status == "Accepted" and lib.placeholders_left(p.read_text(encoding="utf-8", errors="replace")):
        raise ValueError(f"ADR {n:04d} still has the template's placeholder text; write its own content before accepting it")
    if status == "Superseded":
        if by is None:
            raise ValueError("say which record supersedes it (by)")
        lib.supersede(folder, n, by)
    else:
        lib.set_status(p, status)
    lib.update_index(folder, create=False)
    _remember(p, lib)
    return {**public(lib.parse(p)), "content": p.read_text(encoding="utf-8")}


def save_text(ctx: Any, n: int, content: str) -> dict[str, Any]:
    """Replace a Proposed record's text (an accepted one is never rewritten: supersede it)."""
    lib = _lib()
    p = lib.find(adr_folder(ctx), n)
    if p is None:
        raise LookupError(f"no ADR {n:04d}")
    current = lib.parse(p)
    if current["status"] != "Proposed":
        raise ValueError(f"ADR {n:04d} is {current['status'] or 'without a status'}; only a Proposed record is edited. Write a new record that supersedes it")
    after = lib.parse(p, content)
    if after["status"] in lib.FROZEN:
        raise ValueError("change the status with Accept or Supersede, not by editing the text")
    p.write_text(content if content.endswith("\n") else content + "\n", encoding="utf-8")
    lib.update_index(p.parent, create=False)
    return {**public(lib.parse(p)), "content": p.read_text(encoding="utf-8")}


def _remember(path: Path, lib: Any) -> None:
    """A record the person just accepted is frozen from now on (the check compares against this)."""
    from swarm import factory  # noqa: PLC0415

    f = factory.root() / "runs" / "modules" / MID / "adr_snapshot.json"
    try:
        snap = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    except ValueError:
        snap = {}
    a = lib.parse(path)
    if a["status"] in lib.FROZEN:
        snap[path.name] = {"status": a["status"], "hash": lib.frozen_hash(path.read_text(encoding="utf-8", errors="replace"))}
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(snap, indent=1), encoding="utf-8")


def prompt_section(ctx: Any, state: Any = None) -> str:
    run_dir = getattr(state, "run_dir", None) if state is not None else None
    try:
        lib = _lib()
        folder = adr_folder(ctx, Path(run_dir) if run_dir else None)
        data = {"folder": str(folder), "template": settings(ctx)["template"],
                "adrs": [public(a) for a in sorted(lib.list_adrs(folder), key=lambda a: a["number"] or 0)]}
    except Exception:  # noqa: BLE001
        return ""
    lines = ["## Decisions in force (architecture decision records)",
             f"Folder: `{data['folder']}` ({data['template']} template: `{template_file()}`; rules: rules/adr.md). "
             "Read the records the work touches before planning; follow them; never edit an accepted one: supersede it."]
    if not data["adrs"]:
        lines.append("No records yet.")
    for a in data["adrs"]:
        extra = f", superseded by {', '.join(f'{x:04d}' for x in a['superseded_by'])}" if a["superseded_by"] else ""
        lines.append(f"- {a['number']:04d} {a['title']} ({a['status'] or a['status_raw'] or 'no status'}{extra}): `{a['file']}`")
    return "\n".join(lines)


def register(ctx: Any) -> None:
    from fastapi import APIRouter, HTTPException  # noqa: PLC0415

    r = APIRouter()

    @r.get("/adrs")
    def _list() -> dict[str, Any]:
        return listing(ctx)

    @r.get("/adrs/{n}")
    def _one(n: int) -> dict[str, Any]:
        a = one(ctx, n)
        if a is None:
            raise HTTPException(404, f"no ADR {n:04d}")
        return a

    @r.post("/adrs")
    def _new(body: NewAdr) -> dict[str, Any]:
        try:
            return create(ctx, body.title)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @r.put("/adrs/{n}")
    def _save(n: int, body: AdrText) -> dict[str, Any]:
        try:
            return save_text(ctx, n, body.content)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @r.post("/adrs/{n}/status")
    def _status(n: int, body: StatusChange) -> dict[str, Any]:
        try:
            return change_status(ctx, n, body.status, body.by)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    ctx.add_router(r)
    ctx.add_prompt_section(lambda spec=None, state=None, agent=None, **_: prompt_section(ctx, state))

    def setup(p: Any) -> None:
        p.add_argument("action", nargs="?", default="list", choices=["list", "show", "new", "accept", "reject", "deprecate", "propose", "supersede"])
        p.add_argument("arg", nargs="*", help="show/accept/reject/deprecate/supersede: the record number; new: the title")
        p.add_argument("--by", type=int, default=None, help="supersede: the number of the record that replaces it")
        p.add_argument("--json", action="store_true")

    def run(args: Any) -> int:
        rd = _session_run_dir()
        try:
            if args.action == "list":
                data = listing(ctx, rd)
                if args.json:
                    print(json.dumps(data, indent=2))
                    return 0
                print(f"{data['folder']} ({data['template']})")
                if not data["adrs"]:
                    print("no decision records yet; create one with: factory adr new \"<title>\"")
                for a in data["adrs"]:
                    print(f"  {a['number']:04d}  {a['status'] or a['status_raw'] or '?':<11} {a['date'] or '':<10}  {a['title']}")
                for pr in data["problems"]:
                    print(f"  problem: {pr}")
                return 0
            if args.action == "new":
                title = " ".join(args.arg).strip()
                if not title:
                    print("error: give the decision as a title: factory adr new \"Use PostgreSQL for order data\"")
                    return 2
                a = create(ctx, title, rd)
                print(json.dumps(a, indent=2) if args.json else f"created {a['path']} ({a['number']:04d}, Proposed); fill in its sections")
                return 0
            if not args.arg or not str(args.arg[0]).isdigit():
                print(f"error: `factory adr {args.action}` needs the record number")
                return 2
            n = int(args.arg[0])
            if args.action == "show":
                a = one(ctx, n, rd)
                if a is None:
                    print(f"error: no ADR {n:04d}")
                    return 2
                print(json.dumps(a, indent=2) if args.json else a["content"])
                return 0
            status = {"accept": "Accepted", "reject": "Rejected", "deprecate": "Deprecated", "propose": "Proposed", "supersede": "Superseded"}[args.action]
            if status == "Superseded" and args.by is None:
                print("error: supersede needs --by <the number of the record that replaces it>")
                return 2
            a = change_status(ctx, n, status, args.by, rd)
            print(json.dumps(a, indent=2) if args.json else f"{a['file']}: {a['status']}" + (f" by {args.by:04d}" if args.by else ""))
            return 0
        except (ValueError, LookupError) as exc:
            print(f"error: {exc}")
            return 2

    ctx.add_command("adr", "architecture decision records: list | show <n> | new \"<title>\" | accept|reject|deprecate <n> | supersede <n> --by <m>", setup, run)
