"""The metafactory's own API: portfolio, factories, catalog, profiles and presets, preview,
generation, upgrade, harvest (factory changes and catalog branches), kernel. Long operations are
jobs with a live log (``GET /jobs/<id>``). Everything is also reachable by agents: the same
routes, ``factory msf …`` (the generator's CLI) and ``factory metafactory …`` (this module's views)."""

from __future__ import annotations

import json
import sys
import threading
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import portfolio as pf
from . import preview as pv
from . import repo_ops as ro

MODULE = "metafactory"
_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()


def repo() -> Path:
    from swarm import factory  # noqa: PLC0415

    r = (factory.config().metafactory or {}).get("repo")
    if not r:
        raise HTTPException(500, "factory.yaml has no metafactory.repo")
    return Path(r)


def msf():
    p = str(repo() / "metafactory")
    if p not in sys.path:
        sys.path.insert(0, p)
    import msf.catalog  # noqa: PLC0415
    import msf.generate  # noqa: PLC0415
    import msf.lifecycle  # noqa: PLC0415
    import msf.model  # noqa: PLC0415

    return msf


def _catalog():
    return msf().catalog.Catalog.load()


def _registry() -> list[dict[str, Any]]:
    return pf.keyed(msf().generate.registry())


def _entry(key: str) -> dict[str, Any]:
    e = pf.find(msf().generate.registry(), key)
    if e is None:
        raise HTTPException(404, f"no factory {key!r} in the registry")
    return e


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _module_json(m, used: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    d = m.spec.model_dump(mode="json")
    d["dir"] = str(m.dir)
    d["folders"] = sorted(p.name for p in m.dir.iterdir() if p.is_dir() and p.name != "__pycache__")
    if used is not None:
        d["used_by"] = len(used.get(m.id, []))
    return d


def _usage(registry: list[dict[str, Any]], catalog) -> dict[str, list[dict[str, Any]]]:
    """Which factories use each module, with the version and whether it matches the catalog."""
    out: dict[str, list[dict[str, Any]]] = {}
    for e in registry:
        lk = pf.lock(Path(e["path"]))
        if not lk:
            continue
        for m in lk.get("modules", []):
            out.setdefault(m["id"], []).append({"key": e["key"], "name": e.get("name") or e["id"], "kind": e.get("kind", "factory"),
                                                "version": m.get("version"), "hash": m.get("hash")})
    return out


def detect(folder: Path) -> dict[str, Any]:
    """A deterministic first guess of a profile from a folder: one workspace per repository (or
    the folder itself), shapes and stacks from manifests."""
    manifests = {
        "go.mod": ("go", "backend"), "pyproject.toml": ("python", None), "requirements.txt": ("python", None),
        "Cargo.toml": ("rust", None), "pom.xml": ("java", "backend"), "build.gradle": ("java", None), "build.gradle.kts": ("kotlin-android", None),
        "pubspec.yaml": ("flutter", "mobile"), "composer.json": ("php", "backend"), "Package.swift": ("swift-ios", "mobile"),
    }
    skip = {"node_modules", ".git", ".venv", "venv", "dist", "build", "vendor", ".factory", "__pycache__", ".metafactory"}

    def scan(root: Path) -> tuple[list[str], list[str]]:
        stacks, shapes = [], []
        for p in [root, *[c for c in root.rglob("*") if c.is_dir() and not any(s in c.parts for s in skip) and len(c.relative_to(root).parts) <= 3]]:
            for name, (stack, shape) in manifests.items():
                if (p / name).exists():
                    stacks.append(stack)
                    if shape:
                        shapes.append(shape)
            if (p / "package.json").exists():
                try:
                    pkg = json.loads((p / "package.json").read_text(encoding="utf-8"))
                except ValueError:
                    pkg = {}
                deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
                stacks.append("typescript" if "typescript" in deps or (p / "tsconfig.json").exists() else "javascript")
                for key, st, sh in (("next", "nextjs", "frontend"), ("react", "react", "frontend"), ("vue", "vue", "frontend"),
                                    ("@angular/core", "angular", "frontend"), ("react-native", "react", "mobile"),
                                    ("express", None, "backend"), ("fastify", None, "backend"), ("@nestjs/core", None, "backend")):
                    if key in deps:
                        if st:
                            stacks.append(st)
                        shapes.append(sh)
            for _csproj in list(p.glob("*.csproj"))[:1]:
                stacks.append("dotnet")
        if "python" in stacks and not shapes:
            shapes.append("backend")
        order = lambda xs: list(dict.fromkeys(xs))  # noqa: E731
        return order(stacks), order(shapes)

    folder = folder.expanduser().resolve()
    if not folder.is_dir():
        raise HTTPException(422, f"There is no folder at {folder}. Check the path and try again.")
    if (folder / ".git").exists():
        roots = [folder]  # the folder is itself the repository
    else:
        repos = [c for c in sorted(folder.iterdir()) if c.is_dir() and not c.name.startswith(".") and c.name not in skip and (c / ".git").exists()]
        roots = repos or [folder]
    workspaces = []
    for r in roots:
        stacks, shapes = scan(r)
        workspaces.append({"id": (r.name if r != folder else "app").lower().replace("_", "-").replace(" ", "-")[:40] or "app",
                           "path": "." if r == folder else r.name, "shape": shapes[0] if shapes else "",
                           "stack": stacks, "description": ""})
    has_code = any(w["stack"] for w in workspaces)
    name = "".join(ch if ch.isalnum() else "-" for ch in folder.name.lower()).strip("-")[:40] or "project"
    if not name[0].isalpha():
        name = f"p-{name}"[:40]
    existing = (folder / ".factory" / "factory.lock").exists()
    return {"name": name, "title": folder.name.replace("-", " ").replace("_", " ").strip().capitalize(),
            "situation": "brownfield" if has_code else "greenfield", "workspaces": workspaces,
            "project_dir": str(folder), "out": str(folder / ".factory"), "existing_factory": existing,
            "is_repo": (folder / ".git").exists(), "repos": len([r for r in roots if (r / ".git").exists()]),
            "port": ro.suggest_port(_used_ports())}


def _used_ports() -> set[int]:
    used: set[int] = set()
    for e in msf().generate.registry():
        port = pf.config(Path(e["path"])).get("port")
        if isinstance(port, int):
            used.add(port)
    return used


class ProfileBody(BaseModel):
    profile: dict[str, Any]


class GenerateBody(BaseModel):
    profile: dict[str, Any]
    out: str
    build_studio: bool = True
    check: bool = True
    place: bool = True


class PathBody(BaseModel):
    path: str
    dry_run: bool = False
    prefer: str | None = None
    files: list[str] | None = None


class FileBody(BaseModel):
    content: str


class BumpBody(BaseModel):
    part: str = "patch"


class UpgradeBody(BaseModel):
    dry_run: bool = False
    prefer: str | None = None


class ChangeBody(BaseModel):
    add: list[str] = []
    remove: list[str] = []
    answers: dict[str, dict[str, Any]] = {}
    prefer: str | None = None


class NewModuleBody(BaseModel):
    id: str
    category: str
    title: str = ""
    summary: str = ""
    parts: list[str] = []


class FilesBody(BaseModel):
    files: list[str] = []


class ConfirmBody(BaseModel):
    confirm: str = ""


class BranchBody(BaseModel):
    branch: str


def _job(kind: str, fn, **meta) -> dict[str, Any]:
    jid = uuid.uuid4().hex[:10]
    job = {"id": jid, "kind": kind, "status": "running", "log": [], "result": None, "error": None, "started_at": _now(), "finished_at": None, **meta}
    with _jobs_lock:
        _jobs[jid] = job

    def log(msg: str) -> None:
        for line in str(msg).splitlines() or [""]:
            job["log"].append(line)
        if len(job["log"]) > 5000:
            del job["log"][: len(job["log"]) - 4000]

    def work() -> None:
        try:
            job["result"] = fn(log)
            job["status"] = "done"
        except Exception as exc:  # noqa: BLE001
            job["status"] = "failed"
            job["error"] = str(exc) or exc.__class__.__name__
            job["log"].extend(traceback.format_exc(limit=4).splitlines())
        finally:
            job["finished_at"] = _now()

    threading.Thread(target=work, daemon=True).start()
    return job


def _busy(target: str) -> dict[str, Any] | None:
    return next((j for j in _jobs.values() if j.get("target") == target and j["status"] == "running"), None)


def register(ctx) -> None:
    r = APIRouter()

    @r.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "repo": str(repo())}

    # ---- portfolio and factories -------------------------------------------
    def _mark_self(row: dict[str, Any]) -> dict[str, Any]:
        """The metafactory's own entry: its app is the one answering this request."""
        from swarm import factory  # noqa: PLC0415

        try:
            if row.get("exists") and Path(row["path"]).resolve() == factory.root().resolve():
                row["app"] = {"running": True, "url": None, "self": True}
        except OSError:
            pass
        return row

    @r.get("/portfolio")
    def portfolio() -> dict[str, Any]:
        res = pf.portfolio(msf().generate.registry(), _catalog())
        res["factories"] = [_mark_self(x) for x in res["factories"]]
        res["totals"]["apps_running"] = sum(1 for x in res["factories"] if x.get("exists") and (x.get("app") or {}).get("running"))
        return res

    @r.get("/factories")
    def factories() -> list[dict[str, Any]]:
        cat = _catalog()
        hashes = pf.Hashes(cat)
        out = []
        for e in _registry():
            p = Path(e["path"])
            item = {**e, "exists": (p / "factory.lock").exists()}
            if item["exists"]:
                item["drift"] = pf.drift(p, hashes)
            out.append(item)
        return out

    @r.post("/factories/prune")
    def prune() -> dict[str, Any]:
        return {"forgotten": msf().generate.prune()}

    @r.get("/factories/{key}")
    def factory_detail(key: str) -> dict[str, Any]:
        return _mark_self(pf.detail(_entry(key), _catalog()))

    @r.get("/factories/{key}/changes")
    def factory_changes(key: str) -> dict[str, Any]:
        e = _entry(key)
        changes = pf.local_changes(Path(e["path"]), diffs=True)
        by: dict[str, int] = {}
        for c in changes:
            by[c["category"]] = by.get(c["category"], 0) + 1
        return {"changes": changes, "summary": by}

    @r.post("/factories/{key}/upgrade")
    def factory_upgrade(key: str, body: UpgradeBody) -> dict[str, Any]:
        e = _entry(key)
        m = msf()
        path = Path(e["path"])
        if (j := _busy(key)) is not None:
            return j
        if body.dry_run:
            return _job("upgrade-preview", lambda log: ro.upgrade_preview(path, _catalog(), pf.local_changes(path), log), target=key, title="Upgrade preview")
        prefer = body.prefer if body.prefer in ("local", "upstream") else None
        return _job("upgrade", lambda log: m.lifecycle.upgrade(path, prefer=prefer, log=log), target=key,
                    title="Upgrade" + (" preferring local changes" if prefer == "local" else " preferring the catalog" if prefer else ""))

    @r.post("/factories/{key}/change/plan")
    def factory_change_plan(key: str, body: ChangeBody) -> dict[str, Any]:
        """What adding/removing these modules would do, with a preview of the resulting factory."""
        e = _entry(key)
        m = msf()
        try:
            plan = m.lifecycle.plan_change(Path(e["path"]), add=body.add, remove=body.remove, answers=body.answers, catalog=_catalog())
        except m.lifecycle.ChangeError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            plan["preview"] = pv.preview(plan["profile"])
        except Exception as exc:  # noqa: BLE001 — the plan stands without its preview
            plan["preview_error"] = str(exc)
        return {"ok": True, **plan}

    @r.post("/factories/{key}/change")
    def factory_change(key: str, body: ChangeBody) -> dict[str, Any]:
        e = _entry(key)
        m = msf()
        path = Path(e["path"])
        if (j := _busy(key)) is not None:
            return j
        prefer = body.prefer if body.prefer in ("local", "upstream") else None
        what = ", ".join([f"add {x}" for x in body.add] + [f"remove {x}" for x in body.remove]) or "change modules"
        return _job("change", lambda log: m.lifecycle.change(path, add=body.add, remove=body.remove, answers=body.answers, prefer=prefer, log=log),
                    target=key, title=f"Change modules: {what}")

    @r.post("/factories/{key}/harvest")
    def factory_harvest(key: str, body: FilesBody) -> dict[str, Any]:
        e = _entry(key)
        m = msf()
        if not body.files:
            raise HTTPException(422, "Choose at least one change to apply.")
        if (j := _busy(key)) is not None:
            return j
        return _job("harvest", lambda log: m.lifecycle.apply_harvest(Path(e["path"]), files=body.files, log=log), target=key, title="Apply to a catalog branch")

    @r.post("/factories/{key}/validate")
    def factory_validate(key: str) -> dict[str, Any]:
        e = _entry(key)
        return _validate_job(Path(e["path"]), key)

    @r.post("/factories/{key}/retire")
    def factory_retire(key: str, body: ConfirmBody) -> dict[str, Any]:
        e = _entry(key)
        if e.get("kind") == "metafactory":
            raise HTTPException(409, "This is the metafactory itself; it cannot retire itself.")
        if body.confirm != key:
            raise HTTPException(422, f"Type the factory's id ({key}) to confirm.")
        m = msf()
        p = Path(e["path"])
        if pf.probe(pf.config(p).get("port"), p).get("running"):
            raise HTTPException(409, "Its app is running. Stop it (Ctrl+C where `factory serve` runs), then retire it.")
        try:
            if (p / "factory.lock").exists():
                m.generate.remove(p)
            else:
                m.generate.forget(p)
        except OSError as exc:
            raise HTTPException(409, f"Some files could not be deleted ({exc}). Close programs using the folder and try again.") from exc
        return {"retired": str(p)}

    # Path-based routes (for agents and scripts that know the folder rather than the key).
    @r.post("/factories/upgrade")
    def upgrade(body: PathBody) -> dict[str, Any]:
        m = msf()
        return _job("upgrade", lambda log: m.lifecycle.upgrade(Path(body.path), dry_run=body.dry_run, prefer=body.prefer, log=log), out=body.path)

    @r.post("/factories/harvest")
    def harvest(body: PathBody) -> dict[str, Any]:
        return msf().lifecycle.harvest(Path(body.path))

    @r.post("/factories/harvest/apply")
    def harvest_apply(body: PathBody) -> dict[str, Any]:
        m = msf()
        return _job("harvest", lambda log: m.lifecycle.apply_harvest(Path(body.path), files=body.files, log=log), out=body.path)

    @r.post("/factories/retire")
    def retire(body: PathBody) -> dict[str, Any]:
        m = msf()
        p = Path(body.path)
        if (p / "factory.lock").exists():
            m.generate.remove(p)
        else:
            m.generate.forget(p)
        return {"retired": str(p)}

    @r.post("/factories/validate")
    def validate(body: PathBody) -> dict[str, Any]:
        return _validate_job(Path(body.path), None)

    def _validate_job(path: Path, key: str | None) -> dict[str, Any]:
        m = msf()
        import msf.validate as v  # noqa: PLC0415

        lock = json.loads((path / "factory.lock").read_text(encoding="utf-8"))
        prof = m.model.Profile.model_validate(lock["profile"])

        def work(log):
            rep = v.run_all(path, allowed_clis=prof.coding_agents.allowed if prof.interactive else [], studio_built=None, log=log)
            return {"passed": rep.passed, "checks": rep.to_json()}

        return _job("validate", work, out=str(path), target=key, title="Validate")

    # ---- catalog ------------------------------------------------------------
    @r.get("/catalog")
    def catalog() -> dict[str, Any]:
        m = msf()
        cat = m.catalog.Catalog.load()
        used = _usage(_registry(), cat)
        return {
            "categories": [{"id": c, "label": m.model.CATEGORY_LABELS.get(c, c), "modules": [_module_json(x, used) for x in sorted(mods, key=lambda x: x.id)]}
                           for c, mods in cat.by_category().items() if mods],
            "problems": cat.problems,
        }

    @r.get("/catalog/{mid}")
    def module(mid: str) -> dict[str, Any]:
        cat = _catalog()
        if mid not in cat.modules:
            raise HTTPException(404, f"There is no module {mid!r} in the catalog.")
        mo = cat.get(mid)
        files = sorted(p.relative_to(mo.dir).as_posix() for p in mo.dir.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
        reg = _registry()
        usage = _usage(reg, cat).get(mid, [])
        h = mo.content_hash()
        for u in usage:
            u["current"] = u.get("hash") == h
        return {**_module_json(mo), "files": files, "hash": h, "effects": pv.effects(mo, cat),
                "required_by": sorted(x.id for x in cat.modules.values() if mid in x.spec.requires),
                "conflicted_by": sorted(x.id for x in cat.modules.values() if mid in x.spec.conflicts),
                "used_by": usage, "problem": cat.problems.get(mid)}

    def _module_file(mid: str, path: str) -> Path:
        cat = _catalog()
        if mid not in cat.modules:
            raise HTTPException(404, f"There is no module {mid!r} in the catalog.")
        base = cat.get(mid).dir.resolve()
        target = (base / path).resolve()
        if base not in target.parents and target != base:
            raise HTTPException(400, "That path is outside the module.")
        return target

    @r.get("/catalog/{mid}/file")
    def module_file(mid: str, path: str) -> dict[str, Any]:
        f = _module_file(mid, path)
        if not f.is_file():
            raise HTTPException(404, "There is no such file in the module.")
        return {"path": path, "content": f.read_text(encoding="utf-8", errors="replace")}

    @r.put("/catalog/{mid}/file")
    def save_module_file(mid: str, path: str, body: FileBody) -> dict[str, Any]:
        f = _module_file(mid, path)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body.content, encoding="utf-8")
        cat = _catalog()
        return {"saved": path, "problems": cat.problems.get(mid), "version": cat.modules[mid].spec.version if mid in cat.modules else None}

    @r.post("/catalog/new")
    def new_catalog_module(body: NewModuleBody) -> dict[str, Any]:
        msf()
        from msf.scaffold import ScaffoldError, new_module  # noqa: PLC0415

        try:
            return new_module(body.id, category=body.category, title=body.title, summary=body.summary, parts=body.parts or None)
        except ScaffoldError as exc:
            raise HTTPException(422, str(exc)) from exc

    @r.post("/catalog/{mid}/bump")
    def bump_module(mid: str, body: BumpBody) -> dict[str, Any]:
        cat = _catalog()
        if mid not in cat.modules:
            raise HTTPException(404, f"There is no module {mid!r} in the catalog.")
        if body.part not in ("patch", "minor", "major"):
            raise HTTPException(422, "part must be patch, minor or major")
        return ro.bump_module(cat.get(mid).dir, body.part)

    # ---- profiles, presets, preview -----------------------------------------
    @r.post("/profile/resolve")
    def resolve(body: ProfileBody) -> dict[str, Any]:
        import yaml  # noqa: PLC0415

        m = msf()
        try:
            prof = m.model.Profile.model_validate(body.profile)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        cat = m.catalog.Catalog.load()
        try:
            requested = cat.requested(prof)
            mods = cat.resolve(prof)
        except m.catalog.CatalogError as exc:
            try:
                req = cat.requested(prof)
            except m.catalog.CatalogError:
                req = []
            return {"ok": False, "error": str(exc), "requested": req, "suggested": cat.suggestions(prof)}
        why: dict[str, list[str]] = {}
        ids = {x.id for x in mods}
        for x in mods:
            for dep in x.spec.requires:
                if dep in ids:
                    why.setdefault(dep, []).append(x.id)
        return {
            "ok": True,
            "requested": requested,
            "resolved": [x.id for x in mods],
            "implied": [x.id for x in mods if x.id not in requested],
            "required_by": why,
            "suggested": cat.suggestions(prof),
            "questions": [{"module": x.id, "title": x.spec.title, "questions": [q.model_dump(mode="json") for q in x.spec.questions]} for x in mods if x.spec.questions],
            "profile_yaml": yaml.safe_dump(prof.model_dump(mode="json", exclude_defaults=True), sort_keys=False, allow_unicode=True),
        }

    @r.post("/profile/preview")
    def preview(body: ProfileBody) -> dict[str, Any]:
        msf()
        return pv.preview(body.profile)

    @r.post("/profile/detect")
    def detect_route(body: PathBody) -> dict[str, Any]:
        return detect(Path(body.path))

    @r.get("/ports/suggest")
    def port_suggest() -> dict[str, int]:
        return {"port": ro.suggest_port(_used_ports())}

    @r.get("/presets")
    def presets() -> list[dict[str, Any]]:
        return ro.presets(repo(), _catalog())

    @r.get("/profiles")
    def profiles() -> list[dict[str, Any]]:
        return [{"name": p["id"], "profile": p["profile"]} for p in ro.presets(repo(), _catalog()) if p["source"] == "saved"]

    @r.put("/profiles/{name}")
    def save_profile(name: str, body: ProfileBody) -> dict[str, Any]:
        f = ro.save_profile(repo(), name, body.profile)
        return {"saved": str(f), "id": f.stem}

    @r.delete("/profiles/{name}")
    def delete_profile(name: str) -> dict[str, Any]:
        if not ro.delete_profile(repo(), name):
            raise HTTPException(404, "There is no saved profile with that name.")
        return {"deleted": name}

    # ---- generation ------------------------------------------------------------
    @r.post("/generate")
    def generate(body: GenerateBody) -> dict[str, Any]:
        m = msf()
        try:
            prof = m.model.Profile.model_validate(body.profile)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(422, str(exc)) from exc
        out = Path(body.out).expanduser()
        if out.exists() and any(out.iterdir()):
            raise HTTPException(409, f"{out} is not empty. Choose an empty or new folder for the factory.")

        def work(log):
            g = m.generate.generate(prof, out, build_studio=body.build_studio, check=body.check, place=body.place, log=log)
            entry = next((e for e in _registry() if Path(e["path"]).resolve() == g.result.out.resolve()), None)
            return {"out": str(g.result.out), "key": entry["key"] if entry else prof.name, "modules": [x.id for x in g.result.modules],
                    "passed": None if g.report is None else g.report.passed, "checks": None if g.report is None else g.report.to_json(),
                    "placed": g.placed, "warnings": g.result.warnings, "port": prof.port, "url": f"http://127.0.0.1:{prof.port}"}

        return _job("generate", work, out=str(out), name=prof.name, target=f"new:{out}", title=f"Generate {prof.title or prof.name}")

    @r.get("/jobs/{jid}")
    def job(jid: str) -> dict[str, Any]:
        j = _jobs.get(jid)
        if j is None:
            raise HTTPException(404, "That job is not known (the app may have restarted).")
        return j

    @r.get("/jobs")
    def jobs(target: str | None = None) -> list[dict[str, Any]]:
        items = [{k: v for k, v in j.items() if k != "log"} for j in _jobs.values() if target is None or j.get("target") == target]
        return sorted(items, key=lambda j: j["started_at"], reverse=True)

    # ---- harvest branches -------------------------------------------------------
    @r.get("/harvests")
    def harvests() -> dict[str, Any]:
        return ro.harvests(repo())

    @r.get("/harvests/diff")
    def harvest_diff(branch: str) -> dict[str, Any]:
        try:
            return {"branch": branch, "diff": ro.harvest_diff(repo(), branch)}
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc

    @r.post("/harvests/test")
    def harvest_test(body: BranchBody) -> dict[str, Any]:
        rp = repo()
        try:
            h = ro.find_harvest(rp, body.branch)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        if (j := _busy(f"harvest:{body.branch}")) is not None:
            return j

        def work(log):
            log(f"$ uv run --extra dev pytest -q   (in {Path(h['path']) / 'metafactory'})")
            code, lines = ro.stream(["uv", "run", "--quiet", "--extra", "dev", "pytest", "-q"], Path(h["path"]) / "metafactory", log)
            tail = next((ln for ln in reversed(lines) if ln.strip()), "")
            ro.record_tests(rp, body.branch, h["head"], code == 0, tail)
            return {"passed": code == 0, "summary": tail, "exit_code": code}

        return _job("harvest-test", work, target=f"harvest:{body.branch}", title="Catalog tests")

    @r.post("/harvests/merge")
    def harvest_merge(body: BranchBody) -> dict[str, Any]:
        try:
            res = ro.merge_harvest(repo(), body.branch)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        if not res.get("merged"):
            raise HTTPException(409, res.get("error", "not merged"))
        return res

    @r.post("/harvests/discard")
    def harvest_discard(body: BranchBody) -> dict[str, Any]:
        try:
            res = ro.discard_harvest(repo(), body.branch)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        if not res.get("discarded"):
            raise HTTPException(409, res.get("error", "not discarded"))
        return res

    # ---- kernel --------------------------------------------------------------
    @r.get("/kernel")
    def kernel() -> dict[str, Any]:
        msf()
        from msf.assemble import kernel_version  # noqa: PLC0415

        return ro.kernel_info(repo(), _registry(), kernel_version())

    @r.post("/kernel/test")
    def kernel_test() -> dict[str, Any]:
        rp = repo()
        if (j := _busy("kernel")) is not None:
            return j

        def work(log):
            log("$ uv run --extra dev pytest -q   (in kernel/engine)")
            code, lines = ro.stream(["uv", "run", "--quiet", "--extra", "dev", "pytest", "-q"], rp / "kernel" / "engine", log)
            tail = next((ln for ln in reversed(lines) if ln.strip()), "")
            return {"passed": code == 0, "summary": tail, "exit_code": code}

        return _job("kernel-test", work, target="kernel", title="Kernel tests")

    ctx.add_router(r)

    # ---- commands for agents -----------------------------------------------------
    def setup(p):
        import argparse  # noqa: PLC0415

        p.add_argument("args", nargs=argparse.REMAINDER, help="any msf command, e.g. catalog, resolve <profile>, generate <profile> --out <dir>")

    def run(args) -> int:
        msf()
        from msf.cli import main as msf_main  # noqa: PLC0415

        return msf_main(args.args)

    ctx.add_command("msf", "the metafactory's command line (catalog, resolve, generate, list, upgrade, harvest, retire …)", setup, run)

    def setup_views(p):
        p.add_argument("view", choices=["portfolio", "factory", "preview", "presets", "harvests", "kernel", "effects", "bump"])
        p.add_argument("arg", nargs="?", help="factory key (factory), profile YAML (preview), module id (effects, bump)")
        p.add_argument("--part", default="patch", choices=["patch", "minor", "major"], help="for bump")

    def run_views(args) -> int:
        import yaml  # noqa: PLC0415

        msf()
        cat = _catalog()
        if args.view == "portfolio":
            data: Any = pf.portfolio(msf().generate.registry(), cat)
        elif args.view == "factory":
            data = pf.detail(_entry(args.arg), cat)
        elif args.view == "preview":
            data = pv.preview(yaml.safe_load(Path(args.arg).read_text(encoding="utf-8")) or {}, cat)
        elif args.view == "presets":
            data = ro.presets(repo(), cat)
        elif args.view == "harvests":
            data = ro.harvests(repo())
        elif args.view == "kernel":
            from msf.assemble import kernel_version  # noqa: PLC0415

            data = ro.kernel_info(repo(), _registry(), kernel_version())
        elif args.view == "effects":
            data = pv.effects(cat.get(args.arg), cat)
        else:
            data = ro.bump_module(cat.get(args.arg).dir, args.part)
        print(json.dumps(data, indent=1, default=str))
        return 0

    ctx.add_command("metafactory", "the metafactory's views as JSON: portfolio, factory <key>, preview <profile.yaml>, presets, harvests, kernel, effects <module>, bump <module>", setup_views, run_views)
