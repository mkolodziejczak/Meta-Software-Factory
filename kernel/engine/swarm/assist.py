"""The editor's assistant: describe a change, a coding agent makes it, you apply it.

Each assistant conversation works in a sandbox: a copy of the library's definitions (teams,
processes, standing agents and recipes — their YAML only, no memories or connector files)
in the conversation's own folder. The agent edits the copy of the definition that is open
in the editor, the way a coding agent edits any file, and checks it with ``swarm check``.
The engine then reads that file back as a *proposal*: the studio shows what would change,
and nothing reaches the real library unless you apply the proposal and save.

    <runs>/assist/<conversation>/library/   teams/ processes/ agents/ recipes/ (copies)
                                            ASSISTANT.md, schema/<kind>.json
    <runs>/assist/<conversation>/base.json  what the agent was given this turn

Every coding agent gets the same session: read anywhere in the sandbox, write only there,
and a shell that runs only ``swarm check``.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from swarm.agents_lib import SharedAgent
from swarm.org import ProcessSpec, TeamSpec
from swarm.recipes import RecipeSpec

KINDS: dict[str, type[BaseModel]] = {"team": TeamSpec, "process": ProcessSpec, "agent": SharedAgent, "recipe": RecipeSpec}
# Where each kind's file lives, in the library and in the sandbox (relative to its root).
FOLDERS = {"team": "teams", "process": "processes", "agent": "agents", "recipe": "recipes"}
TOOLS = ["Read", "Write", "Edit", "Glob", "Grep", "Bash(swarm check:*)"]
RUN_PREFIX = "ASSIST-"


def rel_path(kind: str, item_id: str) -> str:
    if kind == "recipe":
        return f"recipes/{item_id}.yaml"
    return f"{FOLDERS[kind]}/{item_id}/{kind}.yaml"


def dump(kind: str, data: dict[str, Any]) -> str:
    """A definition as the library writes it (unknown keys kept: the agent sees what the editor holds)."""
    try:
        data = KINDS[kind].model_validate(data).model_dump(mode="json", exclude_none=True, by_alias=True)
    except Exception:  # noqa: BLE001 — an unsaved, half-edited definition is still worth showing as it is
        pass
    for k in ("problems", "mode", "external_roles", "lead_ref", "processes", "runs", "fit", "default_team_name",
              "who", "who_name", "who_icon", "process_name", "schedule_text", "next_fire", "ready"):
        data.pop(k, None)  # the studio's derived fields, not part of the file
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)


def _copy_library(roots: dict[str, Path], dest: Path) -> None:
    """The definitions only: each kind's YAML files, nothing an agent keeps beside them."""
    for kind, folder in FOLDERS.items():
        src, out = Path(roots[kind]), dest / folder
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True, exist_ok=True)
        if not src.exists():
            continue
        if kind == "recipe":
            for p in src.glob("*.yaml"):
                shutil.copyfile(p, out / p.name)
            continue
        name = Path(rel_path(kind, "x")).name
        for child in src.iterdir():
            f = child / name
            if child.is_dir() and f.exists():
                (out / child.name).mkdir(exist_ok=True)
                shutil.copyfile(f, out / child.name / name)


GUIDE = """\
# You are the studio's assistant

The person is editing one definition in Swarm Studio and has asked you to change it. This folder is
a copy of their library, so you can see how their other definitions are written:

- `teams/<id>/team.yaml` — who does the work: a lead, the roles it can bring in, sub-teams (each with
  its own lead), who reports to whom, channels between roles, the shared board, ground rules.
- `processes/<id>/process.yaml` — how the work is done: ordered steps in prose. A process belongs to
  no team: a step says what *kind* of person should do it (`assign: "a reviewer"`), never a role id,
  and is matched against whichever team runs it. Conditions and loops are prose too (`only_if`,
  `for_each`, `repeat_until`).
- `agents/<id>/agent.yaml` — standing agents: they keep a memory in their home and are lent to teams
  (consulted, or handed tasks within their remit).
- `recipes/<id>.yaml` — a saved way to start a run: who, which process, the task, a schedule.
- `schema/<kind>.json` — every field of each kind, with what it means.

## How to work

1. Read the file you are editing (named in the task) and, where it helps, similar definitions here.
2. Edit **only that file**, in place. Keep its `id`. Write the prose the way a person would brief a
   colleague: concrete, short, specific to this work. Keep what the person did not ask to change.
3. Run `swarm check <that file>` and fix what it reports, until it reports no problems.
4. Your note (the reply) says in a few lines what you changed and why, and anything you were unsure
   of. If you need a decision first, ask it there and change nothing yet.

Nothing here is the real library: the person reviews your change and applies it themselves.
"""


def prepare(conv_dir: Path, roots: dict[str, Path], kind: str, item_id: str, base: dict[str, Any]) -> Path:
    """Refresh the sandbox for one turn; returns the file the agent edits."""
    lib = conv_dir / "library"
    lib.mkdir(parents=True, exist_ok=True)
    _copy_library(roots, lib)
    (lib / "ASSISTANT.md").write_text(GUIDE, encoding="utf-8")
    schema = lib / "schema"
    schema.mkdir(exist_ok=True)
    for k, model in KINDS.items():
        (schema / f"{k}.json").write_text(json.dumps(model.model_json_schema(), indent=1), encoding="utf-8")
    target = lib / rel_path(kind, item_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(dump(kind, {**base, "id": item_id}), encoding="utf-8")
    (conv_dir / "base.json").write_text(json.dumps(yaml.safe_load(target.read_text(encoding="utf-8")) or {}), encoding="utf-8")
    return target


def check(path: Path, library: Path | None = None) -> tuple[dict[str, Any] | None, list[str]]:
    """Read a definition file and say what is wrong with it: (the definition, problems)."""
    path = Path(path)
    kind = kind_of(path)
    if kind is None:
        return None, [f"{path.name}: not a team.yaml, process.yaml, agent.yaml or recipes/<id>.yaml file"]
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        return None, [f"not valid YAML: {exc}"]
    try:
        item = KINDS[kind].model_validate(raw)
    except Exception as exc:  # noqa: BLE001
        return None, [str(exc)]
    lib = Path(library) if library else _library_of(path, kind)
    problems: list[str] = []
    expected = path.parent.name if kind != "recipe" else path.stem
    if item.id != expected:
        problems.append(f"the id must stay {expected!r} (it names the file)")
    problems += _structural(kind, item, lib)
    return item.model_dump(mode="json", exclude_none=True, by_alias=True), problems


def kind_of(path: Path) -> str | None:
    if path.name in ("team.yaml", "process.yaml", "agent.yaml"):
        return path.name.split(".")[0]
    if path.suffix == ".yaml" and path.parent.name == "recipes":
        return "recipe"
    return None


def _library_of(path: Path, kind: str) -> Path:
    return path.parent.parent if kind == "recipe" else path.parent.parent.parent


def _structural(kind: str, item: Any, lib: Path) -> list[str]:
    """The editor's own checks, against the sandbox's library."""
    from swarm.org import ProcessLibrary, TeamLibrary, problems_for  # noqa: PLC0415

    teams, procs = TeamLibrary(lib / "teams"), ProcessLibrary(lib / "processes")
    agents = {p.parent.name for p in (lib / "agents").glob("*/agent.yaml")}
    out: list[str] = []
    if kind == "team":
        out += [f"role {r.id} refers to standing agent {r.ref!r}, which does not exist" for r in item.roles if r.ref and r.ref not in agents]
        if not out:
            out += problems_for(item, None)
    elif kind == "process":
        team = teams.get(item.default_team) if item.default_team else None
        if item.default_team and team is None:
            out.append(f"default team {item.default_team!r} not found")
        elif team is not None:
            out += problems_for(team, item)
    elif kind == "recipe":
        if item.team_id and item.agent_id:
            out.append("a recipe names a team or a standing agent, not both")
        if item.team_id and item.team_id != "solo" and teams.get(item.team_id) is None:
            out.append(f"team {item.team_id!r} not found")
        if item.agent_id and item.agent_id not in agents:
            out.append(f"standing agent {item.agent_id!r} not found")
        if item.process_id and procs.get(item.process_id) is None:
            out.append(f"process {item.process_id!r} not found")
        if item.schedule.strip():
            from swarm import schedule as schedule_mod  # noqa: PLC0415

            if not schedule_mod.valid(item.schedule):
                out.append(f"schedule {item.schedule!r} is not a cron expression (minute hour day month weekday)")
    return out


def proposal(conv_dir: Path, kind: str, item_id: str) -> dict[str, Any]:
    """What the agent left in the sandbox, ready for the editor: {definition, problems, changed}."""
    target = conv_dir / "library" / rel_path(kind, item_id)
    base_file = conv_dir / "base.json"
    base = json.loads(base_file.read_text(encoding="utf-8")) if base_file.exists() else {}
    if not target.exists():
        return {"definition": None, "problems": [f"{rel_path(kind, item_id)} was deleted"], "changed": False}
    definition, problems = check(target, conv_dir / "library")
    raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    changed = raw != base
    return {"definition": definition, "problems": problems, "changed": changed}


def spec_for(kind: str, item_id: str, target_rel: str):
    """The session: one lead, the assistant's brief, sandbox tools only."""
    from swarm.playbook import LEAD  # noqa: PLC0415
    from swarm.spec import Defaults, HarnessSpec, Playbook, Role  # noqa: PLC0415

    brief = (
        f"You are the assistant in Swarm Studio's {kind} editor. The person is editing `{target_rel}` "
        f"(the {kind} `{item_id}`) and tells you what they want changed. Read `ASSISTANT.md` in your "
        "working folder first, then make the change in that file, check it with "
        f"`swarm check {target_rel}`, and reply in your note."
    )
    pb = Playbook(roles=[Role(id=LEAD, instructions=brief, tools=list(TOOLS), reports_to=None)],
                  fresh_context_per_step=False, verification="", shared_board=False)
    return HarnessSpec(
        id=f"assist_{kind}"[:64], name=f"Assistant · {kind} {item_id}",
        description=f"the {kind} editor's assistant",
        defaults=Defaults(permission_mode="default", allowed_tools=list(TOOLS)),
        playbook=pb,
    )
