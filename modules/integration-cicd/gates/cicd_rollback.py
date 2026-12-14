# /// script
# requires-python = ">=3.12"
# ///
"""Roll back a failed deployment: ``cicd_rollback.py [production|staging]`` (default production).

Runs ``rollback_command`` (a command line, run by a shell in the workspace, with
``DEPLOY_ENVIRONMENT`` and ``ROLLBACK_FROM_COMMIT`` set) and records it on the stage's deployment
in ``knowledge/deployments.json``: ``rolled_back`` or ``rollback_failed``. With no rollback
command set it fails and says the deployment must be rolled back by hand.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _cicd import deploy_config, load_deployments, now_iso, run_shell, upsert_deployment  # noqa: E402
from _common import context, verdict  # noqa: E402


def main() -> None:
    ctx = context()
    stage = sys.argv[1] if len(sys.argv) > 1 else "production"
    rid = f"{ctx.get('run_id')}-{stage}"
    record = next((d for d in load_deployments() if d.get("id") == rid), None) or {"id": rid, "run_id": ctx.get("run_id"), "environment": stage, "at": now_iso()}
    cmd = deploy_config()["rollback_command"]
    if not cmd:
        upsert_deployment({**record, "rollback": {"status": "not set", "at": now_iso()}})
        verdict(False, f"{stage} failed and no rollback_command is set: roll it back by hand", vars={"rolled_back": False})
    commit = next(iter((record.get("commits") or {}).values()), "")
    code, out, secs = run_shell(cmd, ctx.get("workspace") or ".", {"DEPLOY_ENVIRONMENT": stage, "ROLLBACK_FROM_COMMIT": str(commit)},
                                int(os.environ.get("CICD_DEPLOY_TIMEOUT_S", "3000")))
    log = Path(ctx["run_dir"]) / "deploy" / f"{stage}-rollback.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(f"$ {cmd}\n{out}\n(exit {code}, {secs}s)\n", encoding="utf-8")
    ok = code == 0
    upsert_deployment({**record, "result": "rolled_back" if ok else "rollback_failed",
                       "rollback": {"status": "done" if ok else "failed", "command": cmd, "exit_code": code, "duration_s": secs,
                                    "output_tail": out[-2000:], "at": now_iso()}})
    if not ok:
        verdict(False, f"rollback of {stage} failed (exit {code}): {out.strip()[-600:]}. Roll it back by hand.",
                detail={"log": str(log)}, vars={"rolled_back": False})
    verdict(True, f"{stage} rolled back in {secs}s", detail={"log": str(log), "output_tail": out[-800:]}, vars={"rolled_back": True})


if __name__ == "__main__":
    main()
