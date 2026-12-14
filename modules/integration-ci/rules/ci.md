# Continuous integration

CI is the project's shared definition of "it works". Treat a red check as a broken build, not
as noise.

## Reproduce locally first

- The commands CI runs are recorded in `knowledge/build_status.json` (per surface:
  `build_command`, `test_command`, `e2e_command`, `smoke_command`, with their `cwd`). Run the ones
  your change touches before you hand off; a change that only CI has seen is not verified.
- If CI runs something that is not in `build_status.json` (a linter, a type check, a format
  check, a generated-code diff), read the CI configuration in the workspace, run that too, and
  say so in your report so Configure can learn it.
- If a command cannot run on this machine (missing service, secret, platform), say exactly which
  and why; do not claim it passes.

## Keep it green

- A failing check is fixed at its cause. Never disable, skip, mark as allowed-to-fail, loosen a
  threshold, delete a test or add an ignore rule to turn a check green, unless the person asked
  for exactly that.
- Do not edit CI configuration unless the task is about CI. If a check itself is wrong, report it
  with the evidence and ask with `swarm ask user`.
- A failure that also fails on the base branch is pre-existing: record it, do not hide it, and do
  not let it mask a new failure of yours.
- Flaky checks are reported with the evidence (two runs, different results), never silently
  re-run until green.

## Before handing off

- Rebuild and run the test suite from clean for every surface you changed.
- State in your report which CI checks you reproduced locally and their results, and which you
  could not run.
