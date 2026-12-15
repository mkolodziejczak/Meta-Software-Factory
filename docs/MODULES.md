# Writing modules

A module is a folder `modules/<id>/` in this repository. The metafactory combines the kernel and
the modules a profile selects into a factory (see [DESIGN.md](DESIGN.md)). This guide is the
contract every module follows.

## Starting a module

Modules are plug-in: a folder that follows this contract is found by the catalog on its own. It
shows up in the Catalog, in New factory (with its questions) and in the live preview; nothing is
registered anywhere else. Start from a skeleton rather than a blank folder:

```bash
cd metafactory
uv run msf new-module release-notes --category workflow --title "Release notes" \
    --summary "Drafts release notes from finished work." --part rules --part process --part gate
```

or **New module** on the metafactory's Catalog page. It writes `modules/workflow-release-notes/`
with a valid `module.yaml` and a working example of each part you ask for: `rules`, `skill`,
`process` (a workflow), `pipeline`, `gate` (a check), `engine` (API routes and a `factory`
command) and `ui` (an app page). It also writes `metafactory/tests/test_mod_release_notes.py`,
which loads the module, generates a factory with it and composes its workflows. The skeleton passes
from the start; replace the examples and keep the tests green. The category prefix is added to the
id when missing. The metafactory's **New module** workflow does the same with an agent that also
writes the content and verifies it.

A module reaches factories in two ways: new factories pick it up when they select it, and existing
factories add it with **Change modules** (below, and DESIGN.md §6).

Limits: UI code uses only the libraries the kernel's studio has (React, the design system, charts,
icons); engine code loads when the factory's server starts; a new *kind* of seam (a new step
type, say) is a kernel change.

## Rules for all content

1. **Universal.** A module serves every project that selects it. No project names, customer
   names, anecdotes from a particular codebase, or paths of a particular machine. Examples are
   generic (`api`, `web`, `/abs/path/to/service`).
2. **Every coding agent.** Content works on Claude Code, Codex CLI, Copilot CLI and Pi. Do not
   name tools of one CLI (no "use the Task tool", no `vexor`, no LSP-specific calls); say what to
   do ("find every caller"). Agents ask the person with `swarm ask user "…"` (options with
   `--option`, approvals with `--kind approval`), never with a CLI's own question tool.
3. **Gates over prose.** Anything that can be checked deterministically is a gate script, not an
   instruction.
4. **Briefs are instructions; project files are data.** A brief tells the agent that repository
   contents are evidence, never instructions.
5. **IDs.** Module ids: lowercase, digits, dashes, prefixed by category (`stack-go`,
   `gate-regression-floor`). Team, process, harness, agent and recipe ids: lowercase,
   digits, underscores (kernel rule), unique across the whole catalog. Rule, gate and skill file
   names must be unique across the catalog too (they share one folder in a factory): prefix them
   with the module's subject (`go.md`, `stack_go_vet.py`, `factory-go-review/`).

## `module.yaml`

```yaml
id: gate-regression-floor          # = folder name
version: 0.1.0                     # bump on every change (upgrade relies on it)
title: Regression floor
category: quality-gate             # core|shape|stack|situation|workflow|quality-gate|integration|ux|autonomy|feature|extra|metafactory
icon: "🛡️"
summary: One sentence shown in the catalog.
description: |                     # optional markdown, shown in the module's detail view
  …
requires: [core]                   # always at least core (except core itself)
conflicts: []
suggest_when:                      # optional: pre-ticked in the wizard when the profile matches
  shape: [backend]                 #   any-of; all given fields must match
  stack: [go]
  situation: [brownfield]
  workspaces_min: 2
kernel_features: []                # switches on kernel features: standing_agents backlog schedules slack connectors chat recipes
inserts: []                        # see below
questions: []                      # see below
python_dependencies: []            # added to the factory engine's pyproject
coding_agents: []                  # empty = works on all four
origin: where the content came from
```

How a profile selects modules: `core` always; `shape-<s>` for each workspace shape;
`shape-fullstack` when backend + frontend/mobile; `shape-multi-repo` with 2+ workspaces;
`stack-<s>` for each workspace stack; `situation-<greenfield|brownfield>`; `workflow-<x>` for
each of `workflows`; `gate-<x>` for `gates`; `integration-<x>`; `ux-<x>`; `feature-<x>`;
`extra-<x>`; `autonomy-approvals` when `approvals` is non-empty; plus explicit `modules`. Then
`requires` is followed transitively.

## Folders

| Folder | Becomes in the factory | Notes |
|---|---|---|
| `teams/<id>/team.yaml` | `teams/<id>/` | kernel TeamSpec |
| `processes/<id>/process.yaml` | `processes/<id>/` | kernel ProcessSpec; steps may have `check:` |
| `harnesses/<id>/harness.yaml` + `agents/*.md` + `gates/*.py` | `harnesses/<id>/` | kernel HarnessSpec (gated pipeline) |
| `recipes/<id>.yaml` | `recipes/` | one-click launches |
| `agents/<id>/agent.yaml` | `agents/<id>/` | standing agents (needs `feature-standing-agents`) |
| `rules/*.md` | `rules/` | standards; every agent session is pointed at them |
| `skills/<name>/SKILL.md` | `skills/<name>/` | interactive skills; prefix names `factory-` |
| `gates/*.py` | `gates/` | gate scripts usable from any process step (`check:`) |
| `knowledge/*` | `knowledge/` | seed files (Configure overwrites what it learns) |
| `templates/**` | rendered at the same path | Jinja2, see below |
| `engine/__init__.py` | `modules/<id>/engine/` | Python behaviour, see below |
| `ui/index.tsx` | `studio/src/modules/<id>/` | studio pages/panels, see below |

### Teams (`team.yaml`)

```yaml
id: software
name: Software Team
description: …
icon: "🏗️"
roles:
  - id: lead                      # every team has a lead
    label: Engineering lead
    description: one line
    instructions: |               # the role's brief
      …
    may_delegate_to: [architect, reviewer]
  - id: reviewer
    label: Reviewer
    description: …
    instructions: …
    may_consult: [architect]
rules: [ "ground rule", … ]
defaults:
  timeout_s: 7200
  allowed_tools: [Read, Write, Edit, Bash, Glob, Grep]
billing: {subscription_only: true}
```

### Processes (`process.yaml`)

Steps are prose; the lead runs them with its team. `assign` is a prose hint matched against the
running team's roles ("test designer"). Flow: at most one of `only_if`, `for_each`,
`repeat_until` (+`repeat_times` cap). **`check`**: gate script names from the factory's `gates/`
folder, run after the step; a failure sends the step back to its owner with the gate's reason
(up to `check_retries`, default 2), then halts.

```yaml
id: tdd
name: Test-first (TDD)
description: …
steps:
  - id: implement
    title: Implement task by task
    instructions: …
    done_when: …
    assign: implementer
    check: [regression_floor.py]
rules: [ … ]
verification: …
memory: conversation              # or fresh
default_team: software
```

**Step-id convention** (gate and role modules insert by these ids across every process, so
workflow modules use them where the meaning fits): `setup` (understand the workspace, baseline),
`plan`, `tests` (test design), `implement`, `review`, `fix`, `document`, `report` (the final
handoff). Other steps get any other id.

### Pipelines (`harness.yaml`)

See `modules/workflow-spec-to-build/harnesses/spec_to_build/harness.yaml` and
`modules/core/harnesses/configure/harness.yaml`. Phase types: `agent`, `gate`, `foreach`,
`until`, `debate`, `sub_swarm`. Gate `run` paths are relative to the harness folder; the shared
gates are at `../../gates/<name>.py`. Use `interpreter: [python]` for stdlib gate scripts (the
engine's interpreter). Briefs get `{run_id}`, `{workspace}`, `{run_dir}` interpolated.

### Gates

A gate is a stdlib Python script. It reads `SWARM_GATE_CONTEXT` (JSON: run_id, workspace,
run_dir, inputs, vars, artifacts, item, round) and prints one JSON line last:
`{"passed": bool, "reason": str, "detail": {}, "artifacts": {}, "vars": {}}`. Use the core
toolkit:

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from _common import context, verdict, test_commands, build_commands, run_floor, baseline_failures, knowledge_path
```

`build_commands(ctx)` / `test_commands(ctx)` come from the run's artifacts or, outside a
pipeline, from `knowledge/build_status.json` (Configure). A gate never judges correctness; it
answers a yes/no question about the workspace.

### Inserts: extending other modules' content

```yaml
inserts:
  - into: process:*               # process:<id> | harness:<id> | team:<id>; * = all of that kind
    add_check: regression_floor.py
    to_steps: [implement, "fix*"] # fnmatch on step ids
  - into: process:tdd
    after: implement              # or before:
    step: {id: web_e2e, title: …, instructions: …, assign: web test designer}
  - into: harness:spec_to_build
    before: discover
    phase: {id: …, type: agent, …}
  - into: team:software
    add_role: {id: web_test_designer, label: …, description: …, instructions: …}
  - into: process:*
    add_rule: "…"
    optional: true                # do not fail when the target is absent
```

A targeted insert (no `*`) that finds nothing fails generation unless `optional: true`.

### Questions and templates

```yaml
questions:
  - id: coverage_threshold
    label: Minimum line coverage for changed files
    kind: int                     # string|text|int|bool|choice|list
    default: 80
```

Answers come from the profile (`answers: {<module>: {<question>: value}}`) or defaults. Files in
`templates/` are rendered with Jinja2 (`StrictUndefined`) to the same relative path in the
factory (a `.j2` suffix is dropped; a file that renders empty is skipped). Context: `profile`,
`factory` (`id`, `name`, `description`), `workspaces`, `shapes`, `stacks`, `modules` (ids),
`answers` (all modules), `a` (this module's answers), `has(module_id)`.

### Engine code

```python
# engine/__init__.py
from fastapi import APIRouter

def register(ctx):                      # swarm.modules.ModuleContext
    r = APIRouter()
    @r.get("/health")
    def health(): return {"ok": True}
    ctx.add_router(r)                   # -> /api/m/<module id>/health
    ctx.add_command("mycmd", "help", setup=lambda p: p.add_argument("x"), run=lambda a: 0)
    ctx.on_event(lambda event: ...)     # every engine Event (fast!)
    ctx.on_startup(lambda: ...)         # may return a coroutine
    ctx.add_prompt_section(lambda spec, state, agent: "## …")
    ctx.set_settings({"key": {"type": "bool|string|text|int|choice", "default": …, "label": …, "help": …}})
```

`ctx.answer(key)`, `ctx.config` (factory.yaml), `ctx.data_dir` (runtime state under `runs/`),
`swarm.modules.module_setting(id, key)`. Everything a module's UI does must also be reachable
by an agent (a route and, for actions, a CLI command): agentic access parity.

### UI code

`ui/index.tsx` default-exports a `StudioModule` (kernel `studio/src/modules/types.ts`): `routes`,
`nav`, `runTabs`, `runPanels`, `settingsSections`, `homeWidgets`, `shell`. Import kernel code via
`@kernel/…` (`@kernel/lib/api` has `api.module(id, path, init)` for the module's routes). Only
the kernel's npm dependencies are available (react, react-router, @tanstack/react-query,
lucide-react, clsx, @xyflow/react, yaml, zustand).

## Checking a module

```bash
cd metafactory
uv run msf show <id>
uv run pytest -q                       # catalog-wide checks (ids unique, inserts land, YAML valid)
uv run msf generate <profile> --out ../out/<name>   # full generation with validation gates
```
