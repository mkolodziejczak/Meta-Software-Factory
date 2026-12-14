# /// script
# requires-python = ">=3.12"
# ///
"""Cold smoke: each surface's smoke_command (clean build + boot). A surface with none is reported,
not failed."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import context, run_floor, test_commands, verdict  # noqa: E402

ctx = context()
result = run_floor(test_commands(ctx), "smoke_command", timeout_s=3600)
if not result.ran:
    verdict(True, "no surface reported a smoke command; smoke status unknown", vars={"smoke_status": "unknown"})
if result.failures:
    verdict(False, f"{len(result.failures)} surface(s) failed cold smoke", detail={"failures": sorted(result.failures), "per_repo": result.per_repo}, vars={"smoke_status": "failed"})
verdict(True, f"{len(result.per_repo)} surface(s) cold-boot clean", detail={"per_repo": result.per_repo}, vars={"smoke_status": "passed"})
