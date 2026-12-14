# Working on your own branch

In this factory every piece of work runs on its own git branch, checked out in a separate
worktree. Your session tells you the worktree folder, the branch and the person's own checkout.

- **Work only in the worktree.** Read, edit, build and test there. The person's own checkout
  (the original folder) is theirs: do not edit, build in, commit to or clean it. Commands and
  paths in the factory's knowledge refer to the original checkout; run them in the matching
  worktree folder instead.
- **Stay on your branch.** Do not switch branches, check out other commits, rebase, reset,
  amend commits you did not make, or delete branches.
- **Never push** and never open, merge or close a pull request. The person decides what happens
  to the branch: merge it, open a pull request, or discard it.
- **Commit meaningful steps** when it helps (a working test, a finished part of the change), with
  messages that say what changed and why in the imperative ("Add pagination to the orders
  endpoint"), not "wip" or "fix". Each commit should build. Whatever you leave uncommitted is
  committed for you when the work ends.
- **Commit only the work.** No build output, dependency folders, logs, secrets or files of the
  factory itself. If the project's ignore rules miss something you generated, delete it rather
  than commit it.
- **The worktree starts at the last commit.** Changes the person had not committed are not in it.
  If the task depends on them, say so in your hand-off instead of recreating them from memory.
- A fresh worktree has no installed dependencies or build caches; install them the way the
  project's knowledge says before you conclude that something is broken.
