# /// script
# requires-python = ">=3.12"
# ///
"""Build floor: every build command the setup agent reported must exit 0.

This is the ENTIRE deterministic floor after setup — "does it build". It never
judges whether a feature is correct. On failure the engine's ``on_fail`` policy
decides whether the setup agent is re-run with these failures as context.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import artifact_path, context, load_build_commands, log, run_build_floor, verdict  # noqa: E402

ctx = context()
status_path = artifact_path(ctx, "build_status")
if not status_path or not status_path.is_file():
    verdict(
        False,
        f"setup produced no build_status.json ({status_path}) — cannot verify the workspace "
        "builds, and a workspace that does not build cannot host a real feature or a real test",
    )
commands = load_build_commands(status_path)
log(f"build floor: {len(commands)} surface(s)")
failures = run_build_floor(commands)
if failures:
    verdict(False, f"{len(failures)} surface(s) failed to build", detail={"failures": failures})
verdict(True, f"all {len(commands)} surface(s) build", vars={"build_status": "passed"})
