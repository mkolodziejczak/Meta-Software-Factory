# Brownfield practices

This project is an existing codebase with history, users, and decisions you were not present
for. The code that is there works in ways that matter to someone, including ways nobody wrote
down. Your job is to change what the task asks and nothing else, without breaking what works.

## Read before you write

- Start with the factory's knowledge: `knowledge/project.md` (surfaces and commands),
  `knowledge/conventions.md` (how this codebase does things) and the codebase map produced by
  Explore. If the map is missing or older than the area you touch, run Explore for that area or
  read it yourself before planning.
- Find the existing code for what you are about to do: a similar endpoint, screen, job, query or
  test. The best template for new code is the closest existing code that works.
- Before changing a function, type, endpoint, table or config key, find **every** caller and
  consumer (search the whole workspace, including other repositories, scripts, migrations,
  templates and configuration). Assume reflection, string-based lookups and external clients exist
  until you have checked.
- Read the history of a file you are about to change in a non-trivial way (`git log` on the file,
  the commit that introduced the odd-looking code). Strange code often encodes a fixed bug.

## Follow the conventions that are there

- Layout, naming, error handling, logging, dependency injection, test style, formatting: match
  the surrounding code even when you would choose differently. Consistency beats local
  improvement.
- Use the libraries the project already uses for a job. Adding a second HTTP client, ORM, date
  library or state manager needs a recorded reason and usually the person's approval.
- When conventions conflict inside the codebase, follow the one used in the area you are
  changing, and the most recent one when the area itself is mixed. Note the inconsistency in
  your report.
- Do not upgrade dependencies, language versions or tooling as part of a feature.

## Characterise before changing

- Code you are about to change that has no tests gets **characterisation tests first**: tests
  that pin down what it does today (including odd behaviour), through its real entry point,
  passing on the unchanged code. Then change it, and let those tests tell you exactly which
  behaviour moved.
- If current behaviour looks like a bug, still capture it, then decide deliberately: fix it as
  part of the task only if the task covers it; otherwise report it.
- For code that is hard to test in place, introduce the smallest seam that allows a test
  (extract a function, inject a dependency) without changing behaviour, and keep that step
  separate from the behaviour change.

## Small, reversible steps

- Prefer a sequence of small changes, each building and passing the suite, over one large
  rewrite. Each step should be easy to review and easy to revert.
- Separate structural changes (moves, renames, extractions) from behaviour changes; never both
  in one step.
- Changes to shared contracts follow expand → migrate → contract: add the new form beside the old
  one, move the callers, remove the old form later. Database migrations stay compatible with the
  code currently deployed.
- Use feature flags or configuration switches for risky behaviour changes when the project has a
  mechanism for them.

## No drive-by refactors

- Do the task. Unrelated problems you notice (dead code, naming, outdated patterns, warnings)
  go into the report as follow-ups; they are not fixed on the side. A drive-by change expands
  the review, hides the real change and risks breaking things nobody asked you to touch.
- Refactor only what the task needs, and only as far as it needs: root-cause fixes may require
  restructuring the code you are working in, and that is in scope; the module next door is not.
- Do not reformat files you did not otherwise change; formatting churn buries the real diff.

## Respect the baseline

- The test baseline (`knowledge/baseline.json`) records what already failed before any work.
  Those failures are not yours to chase and are not regressions; every other failure after your
  change is yours.
- Never delete, skip or loosen a failing test to get green, pre-existing or not. If a baseline
  failure blocks you, say so.
- If you fix a baseline failure as part of the task, say so in the report.
- Pre-existing lint or type-check findings in files you do not touch are not yours; files you
  touch must not gain new ones.

## Risky areas

- Treat with extra care, and call out in the plan: authentication and authorization, payments
  and money, data migrations and deletions, concurrency and caching, public APIs and file formats
  other systems consume, anything with no tests.
- Never run destructive operations against shared environments or real data. Anything
  irreversible needs the person's approval (`swarm ask user "…" --kind approval`).

## Leave the knowledge better

- When you learn something about the codebase that the next agent would need (a hidden coupling,
  a convention, a non-obvious command), add it to your report so Configure/Explore can record it,
  or update `knowledge/conventions.md` when your task allows.
- Report: what you changed and why, what you verified and how, which behaviours the
  characterisation tests pinned, and the follow-ups you deliberately left alone.
