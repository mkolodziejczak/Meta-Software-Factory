"""Profile + catalog + kernel -> a factory folder.

The output is laid out like the kernel (see kernel/engine/swarm/factory.py): the factory's own
engine and studio source, its library assembled from the modules, its rules, skills, gates and
knowledge, ``factory.yaml`` and ``factory.lock``. Generation is deterministic: the same profile,
catalog and kernel always produce the same files (``generated_at`` aside).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import jinja2
import yaml

from msf import __version__
from msf.catalog import Catalog, Module, repo_root, tree_hash, walk_files
from msf.inserts import apply as apply_insert
from msf.model import Lock, LockedFile, Profile

KERNEL_SKIP_DIRS = {".venv", "__pycache__", ".pytest_cache", ".ruff_cache", "node_modules", "dist", "runs"}
KERNEL_SKIP_TOP = {"teams", "processes", "harnesses", "recipes", "agents", "runs"}
KERNEL_SKIP_FILES = {".env"}
LIBRARY_DIRS = ("teams", "processes", "harnesses", "recipes", "agents")
FLAT_DIRS = ("rules", "gates")


class GenerateError(Exception):
    pass


@dataclass
class Result:
    out: Path
    modules: list[Module]
    lock: Lock
    warnings: list[str] = field(default_factory=list)


def kernel_dir() -> Path:
    return repo_root() / "kernel"


_KV_CACHE: dict[str, tuple[float, dict[str, str]]] = {}


def kernel_version() -> dict[str, str]:
    """Version and content hash of the kernel (cached for a few seconds: one generation asks twice)."""
    import time  # noqa: PLC0415

    hit = _KV_CACHE.get("k")
    if hit and time.time() - hit[0] < 5:
        return hit[1]
    v = _kernel_version()
    _KV_CACHE["k"] = (time.time(), v)
    return v


def _kernel_version() -> dict[str, str]:
    k = kernel_dir()
    version = (k / "VERSION").read_text(encoding="utf-8").strip() if (k / "VERSION").exists() else "0.0.0"
    return {"version": version, "hash": tree_hash(k, skip=tuple(KERNEL_SKIP_DIRS))}


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def answers_for(m: Module, profile: Profile) -> dict[str, Any]:
    given = profile.answers.get(m.id) or {}
    unknown = sorted(set(given) - {q.id for q in m.spec.questions})
    if unknown:
        raise GenerateError(f"module {m.id}: unknown answers {', '.join(unknown)}")
    out: dict[str, Any] = {}
    for q in m.spec.questions:
        if q.id in given:
            out[q.id] = given[q.id]
        elif q.default is not None:
            out[q.id] = q.default
        elif q.required:
            raise GenerateError(f"module {m.id}: question {q.id!r} ({q.label}) needs an answer")
        else:
            out[q.id] = None
        if q.kind == "choice" and out[q.id] is not None and q.choices and out[q.id] not in q.choices:
            raise GenerateError(f"module {m.id}: {q.id} must be one of {', '.join(q.choices)}")
    return out


class Assembler:
    def __init__(self, profile: Profile, catalog: Catalog, out: Path):
        self.profile = profile
        self.catalog = catalog
        self.out = out
        self.origins: dict[str, str] = {}
        self.hashes: dict[str, str] = {}  # sha of what _place wrote; anything changed later is re-hashed
        self.modified_by: dict[str, list[str]] = {}
        self.warnings: list[str] = []
        self.modules: list[Module] = []
        self.answers: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------------
    def rel(self, p: Path) -> str:
        return p.relative_to(self.out).as_posix()

    def _place(self, src: Path, dst: Path, origin: str, *, overwrite_ok: bool = False) -> None:
        rel = self.rel(dst)
        if dst.exists() and not overwrite_ok:
            raise GenerateError(f"{rel}: provided by both {self.origins.get(rel, '?')} and {origin}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        data = src.read_bytes()
        dst.write_bytes(data)
        self.hashes[rel] = hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()
        self.origins[rel] = origin

    def _copy_tree(self, src: Path, dst: Path, origin_prefix: str, *, skip_dirs: set[str] = KERNEL_SKIP_DIRS) -> None:
        for p in walk_files(src, tuple(skip_dirs)):
            if p.name in KERNEL_SKIP_FILES:
                continue
            self._place(p, dst / p.relative_to(src), f"{origin_prefix}{p.relative_to(src).as_posix()}")

    # ------------------------------------------------------------------
    def run(self) -> Result:
        if self.out.exists() and any(self.out.iterdir()):
            raise GenerateError(f"output folder is not empty: {self.out}")
        self.out.mkdir(parents=True, exist_ok=True)
        self.modules = self.catalog.resolve(self.profile)
        self.answers = {m.id: answers_for(m, self.profile) for m in self.modules}
        self._kernel()
        for m in self.modules:
            self._module(m)
        for m in self.modules:
            for ins in m.spec.inserts:
                for path in apply_insert(self.out, m.id, ins):
                    self.modified_by.setdefault(self.rel(path), []).append(m.id)
        for m in self.modules:
            self._templates(m)
        self._factory_yaml()
        self._studio_registry()
        self._python_deps()
        self._readme()
        self._internal_gitignore()
        for d in ("knowledge", "rules", "gates", "skills", "teams", "processes", "harnesses", "recipes", "agents", "runs"):
            (self.out / d).mkdir(exist_ok=True)
        lock = self._lock()
        return Result(self.out, self.modules, lock, self.warnings)

    def _kernel(self) -> None:
        k = kernel_dir()
        for top in sorted(k.iterdir()):
            if top.name in KERNEL_SKIP_TOP or top.name in KERNEL_SKIP_DIRS or top.name.startswith("."):
                continue
            if top.is_file():
                if top.name not in KERNEL_SKIP_FILES and top.name != "README.md":
                    self._place(top, self.out / top.name, f"kernel:{top.name}")
            else:
                self._copy_tree(top, self.out / top.name, f"kernel:{top.name}/")

    def _module(self, m: Module) -> None:
        origin = f"module:{m.id}:"
        # Library content: one folder per item, ids must not clash across modules.
        for lib in LIBRARY_DIRS:
            src = m.dir / lib
            if src.is_dir():
                self._copy_tree(src, self.out / lib, f"{origin}{lib}/", skip_dirs={"__pycache__"})
        for flat in FLAT_DIRS:
            src = m.dir / flat
            if src.is_dir():
                self._copy_tree(src, self.out / flat, f"{origin}{flat}/", skip_dirs={"__pycache__"})
        if (m.dir / "skills").is_dir():
            self._copy_tree(m.dir / "skills", self.out / "skills", f"{origin}skills/", skip_dirs={"__pycache__"})
        if (m.dir / "knowledge").is_dir():
            # Seeds: a later module's seed of the same file is an error like any clash.
            self._copy_tree(m.dir / "knowledge", self.out / "knowledge", f"{origin}knowledge/", skip_dirs={"__pycache__"})
        # The module's own folder in the factory: module.yaml (+ engine code).
        dst = self.out / "modules" / m.id
        self._place(m.dir / "module.yaml", dst / "module.yaml", f"{origin}module.yaml")
        if (m.dir / "engine").is_dir():
            self._copy_tree(m.dir / "engine", dst / "engine", f"{origin}engine/", skip_dirs={"__pycache__", ".pytest_cache"})
        if (m.dir / "ui").is_dir():
            self._copy_tree(m.dir / "ui", self.out / "studio" / "src" / "modules" / m.id, f"{origin}ui/", skip_dirs={"node_modules"})

    def _context(self, m: Module | None = None) -> dict[str, Any]:
        p = self.profile
        return {
            "profile": p.model_dump(mode="json"),
            "factory": {"id": p.name, "name": p.title or p.name, "description": p.description},
            "workspaces": [w.model_dump(mode="json") for w in p.workspaces],
            "shapes": p.shapes(),
            "stacks": p.stacks(),
            "modules": [x.id for x in self.modules],
            "answers": self.answers,
            "a": self.answers.get(m.id, {}) if m else {},
            "has": lambda mid: any(x.id == mid for x in self.modules),
        }

    def _templates(self, m: Module) -> None:
        src = m.dir / "templates"
        if not src.is_dir():
            return
        env = jinja2.Environment(undefined=jinja2.StrictUndefined, keep_trailing_newline=True, autoescape=False)
        ctx = self._context(m)
        for p in sorted(src.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(src).as_posix()
            try:
                out_rel = env.from_string(rel).render(ctx)
                if out_rel.endswith(".j2"):
                    out_rel = out_rel[:-3]
                text = env.from_string(p.read_text(encoding="utf-8")).render(ctx)
            except jinja2.TemplateError as exc:
                raise GenerateError(f"module {m.id}: template {rel}: {exc}") from exc
            if not text.strip():
                continue  # a template that renders empty is a conditional file that does not apply
            dst = self.out / out_rel
            if dst.exists():
                raise GenerateError(f"{out_rel}: provided by both {self.origins.get(out_rel, '?')} and template of {m.id}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(text, encoding="utf-8")
            self.origins[out_rel] = f"template:{m.id}:templates/{rel}"

    def _write(self, rel: str, text: str, what: str) -> None:
        p = self.out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        self.hashes.pop(rel, None)
        self.origins[rel] = f"generated:{what}"

    def _factory_yaml(self) -> None:
        p = self.profile
        features: list[str] = []
        for m in self.modules:
            for f in m.spec.kernel_features:
                if f not in features:
                    features.append(f)
        settings: dict[str, Any] = {}
        if p.coding_agents.default:
            settings["default_provider"] = p.coding_agents.default
        if p.coding_agents.model:
            settings["default_model"] = p.coding_agents.model
        data = {
            "id": p.name,
            "name": p.title or p.name,
            "description": p.description,
            "kind": p.kind,
            "kernel_version": kernel_version()["version"],
            "workspaces": [w.model_dump(mode="json") for w in p.workspaces],
            "modules": [{"id": m.id, "version": m.spec.version} for m in self.modules],
            "features": features,
            "settings": settings,
            "answers": {k: v for k, v in self.answers.items() if v},
            "metafactory": {"repo": str(repo_root()), "profile": p.model_dump(mode="json")},
            "port": p.port,
            "theme": p.theme,
        }
        self._write("factory.yaml", "# Generated by the metafactory. Change it here or in the metafactory's profile.\n"
                    + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100), "factory.yaml")

    def _studio_registry(self) -> None:
        with_ui = [m for m in self.modules if (m.dir / "ui").is_dir()]
        lines = ["// Generated by the metafactory: the studio modules of this factory.", 'import type { StudioModule } from "./modules/types";']
        for i, m in enumerate(with_ui):
            entry = "index"
            lines.append(f'import m{i} from "./modules/{m.id}/{entry}";')
        lines.append("")
        lines.append("export const MODULES: StudioModule[] = [" + ", ".join(f"m{i}" for i in range(len(with_ui))) + "];")
        self._write("studio/src/modules.generated.ts", "\n".join(lines) + "\n", "studio module registry")

    def _python_deps(self) -> None:
        deps = sorted({d for m in self.modules for d in m.spec.python_dependencies})
        if not deps:
            return
        py = self.out / "engine" / "pyproject.toml"
        text = py.read_text(encoding="utf-8")
        m = re.search(r"dependencies = \[\n(.*?)\n\]", text, re.S)
        if not m:
            raise GenerateError("engine/pyproject.toml: cannot find the dependencies list")
        existing = m.group(1)
        extra = "".join(f'\n    "{d}",' for d in deps if f'"{d}"' not in existing)
        text = text[: m.end(1)] + extra + text[m.end(1):]
        py.write_text(text, encoding="utf-8")
        self.modified_by.setdefault("engine/pyproject.toml", []).extend(m_.id for m_ in self.modules if m_.spec.python_dependencies)

    def _readme(self) -> None:
        p = self.profile
        mods = "\n".join(f"- **{m.spec.title}** (`{m.id}` {m.spec.version}): {m.spec.summary}" for m in self.modules)
        ws = "\n".join(f"- `{w.id}`: `{w.path}` ({w.shape or 'any'}; {', '.join(w.stack) or 'any stack'})" for w in p.workspaces) or "- none"
        text = f"""# {p.title or p.name}

{p.description}

A software factory generated by the Meta Software Factory. It is private: keep this folder out
of the project's repositories (`factory doctor` checks that it is).

## Start

```bash
cd engine && uv sync          # once
uv run factory serve          # http://127.0.0.1:{p.port}
```

Then run **Configure** once (Pipelines → Configure, or `uv run factory run configure`): it learns
the project's build and test commands and writes `knowledge/`.

Other commands: `factory info`, `factory doctor`, `factory interactive <claude|codex|copilot|pi>`,
`factory upgrade`, `factory harvest`.

## Workspaces
{ws}

## Modules
{mods}
"""
        self._write("README.md", text, "readme")

    def _internal_gitignore(self) -> None:
        self._write(".gitignore", "runs/\n.env\n**/.venv/\n**/__pycache__/\n**/.pytest_cache/\nstudio/node_modules/\nstudio/dist/\n.msf-upgrade/\n", "internal gitignore")

    def _lock(self) -> Lock:
        files: dict[str, LockedFile] = {}
        for p in walk_files(self.out, (".venv", "node_modules", "__pycache__", ".git", "dist", "runs")):
            rel = self.rel(p)
            if rel.startswith(("runs/", "studio/dist/", "studio/node_modules/")) or "/.venv/" in f"/{rel}" or "__pycache__" in rel:
                continue
            known = self.hashes.get(rel) if rel not in self.modified_by else None
            files[rel] = LockedFile(sha256=known or _sha(p), origin=self.origins.get(rel, "generated:unknown"), modified_by=self.modified_by.get(rel, []))
        lock = Lock(
            msf_version=__version__,
            generated_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            kernel=kernel_version(),
            modules=[{"id": m.id, "version": m.spec.version, "hash": m.content_hash()} for m in self.modules],
            profile=self.profile.model_dump(mode="json"),
            metafactory_repo=str(repo_root()),
            files=files,
        )
        (self.out / "factory.lock").write_text(json.dumps(lock.model_dump(mode="json"), indent=1, sort_keys=False) + "\n", encoding="utf-8")
        return lock


def assemble(profile: Profile, out: Path, catalog: Catalog | None = None) -> Result:
    return Assembler(profile, catalog or Catalog.load(), out.resolve()).run()
