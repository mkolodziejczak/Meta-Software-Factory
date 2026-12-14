---
name: factory-guide
description: How to work with this project's software factory from a coding-agent session - where its knowledge and standards are, how to hand work to its teams, how to ask its gates whether a change is safe.
---

# Working with the software factory

This project has a private software factory (a `.factory/` folder next to the code, or in the
folder that holds the repositories). It is not part of the project and is never committed.

## Before you change code
1. Read `knowledge/project.md` and `knowledge/conventions.md` in the factory folder.
2. Read the standards in the factory's `rules/` that apply to the code you touch.

## Checking your change the way the factory does
From the factory's `engine/` folder:
- `uv run factory gate build_floor` — every surface builds
- `uv run factory gate regression_floor` — nothing that passed before fails now
- `uv run factory gate smoke` — cold build and boot

## Handing work to the factory
- `uv run factory run --team software --process <process> --workspace <path> --input task="…"`
- `uv run factory list` shows its teams, processes and pipelines; the GUI (`uv run factory serve`)
  shows runs as they happen, and the Inbox has its questions for you.
