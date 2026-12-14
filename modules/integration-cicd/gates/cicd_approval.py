# /// script
# requires-python = ">=3.12"
# ///
"""Approval check: the person approved in the given phase of this run, or the run stops.

``cicd_approval.py <phase id> [<stage>]``: looks for the latest answered approval asked in that
phase (``<run>/questions/*.json``, written by ``swarm ask user … --kind approval``). Passes only
on *approve*. *reject* or *revise*, or no answered approval at all, fails: in the pipeline the
gate halts the run (``on_fail: halt``), so nothing is deployed without approval. With a stage,
a refusal is recorded in ``knowledge/deployments.json``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _cicd import approval, now_iso, upsert_deployment  # noqa: E402
from _common import context, verdict  # noqa: E402


def main() -> None:
    ctx = context()
    if len(sys.argv) < 2:
        verdict(False, "usage: cicd_approval.py <phase id> [<stage>]")
    phase, stage = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else None)
    run_dir = Path(ctx["run_dir"])
    q = approval(run_dir, phase)
    if q is not None and q.get("decision") == "approve":
        verdict(True, f"approved by the person{': ' + q['answer'] if q.get('answer') else ''}",
                detail={"question": q.get("id"), "answered_at": q.get("answered_at")}, vars={f"{phase}_approved": True})
    if stage:
        plan = {}
        p = run_dir / "deploy" / "plan.json"
        if p.is_file():
            plan = json.loads(p.read_text(encoding="utf-8"))
        upsert_deployment({"id": f"{ctx.get('run_id')}-{stage}", "run_id": ctx.get("run_id"), "environment": stage, "at": now_iso(),
                           "commits": {r["repo"]: r["commit"] for r in plan.get("repos") or []},
                           "branch": ((plan.get("repos") or [{}])[0]).get("branch"),
                           "result": "rejected" if q is not None else "not approved",
                           "note": (q or {}).get("answer") or ""})
    if q is None:
        verdict(False, f"no answered approval in step {phase}: nothing is deployed without the person's approval")
    verdict(False, f"the person answered {q.get('decision') or 'no'}" + (f": {q['answer']}" if q.get("answer") else "")
            + "; stopping without deploying", detail={"question": q.get("id")}, vars={f"{phase}_approved": False})


if __name__ == "__main__":
    main()
