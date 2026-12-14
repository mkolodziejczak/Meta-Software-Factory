"""The factory this engine belongs to: ``factory.yaml`` at the factory root.

A generated factory is laid out like the kernel itself::

    <root>/factory.yaml     identity, workspaces, modules, kernel features, settings defaults
    <root>/factory.lock     what it was generated from (written by the metafactory)
    <root>/engine/          this package
    <root>/studio/          the UI
    <root>/teams/ processes/ harnesses/ recipes/ agents/   the library
    <root>/modules/<id>/    module code (engine/, module.yaml) and assets
    <root>/rules/           standards every agent follows (from modules)
    <root>/knowledge/       what the factory knows about its project (written by Configure)
    <root>/gates/           deterministic checks that prose processes can call
    <root>/runs/            runtime state

The kernel run on its own (no ``factory.yaml``) behaves as a plain studio: every kernel
feature on, no modules, no workspaces.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

# Kernel capabilities a factory can switch off. They stay in the kernel (they are woven
# through the runner) and are enabled by the modules of the same name.
KERNEL_FEATURES = ("standing_agents", "backlog", "schedules", "slack", "connectors", "chat", "recipes")
# Opt-in features: off unless a module switches them on (never on by default for the bare kernel).
OPTIONAL_FEATURES = ("branches",)


def root() -> Path:
    env = os.getenv("FACTORY_ROOT")
    return Path(env).resolve() if env else Path(__file__).resolve().parents[2]


class Workspace(BaseModel):
    id: str
    path: str
    shape: str = ""
    stack: list[str] = Field(default_factory=list)
    description: str = ""


class ModuleRef(BaseModel):
    id: str
    version: str = ""


class FactoryConfig(BaseModel):
    id: str = "kernel"
    name: str = "Factory kernel"
    description: str = ""
    kind: str = "factory"  # factory | metafactory
    kernel_version: str = ""
    # Where the factory serves: workspaces resolve relative to the folder that holds the factory.
    workspaces: list[Workspace] = Field(default_factory=list)
    modules: list[ModuleRef] = Field(default_factory=list)
    features: list[str] = Field(default_factory=lambda: list(KERNEL_FEATURES))
    # Defaults written into the studio's settings the first time the factory starts.
    settings: dict[str, Any] = Field(default_factory=dict)
    # Module answers, keyed by module id (the generator also bakes them into files).
    answers: dict[str, dict[str, Any]] = Field(default_factory=dict)
    # The metafactory that generated this factory (upgrade / harvest reach it here).
    metafactory: dict[str, Any] = Field(default_factory=dict)
    port: int = 8710
    theme: dict[str, Any] = Field(default_factory=dict)

    def has(self, feature: str) -> bool:
        return feature in self.features

    def answer(self, module: str, key: str, default: Any = None) -> Any:
        return (self.answers.get(module) or {}).get(key, default)

    def project_dir(self) -> Path:
        return root().parent

    def workspace_paths(self) -> list[tuple[Workspace, Path]]:
        base = self.project_dir()
        return [(w, (base / w.path).resolve()) for w in self.workspaces]

    def default_workspace(self) -> Path | None:
        """One workspace: its folder. Several: the folder that holds the factory (their parent)."""
        paths = self.workspace_paths()
        if len(paths) == 1:
            return paths[0][1]
        if paths:
            return self.project_dir()
        return None


@lru_cache(maxsize=1)
def config() -> FactoryConfig:
    path = root() / "factory.yaml"
    if not path.exists():
        return FactoryConfig()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return FactoryConfig.model_validate(data)


def reload() -> FactoryConfig:
    config.cache_clear()
    return config()


def has(feature: str) -> bool:
    return config().has(feature)


def rules_dir() -> Path:
    return root() / "rules"


def knowledge_dir() -> Path:
    return root() / "knowledge"


def gates_dir() -> Path:
    return root() / "gates"


def _md_files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.rglob("*.md") if p.is_file())


def standards_section() -> str:
    """What every agent session is told about the factory's own standards and knowledge.

    Paths, not contents: a backend agent should not pay for the Flutter standards. The
    agent reads what applies to its work. Empty when the factory has neither.
    """
    rules = _md_files(rules_dir())
    knowledge = _md_files(knowledge_dir())
    if not rules and not knowledge:
        return ""
    lines = ["## This factory's standards and project knowledge"]
    if knowledge:
        lines.append(
            "What this factory knows about the project (build and test commands, structure, "
            "conventions). Read it before you touch the code:"
        )
        lines += [f"- `{p}`" for p in knowledge]
    if rules:
        lines.append(
            "Standards for this project. Read the ones that apply to the code you work on, and "
            "follow them; they override your habits, never the step you were given:"
        )
        lines += [f"- `{p}`" for p in rules]
    return "\n".join(lines)
