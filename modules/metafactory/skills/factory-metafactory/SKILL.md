---
name: factory-metafactory
description: Use the Meta Software Factory from a coding-agent session - list and inspect catalog modules, resolve a profile, generate a factory, upgrade or harvest one.
---

# Metafactory command line

From `metafactory/` in the Meta-Software-Factory repository (or `swarm msf …` inside the
metafactory app):

- `uv run msf catalog` / `uv run msf show <module>`
- `uv run msf resolve <profile.yaml>`: requested, resolved and suggested modules
- `uv run msf generate <profile.yaml> --out <project>/.factory`: generate, build, validate, exclude from git
- `uv run msf list` · `uv run msf validate <factory>`
- `uv run msf upgrade <factory> [--dry-run]` · `uv run msf harvest <factory> [--apply --file <path>]`
- `uv run msf retire <factory>` (deletes it; ask first)

A profile is YAML: `name`, `title`, `description`, `situation` (greenfield|brownfield),
`workspaces: [{id, path, shape, stack: [...]}]`, `workflows`, `gates`, `integrations`, `ux`,
`features`, `extras`, `approvals`, `modules`, `exclude`, `coding_agents: {default, model, allowed}`,
`answers: {<module>: {<question>: value}}`. See docs/MODULES.md for how modules are selected.
