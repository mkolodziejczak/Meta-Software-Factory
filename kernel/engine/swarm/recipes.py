"""Recipes — saved launch configurations you run with one click.

    recipes/<id>.yaml    who (team or standing agent), process (or none),
                         workspace, a fixed task (or a prompt for one), inputs

A recipe with a fixed ``task`` runs immediately; one without asks for the task
when clicked. "No team, no process" is a perfectly good recipe: it is the Solo
Lead with a saved workspace and a saved way of asking.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator

from swarm.spec import _check_id
from swarm.state import replace_retrying


class RecipeSpec(BaseModel):
    id: str
    name: str
    description: str = ""
    icon: str | None = None
    color: str | None = None
    # Exactly one of these — a team, a standing agent, or neither (= solo lead).
    team_id: str | None = None
    agent_id: str | None = None
    process_id: str | None = None
    # A pipeline instead of a team: runs it with its own fixed agents (task optional).
    harness_id: str | None = None
    workspace: str = Field(default="", description="Empty = the lead agent's home, or ask")
    task: str = Field(default="", description="Fixed task text; empty = ask when run")
    task_prompt: str = Field(default="", description="What to ask for when task is empty")
    docs_path: str = ""
    inputs: dict[str, Any] = Field(default_factory=dict)
    on_limit: str | None = None
    pinned: bool = False
    # Run on a cron schedule (studio timezone), e.g. "0 7 * * 1-5" = weekdays 07:00.
    schedule: str = ""
    schedule_enabled: bool = True
    # When a firing comes while this recipe's previous run is still going:
    # skip it, queue one run for when that one ends, or run both in parallel.
    on_overlap: str = Field(default="skip", pattern="^(skip|queue|run)$")
    # A firing missed while the server was down: run it late (within 6 h), or skip it.
    on_missed: str = Field(default="run_late", pattern="^(run_late|skip)$")
    # Where the final note goes when the run completes: nowhere, or Slack.
    deliver: str = Field(default="none", pattern="^(none|slack)$")

    @field_validator("id")
    @classmethod
    def _id_shape(cls, v: str) -> str:
        return _check_id(v, "recipe id")

    @property
    def who(self) -> str:
        if self.harness_id:
            return f"pipeline:{self.harness_id}"
        if self.agent_id:
            return f"agent:{self.agent_id}"
        return f"team:{self.team_id or 'solo'}"


class RecipeLibrary:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, rid: str) -> Path:
        return self.root / f"{rid}.yaml"

    def list(self) -> list[RecipeSpec]:
        out = []
        for p in sorted(self.root.glob("*.yaml")):
            try:
                out.append(RecipeSpec.model_validate(yaml.safe_load(p.read_text(encoding="utf-8")) or {}))
            except Exception:  # noqa: BLE001
                continue
        return sorted(out, key=lambda r: (not r.pinned, r.name.lower()))

    def get(self, rid: str) -> RecipeSpec | None:
        p = self.path(rid)
        return RecipeSpec.model_validate(yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else None

    def save(self, r: RecipeSpec) -> RecipeSpec:
        tmp = self.path(r.id).with_suffix(".yaml.tmp")
        tmp.write_text(yaml.safe_dump(r.model_dump(mode="json", exclude_none=True), sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")
        replace_retrying(tmp, self.path(r.id))  # Windows: a reader holding the file makes a bare replace fail
        return r

    def delete(self, rid: str) -> None:
        p = self.path(rid)
        if p.exists():
            p.unlink()

    def duplicate(self, rid: str, new_id: str) -> RecipeSpec:
        src = self.get(rid)
        if src is None:
            raise KeyError(rid)
        shutil.copyfile(self.path(rid), self.path(new_id))
        return self.save(src.model_copy(update={"id": new_id, "name": f"{src.name} (copy)"}))


def default_root() -> Path:
    import os

    from swarm import factory  # noqa: PLC0415

    return Path(os.getenv("SWARM_RECIPES", factory.root() / "recipes"))
