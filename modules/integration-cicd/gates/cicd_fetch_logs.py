# /// script
# requires-python = ">=3.12"
# ///
"""CI fix: fetch the failing CI jobs' logs of the target branch into the run folder.

Reads ``ci/target.json`` (from ``cicd_target.py``). For each repository it takes the CI runs of
the newest commit on the branch that has runs; while they are still going it waits for them
(bounded, like ``ci_watch.py``). The logs of failed jobs go to ``ci/logs/``; ``ci/failures.md``
lists each failing run and job with a log excerpt: the fixer's starting point.

- fails when no repository has any CI run on the branch (nothing to fix, or CI is not set up);
- passes with ``vars.ci_green = true`` when the latest CI is already green (nothing to fix);
- passes with ``vars.ci_red = true`` and the failures written otherwise.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _cicd import CiError, collect_failures, failures_markdown, overall, runs_for_commit, wait_for_commit  # noqa: E402
from _common import artifact_path, context, read_json, verdict  # noqa: E402


def main() -> None:
    ctx = context()
    run_dir = Path(ctx["run_dir"])
    target = read_json(artifact_path(ctx, "ci_target") or run_dir / "ci" / "target.json")
    if not isinstance(target, dict) or not target.get("repos"):
        verdict(False, "no CI target: the target step did not run or found nothing")
    timeout = float(os.environ.get("CICD_WATCH_TIMEOUT_S", "1800"))
    poll = float(os.environ.get("CICD_WATCH_POLL_S", "30"))
    sections, summary, errors = [], [], []
    for r in target["repos"]:
        try:
            runs = runs_for_commit(r["provider"], r["path"], r["branch"], None)
            if overall(runs) == "running":
                state, runs, why = wait_for_commit(r["provider"], r["path"], r["branch"], runs[0]["sha"],
                                                   timeout_s=timeout, poll_s=poll, appear_s=timeout)
                if state in ("timeout", "error"):
                    errors.append(f"{r['id']}: {why}")
        except CiError as exc:
            errors.append(f"{r['id']}: {exc}")
            continue
        state = overall(runs)
        fails = collect_failures(r["provider"], r["path"], runs, run_dir / "ci" / "logs", r["id"]) if state in ("failing", "cancelled") else []
        sections.append({**r, "state": state, "runs": runs, "failures": fails})
        summary.append(f"{r['id']}@{r['branch']}: {state}" + (f" ({len(fails)} failing run(s))" if fails else ""))
    if not sections:
        verdict(False, "could not read CI: " + "; ".join(errors))
    md = run_dir / "ci" / "failures.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(failures_markdown(sections), encoding="utf-8")
    (run_dir / "ci" / "failures.json").write_text(json.dumps(sections, indent=1, default=str), encoding="utf-8")
    states = {s["state"] for s in sections}
    if states == {"none"}:
        verdict(False, "no CI run found on the branch: " + "; ".join(summary) + ". Push the branch, or set CI up first.",
                detail={"repos": sections, "errors": errors})
    red = bool(states & {"failing", "cancelled"})
    green = not red and states <= {"passing", "none"} and not errors
    reason = ("CI is red: " if red else "CI is already green: " if green else "CI state unclear: ") + "; ".join(summary)
    if errors:
        reason += " (" + "; ".join(errors) + ")"
    verdict(True, reason, detail={"repos": [{k: v for k, v in s.items() if k != "runs"} for s in sections], "errors": errors},
            artifacts={"ci_failures": str(md)}, vars={"ci_red": red, "ci_green": green})


if __name__ == "__main__":
    main()
