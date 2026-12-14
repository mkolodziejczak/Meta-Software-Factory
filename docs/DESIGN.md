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
| Server | `server/app.py` (to be split into routers), `db.py`, `settings.py` |
| Studio | Runs, Run monitor (overview, communication, board, agents, events, cost, artifacts), Launch, Inbox, Teams, Processes, Settings, Chat; Assist panel |
| CLI | `swarm` → renamed `factory` (alias `swarm` kept for prompts and briefs that use it) |

### Moved out into optional modules

| Module | From |
|---|---|
| `slack` | `slack.py`, notify-to-Slack |
| `schedules` | `schedule.py`, scheduled recipes |
| `standing-agents` | `agents_lib.py`, `agent_runner.py`, consult/delegate, journals |
| `backlog` | `backlog.py`, Backlog page |
| `connectors` | `connectors.py`, MCP connector config |

Removed entirely: the non-software example content (trip planning, business office,
opportunities, morning briefing, design studio).

### Added: plugin seams

Swarm Studio is a fixed app today: `App.tsx` holds a static route list and `server/app.py` holds
73 endpoints in one file. The kernel needs places where modules plug in:

| Seam | Mechanism |
|---|---|
| API | A module's `engine/__init__.py` exposes `register(ctx)`; it adds FastAPI routers under `/api/m/<module>/`. `app.py` is split into kernel routers first. |
| CLI | `register(ctx)` may add `factory <subcommand>`s (agentic access parity). |
| Pipeline | Modules contribute step types and gate scripts. |
| Events | Modules subscribe to run events (e.g. tool-summary module listens to tool calls). |
| UI | A module's `ui/index.ts` exports `{routes, nav, slots}`. Slots: `run.tabs`, `run.overview.panels`, `settings.sections`, `home.widgets`, `launch.fields`. The generator writes `studio/src/modules.generated.ts` and builds the studio. |
| Settings | Each module declares its settings schema; the Settings page renders it and the API sets it (parity). |

## 5. Modules

### Layout

```
modules/<id>/
  module.yaml
  agents/            role briefs (markdown, CLI-neutral)
  skills/<name>/     SKILL.md skills for interactive use
  rules/             standards and ground rules (markdown)
  teams/ processes/  kernel YAML (team.yaml, process.yaml)
  harnesses/<id>/    gated pipelines (harness.yaml + gates/*.py)
  engine/            optional Python: register(ctx)
  ui/                optional TypeScript: routes, nav, slots
  templates/         files rendered with the profile's answers (Jinja2)
  tests/             the module's own tests
```

### `module.yaml`

```yaml
id: gate-regression-floor
version: 1.2.0
title: Regression floor
summary: After every implementation step, re-runs the suites and fails on any test that was
  green in the baseline and is red now.
category: quality-gate          # shape | stack | situation | workflow | quality-gate | integration | ux
requires: [baseline]            # other modules
conflicts: []
applies_when: "profile.has_tests"   # shown as a suggestion when true
provides:
  gates: [harnesses/_shared/gates/test_floor.py]
  inserts:                      # extend processes/pipelines provided by other modules
    - into: workflow:*          # any workflow module's pipeline
      after: implement_task
      step: {type: gate, run: test_floor.py, on_fail: retry_previous, max_retries: 2}
questions:
  - id: max_retries
    label: How many times may an implementer retry after a regression?
    kind: int
    default: 2
```

The generator resolves `requires`/`conflicts` and applies `inserts` in a stable order. A
dependency cycle, a conflict, or an insert that matches no step is a generation error, never a
silent skip.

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

```
<project>/.factory/
  factory.yaml        identity, profile (resolved), settings
  factory.lock        kernel version, module ids + versions, hash of every generated file
  changelog.jsonl     append-only: generation, configure, every specialisation
  engine/             kernel + module Python (uv project; `factory` CLI)
  studio/             UI source + prebuilt dist/
  library/            teams/ processes/ harnesses/ recipes/ (resolved from modules)
  skills/ rules/      CLI-neutral content, rendered per CLI on demand
  knowledge/          project.md, explore maps, build_status.json (written by Configure)
  runs/               runtime state, SQLite (never versioned)
  .env                credentials (never versioned)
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
6. **Upgrade**: `factory upgrade` (or the metafactory's Factories page) brings newer kernel and
   module versions in with a 3-way merge between the version it was generated from (`factory.lock`),
   the new version, and the factory's local changes. Conflicts go to you in the Inbox.
7. **Harvest**: `factory harvest` (or the metafactory) diffs the factory against what it was
   generated from, classifies each local change (project-specific / module improvement / kernel
   improvement), and proposes the general ones as changes to the catalog, behind the catalog's
   gates. The retro module feeds this with evidence from past runs.

### Running it

```bash
cd <project>/.factory
uv run factory serve          # GUI on http://127.0.0.1:<port>
uv run factory run spec-to-build --input docs_path=../specs/feature.md
uv run factory interactive claude   # render skills/agents for interactive use (§9)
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

| Content | Claude Code | Codex CLI | Copilot CLI | Pi |
|---|---|---|---|---|
| Roles | `.claude/agents/*.md` | `.codex/agents/*.toml` | `.github/agents/*.agent.md` | `.pi/agents/*.md` |
| Skills | `.claude/skills/` | skills dir | skills dir | via bridge |
| Rules / project knowledge | `CLAUDE.local.md` | `AGENTS.md`* | instructions* | `AGENTS.md`* |

\* Where a CLI has no local-only instructions file, the rendered file is excluded via
`info/exclude`, and only when the project does not already track one. Otherwise the factory
injects its instructions per session instead. The exact paths per CLI are verified against each
CLI's current docs during M2.

## 10. Validation: the metafactory's own gates

Generation fails rather than producing a factory that does not work:

1. Profile schema valid; every module question answered or defaulted.
2. Module resolution: no cycles, no conflicts, every `insert` lands.
3. Every team, process and harness passes `factory check`.
4. Per-CLI render dry-run succeeds for every allowed coding agent.
5. Studio builds with the chosen UI modules (`tsc` + `vite build`).
6. **Boot smoke**: the generated factory starts, `/api/system` answers, and every module's
   routes respond.
7. Optional **fixture run**: a short pipeline against a small sample repo for the chosen stack.
8. Privacy self-test: generating into a scratch git repo leaves `git status` clean.

## 11. The metafactory app

Pages, all on the kernel studio:

| Page | Purpose |
|---|---|
| **New factory** | Wizard: describe the project (or point at a repo to analyse) → suggested modules per category → answer questions → preview of the file tree and pipeline graph → Generate. |
| **Catalog** | All modules with versions, dependencies, what they add; edit a module with Assist. |
| **Factories** | Every generated factory: where it lives, its versions, its changelog, drift against the catalog, and *harvest* / *upgrade* actions. |
| **Kernel** | Kernel version, changelog, tests. |

Its agent team (the videos' Metafactory agent): a lead you talk to, and a **module engineer**
that writes and changes modules and the kernel, behind the same gates as any factory: tests
pass, every catalog module still resolves, fixture generations still boot.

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

## 13. Build order

Everything in this document is in scope; the order below is only the order of construction,
each step leaving the repository green.

| # | Step | Done when |
|---|---|---|
| **1** | Kernel forked | Clean copy of Swarm Studio under `kernel/` (source commit recorded in `kernel/UPSTREAM.md`); example content removed; CLI renamed `factory`; test suite green; `factory serve` boots. |
| **2** | Plugin seams | `app.py` split into routers; module registry for API, CLI, pipeline, events, settings and UI slots; `slack`, `schedules`, `standing-agents`, `backlog`, `connectors` moved out as modules and still pass their tests. |
| **3** | Module format + generator | `module.yaml` schema, resolver, inserts, template rendering, `factory.lock`, privacy setup; `msf generate profile.yaml --out <dir>` with all validation gates of §10. |
| **4** | Catalog | Every module of §12 ported, each with its own tests. |
| **5** | Interactive rendering | `factory interactive <cli>` for all four CLIs, local-only files, privacy gate. |
| **6** | Metafactory GUI | New factory / Catalog / Factories / Kernel pages; metafactory agent team; everything also via `msf` (parity). |
| **7** | Upgrade + harvest | 3-way merge upgrade; harvest classification and proposals; changelog views. |
| **8** | End-to-end on test projects | Factories generated for several fixture profiles (greenfield and brownfield; backend, frontend, mobile, fullstack, multi-repo) boot, configure and complete a task. A real finished project can serve as a brownfield fixture, run on a scratch copy, never in place. |
