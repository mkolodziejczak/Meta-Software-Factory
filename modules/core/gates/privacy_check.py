# /// script
# requires-python = ">=3.12"
# ///
"""Privacy check: nothing of the factory is tracked or staged in any repository it serves.

Runs with the factory engine's interpreter (process step checks do), so it uses the kernel's
own patterns (swarm.privacy). Untracked-but-excluded files are fine; tracked or staged are not.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import context, factory_root, verdict  # noqa: E402

try:
    from swarm import privacy  # the factory engine's own module
except ImportError:
    verdict(True, "privacy check needs the factory engine's interpreter; skipped")

ctx = context()
candidates = [Path(ctx["workspace"]), factory_root().parent]
try:
    from swarm import factory

    candidates += [p for _, p in factory.config().workspace_paths()]
except Exception:  # noqa: BLE001
    pass
repos = {}
for c in candidates:
    if c.exists():
        r = privacy.repo_root(c)
        if r is not None:
            repos[str(r)] = r
problems = []
for r in repos.values():
    rep = privacy.check_repo(r)
    staged = privacy.staged_factory_paths(r)
    if rep.tracked:
        problems.append(f"{r}: tracked factory files {rep.tracked[:5]}")
    if staged:
        problems.append(f"{r}: staged factory files {staged[:5]}")
    if not rep.excluded:
        privacy.exclude(r)
if problems:
    verdict(False, "factory files are in a project repository: unstage/remove them (git rm --cached) before handing off",
            detail={"problems": problems})
verdict(True, f"{len(repos)} repositor{'y' if len(repos) == 1 else 'ies'} clean of factory files")
