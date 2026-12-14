"""The opt-in fixture run: a real, short task through a generated factory on a throwaway repo.

It proves the whole chain on this machine - the factory's engine, a coding agent CLI, the
prompts, the run state - not just that files exist. It costs one small agent session.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from msf.validate import _env, _uv

TASK = ("In calc.py add a function `mean(values)` that returns the arithmetic mean of a non-empty list of numbers "
        "and raises ValueError on an empty list. Add tests for both behaviours to test_calc.py. Run the tests.")

CALC = "def add(a, b):\n    return a + b\n"
TEST = "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"
CHECK = r'''
import sys
sys.path.insert(0, ".")
import calc
assert abs(calc.mean([1, 2, 3, 4]) - 2.5) < 1e-9
try:
    calc.mean([])
except ValueError:
    pass
else:
    raise SystemExit("mean([]) did not raise ValueError")
print("ok")
'''


def make_sample(root: Path) -> Path:
    ws = root / "sample"
    ws.mkdir(parents=True)
    (ws / "calc.py").write_text(CALC, encoding="utf-8")
    (ws / "test_calc.py").write_text(TEST, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(ws)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(ws), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(ws), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "sample"], check=True, capture_output=True)
    return ws


def fixture_run(factory_dir: Path, *, agent: str | None = None, timeout_s: int = 1800) -> tuple[bool, str]:
    tmp = Path(tempfile.mkdtemp(prefix="msf-fixture-"))
    try:
        ws = make_sample(tmp)
        env = _env(factory_dir)
        env["SWARM_RUNS"] = str(tmp / "runs")
        if agent:
            env["SWARM_DEFAULT_PROVIDER"] = agent  # which coding agent CLI executes the run
        proc = subprocess.run([_uv(), "run", "--quiet", "factory", "--runs", str(tmp / "runs"), "run", "--team", "solo", "--workspace", str(ws),
                               "--input", f"task={TASK}", "--on-limit", "exit"],
                              cwd=factory_dir / "engine", env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout_s, check=False)
        runs = sorted((tmp / "runs").glob("*/run_state.json"))
        state = json.loads(runs[-1].read_text(encoding="utf-8")) if runs else {}
        status = state.get("status", "unknown")
        check = subprocess.run([sys.executable, "-c", CHECK], cwd=ws, capture_output=True, text=True, check=False)
        cost = state.get("total_cost_usd")
        if status != "completed" or check.returncode != 0:
            tail = (proc.stdout + proc.stderr).strip().splitlines()[-15:]
            return False, f"run {status}; behaviour check: {(check.stdout + check.stderr).strip()[-300:]}\n" + "\n".join(tail)
        return True, f"solo lead ({agent or 'default agent'}) completed a real task on a sample repo (cost {cost if cost is not None else 'n/a'}); behaviour verified independently"
    except subprocess.TimeoutExpired:
        return False, f"fixture run did not finish within {timeout_s}s"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
