"""The metafactory's own gates: a generated factory is checked before anyone gets it.

1. profile, module answers, resolution, inserts  (enforced while assembling)
2. library check: every team, process, harness, standing agent and recipe validates in the
   factory's own engine
3. interactive render dry-run for every allowed coding agent
4. studio builds with the chosen UI modules
5. boot smoke: the factory serves, every module loaded without error, its routes answer
6. privacy self-test: a factory placed in a git repository leaves `git status` clean
7. (opt-in) fixture run: a real short run against a sample workspace
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from msf import privacy


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    def add(self, name: str, passed: bool, detail: str = "") -> Check:
        c = Check(name, passed, detail)
        self.checks.append(c)
        return c

    def text(self) -> str:
        return "\n".join(f"{'PASS' if c.passed else 'FAIL'}  {c.name}" + (f"\n      {c.detail}" if c.detail else "") for c in self.checks)

    def to_json(self) -> list[dict]:
        return [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in self.checks]


def _uv() -> str:
    exe = shutil.which("uv")
    if not exe:
        raise RuntimeError("uv is not on PATH")
    return exe


def _env(factory_dir: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SWARM_", "FACTORY_", "VIRTUAL_ENV"))}
    env["FACTORY_ROOT"] = str(factory_dir)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def engine_sync(factory_dir: Path) -> tuple[bool, str]:
    proc = subprocess.run([_uv(), "sync", "--quiet"], cwd=factory_dir / "engine", env=_env(factory_dir), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, check=False)
    return proc.returncode == 0, (proc.stderr or proc.stdout).strip()[-2000:]


def factory_cli(factory_dir: Path, *args: str, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run([_uv(), "run", "--quiet", "factory", *args], cwd=factory_dir / "engine", env=_env(factory_dir), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)


LIBRARY_CHECK = r'''
import json, sys
from pathlib import Path
from swarm import factory
from swarm.org import TeamLibrary, ProcessLibrary, problems_for
from swarm.registry import Library
from swarm.agents_lib import AgentLibrary
from swarm.recipes import RecipeLibrary
root = factory.root()
problems = {}
teams = TeamLibrary(root / "teams"); procs = ProcessLibrary(root / "processes")
for t in teams.list():
    p = problems_for(t, None)
    if p: problems[f"team:{t.id}"] = p
for pr in procs.list():
    team = teams.get(pr.default_team) if pr.default_team else None
    if pr.default_team and team is None:
        problems[f"process:{pr.id}"] = [f"default team {pr.default_team!r} is not in this factory"]
        continue
    if team is not None:
        p = problems_for(team, pr)
        if p: problems[f"process:{pr.id}"] = p
lib = Library(root / "harnesses")
for e in lib.list():
    if e.problems: problems[f"harness:{e.id}"] = e.problems
for a in AgentLibrary(root / "agents").list():
    pass
for r in RecipeLibrary(root / "recipes").list():
    if r.team_id and teams.get(r.team_id) is None: problems[f"recipe:{r.id}"] = [f"team {r.team_id!r} missing"]
    if r.process_id and procs.get(r.process_id) is None: problems[f"recipe:{r.id}"] = [f"process {r.process_id!r} missing"]
for d in (root / "gates").glob("*.py"):
    try:
        compile(d.read_text(encoding="utf-8"), str(d), "exec")
    except SyntaxError as exc:
        problems[f"gate:{d.name}"] = [str(exc)]
print(json.dumps({"teams": len(teams.list()), "processes": len(procs.list()), "harnesses": len(lib.list()), "problems": problems}))
'''


def library_check(factory_dir: Path) -> tuple[bool, str]:
    proc = subprocess.run([_uv(), "run", "--quiet", "python", "-c", LIBRARY_CHECK], cwd=factory_dir / "engine", env=_env(factory_dir), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False)
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout).strip()[-2000:]
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    if data["problems"]:
        return False, json.dumps(data["problems"], indent=1)[:3000]
    return True, f"{data['teams']} teams, {data['processes']} processes, {data['harnesses']} pipelines"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(url: str, timeout: float = 5) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 — localhost only
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return 0, str(e)


def boot_smoke(factory_dir: Path, *, wait_s: int = 90) -> tuple[bool, str]:
    port = _free_port()
    env = _env(factory_dir)
    runs = Path(tempfile.mkdtemp(prefix="msf-smoke-"))
    env["SWARM_RUNS"] = str(runs)
    proc = subprocess.Popen([_uv(), "run", "--quiet", "factory", "serve", "--port", str(port)], cwd=factory_dir / "engine", env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    try:
        base = f"http://127.0.0.1:{port}"
        deadline = time.time() + wait_s
        code, body = 0, ""
        while time.time() < deadline:
            code, body = _get(base + "/api/factory", 3)
            if code == 200:
                break
            if proc.poll() is not None:
                break
            time.sleep(1)
        if code != 200:
            out = proc.stdout.read()[-2000:] if proc.poll() is not None and proc.stdout else ""
            return False, f"server did not answer /api/factory ({code}): {body[:300]} {out}"
        info = json.loads(body)
        errs = {m["id"]: m["error"] for m in info["modules"] if m.get("error")}
        if errs:
            return False, "modules failed to load: " + json.dumps(errs)[:2000]
        bad = []
        for path in ("/api/system", "/api/teams", "/api/processes", "/api/harnesses", "/api/modules/settings", "/"):
            c, b = _get(base + path, 10)
            if c != 200:
                bad.append(f"{path} -> {c} {b[:200]}")
        for m in info["modules"]:
            if m["has_engine"]:
                c, _ = _get(base + f"/api/m/{m['id']}/health", 10)
                if c not in (200, 404):
                    bad.append(f"/api/m/{m['id']}/health -> {c}")
        if bad:
            return False, "; ".join(bad)
        return True, f"{len(info['modules'])} modules loaded; API and UI answer on :{port}"
    finally:
        _stop(proc)
        shutil.rmtree(runs, ignore_errors=True)


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
    else:
        proc.terminate()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()


def privacy_selftest() -> tuple[bool, str]:
    tmp = Path(tempfile.mkdtemp(prefix="msf-privacy-"))
    try:
        repo = tmp / "project"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
        (repo / "README.md").write_text("project\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True, capture_output=True)
        fdir = repo / ".factory"
        (fdir / "engine").mkdir(parents=True)
        (fdir / "factory.yaml").write_text("id: x\n", encoding="utf-8")
        for rel in (".claude/agents/swarm__lead.md", ".claude/agents/factory-reviewer.md", ".claude/skills/factory-plan/SKILL.md",
                    ".codex/agents/factory-reviewer.toml", ".github/agents/factory-reviewer.agent.md", ".pi/agents/factory-reviewer.md",
                    ".agents/skills/factory-plan/SKILL.md", ".github/skills/factory-plan/SKILL.md", "CLAUDE.local.md", "AGENTS.override.md"):
            p = repo / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x\n", encoding="utf-8")
        privacy.place(fdir, [repo])
        leaked = privacy.status_clean(repo)
        st = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=all"], capture_output=True, text=True, check=False).stdout
        others = [line for line in st.splitlines() if "README.md" not in line]
        if leaked or others:
            return False, "visible to git: " + ", ".join(leaked or others)
        return True, "factory folder and rendered agent files are invisible to the project's git"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def interactive_dry_run(factory_dir: Path, clis: list[str]) -> tuple[bool, str]:
    problems = []
    scratch = Path(tempfile.mkdtemp(prefix="msf-render-"))  # the project's own folders may not exist yet
    for cli in clis:
        proc = factory_cli(factory_dir, "interactive", cli, "--dry-run", "--workspace", str(scratch))
        if proc.returncode != 0:
            problems.append(f"{cli}: {(proc.stderr or proc.stdout).strip()[-500:]}")
    if not clis:
        return True, "interactive use not requested by the profile"
    return (not problems), ("; ".join(problems) if problems else f"renders for {', '.join(clis)}")


def run_all(factory_dir: Path, *, allowed_clis: list[str], studio_built: tuple[bool, str] | None, fixture_run: bool = False, fixture_agents: list[str] | None = None, log=print) -> Report:
    rep = Report()
    if studio_built is not None:
        rep.add("studio builds with the chosen UI modules", *studio_built)
    ok, detail = engine_sync(factory_dir)
    rep.add("engine environment installs", ok, "" if ok else detail)
    if ok:
        log("checking library …")
        rep.add("library: teams, processes, pipelines, agents, recipes validate", *library_check(factory_dir))
        log("rendering for each coding agent …")
        rep.add("interactive render for every allowed coding agent", *interactive_dry_run(factory_dir, allowed_clis))
        log("booting the factory …")
        rep.add("boot smoke: serves, modules load, routes answer", *boot_smoke(factory_dir))
    rep.add("privacy: invisible to the project's git", *privacy_selftest())
    if fixture_run and ok:
        from msf.fixture import fixture_run as fr  # noqa: PLC0415

        for agent in (fixture_agents or [None]):
            log(f"fixture run{f' on {agent}' if agent else ''} …")
            rep.add(f"fixture run on a sample workspace{f' ({agent})' if agent else ''}", *fr(factory_dir, agent=agent))
    return rep
