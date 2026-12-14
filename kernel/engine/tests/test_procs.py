"""Agent processes never outlive their session, or the engine."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from swarm.providers import procs

# A "coding agent" that starts a long-lived child of its own (a shell command, an MCP server…)
# and reports the child's pid.
AGENT = textwrap.dedent("""
    import subprocess, sys, time
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    print(child.pid, flush=True)
    time.sleep(120)
""")


def alive(pid: int) -> bool:
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def wait_dead(pid: int, timeout_s: float = 10) -> bool:
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        if not alive(pid):
            return True
        time.sleep(0.2)
    return False


def test_stopping_a_session_stops_what_it_started():
    proc = subprocess.Popen([sys.executable, "-c", AGENT], stdout=subprocess.PIPE, text=True, **procs.popen_options())
    procs.track(proc)
    child = int(proc.stdout.readline())
    assert alive(child)
    procs.stop(proc)
    procs.untrack(proc)
    assert proc.poll() is not None and wait_dead(child), "the agent's own child was left running"


def test_stop_all_stops_every_session_still_running():
    a = subprocess.Popen([sys.executable, "-c", AGENT], stdout=subprocess.PIPE, text=True, **procs.popen_options())
    procs.track(a)
    child = int(a.stdout.readline())
    assert procs.stop_all() >= 1
    assert wait_dead(child) and a.poll() is not None


@pytest.mark.skipif(os.name != "nt", reason="the job object is Windows-only")
def test_an_engine_that_is_killed_takes_its_agents_with_it(tmp_path):
    engine = tmp_path / "engine.py"
    engine.write_text(textwrap.dedent(f"""
        import os, subprocess, sys, time
        sys.path.insert(0, {str(Path(procs.__file__).parents[2])!r})
        from swarm.providers import procs
        procs.contain()
        agent = subprocess.Popen([sys.executable, "-c", {AGENT!r}], stdout=subprocess.PIPE, text=True)
        procs.track(agent)
        print(os.getpid(), agent.pid, agent.stdout.readline().strip(), flush=True)
        time.sleep(120)
    """), encoding="utf-8")
    eng = subprocess.Popen([sys.executable, str(engine)], stdout=subprocess.PIPE, text=True)
    engine_pid, agent_pid, child_pid = (int(x) for x in eng.stdout.readline().split())
    assert alive(agent_pid) and alive(child_pid)
    # Kill the engine itself (on Windows a venv's python.exe is a launcher in front of it):
    # no shutdown hook runs, only the job can clean up.
    subprocess.run(["taskkill", "/F", "/PID", str(engine_pid)], capture_output=True, check=False)
    assert wait_dead(agent_pid) and wait_dead(child_pid), "the agents outlived a killed engine"
