# /// script
# requires-python = ">=3.12"
# ///
"""The outcome of a CI/CD pipeline, so the run ends failed when its goal was not reached.

``cicd_verdict.py fix``: passes when CI ended green (``vars.ci_green``).
``cicd_verdict.py deploy``: passes when no stage failed (``vars.staging_failed`` /
``vars.production_failed``); the report has been written before this runs.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import context, verdict  # noqa: E402


def main() -> None:
    ctx = context()
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    v = ctx.get("vars") or {}
    if mode == "fix":
        if v.get("ci_green"):
            verdict(True, "CI is green")
        verdict(False, f"CI is not green ({v.get('ci_conclusion') or 'not fixed'}); see the report for what is left")
    if mode == "deploy":
        failed = [s for s in ("staging", "production") if v.get(f"{s}_failed")]
        if failed:
            rb = " and was rolled back" if v.get("rolled_back") else (" and was NOT rolled back" if "production" in failed else "")
            verdict(False, f"{' and '.join(failed)} failed{rb}; see the report")
        done = [s for s in ("staging", "production") if v.get(f"{s}_deployed")]
        verdict(True, ("deployed to " + " and ".join(done)) if done else "nothing was deployed")
    verdict(False, "usage: cicd_verdict.py <fix|deploy>")


if __name__ == "__main__":
    main()
