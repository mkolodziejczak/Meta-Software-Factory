# /// script
# requires-python = ">=3.12"
# ///
"""Record pre-existing test failures before any change, in the token vocabulary the regression
floor diffs against. Writes <run>/baseline.json (and sets the `baseline` artifact if declared)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import context, log, run_floor, test_commands, verdict  # noqa: E402

ctx = context()
commands = test_commands(ctx)
log(f"baseline: running {len(commands)} surface(s)")
result = run_floor(commands, "test_command")
baseline = sorted(result.failures)
out = Path(ctx["run_dir"]) / "baseline.json"
out.write_text(json.dumps({"failures": baseline, "per_repo": result.per_repo, "skipped": result.skipped}, indent=2), encoding="utf-8")
verdict(
    True,
    f"{len(baseline)} pre-existing failing token(s); {len(result.skipped)} surface(s) with no runnable test command",
    detail={"failures": baseline[:50], "skipped": result.skipped},
    artifacts={"baseline": str(out)},
    vars={"baseline_failures": len(baseline)},
)
