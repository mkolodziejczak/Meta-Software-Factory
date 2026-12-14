"""Module plug-in seams: how a module's own code joins the engine, the API and the CLI.

A module is a folder ``<factory>/modules/<id>/`` with a ``module.yaml``. Most modules are
content only (agents, processes, gates, rules), which the metafactory places into the
library at generation time. A module with behaviour also has ``engine/__init__.py``
exposing::

    def register(ctx: ModuleContext) -> None: ...

and through ``ctx`` it can add API routes (mounted at ``/api/m/<id>``), ``factory``
subcommands, event listeners, startup hooks, a settings schema and prompt sections.
Its UI part (``ui/``) is compiled into the studio by the metafactory, not loaded here.

Everything a module adds through the GUI must also be reachable by an agent: routes
through the API, actions through a CLI subcommand (agentic access parity).
"""

from __future__ import annotations

import argparse
import importlib.machinery
import importlib.util
import sys
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from swarm import factory

CliRun = Callable[[argparse.Namespace], int]
CliSetup = Callable[[argparse.ArgumentParser], None]


@dataclass
class CliCommand:
    name: str
    help: str
    setup: CliSetup
    run: CliRun


@dataclass
class ModuleContext:
    id: str
    dir: Path
    meta: dict[str, Any]
    routers: list[Any] = field(default_factory=list)
    commands: list[CliCommand] = field(default_factory=list)
    listeners: list[Callable[[Any], None]] = field(default_factory=list)
    startup: list[Callable[[], Any]] = field(default_factory=list)
    prompt_sections: list[Callable[..., str]] = field(default_factory=list)
    settings_schema: dict[str, Any] = field(default_factory=dict)

    # --- what a module calls ------------------------------------------------
    def add_router(self, router: Any) -> None:
        """A FastAPI APIRouter; mounted under /api/m/<module id>."""
        self.routers.append(router)

    def add_command(self, name: str, help: str, setup: CliSetup, run: CliRun) -> None:
        """A `factory <name> …` subcommand (also `swarm <name>` inside agent sessions)."""
        self.commands.append(CliCommand(name, help, setup, run))

    def on_event(self, fn: Callable[[Any], None]) -> None:
        """Called with every engine Event the server sees (keep it fast; it runs inline)."""
        self.listeners.append(fn)

    def on_startup(self, fn: Callable[[], Any]) -> None:
        self.startup.append(fn)

    def add_prompt_section(self, fn: Callable[..., str]) -> None:
        """fn(spec=, state=, agent=) -> markdown appended to every session's standards."""
        self.prompt_sections.append(fn)

    def set_settings(self, schema: dict[str, Any]) -> None:
        """{key: {type, default, label, help, choices?}} — rendered in Settings, stored per module."""
        self.settings_schema = schema

    # --- conveniences --------------------------------------------------------
    @property
    def config(self) -> factory.FactoryConfig:
        return factory.config()

    def answer(self, key: str, default: Any = None) -> Any:
        return factory.config().answer(self.id, key, default)

    @property
    def data_dir(self) -> Path:
        """A folder for the module's runtime state, under runs/ (never versioned)."""
        d = factory.root() / "runs" / "modules" / self.id
        d.mkdir(parents=True, exist_ok=True)
        return d


@dataclass
class Registry:
    modules: dict[str, ModuleContext] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    loaded: bool = False

    def all(self) -> list[ModuleContext]:
        return list(self.modules.values())

    def commands(self) -> list[tuple[ModuleContext, CliCommand]]:
        return [(m, c) for m in self.modules.values() for c in m.commands]

    def emit(self, event: Any) -> None:
        for m in self.modules.values():
            for fn in m.listeners:
                try:
                    fn(event)
                except Exception:  # noqa: BLE001 — a module never takes the engine down
                    self.errors[m.id] = traceback.format_exc(limit=3)

    def prompt_text(self, **kw: Any) -> str:
        out = []
        for m in self.modules.values():
            for fn in m.prompt_sections:
                try:
                    text = fn(**kw)
                except Exception:  # noqa: BLE001
                    self.errors[m.id] = traceback.format_exc(limit=3)
                    continue
                if text and text.strip():
                    out.append(text.strip())
        return "\n\n".join(out)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "id": m.id,
                "title": m.meta.get("title", m.id),
                "version": m.meta.get("version", ""),
                "category": m.meta.get("category", ""),
                "summary": m.meta.get("summary", ""),
                "has_engine": (m.dir / "engine" / "__init__.py").exists(),
                "settings": m.settings_schema,
                "commands": [c.name for c in m.commands],
                "error": self.errors.get(m.id),
            }
            for m in self.modules.values()
        ]


REGISTRY = Registry()


def modules_dir() -> Path:
    """<factory>/modules, or FACTORY_MODULES_DIR (development: run a factory's data with the
    catalog's current module code)."""
    import os  # noqa: PLC0415

    env = os.getenv("FACTORY_MODULES_DIR")
    return Path(env) if env else factory.root() / "modules"


def _only() -> set[str] | None:
    import os  # noqa: PLC0415

    raw = os.getenv("FACTORY_MODULES_ONLY", "").strip()
    return {m.strip() for m in raw.split(",") if m.strip()} or None


def _import_engine(mid: str, folder: Path) -> Any:
    init = folder / "engine" / "__init__.py"
    name = f"factory_modules.{mid.replace('-', '_')}"
    if "factory_modules" not in sys.modules:
        pkg = importlib.util.module_from_spec(importlib.machinery.ModuleSpec("factory_modules", None, is_package=True))
        pkg.__path__ = []  # type: ignore[attr-defined]
        sys.modules["factory_modules"] = pkg
    spec = importlib.util.spec_from_file_location(name, init, submodule_search_locations=[str(init.parent)])
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {init}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def load(*, force: bool = False) -> Registry:
    """Load every module present (in factory.yaml order when it lists them). Idempotent."""
    if REGISTRY.loaded and not force:
        return REGISTRY
    REGISTRY.modules.clear()
    REGISTRY.errors.clear()
    base = modules_dir()
    listed = [m.id for m in factory.config().modules]
    present = sorted(p.name for p in base.iterdir() if (p / "module.yaml").exists()) if base.is_dir() else []
    only = _only()
    if only is not None:
        present = [m for m in present if m in only]
    order = [m for m in listed if m in present] + [m for m in present if m not in listed]
    for mid in order:
        folder = base / mid
        try:
            meta = yaml.safe_load((folder / "module.yaml").read_text(encoding="utf-8")) or {}
        except Exception as exc:  # noqa: BLE001
            REGISTRY.errors[mid] = f"module.yaml unreadable: {exc}"
            continue
        ctx = ModuleContext(id=mid, dir=folder, meta=meta)
        REGISTRY.modules[mid] = ctx
        if (folder / "engine" / "__init__.py").exists():
            try:
                mod = _import_engine(mid, folder)
                reg = getattr(mod, "register", None)
                if callable(reg):
                    reg(ctx)
            except Exception:  # noqa: BLE001
                REGISTRY.errors[mid] = traceback.format_exc(limit=5)
    REGISTRY.loaded = True
    return REGISTRY


def module_settings_path() -> Path:
    return factory.root() / "runs" / "module_settings.json"


def module_settings() -> dict[str, dict[str, Any]]:
    import json  # noqa: PLC0415

    p = module_settings_path()
    stored: dict[str, dict[str, Any]] = {}
    if p.exists():
        try:
            stored = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            stored = {}
    out: dict[str, dict[str, Any]] = {}
    for m in REGISTRY.all():
        vals = {k: v.get("default") for k, v in m.settings_schema.items()}
        vals.update({k: v for k, v in (stored.get(m.id) or {}).items() if k in m.settings_schema})
        out[m.id] = vals
    return out


def module_setting(mid: str, key: str, default: Any = None) -> Any:
    return (module_settings().get(mid) or {}).get(key, default)


def save_module_settings(mid: str, values: dict[str, Any]) -> dict[str, Any]:
    import json  # noqa: PLC0415

    m = REGISTRY.modules.get(mid)
    if m is None:
        raise KeyError(mid)
    unknown = sorted(set(values) - set(m.settings_schema))
    if unknown:
        raise ValueError(f"unknown settings for {mid}: {', '.join(unknown)}")
    p = module_settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    stored = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    stored[mid] = {**(stored.get(mid) or {}), **values}
    p.write_text(json.dumps(stored, indent=2), encoding="utf-8")
    return module_settings()[mid]
