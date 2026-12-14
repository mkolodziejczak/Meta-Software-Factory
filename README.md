# Meta Software Factory

An app that generates software factories. You describe a project in its GUI (shape, stack,
greenfield or brownfield, how you want to work), choose the modules the factory should have, and
it generates a self-contained factory app — its own GUI and agent team — that you place into the
project and work with. Factories run on Claude Code, Codex CLI, GitHub Copilot CLI or Pi, and are
kept out of the project's git history.

- Design: [docs/DESIGN.md](docs/DESIGN.md)
- Kernel (engine + studio shared by the metafactory and every factory): [kernel/](kernel/README.md)

Status: building — step 1 of the build order (kernel forked) is done.
