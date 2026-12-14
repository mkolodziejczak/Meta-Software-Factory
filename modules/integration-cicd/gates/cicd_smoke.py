# /// script
# requires-python = ">=3.12"
# ///
"""Smoke check after a deployment: ``cicd_smoke.py <staging|production>``.

Runs ``smoke_<stage>_command``: a URL (``http://…`` / ``https://…``) is fetched until it answers
below 400 (a few attempts, a fresh deployment may still be starting); anything else is a command
line run by a shell in the workspace and must exit 0. The result completes the stage's record
in ``knowledge/deployments.json``: ``success`` or ``smoke_failed``.

No smoke check set: passes, and the deployment is recorded as not verified. A failed check sets
``vars.<stage>_failed`` (production's failure triggers the rollback).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _cicd import deploy_config, http_check, load_deployments, now_iso, run_shell, upsert_deployment  # noqa: E402
from _common import context, verdict  # noqa: E402


def main() -> None:
    ctx = context()
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    if stage not in ("staging", "production"):
        verdict(False, "usage: cicd_smoke.py <staging|production>")
    rid = f"{ctx.get('run_id')}-{stage}"
    record = next((d for d in load_deployments() if d.get("id") == rid), None)
    if record is None or record.get("result") not in ("deployed", "success", "smoke_failed"):
        verdict(True, f"nothing was deployed to {stage} in this run; no smoke check", vars={f"{stage}_smoke": "skipped"})
    check = deploy_config()[f"smoke_{stage}_command"]
    if not check:
        upsert_deployment({**record, "result": "success", "smoke": {"status": "not set"}})
        verdict(True, f"no smoke check is set for {stage} (smoke_{stage}_command): the deployment is not verified",
                vars={f"{stage}_smoke": "not set"})
    if check.startswith(("http://", "https://")):
        attempts = int(os.environ.get("CICD_SMOKE_ATTEMPTS", "5"))
        ok, out = http_check(check, attempts=attempts, wait_s=float(os.environ.get("CICD_SMOKE_WAIT_S", "6")))
        code = 0 if ok else 1
        secs = None
    else:
        code, out, secs = run_shell(check, ctx.get("workspace") or ".", {"DEPLOY_ENVIRONMENT": stage},
                                    int(os.environ.get("CICD_SMOKE_TIMEOUT_S", "900")))
        ok = code == 0
    log = Path(ctx["run_dir"]) / "deploy" / f"{stage}-smoke.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(f"$ {check}\n{out}\n(exit {code})\n", encoding="utf-8")
    upsert_deployment({**record, "result": "success" if ok else "smoke_failed",
                       "smoke": {"status": "passed" if ok else "failed", "check": check, "exit_code": code, "duration_s": secs,
                                 "output_tail": out[-2000:], "at": now_iso()}})
    if not ok:
        verdict(False, f"{stage} smoke check failed: {out.strip()[-600:]}", detail={"log": str(log)},
                vars={f"{stage}_smoke": "failed", f"{stage}_failed": True})
    verdict(True, f"{stage} smoke check passed", detail={"log": str(log), "output_tail": out[-800:]}, vars={f"{stage}_smoke": "passed"})


if __name__ == "__main__":
    main()
