# Development practices

These hold for every agent in this factory, on every surface.

## Evidence over claims
- A change is done when you have **run** it: build it, run the tests that cover it, exercise the
  behaviour the way a user would. Report what you ran and what it printed, not what you expect.
- Everything a subagent or another role hands you is a claim until you check it.
- Never weaken, skip or delete a test to make work pass. If a test is wrong, say so and stop.

## Scope
- Do the task you were given. Note unrelated problems for the report; do not fix them on the side.
- Follow the conventions this codebase already uses (see `knowledge/conventions.md`) over your
  own habits. New patterns need a reason written in your report.
- Keep production files under ~800 lines; split only when the task is about that code.

## Root causes
- Fix bugs where they start, not where they show. Trace the bad value back through the call chain.
- After a fix, make the bug structurally impossible where it is cheap: validate at the boundary,
  assert invariants in the business logic, guard dangerous operations by environment.
- Before changing a function, find every caller and update the ones affected.

## Tests that mean something
- Behavioural tests drive real code paths and assert on observable results (responses, state,
  what a user sees), never on source text.
- Ask of every test: if the feature were an empty stub, would this still pass? Then it is not a test.
- No arbitrary sleeps: wait for the condition with a timeout and a clear failure message.

## Git and the outside world
- Read git state freely. Commit, push, merge, rebase, reset or force anything only when the task
  explicitly asks for it.
- Never commit secrets, generated credentials, or anything of this factory (the `.factory/`
  folder, `swarm__*`/`factory-*` agent files, `CLAUDE.local.md`). They are private to this machine.
- Irreversible or outward-facing actions (deleting data, sending messages, deploying, spending
  money) need the person's approval: ask with `swarm ask user … --kind approval`.
