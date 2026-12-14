"""Run several gate scripts as one gate: in order, stop at the first failure.

A process step's `check:` list becomes ONE gate phase running this script, so whichever check
fails, the engine sends the work back to the step's owner (retry_previous) with that check's
reason. Each script gets the same SWARM_GATE_CONTEXT; vars and artifacts of passing scripts
are merged into the final verdict.

    python gate_chain.py <script> [<script> ...]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def _verdict(stdout: str) -> dict | None:
    for line in reversed((stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if isinstance(data, dict) and "passed" in data:
                return data
    return None


def main(scripts: list[str]) -> int:
    merged_vars: dict = {}
    merged_artifacts: dict = {}
    reasons: list[str] = []
    for script in scripts:
        name = Path(script).stem
        proc = subprocess.run([sys.executable, script], env=os.environ.copy(), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", check=False)
        sys.stderr.write(proc.stderr or "")
        v = _verdict(proc.stdout)
        if v is None:
            tail = " | ".join((proc.stderr or proc.stdout).strip().splitlines()[-5:])
            v = {"passed": False, "reason": f"exited {proc.returncode} without a verdict" + (f": {tail}" if tail else "")}
        merged_vars.update(v.get("vars") or {})
        merged_artifacts.update(v.get("artifacts") or {})
        if not v.get("passed"):
            print(json.dumps({"passed": False, "reason": f"{name}: {v.get('reason', '')}", "detail": {"check": name, **(v.get("detail") or {})},
                              "vars": merged_vars, "artifacts": merged_artifacts}, default=str), flush=True)
            return 0
        reasons.append(f"{name}: {v.get('reason', '')}")
    print(json.dumps({"passed": True, "reason": "; ".join(reasons), "detail": {}, "vars": merged_vars, "artifacts": merged_artifacts}, default=str), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
