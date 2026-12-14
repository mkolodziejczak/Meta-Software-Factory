# /// script
# requires-python = ">=3.12"
# ///
"""Build floor: every surface's build command must exit 0.

Uses the run's build_status artifact when a pipeline produced one, otherwise the factory's
knowledge (Configure). It only answers "does it build", never "is it correct".
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import build_commands, context, log, run_build_floor, verdict  # noqa: E402

ctx = context()
commands = build_commands(ctx)
log(f"build floor: {len(commands)} surface(s)")
failures = run_build_floor(commands)
if failures:
    verdict(False, f"{len(failures)} surface(s) failed to build", detail={"failures": failures})
verdict(True, f"all {len(commands)} surface(s) build", vars={"build_status": "passed"})
