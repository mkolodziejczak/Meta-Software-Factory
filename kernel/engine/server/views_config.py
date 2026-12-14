"""The configuration screens' own endpoints (/api/v/config/...): Project and Factory.

What the generic endpoints do not answer in one call: the gate scripts a step can be checked with,
how fresh the codebase map is, what changed locally since generation and whether the catalog has
something newer, what interactive rendering wrote where, and a backlog item's blockers.
"""

from __future__ import annotations

import ast
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from swarm import factory as factory_mod

router = APIRouter(prefix="/config")

# Folders whose files are the factory's own definition: a file here that the generator did not
# write is a local addition (knowledge, runs and build output are not).
LIBRARY_DIRS = ("teams", "processes", "harnesses", "recipes", "agents", "rules", "skills", "gates", "modules")
SKIP_PARTS = {"__pycache__", "node_modules", ".venv", "dist", "runs", ".git"}


def _app():
    from server import app as app_mod  # noqa: PLC0415 — the router lives inside the app

    return app_mod


def _lock() -> dict[str, Any]:
    f = factory_mod.root() / "factory.lock"
    if not f.exists():
        return {}
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except ValueError:
        return {}


def _git(repo: Path, *args: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


# ---------------------------------------------------------------------------
# Gate scripts a process step can run after it
# ---------------------------------------------------------------------------


def _docstring(f: Path) -> str:
    try:
        return ast.get_docstring(ast.parse(f.read_text(encoding="utf-8", errors="replace"))) or ""
    except (SyntaxError, ValueError):
        return ""


@router.get("/gates")
def gates() -> list[dict[str, Any]]:
    """Every gate script in gates/ (helpers starting with _ excluded), with what it checks."""
    d = factory_mod.gates_dir()
    if not d.is_dir():
        return []
    files = _lock().get("files", {})
    app = _app()
    processes = [(p.id, {c for s in p.steps for c in s.check}) for p in app.procs_lib.list()]
    pipelines = []
    for e in app.library.list():
        if e.spec.playbook is None:
            pipelines.append((e.id, json.dumps(e.spec.model_dump(mode="json")).replace("\\\\", "/")))
    out = []
    for f in sorted(d.glob("*.py")):
        if f.name.startswith("_"):
            continue
        doc = " ".join(_docstring(f).replace("``", "`").split())
        head, sep, rest = doc.partition(": ")
        if sep and 0 < len(head) <= 40 and "." not in head:  # "Build floor: every surface's build command must exit 0."
            title, summary = head.strip(), rest.strip()
            summary = summary[:1].upper() + summary[1:]
        else:
            title, summary = f.stem.replace("_", " ").capitalize(), doc
        origin = (files.get(f"gates/{f.name}") or {}).get("origin", "local")
        out.append({"name": f.name, "id": f.stem, "title": title, "summary": summary, "origin": origin,
                    "workflows": [pid for pid, checks in processes if f.name in checks or f.stem in checks],
                    "pipelines": [hid for hid, text in pipelines if f"gates/{f.name}" in text]})
    return out


# ---------------------------------------------------------------------------
# The codebase map and how fresh it is
# ---------------------------------------------------------------------------


def _first_heading(f: Path) -> str:
    """The document's first Markdown heading (comments and front matter skipped)."""
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("#"):
            return line.lstrip("# ").strip() or f.stem
    return f.stem.replace("_", " ").replace("-", " ").capitalize()


@router.get("/codebase")
def codebase() -> dict[str, Any]:
    """The map's documents, and per repository: the commit it describes vs the commit now."""
    cb = factory_mod.knowledge_dir() / "codebase"
    docs = []
    if cb.is_dir():
        for f in sorted(cb.rglob("*.md")):
            st = f.stat()
            docs.append({"path": f.relative_to(cb).as_posix(), "title": _first_heading(f), "size": st.st_size,
                         "updated_at": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat()})
    fresh: dict[str, Any] | None = None
    fj = cb / "freshness.json"
    if fj.exists():
        try:
            raw = json.loads(fj.read_text(encoding="utf-8"))
        except ValueError:
            raw = None
        if isinstance(raw, dict):
            base = factory_mod.config().project_dir()
            repos = []
            for r in raw.get("repos", []) or []:
                sha = r.get("sha") or r.get("head") or ""
                p = Path(r.get("path") or ".")
                p = p if p.is_absolute() else (base / p).resolve()
                head = _git(p, "rev-parse", "HEAD").strip() if p.exists() else ""
                changed: list[str] = []
                behind = 0
                if head and sha and head != sha:
                    behind = int((_git(p, "rev-list", "--count", f"{sha}..{head}").strip() or "0"))
                    changed = [x for x in _git(p, "diff", "--name-only", sha, head).splitlines() if x.strip()]
                repos.append({"id": r.get("id") or p.name, "path": str(p), "exists": p.exists(), "sha": sha, "head": head or None,
                              "branch": r.get("branch"), "stale": bool(head and sha and head != sha), "commits_since": behind,
                              "changed_files": changed[:50], "changed_count": len(changed)})
            fresh = {"generated_at": raw.get("generated_at"), "run_id": raw.get("run_id"), "depth": raw.get("depth"), "mode": raw.get("mode"),
                     "repos": repos, "partitions": len(raw.get("partitions", []) or []), "stale": any(x["stale"] for x in repos)}
    pipelines = {e.id for e in _app().library.list()}
    return {"docs": docs, "freshness": fresh, "explore": "explore" in pipelines, "configure": "configure" in pipelines}


# ---------------------------------------------------------------------------
# Upgrade and harvest: what is local, what the catalog has
# ---------------------------------------------------------------------------


def _same(f: Path, sha: str) -> bool:
    """The file still has the content it was generated with; a checkout that converted line
    endings (core.autocrlf) is not a change."""
    raw = f.read_bytes()
    if hashlib.sha256(raw).hexdigest() == sha:
        return True
    lf = raw.replace(b"\r\n", b"\n")
    return hashlib.sha256(lf).hexdigest() == sha or hashlib.sha256(lf.replace(b"\n", b"\r\n")).hexdigest() == sha


def _catalog(repo: str) -> dict[str, Any] | None:
    """The metafactory's current kernel and module versions, when it can be reached."""
    if not repo:
        return None
    r = Path(repo)
    if not (r / "kernel").is_dir():
        return None
    kv = (r / "kernel" / "VERSION").read_text(encoding="utf-8").strip() if (r / "kernel" / "VERSION").exists() else ""
    mods: dict[str, str] = {}
    md = r / "modules"
    if md.is_dir():
        for y in md.glob("*/module.yaml"):
            try:
                meta = yaml.safe_load(y.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                continue
            mods[y.parent.name] = str(meta.get("version", ""))
    return {"repo": str(r), "kernel": kv, "modules": mods}


def _newer(a: str, b: str) -> bool:
    def key(v: str) -> tuple[int, ...]:
        out = []
        for part in v.split("+")[0].split("."):
            try:
                out.append(int(part))
            except ValueError:
                out.append(0)
        return tuple(out)
    return bool(a and b) and key(a) > key(b)


@router.get("/upgrade")
def upgrade_status() -> dict[str, Any]:
    """Local changes since generation (by the lock's hashes) and newer versions in the catalog."""
    root = factory_mod.root()
    lock = _lock()
    files: dict[str, dict[str, Any]] = lock.get("files", {}) or {}
    modified, deleted = [], []
    for rel, meta in files.items():
        if rel.startswith("knowledge/"):
            continue  # project knowledge is the factory's own; it never goes back to the catalog
        f = root / rel
        if not f.exists():
            deleted.append({"path": rel, "origin": meta.get("origin", "")})
        elif meta.get("sha256") and not _same(f, meta["sha256"]):
            modified.append({"path": rel, "origin": meta.get("origin", "")})
    added = []
    for d in LIBRARY_DIRS:
        base = root / d
        if not base.is_dir():
            continue
        for f in base.rglob("*"):
            if not f.is_file() or SKIP_PARTS.intersection(f.relative_to(root).parts) or f.suffix in (".pyc",):
                continue
            rel = f.relative_to(root).as_posix()
            if rel not in files:
                added.append({"path": rel, "origin": "local"})
    cfg = factory_mod.config()
    repo = str((cfg.metafactory or {}).get("repo") or lock.get("metafactory_repo") or "")
    cat = _catalog(repo)
    kernel = (lock.get("kernel") or {}).get("version") or cfg.kernel_version
    modules = []
    for m in lock.get("modules", []) or [{"id": x.id, "version": x.version} for x in cfg.modules]:
        latest = (cat or {}).get("modules", {}).get(m["id"]) if cat else None
        modules.append({"id": m["id"], "installed": m.get("version", ""), "catalog": latest, "newer": _newer(latest or "", m.get("version", ""))})
    ahead = [ln for ln in _git(root, "log", "--format=%H%x1f%s%x1f%aI", "upstream..main").splitlines() if ln.strip()] if (root / ".git").exists() else []
    return {
        "generated_at": lock.get("generated_at"), "has_lock": bool(lock),
        "kernel": {"installed": kernel, "catalog": cat["kernel"] if cat else None, "newer": _newer(cat["kernel"] if cat else "", kernel or "")},
        "modules": modules, "updates": sum(1 for m in modules if m["newer"]) + (1 if cat and _newer(cat["kernel"], kernel or "") else 0),
        "local": {"modified": modified, "deleted": deleted, "added": sorted(added, key=lambda x: x["path"])},
        "local_count": len(modified) + len(deleted) + len(added),
        "commits_ahead": [dict(zip(("sha", "subject", "at"), (ln.split("\x1f") + ["", ""])[:3])) for ln in ahead],
        "metafactory": {"repo": repo or None, "reachable": cat is not None},
    }


# ---------------------------------------------------------------------------
# Interactive use: what is rendered where, per coding agent
# ---------------------------------------------------------------------------


@router.get("/interactive")
def interactive_files() -> dict[str, Any]:
    from swarm import interactive, privacy  # noqa: PLC0415

    out = []
    for ws in interactive.workspaces():
        man = interactive._manifest(ws)  # noqa: SLF001
        repo = privacy.repo_root(ws)
        out.append({"workspace": str(ws), "files": {k: v for k, v in man.items()}, "git": repo is not None,
                    "excluded": privacy.check_repo(repo).excluded if repo is not None else None})
    return {"workspaces": out, "clis": list(interactive.CLIS)}


# ---------------------------------------------------------------------------
# Backlog: what an item waits for
# ---------------------------------------------------------------------------


class BlockedBy(BaseModel):
    blocked_by: list[str]
    note: str = ""


@router.put("/backlog/{owner}/{item_id}/blocked-by")
def set_blocked_by(owner: str, item_id: str, body: BlockedBy) -> dict[str, Any]:
    """Set the items this one waits for; blocking moves an open item to blocked, unblocking back to todo."""
    from swarm import backlog as backlog_mod  # noqa: PLC0415

    app = _app()
    o, bl = app._backlog_for(owner)  # noqa: SLF001
    try:
        it = bl.get(item_id)
    except backlog_mod.BacklogError as exc:
        raise HTTPException(404, str(exc)) from exc
    ids = {i.id for i in bl.items()}
    wanted = [x.strip() for x in body.blocked_by if x.strip()]
    unknown = [x for x in wanted if x not in ids]
    if unknown:
        raise HTTPException(422, f"no such item: {', '.join(unknown)}")
    if it.id in wanted:
        raise HTTPException(422, "an item cannot wait for itself")
    fields: dict[str, Any] = {"blocked_by": wanted}
    if wanted and it.status in ("todo", "doing"):
        fields["status"] = "blocked"
    elif not wanted and it.status == "blocked":
        fields["status"] = "todo"
    try:
        bl.update(it.id, by="user", note=body.note, **fields)
    except backlog_mod.BacklogError as exc:
        raise HTTPException(422, str(exc)) from exc
    return app._backlog_json(o, bl)  # noqa: SLF001


# ---------------------------------------------------------------------------
# Installed modules: every module the factory lists, with what it says about itself
# ---------------------------------------------------------------------------


@router.get("/modules")
def installed_modules() -> list[dict[str, Any]]:
    """Every module in factory.yaml: its own description (module.yaml) and, when its engine part is
    loaded, its settings, commands and load error."""
    app = _app()
    cfg = factory_mod.config()
    loaded = {m.id: m for m in app.MODULES.all()}
    refs = [(r.id, r.version) for r in cfg.modules] or [(m.id, m.meta.get("version", "")) for m in loaded.values()]
    out = []
    for mid, version in refs:
        meta: dict[str, Any] = {}
        y = factory_mod.root() / "modules" / mid / "module.yaml"
        if y.exists():
            try:
                meta = yaml.safe_load(y.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                meta = {}
        m = loaded.get(mid)
        if m is not None:
            meta = {**meta, **m.meta}
        out.append({
            "id": mid, "version": str(meta.get("version") or version or ""), "title": meta.get("title", mid), "category": meta.get("category", ""),
            "summary": meta.get("summary", ""), "description": meta.get("description", ""), "kernel_features": meta.get("kernel_features", []) or [],
            "loaded": m is not None, "has_engine": (factory_mod.root() / "modules" / mid / "engine" / "__init__.py").exists() or bool(m and (m.dir / "engine" / "__init__.py").exists()),
            "has_settings": bool(m and m.settings_schema), "commands": [c.name for c in m.commands] if m else [], "error": app.MODULES.errors.get(mid),
        })
    return out
