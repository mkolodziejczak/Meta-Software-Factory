# Upstream

The kernel is a clean copy (no history) of **Swarm Studio**, taken on 2026-12-14 from:

- repository: `swarmmgmt/swarm-studio` (local)
- commit: `ea76525a6abce99d0940468e3d7407788754757e` (2026-10-27, "Fix for new Claude subagents mechanism 2.1.311")
- **plus** the uncommitted working-tree changes present at copy time in `engine/server/app.py`,
  `engine/server/db.py`, `engine/swarm/slack.py`, `engine/tests/test_providers.py` and
  `engine/tests/test_slack.py` (Slack work; the full suite passed with them: 182 tests).

Only files tracked by git were copied, so personal standing agents, their teams, processes and
recipes, `runs/`, `.env` and build outputs were not.

From here on the kernel evolves independently. Changes made at fork time:

- Non-software example content removed from the library (`teams/trip_planning`, `teams/research`,
  `teams/design_studio`, `teams/product_org`, `agents/example_assistant`). The tests still use
  it, from `engine/tests/fixtures/library/`, which mirrors the library as it was upstream.
- Package renamed `factory-kernel`; CLI available as `factory` (and `swarm`, which agent briefs
  and prompts use).
- Pytest no longer recurses into `tests/fixtures` (the builder gates there are named `test_*.py`).
