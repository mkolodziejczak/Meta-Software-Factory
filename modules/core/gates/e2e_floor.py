# /// script
# requires-python = ">=3.12"
# ///
"""E2E floor: each web surface's e2e_command (e.g. Playwright against the running app); new
failures versus the baseline fail the gate. Surfaces without one are skipped."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import baseline_failures, context, run_floor, test_commands, verdict  # noqa: E402

ctx = context()
result = run_floor(test_commands(ctx), "e2e_command", timeout_s=3600)
if not result.ran:
    verdict(True, "no surface has an e2e command", vars={"e2e_status": "none"})
baseline, _ = baseline_failures(ctx)
new = sorted(result.failures - baseline)
if new:
    verdict(False, f"{len(new)} e2e failure(s)", detail={"failures": new, "per_repo": result.per_repo}, vars={"e2e_status": "failed"})
verdict(True, f"e2e green on {len(result.per_repo)} surface(s)", vars={"e2e_status": "passed"})
