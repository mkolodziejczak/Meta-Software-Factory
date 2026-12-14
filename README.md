# Meta Software Factory

An app that generates software factories. You describe a project in its GUI (shape, stack,
greenfield or brownfield, how you want to work), choose the modules its factory should have, and
it generates a self-contained factory app (its own GUI, agent team, processes, gated pipelines and
project knowledge) that you place into the project and work with. Factories run on Claude Code,
Codex CLI, GitHub Copilot CLI or Pi, and are kept out of the project's git history.

- **Design:** [docs/DESIGN.md](docs/DESIGN.md) · **Writing modules:** [docs/MODULES.md](docs/MODULES.md)
- **Kernel** (engine + studio shared by the metafactory and every factory; forked from Swarm Studio): [kernel/](kernel/README.md)
- **Catalog:** [modules/](modules/) (53 modules: core, shapes, stacks, situations, workflows, quality gates,
  integrations, kernel features, autonomy, UI, extras, metafactory)
- **Generator:** [metafactory/](metafactory/) (`msf`)

## Quick start

Requirements: Python 3.12+ with [uv](https://docs.astral.sh/uv/), Node 18+, git, and at least one
coding-agent CLI on PATH.

```bash
cd metafactory
uv sync --extra dev
uv run msf self                  # generate the metafactory app into ../.metafactory
cd ../.metafactory/engine
uv run factory serve             # http://127.0.0.1:8700 → New factory
```

Or from the command line:

```bash
cd metafactory
uv run msf catalog
uv run msf resolve my-profile.yaml
uv run msf generate my-profile.yaml --out C:\path\to\project\.factory
```

Then, in the generated factory:

```bash
cd C:\path\to\project\.factory\engine
uv run factory serve             # its GUI
uv run factory run configure     # once: learns the project, writes knowledge/
uv run factory interactive claude   # optional: its roles/skills/standards in plain CLI sessions
uv run factory doctor            # privacy and health check
```

Example profiles: `metafactory/tests/fixtures/profiles/`.

## Tests

```bash
cd kernel/engine && uv run pytest -q     # kernel
cd metafactory && uv run pytest -q       # generator, lifecycle, catalog invariants, every fixture profile
```
