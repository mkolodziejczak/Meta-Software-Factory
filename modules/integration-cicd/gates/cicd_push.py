# /// script
# requires-python = ">=3.12"
# ///
"""CI fix: push the fix, only when allowed.

Allowed when the run's input ``push`` is true (the person said so when starting it), or when the
person approved the push in this run (an answered approval asked in the phase given as the first
argument, default ``approve_push``). Never forces: a rejected push (the remote moved on) is
reported, not overwritten.

Sets ``vars.ci_stopped = true`` (the fix loop ends) when nothing is pushed: the push was declined
or never approved, the fix left uncommitted changes, or there is no new commit to push. Advisory
in the pipeline (``on_fail: continue``); the reason says what happened.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _cicd import approval, git, run  # noqa: E402
from _common import artifact_path, context, read_json, verdict  # noqa: E402


def truthy(v: object) -> bool:
    return v is True or str(v).strip().lower() in ("1", "true", "yes", "on")


def main() -> None:
    ctx = context()
    run_dir = Path(ctx["run_dir"])
    phase = sys.argv[1] if len(sys.argv) > 1 else "approve_push"
    target = read_json(artifact_path(ctx, "ci_target") or run_dir / "ci" / "target.json") or {}
    if not target.get("repos"):
        verdict(False, "no CI target to push", vars={"ci_stopped": True})
    if truthy((ctx.get("inputs") or {}).get("push")):
        why = "the run was started with permission to push"
    else:
        q = approval(run_dir, phase)
        if q is None:
            verdict(False, "not pushed: nobody approved the push (the approval step did not ask, or the question is unanswered)",
                    vars={"ci_stopped": True, "ci_push": "not approved"})
        if q.get("decision") != "approve":
            note = f": {q['answer']}" if q.get("answer") else ""
            verdict(False, f"not pushed: the person answered {q.get('decision') or 'no'}{note}",
                    vars={"ci_stopped": True, "ci_push": q.get("decision") or "declined"})
        why = "the person approved the push"
    pushed, problems = [], []
    for r in target["repos"]:
        path, branch = r["path"], r["branch"]
        dirty = git(["status", "--porcelain", "--untracked-files=no"], path)
        if dirty:
            problems.append(f"{r['id']}: uncommitted changes in {path}; the fix must be committed before it is pushed")
            continue
        local = git(["rev-parse", "HEAD"], path)
        remote = git(["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}"], path)
        if remote and local == remote:
            problems.append(f"{r['id']}: no new commit on {branch} since CI last ran; nothing to push")
            continue
        code, out, err = run(["git", "push", "-u", "origin", f"HEAD:refs/heads/{branch}"], path, timeout=300)
        if code != 0:
            problems.append(f"{r['id']}: push of {branch} failed: {(err or out).strip()[-400:]}")
            continue
        pushed.append(f"{r['id']}: {branch} @ {str(local)[:10]}")
    if not pushed:
        verdict(False, "nothing pushed: " + "; ".join(problems), detail={"problems": problems}, vars={"ci_stopped": True, "ci_push": "nothing"})
    verdict(True, f"pushed ({why}): " + "; ".join(pushed) + (f"; not pushed: {'; '.join(problems)}" if problems else ""),
            detail={"pushed": pushed, "problems": problems}, vars={"ci_push": "pushed"})


if __name__ == "__main__":
    main()
