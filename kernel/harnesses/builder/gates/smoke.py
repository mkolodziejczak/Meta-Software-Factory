# /// script
# requires-python = ">=3.12"
# ///
"""Cold smoke gate: clean build + boot per surface, from each surface's
``smoke_command``. A build that compiles incrementally but does not cold-start
is a ship-blocker a green suite cannot see.

Advisory by default in the harness (``on_fail: continue``) so a surface that
honestly reports no smoke command does not halt a run; the final report agent
reads the verdict and says so.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, read_json, run_floor, verdict  # noqa: E402

ctx = context()
commands = (read_json(artifact_path(ctx, "test_commands")) or {}).get("repos", [])
result = run_floor(commands, "smoke_command", timeout_s=3600)
if not result.ran:
    verdict(True, "no surface reported a smoke command — smoke status unknown", vars={"smoke_status": "unknown"})
if result.failures:
    verdict(False, f"{len(result.failures)} surface(s) failed cold smoke", detail={"failures": sorted(result.failures), "per_repo": result.per_repo}, vars={"smoke_status": "failed"})
verdict(True, f"{len(result.per_repo)} surface(s) cold-boot clean", detail={"per_repo": result.per_repo}, vars={"smoke_status": "passed"})
