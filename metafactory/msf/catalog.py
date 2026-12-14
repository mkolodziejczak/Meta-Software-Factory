"""The module catalog and how a profile becomes an ordered set of modules."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from msf.model import CATEGORY_ORDER, ModuleSpec, Profile

# Folders inside a module that the generator understands.
CONTENT_DIRS = ("teams", "processes", "harnesses", "recipes", "agents", "rules", "skills", "gates", "knowledge", "templates", "engine", "ui")

# Profile fields that select modules by category, and the id prefix of that category.
SELECTORS = {
    "workflows": "workflow-",
    "gates": "gate-",
    "integrations": "integration-",
    "ux": "ux-",
    "features": "feature-",
    "extras": "extra-",
}


class CatalogError(Exception):
    pass


def repo_root() -> Path:
    """The Meta-Software-Factory repository (this file is metafactory/msf/catalog.py)."""
    return Path(__file__).resolve().parents[2]


@dataclass
class Module:
    spec: ModuleSpec
    dir: Path

    @property
    def id(self) -> str:
        return self.spec.id

    def has(self, folder: str) -> bool:
        return (self.dir / folder).is_dir() and any((self.dir / folder).iterdir())

    def content_hash(self) -> str:
        return tree_hash(self.dir)


DEFAULT_SKIP = ("__pycache__", ".pytest_cache", "node_modules", ".venv", "dist", ".ruff_cache")


def walk_files(folder: Path, skip=DEFAULT_SKIP) -> list[Path]:
    """Files under folder, sorted, never descending into skipped directories (fast on big trees)."""
    import os  # noqa: PLC0415

    out: list[Path] = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in skip)
        out.extend(Path(root) / f for f in files)
    return sorted(out)


def tree_hash(folder: Path, *, skip: tuple[str, ...] = DEFAULT_SKIP) -> str:
    h = hashlib.sha256()
    for p in walk_files(folder, skip):
        h.update(p.relative_to(folder).as_posix().encode())
        h.update(b"\0")
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
        h.update(b"\0")
    return h.hexdigest()[:16]


@dataclass
class Catalog:
    root: Path
    modules: dict[str, Module] = field(default_factory=dict)
    problems: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, root: Path | None = None) -> Catalog:
        root = (root or repo_root() / "modules").resolve()
        cat = cls(root=root)
        if not root.is_dir():
            return cat
        for d in sorted(root.iterdir()):
            f = d / "module.yaml"
            if not f.is_file():
                continue
            try:
                spec = ModuleSpec.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
            except Exception as exc:  # noqa: BLE001
                cat.problems[d.name] = str(exc)
                continue
            if spec.id != d.name:
                cat.problems[d.name] = f"module.yaml id {spec.id!r} does not match its folder {d.name!r}"
                continue
            cat.modules[spec.id] = Module(spec, d)
        for m in cat.modules.values():
            for ref in m.spec.requires + m.spec.conflicts:
                if ref not in cat.modules:
                    cat.problems.setdefault(m.id, f"refers to unknown module {ref!r}")
        return cat

    def get(self, mid: str) -> Module:
        if mid not in self.modules:
            raise CatalogError(f"unknown module {mid!r}" + (f" ({self.problems[mid]})" if mid in self.problems else ""))
        return self.modules[mid]

    def by_category(self) -> dict[str, list[Module]]:
        out: dict[str, list[Module]] = {c: [] for c in CATEGORY_ORDER}
        for m in self.modules.values():
            out.setdefault(m.spec.category, []).append(m)
        return out

    # ------------------------------------------------------------------
    # Selection
    # ------------------------------------------------------------------

    def requested(self, profile: Profile) -> list[str]:
        """The modules a profile asks for, before dependencies: core, its shapes and stacks,
        situation, one per selector entry, approvals, explicit ids."""
        want: list[str] = []

        def add(mid: str, why: str) -> None:
            if mid not in self.modules:
                raise CatalogError(f"profile asks for {why} but the catalog has no module {mid!r}")
            if mid not in want:
                want.append(mid)

        if profile.kind == "metafactory":
            add("metafactory", "a metafactory")
        add("core", "the core")
        shapes = profile.shapes()
        for s in shapes:
            add(f"shape-{s}", f"shape {s!r}")
        if "backend" in shapes and ("frontend" in shapes or "mobile" in shapes) and "shape-fullstack" in self.modules:
            add("shape-fullstack", "backend plus a client")
        if len(profile.workspaces) > 1:
            add("shape-multi-repo", "several workspaces")
        for s in profile.stacks():
            add(f"stack-{s}", f"stack {s!r}")
        if profile.workspaces or profile.kind == "factory":
            add(f"situation-{profile.situation}", f"situation {profile.situation!r}")
        for fieldname, prefix in SELECTORS.items():
            for name in getattr(profile, fieldname):
                add(name if name.startswith(prefix) else prefix + name, f"{fieldname[:-1]} {name!r}")
        if profile.approvals:
            add("autonomy-approvals", "approval points")
        for mid in profile.modules:
            add(mid, f"module {mid!r}")
        return want

    def resolve(self, profile: Profile) -> list[Module]:
        """Requested modules plus everything they require, minus exclusions; conflicts refused.
        Ordered by dependency first, then category, then id — so the same profile always
        yields the same order."""
        chosen: list[str] = []
        stack = list(self.requested(profile))
        while stack:
            mid = stack.pop(0)
            if mid in chosen:
                continue
            if mid in profile.exclude:
                continue
            chosen.append(mid)
            stack.extend(r for r in self.get(mid).spec.requires if r not in chosen)
        for mid in profile.exclude:
            dependants = [c for c in chosen if mid in self.get(c).spec.requires]
            if dependants:
                raise CatalogError(f"cannot exclude {mid!r}: required by {', '.join(dependants)}")
        for a in chosen:
            for b in self.get(a).spec.conflicts:
                if b in chosen:
                    raise CatalogError(f"modules {a!r} and {b!r} conflict; choose one")
        return [self.get(m) for m in topo_order(chosen, self)]

    def suggestions(self, profile: Profile) -> list[str]:
        """Modules whose `suggest_when` matches the profile (the wizard pre-ticks them)."""
        out = []
        shapes, stacks = set(profile.shapes()), set(profile.stacks())
        for m in self.modules.values():
            sw = m.spec.suggest_when
            if sw is None:
                continue
            if sw.shape and not shapes & set(sw.shape):
                continue
            if sw.stack and not stacks & set(sw.stack):
                continue
            if sw.situation and profile.situation not in sw.situation:
                continue
            if len(profile.workspaces) < sw.workspaces_min:
                continue
            out.append(m.id)
        return sorted(out)


def topo_order(ids: list[str], cat: Catalog) -> list[str]:
    rank = {c: i for i, c in enumerate(CATEGORY_ORDER)}
    key = lambda m: (rank.get(cat.get(m).spec.category, 99), m)  # noqa: E731
    remaining = sorted(ids, key=key)
    done: list[str] = []
    while remaining:
        ready = [m for m in remaining if all(r in done or r not in ids for r in cat.get(m).spec.requires)]
        if not ready:
            raise CatalogError("dependency cycle among: " + ", ".join(remaining))
        nxt = ready[0]
        done.append(nxt)
        remaining.remove(nxt)
    return done
