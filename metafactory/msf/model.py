"""The metafactory's data: modules, profiles, and the lock a generated factory carries.

A **module** is a folder ``modules/<id>/`` with a ``module.yaml`` (``ModuleSpec``) and any of
these folders, each placed into the factory at generation time:

    teams/ processes/ harnesses/ recipes/ agents/   library content (kernel YAML)
    rules/        standards every agent is pointed at          -> <factory>/rules/
    skills/<n>/   SKILL.md skills (interactive use + agents)   -> <factory>/skills/<n>/
    gates/        deterministic check scripts                  -> <factory>/gates/
    knowledge/    seed project knowledge (never overwritten)   -> <factory>/knowledge/
    templates/    Jinja2 files rendered with the profile       -> <factory>/<same path>
    engine/       Python with register(ctx)                    -> <factory>/modules/<id>/engine/
    ui/           studio code exporting a StudioModule         -> <factory>/studio/src/modules/<id>/

A **profile** describes one project; the factory is generated from it.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")

Category = Literal[
    "core", "shape", "stack", "situation", "workflow", "quality-gate", "integration", "ux",
    "autonomy", "extra", "feature", "metafactory",
]

CATEGORY_ORDER: list[str] = [
    "core", "shape", "stack", "situation", "workflow", "quality-gate", "integration", "ux",
    "autonomy", "feature", "extra", "metafactory",
]

CATEGORY_LABELS = {
    "core": "Core",
    "shape": "Project shape",
    "stack": "Stack",
    "situation": "Situation",
    "workflow": "Ways of working",
    "quality-gate": "Quality gates",
    "integration": "Integrations",
    "ux": "Factory UI",
    "autonomy": "Autonomy",
    "feature": "Kernel features",
    "extra": "Extras",
    "metafactory": "Metafactory",
}


class Question(BaseModel):
    id: str
    label: str
    kind: Literal["string", "text", "int", "bool", "choice", "list"] = "string"
    default: Any = None
    choices: list[str] = Field(default_factory=list)
    help: str = ""
    required: bool = False


class Insert(BaseModel):
    """Extend content another module provides, after placement.

    ``into`` names a file kind and id: ``process:tdd``, ``harness:spec_to_build``,
    ``team:software``; ``*`` matches every one of that kind (``process:*``). Exactly one
    action per insert. An insert whose target is absent is an error unless ``optional``
    (a module that is only *suggested* alongside another should mark its inserts optional).
    """

    into: str
    optional: bool = False
    # process / harness: a new step or phase after/before an existing one (by id; nested ok)
    after: str | None = None
    before: str | None = None
    step: dict[str, Any] | None = None
    phase: dict[str, Any] | None = None
    # process: add check scripts to existing steps (ids, or "*" for every step whose id matches `steps_like`)
    add_check: str | None = None
    to_steps: list[str] = Field(default_factory=list)
    # process / team: an extra ground rule
    add_rule: str | None = None
    # team: an extra role
    add_role: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _one_action(self) -> Insert:
        actions = [self.step, self.phase, self.add_check, self.add_rule, self.add_role]
        if sum(a is not None for a in actions) != 1:
            raise ValueError(f"insert into {self.into!r}: give exactly one of step, phase, add_check, add_rule, add_role")
        if (self.step is not None or self.phase is not None) and not (self.after or self.before):
            raise ValueError(f"insert into {self.into!r}: a step/phase needs `after` or `before`")
        if self.add_check is not None and not self.to_steps:
            raise ValueError(f"insert into {self.into!r}: add_check needs to_steps")
        kind = self.into.split(":", 1)[0]
        if kind not in ("process", "harness", "team"):
            raise ValueError(f"insert into {self.into!r}: kind must be process, harness or team")
        return self


class Match(BaseModel):
    """When a module is suggested for a profile: every given field must match (any-of within a field)."""

    shape: list[str] = Field(default_factory=list)
    stack: list[str] = Field(default_factory=list)
    situation: list[str] = Field(default_factory=list)
    workspaces_min: int = 0


class ModuleSpec(BaseModel):
    id: str
    version: str = "0.1.0"
    title: str
    summary: str = ""
    description: str = ""
    category: Category
    icon: str = ""
    requires: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    # Suggested (pre-ticked) in the wizard when the profile matches.
    suggest_when: Match | None = None
    # Kernel features this module switches on (see swarm.factory.KERNEL_FEATURES).
    kernel_features: list[str] = Field(default_factory=list)
    inserts: list[Insert] = Field(default_factory=list)
    questions: list[Question] = Field(default_factory=list)
    python_dependencies: list[str] = Field(default_factory=list)
    # Coding agents the module needs something specific from (empty = works on all).
    coding_agents: list[str] = Field(default_factory=list)
    # Where it came from, for people reading the catalog.
    origin: str = ""

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not ID_RE.fullmatch(v):
            raise ValueError(f"module id must be lowercase letters, digits and dashes: {v!r}")
        return v


class WorkspaceSpec(BaseModel):
    id: str
    path: str
    shape: str = ""
    stack: list[str] = Field(default_factory=list)
    description: str = ""


class CodingAgents(BaseModel):
    default: str = ""
    model: str = ""
    allowed: list[str] = Field(default_factory=lambda: ["claude", "codex", "copilot", "pi"])


class Profile(BaseModel):
    name: str
    title: str = ""
    description: str = ""
    kind: Literal["factory", "metafactory"] = "factory"
    situation: Literal["greenfield", "brownfield"] = "brownfield"
    workspaces: list[WorkspaceSpec] = Field(default_factory=list)
    # Module selection by category (names without the category prefix) plus explicit ids.
    workflows: list[str] = Field(default_factory=list)
    gates: list[str] = Field(default_factory=list)
    integrations: list[str] = Field(default_factory=list)
    ux: list[str] = Field(default_factory=list)
    features: list[str] = Field(default_factory=list)
    extras: list[str] = Field(default_factory=list)
    approvals: list[str] = Field(default_factory=list)
    modules: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)
    interactive: bool = True
    coding_agents: CodingAgents = Field(default_factory=CodingAgents)
    budget: dict[str, Any] = Field(default_factory=dict)
    answers: dict[str, dict[str, Any]] = Field(default_factory=dict)
    port: int = 8710
    theme: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not ID_RE.fullmatch(v):
            raise ValueError(f"profile name must be lowercase letters, digits and dashes: {v!r}")
        return v

    def shapes(self) -> list[str]:
        out = []
        for w in self.workspaces:
            if w.shape and w.shape not in out:
                out.append(w.shape)
        return out

    def stacks(self) -> list[str]:
        out: list[str] = []
        for w in self.workspaces:
            for s in w.stack:
                if s not in out:
                    out.append(s)
        return out


class LockedFile(BaseModel):
    sha256: str
    origin: str  # kernel:<path> | module:<id>:<path> | template:<id>:<path> | generated:<what>
    modified_by: list[str] = Field(default_factory=list)  # module ids whose inserts changed it


class Lock(BaseModel):
    msf_version: str
    generated_at: str
    kernel: dict[str, str]  # {version, hash}
    modules: list[dict[str, str]]  # [{id, version, hash}]
    profile: dict[str, Any]
    metafactory_repo: str
    files: dict[str, LockedFile]
