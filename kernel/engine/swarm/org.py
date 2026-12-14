"""Teams and Processes — the two things a user actually writes.

    teams/<id>/team.yaml          who: roles (incl. shared-agent refs), sub-teams, channels,
                                  how the team works (rules), lead notes, provider defaults
    processes/<id>/process.yaml   how: ordered steps, process rules, verification, a default team

A run is a Team × Process × Task. A team alone (no process) is mode 1/2 — the
lead decides how; a process with a team is mode 3. ``compose`` joins the two
into the ``HarnessSpec`` the engine executes, so nothing below this layer
changes. Saved runs keep the composed spec as a snapshot.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from swarm.spec import (
    BillingPolicy,
    Channel,
    Defaults,
    HarnessSpec,
    InputSpec,
    Playbook,
    Role,
    Step,
    Team,
    _check_id,
)
from swarm.state import replace_retrying

TEAM_FILE = "team.yaml"
PROCESS_FILE = "process.yaml"


class TeamSpec(BaseModel):
    id: str
    name: str
    description: str = ""
    icon: str | None = None
    color: str | None = None
    tags: list[str] = Field(default_factory=list)
    roles: list[Role] = Field(default_factory=list)
    teams: list[Team] = Field(default_factory=list)
    channels: list[Channel] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list, description="How this team works, whatever the process")
    lead_instructions: str = ""
    verification: str = Field(default="", description="How the lead proves work is done when no process says otherwise")
    shared_board: bool = Field(default=True, description="A notice board every role may post to and read; off = only declared channels")
    # Team memory: a home the lead is primed from at the start of every run and
    # updates at the end. Only for a team whose lead is a role of the team — a
    # standing agent leading it brings its own memory instead.
    memory: bool = Field(default=False, description="Keep a team home across runs")
    home: str = Field(default="", description="Where the team's memory lives; empty = ~/SwarmTeams/<id>")
    # Canvas positions for the org chart: {"roles": {id: {x, y}}, "teams": {id: {x, y, w, h}}}.
    # Pure presentation; the engine never reads it.
    layout: dict[str, Any] = Field(default_factory=dict)
    defaults: Defaults = Field(default_factory=Defaults)
    billing: BillingPolicy = Field(default_factory=BillingPolicy)
    providers: dict[str, dict[str, Any]] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}

    @field_validator("id")
    @classmethod
    def _id_shape(cls, v: str) -> str:
        return _check_id(v, "team id")

    def lead(self) -> Role | None:
        return next((r for r in self.roles if r.id == "lead"), None)

    def home_path(self) -> Path:
        return Path(os.path.expandvars(os.path.expanduser(self.home.strip() or f"~/SwarmTeams/{self.id}")))

    @property
    def remembers(self) -> bool:
        lead = self.lead()
        return self.memory and not (lead is not None and lead.ref)

    @property
    def mode(self) -> int:
        return 2 if any(r.id != "lead" for r in self.roles) else 1


class ProcessSpec(BaseModel):
    id: str
    name: str
    description: str = ""
    icon: str | None = None
    color: str | None = None
    tags: list[str] = Field(default_factory=list)
    steps: list[Step] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list)
    verification: str = ""
    # How the lead (and each sub-team lead) remembers across the steps:
    #   conversation — ONE provider session per owner, resumed turn by turn; the
    #                  engine still runs the steps, judges and loops in between.
    #   fresh        — a new session per step that reads the handoff notes.
    memory: Literal["conversation", "fresh"] = "conversation"
    # Derived from `memory`; kept because the engine's Playbook and old files use it.
    fresh_context_per_step: bool = False
    default_team: str | None = None
    # Extra launch inputs beyond task + reference material.
    inputs: list[InputSpec] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _id_shape(cls, v: str) -> str:
        return _check_id(v, "process id")

    @model_validator(mode="before")
    @classmethod
    def _legacy_memory(cls, data: Any) -> Any:
        if isinstance(data, dict) and "memory" not in data and data.get("fresh_context_per_step") is True:
            data = {**data, "memory": "fresh"}
        return data

    @model_validator(mode="after")
    def _sync_memory(self) -> ProcessSpec:
        self.fresh_context_per_step = self.memory == "fresh"
        return self


# ---------------------------------------------------------------------------
# Composition
# ---------------------------------------------------------------------------


def agent_team(agent: Any) -> TeamSpec:
    """A standing agent as a one-member team that leads its own run.

    This is how the USER gives an agent a task (as opposed to another agent
    consulting it): no consult restrictions, the agent's own rules, its own
    provider/model/tools, and — via the lead ref — its home as the workspace.
    """
    lead = Role(
        id="lead",
        ref=agent.id,
        label=agent.label or agent.id,
        description=agent.description,
        reports_to=None,
        provider=agent.provider,
        model=agent.model,
        tools=agent.tools,
        color=agent.color,
        icon=agent.icon,
    )
    return TeamSpec(
        id=f"agent_{agent.id}"[:64],
        name=agent.label or agent.id,
        description=agent.description,
        icon=agent.icon,
        color=agent.color,
        tags=["standing-agent"],
        roles=[lead],
        rules=list(agent.rules),
        defaults=Defaults(provider=agent.provider or "", model=agent.model or "", allowed_tools=list(agent.tools) if agent.tools else Defaults().allowed_tools),
    )


def _slug(text: str) -> str:
    import re

    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def match_role(team: TeamSpec, assign: str) -> Role | None:
    """The team member whose id or label best matches a prose assign hint.

    Exact id / label match first; then a role whose id, label or description
    contains every word of the hint. Conservative on purpose: a wrong match is
    worse than the lead improvising.
    """
    hint = _slug(assign)
    if not hint:
        return None
    cands = [r for r in team.roles if r.id != "lead" and not r.external]
    for r in cands:
        if r.id == hint or _slug(r.label or "") == hint:
            return r
    words = [w for w in hint.split("_") if len(w) > 2]
    if not words:
        return None
    for r in cands:
        hay = _slug(" ".join([r.id, r.label or "", r.description or ""]))
        if all(w in hay for w in words):
            return r
    return None


def resolve_assignments(team: TeamSpec, process: ProcessSpec) -> list[dict[str, Any]]:
    """Per step: the assign hint, the matched role (if any), and who owns the session.

    A matched role owns the session only when it can run a team of its own (it
    leads a sub-team or may delegate); otherwise the lead owns the session and
    delegates the core work to the matched role — or improvises when none.
    """
    out = []
    for s in process.steps:
        matched = match_role(team, s.assign) if s.assign else None
        runs_team = bool(matched and (matched.may_delegate_to or any(t.lead == matched.id for t in team.teams)))
        out.append({
            "step": s.id,
            "title": s.title,
            "assign": s.assign,
            "matched": matched.id if matched else None,
            "owner": matched.id if runs_team else "lead",
        })
    return out


def compose(team: TeamSpec, process: ProcessSpec | None) -> HarnessSpec:
    """Team × Process → the runnable spec. Team rules first, then process rules."""
    rules = list(team.rules) + [r for r in (process.rules if process else []) if r not in team.rules]
    steps = []
    if process:
        assignments = {a["step"]: a for a in resolve_assignments(team, process)}
        for s in process.steps:
            a = assignments[s.id]
            steps.append(s.model_copy(deep=True, update={"owner": a["owner"]}))
    pb = Playbook(
        roles=[r.model_copy(deep=True) for r in team.roles],
        teams=[t.model_copy(deep=True) for t in team.teams],
        channels=[c.model_copy(deep=True) for c in team.channels],
        steps=steps,
        rules=rules,
        fresh_context_per_step=process.fresh_context_per_step if process else False,
        verification=(process.verification if process and process.verification.strip() else team.verification),
        lead_instructions=team.lead_instructions,
        shared_board=team.shared_board,
        team_id=team.id,
        team_home=str(team.home_path()) if team.remembers else None,
    )
    hid = f"{team.id}__{process.id}" if process else team.id
    name = f"{team.name} · {process.name}" if process else team.name
    return HarnessSpec(
        id=hid[:64],
        name=name,
        description=(process.description if process else team.description),
        icon=(process.icon if process and process.icon else team.icon),
        color=team.color or (process.color if process else None),
        tags=sorted(set(team.tags) | set(process.tags if process else [])),
        inputs=[i.model_copy() for i in (process.inputs if process else [])],
        defaults=team.defaults.model_copy(deep=True),
        billing=team.billing.model_copy(deep=True),
        providers=dict(team.providers),
        playbook=pb,
    )


def problems_for(team: TeamSpec, process: ProcessSpec | None) -> list[str]:
    out: list[str] = []
    ids = {r.id for r in team.roles}
    for r in team.roles:
        if r.reports_to and r.reports_to not in ids and r.id != "lead":
            out.append(f"role {r.id} reports to unknown role {r.reports_to!r}")
        for x in r.may_consult:
            if x not in ids:
                out.append(f"role {r.id} may consult unknown role {x!r}")
        for x in r.may_delegate_to:
            if x not in ids:
                out.append(f"role {r.id} may delegate to unknown role {x!r}")
        if not r.ref and not (r.instructions or "").strip() and not r.brief and r.id != "lead":
            out.append(f"role {r.id} has no instructions")
    for t in team.teams:
        if t.lead not in ids:
            out.append(f"team {t.id} has unknown lead {t.lead!r}")
        for m in t.members:
            if m not in ids:
                out.append(f"team {t.id} has unknown member {m!r}")
    team_ids = {t.id for t in team.teams}
    for c in team.channels:
        if c.from_ not in ids | team_ids or c.to not in ids | team_ids:
            out.append(f"channel {c.from_} → {c.to} names an unknown role or sub-team")
    if process:
        seen: set[str] = set()
        for s in process.steps:
            if not s.title.strip():
                out.append(f"step {s.id} has no title")
            if s.id in seen:
                out.append(f"step id {s.id!r} is used twice")
            seen.add(s.id)
    try:
        spec = compose(team, process)
        out += spec.validate_graph()
    except Exception as exc:  # noqa: BLE001
        out.append(f"cannot compose: {exc}")
    return out


# ---------------------------------------------------------------------------
# Libraries
# ---------------------------------------------------------------------------


class _YamlLib:
    file: str = ""
    model: type[BaseModel] = BaseModel

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def dir_for(self, item_id: str) -> Path:
        return self.root / item_id

    def _load(self, path: Path) -> Any:
        return self.model.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})

    def list(self) -> list[Any]:
        out = []
        for child in sorted(self.root.iterdir()):
            p = child / self.file
            if p.exists():
                try:
                    out.append(self._load(p))
                except Exception:  # noqa: BLE001
                    continue
        return out

    def get(self, item_id: str) -> Any | None:
        p = self.dir_for(item_id) / self.file
        return self._load(p) if p.exists() else None

    def save(self, item: Any) -> Any:
        d = self.dir_for(item.id)
        d.mkdir(parents=True, exist_ok=True)
        data = item.model_dump(mode="json", exclude_none=True, by_alias=True)
        tmp = d / (self.file + ".tmp")
        tmp.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")
        replace_retrying(tmp, d / self.file)  # Windows: a reader holding the file makes a bare replace fail
        return item

    def delete(self, item_id: str) -> None:
        d = self.dir_for(item_id)
        if d.exists():
            shutil.rmtree(d)

    def duplicate(self, item_id: str, new_id: str, new_name: str | None = None) -> Any:
        src = self.get(item_id)
        if src is None:
            raise KeyError(item_id)
        if self.dir_for(new_id).exists():
            raise FileExistsError(new_id)
        shutil.copytree(self.dir_for(item_id), self.dir_for(new_id), ignore=shutil.ignore_patterns("__pycache__"))
        copy = src.model_copy(update={"id": new_id, "name": new_name or f"{src.name} (copy)"})
        return self.save(copy)


class TeamLibrary(_YamlLib):
    file = TEAM_FILE
    model = TeamSpec


class ProcessLibrary(_YamlLib):
    file = PROCESS_FILE
    model = ProcessSpec


def default_roots() -> tuple[Path, Path]:
    import os

    from swarm import factory  # noqa: PLC0415

    base = factory.root()
    return Path(os.getenv("SWARM_TEAMS", base / "teams")), Path(os.getenv("SWARM_PROCESSES", base / "processes"))


def process_outline(process: ProcessSpec) -> str:
    """A process as background for a conversation about its work: what each step did, not steps to run."""
    lines = [f"**{process.name}**" + (f" — {process.description.strip()}" if process.description.strip() else "")]
    for i, s in enumerate(process.steps, 1):
        who = f" ({s.assign.strip()})" if s.assign.strip() else ""
        lines.append(f"{i}. **{s.title}**{who}" + (f": {' '.join(s.instructions.split())[:400]}" if s.instructions.strip() else ""))
        if s.done_when.strip():
            lines.append(f"   Done when: {' '.join(s.done_when.split())[:200]}")
    return "\n".join(lines)
