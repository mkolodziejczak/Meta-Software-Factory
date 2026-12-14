# /// script
# requires-python = ">=3.12"
# ///
"""CI watch: wait for the CI run of the pushed commit and pass or fail on its conclusion.

For each repository of the CI fix target (``ci/target.json``) it takes the local HEAD of the fix
folder, checks it is what origin has for the branch (pushed), and polls the CI platform until
every run for that commit has finished: bounded by ``CICD_WATCH_TIMEOUT_S`` (default 1800 s),
polling every ``CICD_WATCH_POLL_S`` (default 30 s); when no run has started for the commit after
``CICD_WATCH_APPEAR_S`` (default 600 s) it stops waiting.

- passes when every run concluded green (``vars.ci_green = true``);
- fails when a run is red: the new failures and their logs replace ``ci/failures.md`` for the
  next round of the fixer (``vars.ci_green = false``);
- fails and ends the loop (``vars.ci_stopped = true``) on a timeout, when no CI run starts, or
  when the commit was not pushed.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _cicd import collect_failures, failures_markdown, git, wait_for_commit  # noqa: E402
from _common import artifact_path, context, read_json, verdict  # noqa: E402


def main() -> None:
    ctx = context()
    run_dir = Path(ctx["run_dir"])
    target = read_json(artifact_path(ctx, "ci_target") or run_dir / "ci" / "target.json") or {}
    if not target.get("repos"):
        verdict(False, "no CI target to watch", vars={"ci_green": False, "ci_stopped": True})
    timeout = float(os.environ.get("CICD_WATCH_TIMEOUT_S", "1800"))
    poll = float(os.environ.get("CICD_WATCH_POLL_S", "30"))
    appear = min(timeout, float(os.environ.get("CICD_WATCH_APPEAR_S", "600")))
    rnd = ctx.get("round")
    sections, summary, stop = [], [], []
    red = False
    for r in target["repos"]:
        path, branch = r["path"], r["branch"]
        sha = git(["rev-parse", "HEAD"], path) or ""
        remote = git(["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}"], path)
        if not sha or remote != sha:
            stop.append(f"{r['id']}: commit {sha[:10] or '?'} is not on origin/{branch}; CI cannot judge an unpushed commit")
            continue
        state, runs, why = wait_for_commit(r["provider"], path, branch, sha, timeout_s=timeout, poll_s=poll, appear_s=appear)
        if state in ("timeout", "none", "error"):
            stop.append(f"{r['id']}: {why}")
            if state == "timeout" and runs:
                summary.append(f"{r['id']}@{branch} {sha[:10]}: still running after {int(timeout)}s")
            continue
        fails = collect_failures(r["provider"], path, runs, run_dir / "ci" / "logs" / f"round-{rnd or 0}", r["id"]) \
            if state in ("failing", "cancelled") else []
        red = red or bool(fails) or state != "passing"
        sections.append({**r, "state": state, "runs": runs, "failures": fails})
        names = ", ".join(f"{x['name']} {x['conclusion']}" for x in runs)
        summary.append(f"{r['id']}@{branch} {sha[:10]}: {state} ({names})")
    detail = {"repos": [{k: v for k, v in s.items()} for s in sections], "stopped": stop}
    if stop and not sections:
        verdict(False, "stopped watching CI: " + "; ".join(stop + summary), detail=detail,
                vars={"ci_green": False, "ci_stopped": True, "ci_conclusion": "timeout" if any("within" in s for s in stop) else "not watched"})
    if red:
        md = run_dir / "ci" / "failures.md"
        md.write_text(failures_markdown(sections), encoding="utf-8")
        (run_dir / "ci" / "failures.json").write_text(json.dumps(sections, indent=1, default=str), encoding="utf-8")
        verdict(False, "CI is still red: " + "; ".join(summary + stop) + ". The new failures are in ci/failures.md.", detail=detail,
                artifacts={"ci_failures": str(md)}, vars={"ci_green": False, "ci_stopped": bool(stop), "ci_conclusion": "failure"})
    if stop:
        verdict(False, "CI green where it ran, but: " + "; ".join(stop), detail=detail,
                vars={"ci_green": False, "ci_stopped": True, "ci_conclusion": "partial"})
    verdict(True, "CI is green: " + "; ".join(summary), detail=detail, vars={"ci_green": True, "ci_conclusion": "success"})


if __name__ == "__main__":
    main()
