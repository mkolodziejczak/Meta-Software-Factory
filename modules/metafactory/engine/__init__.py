"""The metafactory's own API: catalog, profiles, generation jobs, factories, kernel."""

from __future__ import annotations

import json
import sys
import threading
import traceback
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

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


def _module_json(m) -> dict[str, Any]:
    d = m.spec.model_dump(mode="json")
    d["dir"] = str(m.dir)
    d["folders"] = sorted(p.name for p in m.dir.iterdir() if p.is_dir() and p.name != "__pycache__")
    return d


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
            for csproj in list(p.glob("*.csproj"))[:1]:
                stacks.append("dotnet")
        if "python" in stacks and not shapes:
            shapes.append("backend")
        order = lambda xs: list(dict.fromkeys(xs))  # noqa: E731
        return order(stacks), order(shapes)

    folder = folder.resolve()
    if not folder.is_dir():
        raise HTTPException(422, f"not a folder: {folder}")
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
    return {"name": folder.name.lower().replace("_", "-").replace(" ", "-")[:40] or "project", "title": folder.name,
            "situation": "brownfield" if has_code else "greenfield", "workspaces": workspaces,
            "project_dir": str(folder), "out": str(folder / ".factory")}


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


def _job(kind: str, fn, **meta) -> dict[str, Any]:
    jid = uuid.uuid4().hex[:10]
    job = {"id": jid, "kind": kind, "status": "running", "log": [], "result": None, "error": None, **meta}
    with _jobs_lock:
        _jobs[jid] = job

    def log(msg: str) -> None:
        job["log"].append(str(msg))

    def work() -> None:
        try:
            job["result"] = fn(log)
            job["status"] = "done"
        except Exception as exc:  # noqa: BLE001
            job["status"] = "failed"
            job["error"] = f"{exc}\n{traceback.format_exc(limit=4)}"

    threading.Thread(target=work, daemon=True).start()
    return job


def register(ctx) -> None:
    r = APIRouter()

    @r.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "repo": str(repo())}

    # ---- catalog ------------------------------------------------------------
    @r.get("/catalog")
    def catalog() -> dict[str, Any]:
        m = msf()
        cat = m.catalog.Catalog.load()
        return {
            "categories": [{"id": c, "label": m.model.CATEGORY_LABELS.get(c, c), "modules": [_module_json(x) for x in sorted(mods, key=lambda x: x.id)]}
                           for c, mods in cat.by_category().items() if mods],
            "problems": cat.problems,
        }

    @r.get("/catalog/{mid}")
    def module(mid: str) -> dict[str, Any]:
        cat = msf().catalog.Catalog.load()
        if mid not in cat.modules:
            raise HTTPException(404, f"no module {mid}")
        mo = cat.get(mid)
        files = sorted(p.relative_to(mo.dir).as_posix() for p in mo.dir.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
        return {**_module_json(mo), "files": files, "hash": mo.content_hash()}

    def _module_file(mid: str, path: str) -> Path:
        cat = msf().catalog.Catalog.load()
        if mid not in cat.modules:
            raise HTTPException(404, f"no module {mid}")
        base = cat.get(mid).dir.resolve()
        target = (base / path).resolve()
        if base not in target.parents and target != base:
            raise HTTPException(400, "path escapes the module")
        return target

    @r.get("/catalog/{mid}/file")
    def module_file(mid: str, path: str) -> dict[str, Any]:
        f = _module_file(mid, path)
        if not f.is_file():
            raise HTTPException(404, "no such file")
        return {"path": path, "content": f.read_text(encoding="utf-8", errors="replace")}

    @r.put("/catalog/{mid}/file")
    def save_module_file(mid: str, path: str, body: FileBody) -> dict[str, Any]:
        f = _module_file(mid, path)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body.content, encoding="utf-8")
        cat = msf().catalog.Catalog.load()
        return {"saved": path, "problems": cat.problems.get(mid)}

    # ---- profiles ------------------------------------------------------------
    @r.post("/profile/resolve")
    def resolve(body: ProfileBody) -> dict[str, Any]:
        m = msf()
        try:
            prof = m.model.Profile.model_validate(body.profile)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        cat = m.catalog.Catalog.load()
        try:
            mods = cat.resolve(prof)
        except m.catalog.CatalogError as exc:
            return {"ok": False, "error": str(exc), "suggested": cat.suggestions(prof)}
        requested = cat.requested(prof)
        return {
            "ok": True,
            "requested": requested,
            "resolved": [x.id for x in mods],
            "implied": [x.id for x in mods if x.id not in requested],
            "suggested": cat.suggestions(prof),
            "questions": [{"module": x.id, "title": x.spec.title, "questions": [q.model_dump(mode="json") for q in x.spec.questions]} for x in mods if x.spec.questions],
            "profile_yaml": __import__("yaml").safe_dump(prof.model_dump(mode="json", exclude_defaults=True), sort_keys=False, allow_unicode=True),
        }

    @r.post("/profile/detect")
    def detect_route(body: PathBody) -> dict[str, Any]:
        return detect(Path(body.path))

    @r.get("/profiles")
    def profiles() -> list[dict[str, Any]]:
        d = repo() / ".msf" / "profiles"
        out = []
        for p in sorted(d.glob("*.yaml")) if d.is_dir() else []:
            import yaml  # noqa: PLC0415

            out.append({"name": p.stem, "profile": yaml.safe_load(p.read_text(encoding="utf-8"))})
        return out

    @r.put("/profiles/{name}")
    def save_profile(name: str, body: ProfileBody) -> dict[str, Any]:
        import yaml  # noqa: PLC0415

        d = repo() / ".msf" / "profiles"
        d.mkdir(parents=True, exist_ok=True)
        safe = "".join(ch for ch in name if ch.isalnum() or ch in "-_") or "profile"
        (d / f"{safe}.yaml").write_text(yaml.safe_dump(body.profile, sort_keys=False, allow_unicode=True), encoding="utf-8")
        return {"saved": str(d / f"{safe}.yaml")}

    # ---- generation ------------------------------------------------------------
    @r.post("/generate")
    def generate(body: GenerateBody) -> dict[str, Any]:
        m = msf()
        prof = m.model.Profile.model_validate(body.profile)
        out = Path(body.out)

        def work(log):
            g = m.generate.generate(prof, out, build_studio=body.build_studio, check=body.check, place=body.place, log=log)
            return {"out": str(g.result.out), "modules": [x.id for x in g.result.modules], "passed": None if g.report is None else g.report.passed,
                    "checks": None if g.report is None else g.report.to_json(), "placed": g.placed, "warnings": g.result.warnings}

        return _job("generate", work, out=str(out), name=prof.name)

    @r.get("/jobs/{jid}")
    def job(jid: str) -> dict[str, Any]:
        j = _jobs.get(jid)
        if j is None:
            raise HTTPException(404, "no such job")
        return j

    @r.get("/jobs")
    def jobs() -> list[dict[str, Any]]:
        return [{k: v for k, v in j.items() if k != "log"} for j in _jobs.values()]

    # ---- factories ------------------------------------------------------------
    @r.post("/factories/prune")
    def prune() -> dict[str, Any]:
        return {"forgotten": msf().generate.prune()}

    @r.get("/factories")
    def factories() -> list[dict[str, Any]]:
        m = msf()
        cat = m.catalog.Catalog.load()
        out = []
        for f in m.generate.registry():
            p = Path(f["path"])
            item = {**f, "exists": (p / "factory.lock").exists()}
            if item["exists"]:
                try:
                    item["drift"] = m.lifecycle.drift(p, cat)
                except Exception as exc:  # noqa: BLE001
                    item["drift"] = {"error": str(exc)}
            out.append(item)
        return out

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
        m = msf()
        import msf.validate as v  # noqa: PLC0415

        lock = json.loads((Path(body.path) / "factory.lock").read_text(encoding="utf-8"))
        prof = m.model.Profile.model_validate(lock["profile"])
        return _job("validate", lambda log: v.run_all(Path(body.path), allowed_clis=prof.coding_agents.allowed if prof.interactive else [], studio_built=None, log=log).to_json(), out=body.path)

    # ---- kernel --------------------------------------------------------------
    @r.get("/kernel")
    def kernel() -> dict[str, Any]:
        msf()
        from msf.assemble import kernel_version  # noqa: PLC0415

        k = repo() / "kernel"
        up = (k / "UPSTREAM.md").read_text(encoding="utf-8") if (k / "UPSTREAM.md").exists() else ""
        return {**kernel_version(), "path": str(k), "upstream": up}

    ctx.add_router(r)

    def setup(p):
        import argparse  # noqa: PLC0415

        p.add_argument("args", nargs=argparse.REMAINDER, help="any msf command, e.g. catalog, resolve <profile>, generate <profile> --out <dir>")

    def run(args) -> int:
        msf()
        from msf.cli import main as msf_main  # noqa: PLC0415

        return msf_main(args.args)

    ctx.add_command("msf", "the metafactory's command line (catalog, resolve, generate, list, upgrade, harvest, retire …)", setup, run)
