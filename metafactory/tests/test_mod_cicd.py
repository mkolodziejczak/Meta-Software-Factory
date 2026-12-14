"""integration-cicd: gates with fake contexts and a fake `gh`/`glab` on PATH, the engine routes and
CLI against a generated factory, and the pipelines/process validating in the kernel."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml

from msf.assemble import assemble
from msf.catalog import Catalog, repo_root
from msf.model import Profile

KERNEL = repo_root() / "kernel" / "engine"

# A stand-in for gh / glab: answers from $FAKE_CI_DIR/<tool>.json. A key's tokens must all appear in
# the arguments (the key with most tokens, then the longest, wins); {"seq": [...]} answers in turn and then repeats the
# last; {"exit": n, "stderr": "..."} fails. `run list --branch X` / `pipelines?ref=X` filter by branch.
FAKE = r'''
import json, os, sys
from pathlib import Path
tool = sys.argv[1]; args = sys.argv[2:]
d = Path(os.environ["FAKE_CI_DIR"])
with open(d / "calls.log", "a", encoding="utf-8") as f:
    f.write(tool + " " + " ".join(args) + "\n")
conf = json.loads((d / f"{tool}.json").read_text(encoding="utf-8")) if (d / f"{tool}.json").exists() else {}
joined = " ".join(args)
best = None
for key in conf:
    toks = key.split()
    if all(t in joined for t in toks) and (best is None or (len(toks), len(key)) > (len(best.split()), len(best))):
        best = key
if best is None:
    print(f"fake {tool}: no answer for {joined}", file=sys.stderr); sys.exit(1)
ans = conf[best]
if isinstance(ans, dict) and "seq" in ans:
    cf = d / ("count-" + "".join(c if c.isalnum() else "_" for c in best))
    n = int(cf.read_text()) if cf.exists() else 0
    cf.write_text(str(n + 1))
    ans = ans["seq"][min(n, len(ans["seq"]) - 1)]
if isinstance(ans, dict) and "exit" in ans:
    print(ans.get("stderr", ""), file=sys.stderr); sys.exit(ans["exit"])
if isinstance(ans, list):
    br = args[args.index("--branch") + 1] if "--branch" in args else None
    if br is None and "?ref=" in joined:
        br = joined.split("?ref=")[1].split()[0].split("&")[0]
    if br is not None:
        ans = [r for r in ans if r.get("headBranch", r.get("ref", br)) == br]
sys.stdout.write(ans if isinstance(ans, str) else json.dumps(ans))
'''


def make_fake_bin(root: Path) -> Path:
    b = root / "fakebin"
    b.mkdir(parents=True, exist_ok=True)
    (b / "fake_ci.py").write_text(FAKE, encoding="utf-8")
    for tool in ("gh", "glab"):
        if os.name == "nt":
            (b / f"{tool}.cmd").write_text(f'@"{sys.executable}" "%~dp0fake_ci.py" {tool} %*\r\n', encoding="utf-8")
        else:
            p = b / tool
            p.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/fake_ci.py" {tool} "$@"\n', encoding="utf-8")
            p.chmod(0o755)
    return b


def git(cwd: Path, *args: str) -> str:
    p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-c", "init.defaultBranch=main", *args],
                       cwd=cwd, capture_output=True, text=True, check=True)
    return p.stdout.strip()


def gh_run(sha: str, branch: str = "main", status: str = "completed", conclusion: str = "success", rid: int = 101, name: str = "CI") -> dict:
    return {"databaseId": rid, "number": rid, "status": status, "conclusion": conclusion if status == "completed" else "",
            "headSha": sha, "headBranch": branch, "workflowName": name, "displayTitle": "a change",
            "url": f"https://github.com/acme/app/actions/runs/{rid}", "createdAt": "2026-12-14T10:00:00Z",
            "startedAt": "2026-12-14T10:00:05Z", "updatedAt": "2026-12-14T10:03:05Z", "event": "push"}


JOBS_RED = {"jobs": [{"databaseId": 9, "name": "test", "status": "completed", "conclusion": "failure", "url": "https://github.com/acme/app/actions/runs/101/job/9",
                      "startedAt": "2026-12-14T10:00:05Z", "completedAt": "2026-12-14T10:02:00Z",
                      "steps": [{"name": "Run tests", "conclusion": "failure"}, {"name": "Checkout", "conclusion": "success"}]},
                     {"databaseId": 8, "name": "build", "status": "completed", "conclusion": "success", "steps": []}]}
LOG_RED = "test\tRun tests\t2026-12-14T10:01:00Z collecting\n" + "noise line\n" * 100 + \
          "test\tRun tests\t2026-12-14T10:01:30Z FAILED tests/test_x.py::test_add - assert 3 == 4\nerror: 1 failed\n"


# ---------------------------------------------------------------------------
# One generated factory for everything below
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def fac(tmp_path_factory):
    base = tmp_path_factory.mktemp("cicd")
    proj = base / "proj"
    proj.mkdir()
    git(proj, "init", "-q")
    (proj / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (proj / ".github" / "workflows").mkdir(parents=True)
    (proj / ".github" / "workflows" / "ci.yml").write_text(
        "name: CI\non: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n      - run: python -c \"print('ok')\"\n",
        encoding="utf-8")
    git(proj, "add", "-A")
    git(proj, "commit", "-q", "-m", "first")
    remote = base / "remote.git"
    git(base, "init", "-q", "--bare", str(remote))
    git(proj, "remote", "add", "origin", str(remote))
    git(proj, "push", "-q", "-u", "origin", "main")
    prof = Profile.model_validate({
        "name": "cicdtest", "title": "CI/CD test", "situation": "brownfield",
        "workspaces": [{"id": "app", "path": ".", "shape": "backend", "stack": ["python"]}],
        "workflows": ["tdd"], "integrations": ["github", "ci", "cicd"],
        "answers": {"integration-cicd": {
            "deploy_staging_command": "python -c \"print('deployed staging')\"",
            "smoke_staging_command": "python -c \"print('staging ok')\"",
            "deploy_production_command": "python -c \"print('deployed production')\"",
            "smoke_production_command": "python -c \"import sys; print('prod down'); sys.exit(3)\"",
            "rollback_command": "python -c \"print('rolled back')\""}},
    })
    out = proj / ".factory"
    res = assemble(prof, out)
    assert "integration-cicd" in [m.id for m in res.modules] and "integration-ci" in [m.id for m in res.modules]
    # the factory folder must not show in the project's git status
    (proj / ".git" / "info").mkdir(exist_ok=True)
    with open(proj / ".git" / "info" / "exclude", "a", encoding="utf-8") as f:
        f.write("\n.factory/\n")
    (out / "knowledge").mkdir(exist_ok=True)
    (out / "knowledge" / "build_status.json").write_text(json.dumps({"repos": [{
        "repo": "app", "cwd": ".", "build_command": [sys.executable, "-c", "import app"],
        "test_command": [sys.executable, "-c", "import app; assert app.add(1, 2) == 3"]}]}), encoding="utf-8")
    fake_dir = base / "fakeci"
    fake_dir.mkdir()
    return {"base": base, "proj": proj, "factory": out, "remote": remote, "bin": make_fake_bin(base), "fake": fake_dir}


def set_fake(fac, tool: str, conf: dict) -> None:
    for f in fac["fake"].glob("count-*"):
        f.unlink()
    (fac["fake"] / f"{tool}.json").write_text(json.dumps(conf), encoding="utf-8")


def env_for(fac, **extra) -> dict:
    return {**os.environ, "PATH": str(fac["bin"]) + os.pathsep + os.environ.get("PATH", ""), "FAKE_CI_DIR": str(fac["fake"]),
            "PYTHONIOENCODING": "utf-8", **extra}


def run_gate(fac, name: str, run_dir: Path, *args: str, inputs=None, vars=None, artifacts=None, workspace=None, run_id="RUN-1", env=None) -> dict:
    run_dir.mkdir(parents=True, exist_ok=True)
    ctx = {"run_id": run_id, "workspace": str(workspace or fac["proj"]), "run_dir": str(run_dir), "inputs": inputs or {},
           "vars": vars or {}, "artifacts": artifacts or {}, "item": None, "round": 1}
    p = subprocess.run([sys.executable, str(fac["factory"] / "gates" / name), *args], cwd=str(workspace or fac["proj"]),
                       env={**env_for(fac), **(env or {}), "SWARM_GATE_CONTEXT": json.dumps(ctx)},
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in p.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"{name}: no verdict\n{p.stdout}\n{p.stderr}"
    return json.loads(lines[-1])


def head(fac) -> str:
    return git(fac["proj"], "rev-parse", "HEAD")


# ---------------------------------------------------------------------------
# Catalog and kernel validation
# ---------------------------------------------------------------------------


def test_module_resolves_with_ci_and_files_land(fac):
    cat = Catalog.load()
    assert set(cat.get("integration-cicd").spec.requires) == {"core", "integration-ci"}
    f = fac["factory"]
    for rel in ("gates/ci_watch.py", "gates/_cicd.py", "gates/cicd_deploy.json", "rules/cicd.md", "harnesses/ci_fix/harness.yaml",
                "harnesses/deploy/harness.yaml", "processes/ci_setup/process.yaml", "modules/integration-cicd/engine/__init__.py",
                "studio/src/modules/integration-cicd/index.tsx"):
        assert (f / rel).exists(), rel
    cfg = json.loads((f / "gates" / "cicd_deploy.json").read_text(encoding="utf-8"))
    assert cfg["rollback_command"] == "python -c \"print('rolled back')\""


def test_pipelines_validate_and_process_composes(fac):
    script = (
        "import json\n"
        "from swarm import factory\n"
        "from swarm.org import TeamLibrary, ProcessLibrary, compose, problems_for\n"
        "from swarm.registry import Library\n"
        "r = factory.root(); bad = {}\n"
        "for e in Library(r/'harnesses').list():\n"
        "    if e.problems: bad['harness:'+e.id] = e.problems\n"
        "ids = [e.id for e in Library(r/'harnesses').list()]\n"
        "pr = ProcessLibrary(r/'processes').get('ci_setup'); team = TeamLibrary(r/'teams').get('software')\n"
        "probs = problems_for(team, pr)\n"
        "g = compose(team, pr).validate_graph() if not probs else probs\n"
        "print(json.dumps({'bad': bad, 'ids': ids, 'compose': g}))\n"
    )
    p = subprocess.run(["uv", "run", "--quiet", "--project", str(KERNEL), "python", "-c", script],
                       env={**os.environ, "FACTORY_ROOT": str(fac["factory"])}, capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stderr[-2000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["bad"] == {}
    assert {"ci_fix", "deploy"} <= set(out["ids"])
    assert not out["compose"]


# ---------------------------------------------------------------------------
# CI fix gates
# ---------------------------------------------------------------------------


def target_doc(fac, run_dir: Path, branch="main", path=None) -> Path:
    d = run_dir / "ci"
    d.mkdir(parents=True, exist_ok=True)
    doc = {"target": "", "kind": "current", "repos": [{"id": "app", "repo": str(fac["proj"]), "path": str(path or fac["proj"]),
                                                     "branch": branch, "provider": "github", "platform": "GitHub Actions"}]}
    (d / "target.json").write_text(json.dumps(doc), encoding="utf-8")
    return d / "target.json"


def test_target_current_branch_and_a_named_branch_get_a_worktree(fac, tmp_path):
    v = run_gate(fac, "cicd_target.py", tmp_path / "r1")
    assert v["passed"], v
    assert v["vars"]["ci_branch"] == "main" and v["vars"]["ci_provider"] == "github"
    assert Path(v["vars"]["ci_path"]).resolve() == fac["proj"].resolve()
    assert "build_status" not in v["artifacts"]  # fixed in place: knowledge applies as is

    git(fac["proj"], "branch", "feature-x")
    v = run_gate(fac, "cicd_target.py", tmp_path / "r2", inputs={"target": "feature-x"}, run_id="RUN-WT")
    assert v["passed"], v
    wt = Path(v["vars"]["ci_path"])
    assert wt.is_dir() and "cifix-RUN-WT" in str(wt)
    assert git(wt, "rev-parse", "--abbrev-ref", "HEAD") == "feature-x"
    bs = json.loads(Path(v["artifacts"]["build_status"]).read_text(encoding="utf-8"))
    assert Path(bs["repos"][0]["cwd"]).resolve() == wt.resolve()
    git(fac["proj"], "worktree", "remove", "--force", str(wt))

    v = run_gate(fac, "cicd_target.py", tmp_path / "r3", inputs={"target": "no-such-branch"})
    assert not v["passed"] and "no-such-branch" in v["reason"]


def test_target_from_a_work_run_uses_its_worktree(fac, tmp_path):
    runs = fac["factory"] / "runs"
    wt = fac["base"] / "wt-run"
    git(fac["proj"], "worktree", "add", "-q", "-b", "factory/run-9-x", str(wt))
    (runs / "RUN-9").mkdir(parents=True, exist_ok=True)
    (runs / "RUN-9" / "branches.json").write_text(json.dumps({"workspace": str(wt), "original": str(fac["proj"]), "repos": [
        {"repo": str(fac["proj"]), "worktree": str(wt), "branch": "factory/run-9-x", "base": head(fac), "base_branch": "main"}]}), encoding="utf-8")
    v = run_gate(fac, "cicd_target.py", tmp_path / "r", inputs={"target": "RUN-9"})
    assert v["passed"], v
    assert Path(v["vars"]["ci_path"]).resolve() == wt.resolve() and v["vars"]["ci_branch"] == "factory/run-9-x"
    git(fac["proj"], "worktree", "remove", "--force", str(wt))


def test_fetch_logs_writes_failures_with_excerpt(fac, tmp_path):
    sha = head(fac)
    set_fake(fac, "gh", {"run list": [gh_run(sha, conclusion="failure"), gh_run("old", rid=99)],
                         "run view --json jobs": JOBS_RED, "run view --log-failed": LOG_RED})
    run_dir = tmp_path / "r"
    target_doc(fac, run_dir)
    v = run_gate(fac, "cicd_fetch_logs.py", run_dir)
    assert v["passed"] and v["vars"]["ci_red"] is True and v["vars"]["ci_green"] is False, v
    md = (run_dir / "ci" / "failures.md").read_text(encoding="utf-8")
    assert "Failed job: **test** (steps: Run tests)" in md and "assert 3 == 4" in md
    assert "noise line" in md  # the end of the log is kept too
    logs = list((run_dir / "ci" / "logs").glob("*.log"))
    assert logs and "FAILED tests/test_x.py" in logs[0].read_text(encoding="utf-8")


def test_fetch_logs_green_and_no_runs(fac, tmp_path):
    set_fake(fac, "gh", {"run list": [gh_run(head(fac))]})
    target_doc(fac, tmp_path / "g")
    v = run_gate(fac, "cicd_fetch_logs.py", tmp_path / "g")
    assert v["passed"] and v["vars"]["ci_green"] is True and not v["vars"]["ci_red"]
    set_fake(fac, "gh", {"run list": []})
    target_doc(fac, tmp_path / "n")
    v = run_gate(fac, "cicd_fetch_logs.py", tmp_path / "n")
    assert not v["passed"] and "no CI run" in v["reason"]


def test_ci_watch_pass_fail_timeout_and_unpushed(fac, tmp_path):
    sha = head(fac)
    fast = {"CICD_WATCH_POLL_S": "0.05", "CICD_WATCH_TIMEOUT_S": "5", "CICD_WATCH_APPEAR_S": "5"}
    # running, then green
    set_fake(fac, "gh", {"run list": {"seq": [[gh_run(sha, status="in_progress")], [gh_run(sha, status="in_progress")], [gh_run(sha)]]}})
    target_doc(fac, tmp_path / "a")
    v = run_gate(fac, "ci_watch.py", tmp_path / "a", env=fast)
    assert v["passed"] and v["vars"]["ci_green"] is True, v
    # red: new failures for the next round
    set_fake(fac, "gh", {"run list": [gh_run(sha, conclusion="failure")], "run view --json jobs": JOBS_RED, "run view --log-failed": LOG_RED})
    target_doc(fac, tmp_path / "b")
    v = run_gate(fac, "ci_watch.py", tmp_path / "b", env=fast)
    assert not v["passed"] and v["vars"]["ci_green"] is False and not v["vars"]["ci_stopped"], v
    assert "assert 3 == 4" in (tmp_path / "b" / "ci" / "failures.md").read_text(encoding="utf-8")
    # never finishes: bounded wait, the loop stops
    set_fake(fac, "gh", {"run list": [gh_run(sha, status="in_progress")]})
    target_doc(fac, tmp_path / "c")
    t0 = time.monotonic()
    v = run_gate(fac, "ci_watch.py", tmp_path / "c", env={**fast, "CICD_WATCH_TIMEOUT_S": "1"})
    assert time.monotonic() - t0 < 30
    assert not v["passed"] and v["vars"]["ci_stopped"] is True and v["vars"]["ci_conclusion"] == "timeout", v
    # no run ever starts for the commit
    set_fake(fac, "gh", {"run list": [gh_run("someothersha")]})
    target_doc(fac, tmp_path / "d")
    v = run_gate(fac, "ci_watch.py", tmp_path / "d", env={**fast, "CICD_WATCH_APPEAR_S": "0.3"})
    assert not v["passed"] and v["vars"]["ci_stopped"] and "no CI run started" in v["reason"]
    # a local commit that is not on origin is not watched
    git(fac["proj"], "commit", "-q", "--allow-empty", "-m", "local only")
    target_doc(fac, tmp_path / "e")
    v = run_gate(fac, "ci_watch.py", tmp_path / "e", env=fast)
    assert not v["passed"] and v["vars"]["ci_stopped"] and "not on origin" in v["reason"]
    git(fac["proj"], "reset", "-q", "--hard", sha)


def test_push_needs_permission_or_approval(fac, tmp_path):
    run_dir = tmp_path / "p"
    target_doc(fac, run_dir)
    v = run_gate(fac, "cicd_push.py", run_dir, "approve_push")
    assert not v["passed"] and v["vars"]["ci_stopped"] and "nobody approved" in v["reason"]
    q = run_dir / "questions"
    q.mkdir(parents=True)
    (q / "q1.json").write_text(json.dumps({"id": "q1", "phase_id": "approve_push", "kind": "approval", "status": "answered",
                                           "decision": "reject", "answer": "not now", "answered_at": "2026-12-14T10:00:00Z"}), encoding="utf-8")
    v = run_gate(fac, "cicd_push.py", run_dir, "approve_push")
    assert not v["passed"] and "not now" in v["reason"]
    (q / "q2.json").write_text(json.dumps({"id": "q2", "phase_id": "approve_push", "kind": "approval", "status": "answered",
                                           "decision": "approve", "answered_at": "2026-12-14T11:00:00Z"}), encoding="utf-8")
    v = run_gate(fac, "cicd_push.py", run_dir, "approve_push")
    assert not v["passed"] and "nothing to push" in v["reason"]  # no new commit
    (fac["proj"] / "fix.txt").write_text("fix\n", encoding="utf-8")
    git(fac["proj"], "add", "fix.txt")
    git(fac["proj"], "commit", "-q", "-m", "Fix CI")
    new = head(fac)
    v = run_gate(fac, "cicd_push.py", run_dir, "approve_push")
    assert v["passed"], v
    assert git(fac["remote"], "rev-parse", "main") == new
    # allowed by the run's input, no question needed
    (fac["proj"] / "fix2.txt").write_text("fix\n", encoding="utf-8")
    git(fac["proj"], "add", "fix2.txt")
    git(fac["proj"], "commit", "-q", "-m", "Fix CI 2")
    v = run_gate(fac, "cicd_push.py", tmp_path / "p2", inputs={"push": True}, artifacts={"ci_target": str(target_doc(fac, tmp_path / "p2"))})
    assert v["passed"] and "permission" in v["reason"]


def test_regression_floor_runs_in_the_fix_folder(fac, tmp_path):
    v = run_gate(fac, "regression_floor.py", tmp_path / "f")
    assert v["passed"], v


# ---------------------------------------------------------------------------
# Set up CI: the configuration check
# ---------------------------------------------------------------------------


def test_yaml_check(fac, tmp_path):
    assert run_gate(fac, "cicd_yaml_check.py", tmp_path / "y")["passed"]
    ws = tmp_path / "ws"
    ws.mkdir()
    git(ws, "init", "-q")
    v = run_gate(fac, "cicd_yaml_check.py", tmp_path / "y2", workspace=ws)
    assert not v["passed"] and "no CI configuration" in v["reason"]
    (ws / ".gitlab-ci.yml").write_text("stages: [test]\ntest:\n  stage: build\n  image: python\n", encoding="utf-8")
    v = run_gate(fac, "cicd_yaml_check.py", tmp_path / "y3", workspace=ws)
    assert not v["passed"] and "no `script`" in v["reason"] and "stage 'build'" in v["reason"]
    (ws / ".gitlab-ci.yml").write_text("test:\n  script: [pytest]\n", encoding="utf-8")
    assert run_gate(fac, "cicd_yaml_check.py", tmp_path / "y4", workspace=ws)["passed"]
    (ws / ".github" / "workflows").mkdir(parents=True)
    (ws / ".github" / "workflows" / "bad.yml").write_text("on: push\njobs:\n  t:\n    steps: [ {name: x\n", encoding="utf-8")
    v = run_gate(fac, "cicd_yaml_check.py", tmp_path / "y5", workspace=ws)
    assert not v["passed"] and "not valid YAML" in v["reason"]


# ---------------------------------------------------------------------------
# Deploy gates
# ---------------------------------------------------------------------------


def approve(run_dir: Path, phase: str, decision: str = "approve") -> None:
    q = run_dir / "questions"
    q.mkdir(parents=True, exist_ok=True)
    (q / f"{phase}.json").write_text(json.dumps({"id": phase, "phase_id": phase, "kind": "approval", "status": "answered",
                                                 "decision": decision, "answered_at": "2026-12-14T12:00:00Z"}), encoding="utf-8")


def deployments(fac) -> list[dict]:
    return json.loads((fac["factory"] / "knowledge" / "deployments.json").read_text(encoding="utf-8"))["deployments"]


def test_deploy_flow_with_smoke_failure_and_rollback(fac, tmp_path):
    rd = tmp_path / "d"
    rid = "DEPLOY-1"
    v = run_gate(fac, "cicd_deploy_plan.py", rd, run_id=rid)
    assert v["passed"] and v["vars"]["has_staging"] and v["vars"]["has_production"], v
    assert "No earlier successful deployment" in (rd / "deploy" / "plan.md").read_text(encoding="utf-8")
    # nothing ships without an approval
    v = run_gate(fac, "cicd_approval.py", rd, "approve_staging", "staging", run_id=rid)
    assert not v["passed"] and "approval" in v["reason"]
    approve(rd, "approve_staging")
    assert run_gate(fac, "cicd_approval.py", rd, "approve_staging", "staging", run_id=rid)["passed"]
    v = run_gate(fac, "cicd_deploy.py", rd, "staging", run_id=rid)
    assert v["passed"] and v["vars"]["staging_deployed"], v
    assert "deployed staging" in (rd / "deploy" / "staging.log").read_text(encoding="utf-8")
    v = run_gate(fac, "cicd_smoke.py", rd, "staging", run_id=rid)
    assert v["passed"] and v["vars"]["staging_smoke"] == "passed"
    approve(rd, "approve_production")
    assert run_gate(fac, "cicd_approval.py", rd, "approve_production", "production", run_id=rid)["passed"]
    assert run_gate(fac, "cicd_deploy.py", rd, "production", run_id=rid)["vars"]["production_deployed"]
    v = run_gate(fac, "cicd_smoke.py", rd, "production", run_id=rid)
    assert not v["passed"] and v["vars"]["production_failed"] and "prod down" in v["reason"]
    v = run_gate(fac, "cicd_rollback.py", rd, "production", run_id=rid)
    assert v["passed"] and v["vars"]["rolled_back"]
    v = run_gate(fac, "cicd_verdict.py", rd, "deploy", run_id=rid, vars={"staging_deployed": True, "production_deployed": True,
                                                                        "production_failed": True, "rolled_back": True})
    assert not v["passed"] and "rolled back" in v["reason"]
    recs = {d["environment"]: d for d in deployments(fac) if d["run_id"] == rid}
    assert recs["staging"]["result"] == "success" and recs["staging"]["smoke"]["status"] == "passed"
    assert recs["production"]["result"] == "rolled_back" and recs["production"]["commits"]["proj"] == head(fac)
    assert "rolled back" in recs["production"]["rollback"]["output_tail"]
    # the next plan counts commits since the last successful deployment (staging here)
    (fac["proj"] / "next.txt").write_text("x\n", encoding="utf-8")
    git(fac["proj"], "add", "next.txt")
    git(fac["proj"], "commit", "-q", "-m", "Next change")
    run_gate(fac, "cicd_deploy_plan.py", tmp_path / "d2", run_id="DEPLOY-2")
    plan = (tmp_path / "d2" / "deploy" / "plan.md").read_text(encoding="utf-8")
    assert "1 commit(s) since the deployment" in plan and "Next change" in plan


def test_deploy_reject_and_skipped_stage_and_url_smoke(fac, tmp_path):
    rd = tmp_path / "r"
    approve(rd, "approve_staging", "reject")
    v = run_gate(fac, "cicd_approval.py", rd, "approve_staging", "staging", run_id="DEPLOY-R")
    assert not v["passed"] and "reject" in v["reason"]
    assert any(d["run_id"] == "DEPLOY-R" and d["result"] == "rejected" for d in deployments(fac))

    class Ok(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200 if self.path == "/health" else 503)
            self.end_headers()
            self.wfile.write(b"fine")

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Ok)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    settings = fac["factory"] / "runs" / "module_settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    try:
        port = srv.server_address[1]
        settings.write_text(json.dumps({"integration-cicd": {"deploy_staging_command": "", "smoke_production_command": f"http://127.0.0.1:{port}/health"}}), encoding="utf-8")
        rd = tmp_path / "u"
        v = run_gate(fac, "cicd_deploy.py", rd, "staging", run_id="DEPLOY-U")
        assert v["passed"] and v["vars"]["staging_skipped"] and "skipped" in v["reason"]
        run_gate(fac, "cicd_deploy_plan.py", rd, run_id="DEPLOY-U")
        assert run_gate(fac, "cicd_deploy.py", rd, "production", run_id="DEPLOY-U")["passed"]
        v = run_gate(fac, "cicd_smoke.py", rd, "production", run_id="DEPLOY-U")
        assert v["passed"], v
        settings.write_text(json.dumps({"integration-cicd": {"smoke_production_command": f"http://127.0.0.1:{port}/down"}}), encoding="utf-8")
        run_gate(fac, "cicd_deploy.py", rd, "production", run_id="DEPLOY-V")
        v = run_gate(fac, "cicd_smoke.py", rd, "production", run_id="DEPLOY-V", env={"CICD_SMOKE_ATTEMPTS": "1"})
        assert not v["passed"] and "503" in v["reason"]
        settings.write_text(json.dumps({"integration-cicd": {"deploy_staging_command": "", "deploy_production_command": ""}}), encoding="utf-8")
        v = run_gate(fac, "cicd_deploy_plan.py", tmp_path / "none", run_id="DEPLOY-N")
        assert not v["passed"] and "no deploy command" in v["reason"]
    finally:
        srv.shutdown()
        settings.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Engine routes and CLI (in the kernel's environment, against the generated factory)
# ---------------------------------------------------------------------------

ENGINE_SCRIPT = r'''
import json, sys, argparse
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from swarm import factory, modules
import importlib.util
root = factory.root()
spec = importlib.util.spec_from_file_location("cicd_engine", root / "modules" / "integration-cicd" / "engine" / "__init__.py")
eng = importlib.util.module_from_spec(spec); spec.loader.exec_module(eng)
ctx = modules.ModuleContext(id="integration-cicd", dir=root / "modules" / "integration-cicd", meta={})
eng.register(ctx)
app = FastAPI()
for r in ctx.routers:
    app.include_router(r, prefix="/api/m/integration-cicd")
c = TestClient(app)
out = {}
out["health"] = c.get("/api/m/integration-cicd/health").json()
out["status"] = c.get("/api/m/integration-cicd/status?refresh=true").json()
out["jobs"] = c.get("/api/m/integration-cicd/jobs?run=https://github.com/acme/app/actions/runs/101").json()
out["logs"] = c.get("/api/m/integration-cicd/logs?run=101").json()
out["logs_full"] = c.get("/api/m/integration-cicd/logs?run=101&full=true").json()
out["bad_run"] = c.get("/api/m/integration-cicd/logs?run=nonsense").status_code
out["work"] = c.get("/api/m/integration-cicd/work/RUN-W").json()
out["work_missing"] = c.get("/api/m/integration-cicd/work/NOPE-1").status_code
out["deployments"] = c.get("/api/m/integration-cicd/deployments").json()
out["settings"] = sorted(ctx.settings_schema)
cmd = ctx.commands[0]
p = argparse.ArgumentParser(); cmd.setup(p)
import io, contextlib
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = cmd.run(p.parse_args(["logs", "101"]))
out["cli_logs"] = [code, buf.getvalue()]
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = cmd.run(p.parse_args(["status"]))
out["cli_status"] = [code, buf.getvalue()]
print(json.dumps(out))
'''


def test_engine_routes_and_cli(fac):
    sha = head(fac)
    git(fac["proj"], "push", "-q", "origin", "main")
    # the default branch is red; a work branch is pushed and running
    set_fake(fac, "gh", {"run list": [gh_run(sha, conclusion="failure"), gh_run(sha, name="Lint", rid=102),
                                      gh_run("abc", branch="factory/run-w", status="in_progress", rid=103)],
                         "run view --json jobs": JOBS_RED, "run view --log-failed": LOG_RED, "auth status": "ok"})
    wt = fac["base"] / "wt-w"
    git(fac["proj"], "worktree", "add", "-q", "-b", "factory/run-w", str(wt))
    git(wt, "push", "-q", "origin", "factory/run-w")
    rd = fac["factory"] / "runs" / "RUN-W"
    rd.mkdir(parents=True, exist_ok=True)
    (rd / "branches.json").write_text(json.dumps({"workspace": str(wt), "original": str(fac["proj"]), "repos": [
        {"repo": str(fac["proj"]), "worktree": str(wt), "branch": "factory/run-w", "base": sha, "base_branch": "main"}]}), encoding="utf-8")
    dep = fac["factory"] / "knowledge" / "deployments.json"
    if not dep.exists():
        dep.write_text(json.dumps({"deployments": [{"id": "D-1-production", "run_id": "D-1", "environment": "production",
                                                    "at": "2026-12-14T10:00:00Z", "commits": {"proj": sha}, "result": "success"}]}), encoding="utf-8")
    p = subprocess.run(["uv", "run", "--quiet", "--extra", "dev", "--project", str(KERNEL), "python", "-c", ENGINE_SCRIPT],
                       env=env_for(fac, FACTORY_ROOT=str(fac["factory"])), capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stderr[-3000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["health"]["tools"] == {"github": True, "gitlab": True}
    ws = out["status"]["workspaces"][0]
    assert ws["provider"] == "github" and ws["ci_files"] == [".github/workflows/ci.yml"] and ws["branch"] == "main"
    assert ws["current"]["state"] == "failing" and [r["name"] for r in ws["current"]["runs"]] == ["CI", "Lint"]
    assert ws["current"]["runs"][0]["duration_s"] == 180
    assert out["status"]["default_red"] == ["app"]
    assert [j["name"] for j in out["jobs"]["jobs"]] == ["test", "build"] and out["jobs"]["jobs"][0]["failed_steps"] == ["Run tests"]
    assert "assert 3 == 4" in out["logs"]["text"] and out["logs"]["text"].count("noise line") < 70
    assert out["logs_full"]["text"].count("noise line") == 100
    assert out["bad_run"] == 400 or out["bad_run"] == 502
    w = out["work"]
    assert w["isolated"] and w["repos"][0]["pushed"] and w["repos"][0]["ci"]["state"] == "running"
    assert out["work_missing"] == 404
    assert out["deployments"]["configured"] and out["deployments"]["stages"]["production"]["deploy"].startswith("python")
    assert any(d["environment"] == "production" for d in out["deployments"]["deployments"])
    assert out["settings"] == sorted(["deploy_staging_command", "smoke_staging_command", "deploy_production_command",
                                      "smoke_production_command", "rollback_command"])
    assert out["cli_logs"][0] == 0 and "assert 3 == 4" in out["cli_logs"][1]
    assert out["cli_status"][0] == 1 and "failing" in out["cli_status"][1] and "default branch red in: app" in out["cli_status"][1]
    git(fac["proj"], "worktree", "remove", "--force", str(wt))


def test_engine_degrades_without_the_cli(fac):
    script = ENGINE_SCRIPT.replace('out["jobs"]', 'out["_jobs"]')
    env = env_for(fac, FACTORY_ROOT=str(fac["factory"]))
    env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if p != str(fac["bin"]) and not (Path(p) / ("gh.exe" if os.name == "nt" else "gh")).exists())
    p = subprocess.run(["uv", "run", "--quiet", "--extra", "dev", "--project", str(KERNEL), "python", "-c",
                        "import json\n" + script.split("out = {}")[0] + "out = {}\n"
                        "out['status'] = c.get('/api/m/integration-cicd/status?refresh=true').json()\n"
                        "out['logs'] = c.get('/api/m/integration-cicd/logs?run=101')\n"
                        "print(json.dumps({'status': out['status'], 'logs': [out['logs'].status_code, out['logs'].json()]}))\n"],
                       env=env, capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stderr[-3000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])
    ws = out["status"]["workspaces"][0]
    assert ws["provider"] == "github" and ws["cli_installed"] is False and ws["current"] is None
    assert out["logs"][0] == 502 and "not installed" in out["logs"][1]["detail"]


def test_gitlab_through_glab(fac, tmp_path, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location("cicd_lib_t", fac["factory"] / "gates" / "_cicd.py")
    L = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(L)
    repo = tmp_path / "gl"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "remote", "add", "origin", "git@gitlab.example.org:group/sub/app.git")
    assert L.detect(repo)[0] == "gitlab"
    (repo / ".gitlab-ci.yml").write_text("test:\n  script: [pytest]\n", encoding="utf-8")
    assert L.detect(repo) == ("gitlab", ".gitlab-ci.yml in the repository")
    proj = "projects/group%2Fsub%2Fapp"
    set_fake(fac, "glab", {
        f"api {proj}/pipelines": [
            {"id": 7, "iid": 3, "status": "failed", "ref": "main", "sha": "s1", "web_url": "https://gitlab.example.org/group/sub/app/-/pipelines/7",
             "created_at": "2026-12-14T10:00:00Z", "updated_at": "2026-12-14T10:05:00Z", "source": "push"},
            {"id": 6, "status": "running", "ref": "dev", "sha": "s0", "created_at": "2026-12-14T09:00:00Z"}],
        f"api {proj}/pipelines/7/jobs": [
            {"id": 70, "name": "unit", "stage": "test", "status": "failed", "web_url": "https://gitlab.example.org/j/70", "duration": 61.2},
            {"id": 71, "name": "lint", "stage": "test", "status": "failed", "allow_failure": True},
            {"id": 72, "name": "build", "stage": "build", "status": "success"}],
        f"api {proj}/jobs/70/trace": "\x1b[31mERROR: test_add failed\x1b[0m\nJob failed: exit code 1\n",
    })
    monkeypatch.setenv("PATH", str(fac["bin"]) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("FAKE_CI_DIR", str(fac["fake"]))
    runs = L.list_runs("gitlab", repo, "main")
    assert len(runs) == 1 and runs[0]["state"] == "failing" and runs[0]["duration_s"] == 300 and runs[0]["id"] == "7"
    jobs = L.jobs("gitlab", repo, "7")
    assert [j["state"] for j in jobs] == ["failing", "passing", "passing"]  # allowed-to-fail counts as neutral
    log = L.failed_log("gitlab", repo, L.run_id_from("https://gitlab.example.org/group/sub/app/-/pipelines/7"))
    assert "ERROR: test_add failed" in log and "\x1b" not in log and "job unit" in log
