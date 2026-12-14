# /// script
# requires-python = ">=3.12"
# ///
"""Run the suite once, BEFORE the implement loop, to record pre-existing failures.

Our own deterministic baseline, in the exact token vocabulary the regression
gate later diffs against. A token in here is pre-existing and is NEVER counted
as a regression.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, log, read_json, run_floor, verdict  # noqa: E402

ctx = context()
commands = (read_json(artifact_path(ctx, "test_commands")) or {}).get("repos", [])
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
