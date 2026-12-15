# Meta Software Factory — Design

Status: **draft for review** · 2026-12-14

## 1. What we are building

**The metafactory** is an app with a GUI. In it you describe a project (backend, mobile,
frontend, fullstack; greenfield or brownfield; its stack; how you want to work), pick the modules
the factory should have, and press *Generate*. The output is a **software factory**: a complete,
self-contained app with its own GUI and agent team, made for that one project.

**A software factory** is placed into a project's folder and serves only that project. You give it
work (a spec, an issue, a bug); its agent team plans, tests, builds, reviews and reports, running
on Claude Code, Codex CLI, Copilot CLI or Pi. It stops only when it needs you, so you are *near*
the loop, not in it.

Both apps are built on one **kernel**, a fork of Swarm Studio specialised for software work. As
the videos put it, even the metafactory starts as an empty factory.

### Principles

1. **Composition, not levels.** A factory is a kernel plus the modules a project needs. A
   brownfield Go + Flutter factory and a greenfield React factory differ in their modules, not in
   a "level".
2. **Liquid software.** A factory ships its own source. You and its agents may change it for the
   project it serves. `factory.lock` records where it came from, so improvements flow back to
   the metafactory (*harvest*) and catalog improvements flow out to factories (*upgrade*).
3. **Gates over prose.** What protects quality is deterministic checks between agent steps (the
   build compiles, nothing *new* broke against the baseline, the coverage ledger is honest).
   Earlier Builder-Harness experiments showed this is what turns hollow builds into sound ones.
4. **Every CLI, same behaviour.** Anything a factory does works on Claude Code, Codex CLI,
   Copilot CLI and Pi, through the kernel's provider layer (inherited from Swarm Studio).
5. **Private by default.** A factory sits in the project's folder but is never part of the
   project's history and never visible to the customer (§8).
6. **Universal.** Nothing in the kernel or the catalog is shaped around one project. Projects
   differ only by profile and modules; a test project is a fixture, never a design input.
7. **Agentic access parity.** Everything the GUI can do, an agent can do through the `factory`
   CLI and the API.

## 2. Vocabulary

| Term | Meaning |
|---|---|
| **Kernel** | The engine (Python) + studio (React) both apps are built on. Forked from Swarm Studio. |
| **Module** | A unit of capability: agents, skills, rules, processes, pipelines, gates, and optionally engine code and UI pages. Versioned. |
| **Profile** | The description of a project (`profile.yaml`) that a factory is generated from. |
| **Factory** | A generated app: kernel + resolved modules + the profile's answers, placed into a project. |
| **Generate** | Metafactory → factory folder. Deterministic: same profile + same versions → same output. |
| **Configure** | First run inside the project: an agent job discovers build/test commands, structure and conventions and writes the factory's project knowledge. |
| **Specialize** | Ongoing changes to one factory for its project, by you or its agents, recorded in its change log. |
| **Harvest** | Turning a factory's local improvement back into a module or kernel change in the metafactory. |
| **Upgrade** | Pulling newer module and kernel versions into an existing factory with a 3-way merge. |

## 3. Architecture

```
┌──────────────────────── Meta-Software-Factory repo ────────────────────────┐
│                                                                             │
│  kernel/            engine (Python, uv) + studio (React, Vite)              │
│     │               runs, board, inbox, ask-user, gates, cost, 4 CLIs       │
│     │               + plugin seams (API routers, CLI cmds, UI routes/slots)│
│     │                                                                       │
│  modules/<id>/      module.yaml + content + optional engine/ui code         │
│     │                                                                       │
│  metafactory/       the metafactory's own module(s): catalog, profile       │
│     │               wizard, generator, factory registry                     │
│     ▼                                                                       │
│  metafactory app  = kernel + metafactory modules    (you run this)          │
│                                                                             │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │  generate(profile)
                                ▼
        <project>/.factory/   = kernel + chosen modules + answers   (gitignored)
                                │  factory serve
                                ▼
                     factory GUI for that project; agents work in the project
```

The metafactory app and every factory share the kernel, so a kernel improvement made for one
can benefit all of them.

## 4. The kernel (fork of Swarm Studio)

Swarm Studio already has most of what a factory needs. The fork is a clean copy (no
history); `kernel/UPSTREAM.md` records the Swarm Studio commit it was taken from.

### Kept as kernel core

| Area | Swarm Studio code |
|---|---|
| Spec and execution | `spec.py`, `runner.py`, `state.py`, `events.py`, `expr.py`, `steps/`, `registry.py` |
| Teams × processes | `org.py`, `playbook.py`, `prompt.py` |
| Coordination | `board.py`, `mail.py` (board + channels), `questions.py` (ask user), `continuity.py` |
| Providers (multi-CLI) | `providers/*` incl. `team_files.py` (native subagent files per CLI), `rate_limit.py` |
| Isolation | `worktree.py` |
| Server | `server/app.py`, `db.py`, `settings.py` |
| Studio | Runs, Run monitor (overview, communication, board, agents, events, cost, artifacts), Launch, Inbox, Teams, Processes, Settings, Chat; Assist panel |
| CLI | `swarm` → renamed `factory` (alias `swarm` kept for prompts and briefs that use it) |

### Kernel features switched on by modules

Slack, schedules, standing agents, the backlog and connectors are woven through the runner
(journals, consults, delivery, due-date lines), so extracting their code would mean rewriting
the parts of the kernel that make them reliable. They stay in the kernel as **features** that a
factory switches on through `factory.yaml` `features:`, which the modules `feature-standing-agents`,
`feature-backlog`, `feature-schedules`, `feature-connectors`, `integration-slack` (and `core`: `chat`,
`recipes`) list in `kernel_features`. A switched-off feature has no navigation entry, no
scheduler tick, no Slack connection.

Removed entirely: the non-software example content (trip planning, business office,
opportunities, morning briefing, design studio). The kernel ships no library of its own; the
software team, the processes and the builder pipeline moved into modules (`core`,
`workflow-tdd`, `workflow-implement-first`, `workflow-spec-to-build`). The kernel's tests use a
fixture library.

### Added: plugin seams

Implemented in `kernel/engine/swarm/factory.py` (factory.yaml, features, workspaces, standards),
`kernel/engine/swarm/modules.py` (module loader and `ModuleContext`) and
`kernel/studio/src/modules/` (studio registry):

| Seam | Mechanism |
|---|---|
| API | A module's `engine/__init__.py` exposes `register(ctx)`; `ctx.add_router` mounts under `/api/m/<module>/`. |
| CLI | `ctx.add_command` adds `factory <subcommand>` (also `swarm <subcommand>` inside agent sessions): agentic access parity. |
| Events | `ctx.on_event` sees every engine event, from server-run, CLI-run and ingested runs. |
| Prompts | `ctx.add_prompt_section`; plus every session is pointed at the factory's `rules/` and `knowledge/`. |
| Process checks | A prose process step's `check:` lists gate scripts run after it (failure retries the step's owner). |
| Settings | `ctx.set_settings` declares a schema; the Settings page renders it, `/api/modules/<id>/settings` sets it. |
| UI | `ui/index.tsx` default-exports a `StudioModule`: `routes`, `nav`, `runTabs`, `runPanels`, `settingsSections`, `homeWidgets`, `shell`. The generator writes `studio/src/modules.generated.ts` and builds the studio. |

## 5. Modules

The full contract (folders, `module.yaml`, inserts, questions and templates, engine and UI
code, the step-id convention) is [MODULES.md](MODULES.md). In short: a module folder holds
library content (`teams/ processes/ harnesses/ recipes/ agents/`), `rules/`, `skills/`, `gates/`,
`knowledge/` seeds, Jinja2 `templates/`, and optional `engine/` and `ui/` code; `module.yaml`
declares category, `requires`/`conflicts`, `suggest_when`, `kernel_features`, `inserts`,
`questions` and `python_dependencies`. Resolution follows `requires` transitively; a conflict,
a cycle, a clash of two modules providing the same file, or a targeted insert that lands nowhere
is a generation error, never a silent skip.

### Categories (the axes of the metafactory wizard)

| Category | Examples |
|---|---|
| shape | `backend`, `frontend`, `mobile`, `fullstack`, `multi-repo` |
| stack | `go`, `python`, `typescript`, `react`, `flutter` |
| situation | `greenfield` (scaffold, stack decisions), `brownfield` (explore, baseline, follow conventions) |
| workflow | `spec-to-build`, `issue-sdlc`, `tdd`, `implement-first`, `quick-fix` |
| quality-gate | `build-floor`, `baseline`, `regression-floor`, `coverage-ledger`, `web-e2e`, `mobile-widget-tests`, `cold-smoke` |
| integration | `github`, `slack`, `ci` |
| ux | `tool-summaries`, `themes`, `hotkeys` (Level-2 features from the videos) |
| autonomy | `approvals`: where the factory must stop for you (plan, before merge, spend over $X) |

## 6. The profile

The single input to generation. Filled in by the wizard, by an agent reading a description or a
repository, or by hand.

```yaml
# profile.yaml — example: a brownfield web product with an API and a SPA in two repositories
name: acme-portal
description: Customer portal. Python API + React single-page app.
situation: brownfield            # greenfield | brownfield
workspaces:                      # one or more; each is a folder (usually its own git repo)
  - id: api
    path: ../acme-api            # relative to where the factory lives
    shape: backend
    stack: [python]
  - id: web
    path: ../acme-web
    shape: frontend
    stack: [typescript, react]
workflows: [spec-to-build, issue-sdlc]
gates: [build-floor, baseline, regression-floor, coverage-ledger, web-e2e, cold-smoke]
integrations: [github]
ux: [tool-summaries]
approvals: [plan, before-merge]
interactive: true                # render skills/agents for plain CLI sessions too
coding_agents:
  default: claude
  allowed: [claude, codex, copilot, pi]
budget:
  per_run_usd: null              # subscription_only stays on by default
answers:                         # module questions, keyed by module id
  gate-regression-floor: {max_retries: 2}
```

## 7. A generated factory

### Layout

A factory is laid out like the kernel, so the engine finds everything relative to itself:

```
<project>/.factory/
  factory.yaml        identity, workspaces, modules, features, settings, answers, metafactory link
  factory.lock        kernel version+hash, module versions+hashes, every file's sha256 and origin
  changelog.jsonl     append-only: upgrades, harvests
  .git/               the factory's OWN repository: branch upstream = as generated, main = as used
  engine/             kernel Python (uv project; `factory` CLI) and its tests
  studio/             UI source (+ module UIs under src/modules/) and prebuilt dist/
  teams/ processes/ harnesses/ recipes/ agents/   the library, assembled from modules
  modules/<id>/       module.yaml and engine code of each module
  rules/ skills/ gates/   standards, interactive skills, gate scripts
  knowledge/          project.md, conventions.md, build_status.json, baseline.json (Configure)
  runs/               runtime state, SQLite (never versioned)
```

### Lifecycle

1. **Generate** (metafactory): resolve modules, render templates with answers, build the studio
   with the chosen UI modules, validate (§10), write the folder, record it in the metafactory's
   registry. Generating straight into a target folder also writes the `info/exclude` entries (§8).
2. **Place**: the folder goes into the project (single repository) or into a parent folder that
   holds several repositories, which it lists as workspaces. Both are first-class.
3. **Configure** (first run, inside the factory): an agent job builds every workspace, finds the
   real test commands, records the baseline, maps structure and conventions, and writes
   `knowledge/`. You approve the result in the Inbox.
4. **Work**: give it specs and issues from its GUI, or use its skills interactively in your CLI.
5. **Specialize**: change the factory for this project (by hand, or via Assist: "add a step that
   regenerates the OpenAPI client after backend changes"). Every change is a changelog entry.
6. **Upgrade**: `factory upgrade` (or the metafactory's Factories page) regenerates the factory's
   profile from the current kernel and catalog onto its `upstream` branch and merges that into
   `main`: git's three-way merge keeps local changes and brings in new ones. Real conflicts are
   reported and the merge undone; re-run preferring `local` or `upstream`, or merge by hand.
   The studio is rebuilt and the engine environment synced when they changed.
7. **Change modules**: `factory change --add X --remove Y` (or **Change modules** on the factory's
   page in the metafactory, with the same picker, questions and live preview as New factory)
   edits the profile in `factory.lock` the way the choice would have been made at generation
   (a selector field, an explicit module, or an `exclude` for one the project's shape or stack
   pulled in), resolves it (dependencies come along or go), and then works exactly like upgrade:
   regenerate onto `upstream`, three-way merge into `main`. Local changes stay; a removed module's
   files go unless the factory changed them, which is reported as a conflict (keep local or take
   the catalog's). `--dry-run` shows the plan: modules in and out, features switched, questions
   that still need answers.
8. **Harvest**: `factory harvest` (or the metafactory) lists `upstream..main`, traces each file
   through `factory.lock` to its origin (kernel file, module file, template, generated, new),
   and classifies it. Project knowledge never leaves the factory. Chosen kernel/module changes are
   applied to the catalog on a new branch in a separate worktree (three-way merged against the
   catalog's current file, module versions bumped), for review and tests before merging. The
   `harvest_review` process of the metafactory team does the judgement part; the retro module
   supplies evidence from past runs.

### Running it

```bash
cd <project>/.factory
uv run factory serve          # GUI on http://127.0.0.1:<port>
uv run factory run configure        # once: learn the project
uv run factory run spec_to_build --input docs_path=../specs/feature.md
uv run factory run --team software --process tdd --input task="…"
uv run factory interactive claude   # render roles/skills/standards for plain CLI sessions (§9)
uv run factory gate regression_floor   # any gate, by hand
uv run factory doctor [--fix] [--install-hook]
uv run factory upgrade | harvest | change --add <module> --remove <module>
```

Requirements on the machine: Python 3.12+ with uv, and at least one coding-agent CLI. Node is
only needed to rebuild the studio after changing its source.

## 8. Privacy: keeping factories out of project repositories

A factory must never reach a customer, not even as a `.gitignore` line that hints at it.

- The factory folder is excluded through **`.git/info/exclude`** of every workspace repository
  it serves. That file is local to the clone and never committed or pushed.
- Files a CLI must find inside the workspace (subagent definitions under `.claude/agents/`,
  `.codex/agents/`, `.github/agents/`, `.pi/agents/`) are written only for the length of a
  session and removed afterwards, as Swarm Studio already does. Their paths are also added to
  `info/exclude`, so an interrupted session cannot leave them staged.
- For interactive use, the factory prefers the CLIs' local-only files where they exist (e.g.
  `CLAUDE.local.md`, `.claude/settings.local.json`) and never edits files the project tracks
  (an existing `CLAUDE.md` or `AGENTS.md` stays untouched).
- A **privacy gate** runs before every commit the factory makes: `git status --porcelain` and
  the staged diff must contain no factory path, no factory marker and no rendered agent file.
  Failure blocks the commit.
- `factory doctor` re-checks all of the above on demand.

## 9. Multi-CLI

Execution runs through the kernel's provider layer: the same team and process run on Claude
Code, Codex CLI, Copilot CLI or Pi, with the same tool limits, write confinement, ask-user
behaviour and limit handling (see Swarm Studio's `docs/coding-agents.md`). Chosen per factory,
per team or per role in Settings.

Interactive use renders the factory's CLI-neutral content into each CLI's native places:

`factory interactive <claude|codex|copilot|pi|all>` (kernel `swarm/interactive.py`) writes, in
every workspace, only `factory-*`-prefixed or local-only files, all excluded through
`info/exclude`; `--clean` removes them (a manifest records what was written):

| Content | Claude Code | Codex CLI | Copilot CLI | Pi |
|---|---|---|---|---|
| Roles (not the lead: you are the lead) | `.claude/agents/factory-*.md` | `.codex/agents/factory-*.toml` | `.github/agents/factory-*.agent.md` | `.pi/prompts/factory-*.md` (as `/factory-…`) |
| Skills | `.claude/skills/factory-*/` | `.agents/skills/factory-*/` | `.agents/skills/factory-*/` | `.agents/skills/factory-*/` |
| Standards + knowledge pointers | `CLAUDE.local.md` | `AGENTS.override.md` (carries the project's own `AGENTS.md` first, since Codex reads the override instead) | `.github/instructions/factory.instructions.md` | `AGENTS.md` only when the project has none; otherwise the skills carry it |

Files a project already owns (`CLAUDE.local.md`, `AGENTS.override.md` without the factory's
marker, a tracked `AGENTS.md`) are never overwritten.

## 10. Validation: the metafactory's own gates

Generation fails rather than producing a factory that does not work:

1. Profile schema valid; every module question answered or defaulted.
2. Module resolution: no cycles, no conflicts, every `insert` lands.
3. Every team, process, harness and recipe validates in the factory's own engine; gates compile.
4. Per-CLI render dry-run succeeds for every allowed coding agent.
5. Studio builds with the chosen UI modules (`tsc` + `vite build`).
6. **Boot smoke**: the generated factory starts, `/api/system` answers, and every module's
   routes respond.
7. Privacy self-test: a factory and every interactive file placed in a scratch git repository
   leave `git status` clean.

Implemented in `metafactory/msf/validate.py`; `msf validate <factory>` re-runs them. End-to-end runs
with a real coding agent on sample projects are the job of the test projects (build order step 8).

## 10a. The user interface

Two dedicated apps on one design system ("Calm line": calm light/dark dashboard, the work line as
its signature element), described in [UI.md](UI.md). The **factory app**: Home, Work (list, new
work, the run page with steps, checks, code changes, conversation, agents), Inbox, Ask the team,
Activity, Quality, Spend (with enforced budgets), Schedules, Project (what the factory knows) and
Factory (workflows, roles, rules, coding agents, modules, privacy, settings). The **metafactory
app**: Factories (portfolio), a factory's page (upgrade, harvest, validate, retire), New factory
with a live preview, Catalog, Presets, Harvest, Kernel. Swarm Studio's original pages were removed.

## 11. The metafactory app

Pages, all on the kernel studio:

| Page | Purpose |
|---|---|
| **New factory** | Wizard: project folder (Detect reads its manifests) and workspaces → modules by category (required ones locked, suggested ones pre-ticked, conflicts shown live) → module questions → coding agents → review the profile YAML → Generate (live log and gate results). Profiles can be saved. |
| **Catalog** | Every module with version, category, folders; a module's files, editable in place. |
| **Factories** | Every generated factory: versions, drift against the catalog, Validate, Upgrade, Harvest (per-file diff, origin, target; apply chosen files to a catalog branch), Retire. |
| **Kernel** | Kernel version, content hash, upstream record. |

The metafactory is itself generated: `msf self` builds it from `metafactory/profile.yaml`
(kind `metafactory`: the `metafactory` module + core + UX modules) into `.metafactory/`. Its
agent team (`metafactory_team`): the **Metafactory lead** you talk to, a **module engineer**, a
**kernel engineer** and a **factory owner**, with processes *New module*, *Harvest a factory* and
*Upgrade factories*. Everything the pages do is also `factory msf …` for agents.

## 12. Where the first modules come from

| Module | Source |
|---|---|
| `situation/brownfield` | AIFramework explore ADW (scan → partition → analyze → synthesize, freshness SHAs); Builder setup agent; AIFramework `/install` detection |
| `situation/greenfield` | Builder scaffold agent + `detect_greenfield` gate |
| `stack/go`, `python`, `typescript`, `react` | AIFramework `rules/standards-*.md` |
| `stack/flutter` | Builder `mobile_test_designer`; new standards file |
| `workflow/spec-to-build` | Swarm Studio `harnesses/builder` (gated pipeline) + AIFramework `agents/builder` |
| `workflow/issue-sdlc` | AIFramework SDLC ADW: council planning (3 scouts + plan), build, test, review, document |
| `workflow/tdd`, `implement-first` | Swarm Studio processes + software team |
| `gate/*` | Builder gates: `build_floor`, `baseline`, `test_floor`, `coverage_check`, `derive_tasks`, `smoke` |
| `integration/github` | AIFramework `github-integration` skill |
| `integration/slack` | Swarm Studio `slack.py` |
| `ux/tool-summaries` | new (cheap model summarises tool calls; videos' Level 2) |

| `workflow/retro` | AIFramework retro ADW: KPIs and failure patterns from past runs; evidence for *harvest* |
| `workflow/explore` (standalone) | AIFramework explore ADW modes: security, migration, architecture |
| `extra/deliberation` | AIFramework deliberation council (architecture and go/no-go decisions) |
| `extra/design-landing` | AIFramework design ADW (deck → landing pages with brand/a11y validation) |
| `ux/themes`, `ux/hotkeys` | new (videos' Level 2: customisable UI, all settable by agents too) |
| `standing-agents`, `backlog`, `schedules`, `connectors` | Swarm Studio, moved out of the core |

## 13. Build order and status

Everything in this document is in scope. All eight steps are built; the column says how each
was verified.

| # | Step | Status |
|---|---|---|
| **1** | Kernel forked | Done. `kernel/` (clean copy, `UPSTREAM.md`), example content in test fixtures, CLI `factory`. |
| **2** | Plugin seams | Done. factory.yaml, module loader (API, CLI, events, prompts, settings), step checks, studio registry; kernel features as switches (§4). |
| **3** | Module format + generator | Done. `msf` resolve/assemble/inserts/templates/lock/studio build/validation/privacy. |
| **4** | Catalog | Done. 53 modules; catalog-wide invariant tests (ids, YAML, universality, inserts). |
| **5** | Interactive rendering | Done. `factory interactive` for all four CLIs, `doctor`, `gate`, privacy hook. |
| **6** | Metafactory GUI | Done. `msf self`; wizard, catalog, factories, kernel pages; team and processes; `factory msf`. API exercised end to end. |
| **7** | Upgrade + harvest | Done. Tested: three-way merge keeping local changes, conflict report and resolution, harvest mapping and worktree apply. |
| **8** | End to end | Five fixture profiles (greenfield/brownfield; backend, frontend, mobile, fullstack, multi-repo, everything) generate and pass every validation gate. A factory placed in a sample brownfield repository passed `doctor` and ran, with live coding agents: **Configure** (knowledge installed by its gates), the **TDD process** with the Software Team (every step check passed; result verified independently), **Explore** (codebase map installed), and the fixture task on **Codex**. Interactive rendering was checked in a live Claude Code session; a stale factory was **upgraded** keeping its local change. |

Not yet exercised with a live agent: the Spec-to-build, Retro, Deliberation and Design pipelines
and the Issue SDLC process (their gates are tested with fake contexts; their YAML validates and
composes), and Copilot CLI and Pi as the executing agent (the kernel's provider layer is inherited
from Swarm Studio, where each was tested).
