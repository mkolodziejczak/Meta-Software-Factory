# Meta Software Factory

An app that generates software factories. You describe a project in its GUI (shape, stack,
greenfield or brownfield, how you want to work), choose the modules its factory should have, and
it generates a self-contained factory app (its own GUI, agent team, workflows, gated pipelines and
project knowledge) that you place into the project and work with. Factories run on Claude Code,
Codex CLI, GitHub Copilot CLI or Pi, and are kept out of the project's git history.

- **Design:** [docs/DESIGN.md](docs/DESIGN.md) · **Writing modules:** [docs/MODULES.md](docs/MODULES.md) · **UI:** [docs/UI.md](docs/UI.md)
- **Kernel** (engine + studio shared by the metafactory and every factory; forked from Swarm Studio): [kernel/](kernel/README.md)
- **Catalog:** [modules/](modules/) (61 modules: core, shapes, stacks, situations, workflows, quality gates,
  integrations, kernel features, autonomy, app views, extras, metafactory)
- **Presets:** [metafactory/presets/](metafactory/presets/) (8 starting profiles: web app, backend service,
  CLI tool, library/SDK, mobile with backend, full-stack product, greenfield prototype, brownfield maintenance)
- **Generator:** [metafactory/](metafactory/) (`msf`)

## The two apps

**The metafactory** (this repository's own app):

- **Factories:** every generated factory, with its runs, spend, health and how far behind the catalog it is.
- **A factory's page:**
  - upgrade it;
  - change its modules;
  - harvest its local improvements back into the catalog;
  - validate it;
  - retire it.
- **New factory:** a guided flow from a project folder or a preset, with a live preview of the
  workflows, roles and checks your choices produce.
- **Catalog:** browse and edit modules, or create a new one.
- **Presets, Harvest and Kernel** pages.

**A factory** (one per project):

- **Board and Team work:** start work, follow runs step by step, review changes.
- **Inbox:** questions and approvals from the agents.
- **Ask the team:** ask the agents something directly.
- **Schedules.**
- **Insight:** activity, spend and budgets, agent observability.
- **Configuration:** teams, workflows, rules, knowledge and settings.

The modules you choose decide which of these pages a factory has.

## Quick start

Requirements:

- Python 3.12+ with [uv](https://docs.astral.sh/uv/)
- Node 20.19+ or 22.12+
- git
- at least one coding-agent CLI on PATH

```bash
cd metafactory
uv sync --extra dev
uv run msf self                  # generate the metafactory app into ../.metafactory
cd ../.metafactory/engine
uv run factory serve             # http://127.0.0.1:8700, then New factory
```

Or from the command line:

```bash
cd metafactory
uv run msf catalog                                   # the modules
uv run msf resolve presets/web-app.yaml              # which modules a profile gets, and suggestions
uv run msf generate my-profile.yaml --out /path/to/project/.factory
```

Then, in the generated factory:

```bash
cd /path/to/project/.factory/engine
uv run factory serve                # its app
uv run factory run configure        # once: learns the project, writes knowledge/
uv run factory run --team software --process tdd --input task="..."
uv run factory interactive claude   # optional: its roles, skills and standards in plain CLI sessions
uv run factory doctor               # privacy and health check
```

## Keeping factories current

Each factory has its own git history (`upstream` is what the metafactory generated, `main` is
what you use). These commands run from `metafactory/`, from inside a factory as `factory <command>`,
or from the factory's page in the metafactory app:

```bash
uv run msf upgrade  <factory>                        # newer kernel and modules, local changes kept (3-way merge)
uv run msf change   <factory> --add <module> --remove <module> [--dry-run]
uv run msf harvest  <factory> [--apply]              # local improvements mapped back to the catalog
uv run msf validate <factory>                        # re-run the validation checks
```

## Adding a module

Modules are plug-in: a folder in `modules/` that follows [docs/MODULES.md](docs/MODULES.md) is
found automatically by the catalog, New factory and the preview. Start from a working skeleton:

```bash
cd metafactory
uv run msf new-module release-notes --category workflow --part rules --part process --part gate
```

or use **New module** on the Catalog page, or the metafactory team's New module workflow (an
agent designs, writes and verifies it). Existing factories pick a new module up with `change --add`.

## Tests

```bash
cd kernel/engine && uv run --extra dev pytest -q   # kernel
cd metafactory && uv run --extra dev pytest -q     # generator, lifecycle, catalog invariants, presets, every fixture profile
```
