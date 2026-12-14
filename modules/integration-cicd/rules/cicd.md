# CI/CD

CI is the project's shared verdict on a commit, and a deployment reaches real users. Both are
treated with care, and both are visible to the person through the factory (`swarm ci status`).

## Keep CI green

- A red pipeline on the default branch is the most urgent problem in the project. Say so in your
  report when you see one, even if your task is about something else.
- Never skip, disable, weaken or delete a check to get green: no `continue-on-error`,
  `allow_failure`, `if: false`, commented-out jobs, raised thresholds, `skip`/`xfail` markers or
  deleted tests, unless the person asked for exactly that. Fix the cause.
- Do not change the CI configuration unless the task is about CI. A wrong check is reported to
  the person with the evidence (`swarm ask user "…"`), not quietly edited.

## Read the logs before guessing

- Before you change anything for a red pipeline, read the failing job's log
  (`swarm ci logs <run url or id>`, or `gh run view <id> --log-failed` /
  the job trace on GitLab). Quote the line that fails in your notes.
- Reproduce the failure locally with the project's commands (`knowledge/build_status.json`) or
  the exact command the job runs. A fix that was never seen failing and then passing locally is
  a guess.
- A failure that cannot happen locally (a secret, a service, the CI image, a flaky network) is
  named as such, with the evidence, and not "fixed" by changing the test.
- Flaky jobs are reported with the evidence (the same commit red, then green), never re-run
  until green and called fixed.

## Pushing

- Push only when the task says so or after the person approved it with
  `swarm ask user "<branch, commits, what they fix, how it was verified>" --kind approval`.
  Never force-push and never rewrite pushed history. A push to the default branch needs that
  approval to name the default branch.

## Deploying

- Nothing is deployed, released or migrated without the person's approval for that
  environment, asked with `swarm ask user "…" --kind approval` and showing what will ship (the
  commits since the last deployment), where, how it is checked and how it is undone.
- Deploy only with the deploy pipeline or the commands the person set up; never improvise a
  deployment by hand.
- A failed smoke check after a deployment is an incident: roll back (or say clearly that nobody
  can), then report what happened. Never call an unverified deployment successful.
