# /// script
# requires-python = ">=3.12"
# ///
"""Regression gate after a build step: build still green, and no NEW test
failure versus the baseline.

Thin on purpose. It answers only "did it run" and "did something that used to
pass now fail". Whether the feature is *correct* is the review agent's job.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, load_build_commands, log, read_json, run_build_floor, run_floor, verdict  # noqa: E402

ctx = context()
build_failures = run_build_floor(load_build_commands(artifact_path(ctx, "build_status")))
commands = (read_json(artifact_path(ctx, "test_commands")) or {}).get("repos", [])
baseline = set((read_json(artifact_path(ctx, "baseline")) or {}).get("failures", []))
log(f"test floor: {len(commands)} surface(s), {len(baseline)} baselined failure(s)")
result = run_floor(commands, "test_command")
new_failures = sorted(result.failures - baseline)
fixed = sorted(baseline - result.failures)

if build_failures or new_failures:
    parts = []
    if build_failures:
        parts.append(f"{len(build_failures)} build failure(s)")
    if new_failures:
        parts.append(f"{len(new_failures)} NEW test failure(s) vs baseline")
    verdict(
        False,
        "; ".join(parts),
        detail={
            "build_failures": build_failures,
            "new_failures": new_failures,
            "per_repo": result.per_repo,
            "note": "Pre-existing baseline failures are excluded and are not yours to chase.",
        },
    )
verdict(
    True,
    "build green, no new failures" + (f" ({len(fixed)} baseline failure(s) now pass)" if fixed else ""),
    detail={"baseline_fixed": fixed, "per_repo": result.per_repo},
)
