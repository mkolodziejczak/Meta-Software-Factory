# /// script
# requires-python = ">=3.12"
# ///
"""Regression floor: the build is still green and no test that passed in the baseline fails now.

Baseline, in order: this run's `baseline` artifact, <run>/baseline.json, knowledge/baseline.json.
Thin on purpose: whether a feature is *correct* is the reviewer's job.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import baseline_failures, build_commands, context, log, run_build_floor, run_floor, test_commands, verdict  # noqa: E402

ctx = context()
build_failures = run_build_floor(build_commands(ctx))
commands = test_commands(ctx)
baseline, source = baseline_failures(ctx)
log(f"regression floor: {len(commands)} surface(s), {len(baseline)} baselined failure(s) from {source}")
result = run_floor(commands, "test_command")
new_failures = sorted(result.failures - baseline)
fixed = sorted(baseline - result.failures)
if build_failures or new_failures:
    parts = []
    if build_failures:
        parts.append(f"{len(build_failures)} build failure(s)")
    if new_failures:
        parts.append(f"{len(new_failures)} NEW test failure(s) vs baseline ({source})")
    verdict(False, "; ".join(parts), detail={
        "build_failures": build_failures, "new_failures": new_failures, "per_repo": result.per_repo,
        "note": "Pre-existing baseline failures are excluded and are not yours to chase.",
    })
verdict(True, "build green, no new failures" + (f" ({len(fixed)} baseline failure(s) now pass)" if fixed else ""),
        detail={"baseline_fixed": fixed, "baseline_source": source})
