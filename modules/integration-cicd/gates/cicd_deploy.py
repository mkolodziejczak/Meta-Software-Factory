# /// script
# requires-python = ">=3.12"
# ///
"""Deploy one stage: ``cicd_deploy.py <staging|production>``.

Runs ``deploy_<stage>_command`` (a command line as the person would type it, run by a shell in
the workspace) with ``DEPLOY_ENVIRONMENT``, ``DEPLOY_COMMIT`` and ``FACTORY_RUN_ID`` set, keeps its
output in ``deploy/<stage>.log`` and records the deployment in ``knowledge/deployments.json``.
When the command is not set the stage is skipped with that reason (passes). Sets
``vars.<stage>_deployed`` and, on failure, ``vars.<stage>_failed``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _cicd import deploy_config, now_iso, run_shell, upsert_deployment  # noqa: E402
from _common import context, verdict  # noqa: E402


def main() -> None:
    ctx = context()
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    if stage not in ("staging", "production"):
        verdict(False, "usage: cicd_deploy.py <staging|production>")
    cmd = deploy_config()[f"deploy_{stage}_command"]
    if not cmd:
        verdict(True, f"{stage} skipped: no deploy_{stage}_command is set", vars={f"{stage}_deployed": False, f"{stage}_skipped": True})
    run_dir = Path(ctx["run_dir"])
    plan_p = run_dir / "deploy" / "plan.json"
    plan = json.loads(plan_p.read_text(encoding="utf-8")) if plan_p.is_file() else {}
    repos = plan.get("repos") or []
    commits = {r["repo"]: r["commit"] for r in repos}
    first = repos[0] if repos else {}
    rid = f"{ctx.get('run_id')}-{stage}"
    record = {"id": rid, "run_id": ctx.get("run_id"), "environment": stage, "at": now_iso(), "commits": commits,
              "branch": first.get("branch"), "changes": sum(len(r.get("commits") or []) for r in repos if not r.get("first")),
              "summary": (first.get("commits") or [""])[0] if first else "", "command": cmd, "result": "deploying"}
    upsert_deployment(record)
    env = {"DEPLOY_ENVIRONMENT": stage, "DEPLOY_COMMIT": str(first.get("commit") or ""), "FACTORY_RUN_ID": str(ctx.get("run_id") or "")}
    timeout = int(os.environ.get("CICD_DEPLOY_TIMEOUT_S", "3000"))
    code, out, secs = run_shell(cmd, ctx.get("workspace") or ".", env, timeout)
    (run_dir / "deploy").mkdir(parents=True, exist_ok=True)
    log = run_dir / "deploy" / f"{stage}.log"
    log.write_text(f"$ {cmd}\n{out}\n(exit {code}, {secs}s)\n", encoding="utf-8")
    ok = code == 0
    upsert_deployment({**record, "result": "deployed" if ok else "failed", "exit_code": code, "duration_s": secs,
                       "finished_at": now_iso(), "output_tail": out[-3000:], "log": str(log)})
    if not ok:
        verdict(False, f"{stage} deployment failed (exit {code}) after {secs}s: {out.strip()[-600:]}", detail={"log": str(log)},
                vars={f"{stage}_deployed": False, f"{stage}_failed": True})
    verdict(True, f"deployed to {stage} in {secs}s", detail={"log": str(log), "output_tail": out[-1500:]},
            vars={f"{stage}_deployed": True, f"{stage}_failed": False})


if __name__ == "__main__":
    main()
