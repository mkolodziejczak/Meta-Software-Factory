# Greenfield practices

This project started from an empty workspace. There is no existing code to follow, so the
conventions are being set now, and every early shortcut becomes the pattern everyone copies.

## Decisions are written down

- `knowledge/decisions.md` is the record of every stack and architecture decision: the decision,
  the reason, the alternatives considered, and its source (given, decided by an agent, answered
  by the person). Read it before planning.
- When you make a decision later work depends on (a library, a data model shape, an auth
  approach, a folder convention), add it there in the same change. A decision that lives only
  in a chat or a report is lost.
- Never silently reverse a recorded decision. Mark it superseded, record the new one and why,
  and call it out in your report. Consequential reversals need the person's approval
  (`swarm ask user "…" --kind approval`).
- Prefer boring, widely known technology. Each new framework, language or service is a cost
  for everyone who maintains the project; it needs a reason in the record.

## Walking skeleton first

- Build the thinnest end-to-end path through every surface before any feature is deep: the
  client calls the API, the API reads and writes the database, the result shows on screen, and
  a test proves it. Integration problems surface on day one instead of at the end.
- Then grow features as vertical slices (contract → server → client → tests), each one shippable,
  rather than building all of one layer first.
- Do not build for imagined scale or configurability. Add a layer, abstraction or option when a
  second real use needs it, and record the decision.

## Quality from the first commit

- The build, the formatter, the linter and the test suite run from one documented command each,
  and a CI workflow runs them on every change. Adding CI later means fixing hundreds of
  findings at once; adding it now costs nothing.
- Lint and type-check at the strictest setting the team can sustain, and keep it at zero
  findings. Never disable a rule globally to make one finding go away.
- Every feature arrives with behavioural tests on the real substrate (real router, ephemeral
  database, real browser or emulator for the main journeys). The test substrate is part of the
  product, not an afterthought.
- Dependencies are pinned through the lockfile and added deliberately; check licence and
  maintenance before adding one.

## Establish conventions on purpose

- The skeleton's structure is the convention: follow `knowledge/conventions.md`, and when a
  question comes up it does not answer (where do background jobs live? how are errors mapped?),
  decide once, apply it, and write it into `knowledge/conventions.md`.
- Pick one way to do each thing: one error shape, one logging approach, one state management
  approach, one styling approach, one way to access data. Two ways of doing the same thing in a
  young codebase become five.
- Configuration through environment/config files with a committed example; secrets never in the
  repository, not even "temporarily".

## Contracts and data

- If there is a server with clients, the API contract file and client generation exist from the
  first endpoint and every endpoint goes through them.
- Every schema change is a migration from the start, even while "nothing is in production yet".
  Resetting the database to change a schema hides migration problems until it is too late.
- Seed data for development and tests is scripted and deterministic.

## Scope discipline

- Build what the spec asks for. When the spec is silent on something that blocks you, make the
  smallest reasonable decision, record it as decided, and flag it in the report; do not invent
  features.
- Keep the initial history clean and meaningful. Commit only when the task asks you to.
