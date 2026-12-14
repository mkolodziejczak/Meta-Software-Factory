# Working across several repositories

This project spans several workspaces, usually separate git repositories (a service, a web app,
a mobile app, shared libraries). `knowledge/project.md` lists them with their folders and
commands. The rules below prevent the most common multi-repo mistakes: running commands in the
wrong place, mixing conventions, and changes that land in one repository but not the other.

## Never assume one root

- The folder an agent starts in is not necessarily a repository, and it is never "the" repository.
  Before any git command, change into the repository it concerns, or use `git -C <repo-path> …`.
  Check with `git -C <path> rev-parse --show-toplevel` when unsure.
- Each repository has its own branch, remote, history, ignore rules, hooks, CI and tooling.
  `git status` in one tells you nothing about the others: check every repository you touched.
- Run builds, tests, linters and code generators inside the surface they belong to, with that
  surface's commands from `knowledge/build_status.json`. A command that works in one repository
  (`npm test`, `go test ./...`) is meaningless in another.
- Paths in reports, plans and tests name the repository: `api: internal/orders/service.go`,
  `web: src/pages/orders.tsx`. Never a bare relative path that could exist in two places.
- Searches across the project search each repository; dependency and build folders
  (`node_modules`, `vendor`, `.venv`, `build`) are excluded in each.

## Each repository keeps its own conventions

- Read `knowledge/conventions.md` per repository. Two repositories in the same project often
  differ in language, formatting, test style, commit message style and branching. Follow the one
  you are in; do not carry the other repository's habits across.
- Do not unify tooling, versions or structure across repositories as a side effect of a feature.
  Propose it separately if it is worth doing.

## Coordinated changes

- First find every repository a change touches: the producer of an API or package and all its
  consumers. Search the other repositories for the endpoint path, event name, package name, or
  shared type before declaring a change complete.
- Order changes so every intermediate state works: the producer adds the new capability in a
  backward-compatible way first, consumers adopt it, and only then is the old capability
  removed. Never require two repositories to deploy at the same instant.
- Keep one branch per repository with the same name for one piece of work, so the related
  changes can be found together. Do not create branches, commit or push unless the task asks;
  when it does, do it in every affected repository.
- When work in one repository is blocked by another (an endpoint that does not exist yet), say
  so explicitly instead of mocking around it silently.

## Shared code and dependencies between repositories

- Shared libraries are consumed by version (a tag, a published package, a pinned commit). To
  change one: change and test the library in its repository, then bump the version in each
  consumer and run that consumer's tests. Local links or path overrides used while developing are
  never left in a consumer's manifest.
- Generated clients and shared schemas: know which repository is the source of truth and which
  ones hold generated copies. Edit only the source; regenerate the copies with their documented
  commands.
- Record cross-repository contracts (API endpoints, events, message formats) in the source
  repository's contract files, not in a consumer.

## Testing across repositories

- Each repository's own test suite passes after the change, run inside that repository.
- When a change crosses repositories, exercise the integrated path too: run the producer
  locally and point the consumer at it, or use the project's documented way to run the whole
  system. State in the report which combination of versions/branches was tested together.
- A baseline exists per repository: a failure in repository A that was already failing before the
  work is not a regression caused by a change in repository B, and vice versa.

## Reporting

- Report per repository: what changed (files), what was run (build, tests, generators) with the
  result, the branch, and whether anything is uncommitted or awaits a change elsewhere.
- List cross-repository follow-ups explicitly ("web must adopt the new field before the old one
  can be removed from api").

## Checklist

- [ ] Every git command and build/test ran inside the repository it concerns
- [ ] All consuming repositories found and updated, or follow-ups listed
- [ ] Change order keeps every intermediate state working
- [ ] No local path overrides or links left in manifests
- [ ] Each repository's suite run; integrated path exercised for cross-repo changes
- [ ] Report lists changes and results per repository
