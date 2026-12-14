"""feature-branch-per-work and workflow-code-review: catalog shape, the review process composing with its
team, the findings gate with fake contexts, the branch engine against a real temporary git repository
(states, merge, discard, pull request without a remote, clean-up), and the module routes and CLI
commands through the kernel engine."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from msf.catalog import Catalog, repo_root

ROOT = repo_root()
KERNEL = ROOT / "kernel" / "engine"
if str(KERNEL) not in sys.path:
    sys.path.append(str(KERNEL))  # swarm.branches / swarm.org (pydantic + yaml only)

BR = ROOT / "modules" / "feature-branch-per-work"
CR = ROOT / "modules" / "workflow-code-review"
GATE = CR / "gates" / "review_findings_check.py"
COMMON = ROOT / "modules" / "core" / "gates" / "_common.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


core = _load(BR / "engine" / "core.py", "branch_per_work_core_test")
review = _load(CR / "engine" / "core.py", "code_review_core_test")


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------


def test_modules_are_in_the_catalog():
    cat = Catalog.load()
    br = cat.get("feature-branch-per-work")
    assert br.spec.category == "feature" and "branches" in br.spec.kernel_features and br.spec.requires == ["core"]
    for words in ("factory/<run-id>", "not** carried", "Nothing is pushed"):
        assert words in br.spec.description
    cr = cat.get("workflow-code-review")
    assert cr.spec.category == "workflow" and cr.spec.requires == ["core"]
    recipe = yaml.safe_load((CR / "recipes" / "review_pr.yaml").read_text(encoding="utf-8"))
    assert recipe["process_id"] == "code_review" and recipe["team_id"] == "review_team"
    assert recipe["task_prompt"] == "Which pull request or branch?"


def test_review_process_composes_with_its_team():
    from swarm.org import ProcessSpec, TeamSpec, compose, problems_for, resolve_assignments

    team = TeamSpec.model_validate(yaml.safe_load((CR / "teams" / "review_team" / "team.yaml").read_text(encoding="utf-8")))
    proc = ProcessSpec.model_validate(yaml.safe_load((CR / "processes" / "code_review" / "process.yaml").read_text(encoding="utf-8")))
    assert problems_for(team, proc) == []
    spec = compose(team, proc)
    assert spec.validate_graph() == []
    assert [s.id for s in proc.steps] == ["setup", "review_lenses", "synthesize", "report"]
    lenses = next(s for s in proc.steps if s.id == "review_lenses")
    assert lenses.for_each and lenses.for_each_concurrency == 3
    assert next(s for s in proc.steps if s.id == "synthesize").check == ["review_findings_check.py"]
    assert {i.name for i in proc.inputs} == {"target", "focus"} and not any(i.required for i in proc.inputs)
    assert {r.id for r in team.roles} == {"lead", "correctness_reviewer", "test_reviewer", "security_reviewer",
                                           "maintainability_reviewer", "performance_reviewer"}
    assert all(a["owner"] == "lead" for a in resolve_assignments(team, proc))
    text = (CR / "processes" / "code_review" / "process.yaml").read_text(encoding="utf-8")
    assert "--kind approval" in text and "gh pr review" in text and "gh pr diff" in text and "git diff HEAD" in text


# ---------------------------------------------------------------------------
# The findings gate (fake contexts)
# ---------------------------------------------------------------------------

DIFF = """diff --git a/src/orders.py b/src/orders.py
index 1111111..2222222 100644
--- a/src/orders.py
+++ b/src/orders.py
@@ -10,6 +10,9 @@ def total(items):
     s = 0
     for i in items:
         s += i.price
+    if s < 0:
+        s = 0
+    return s
@@ -40,3 +43,4 @@ def refund(order):
     pay(order)
+    pay(order)
diff --git a/src/new_mod.py b/src/new_mod.py
new file mode 100644
--- /dev/null
+++ b/src/new_mod.py
@@ -0,0 +1,5 @@
+def f():
+    return 1
+
+def g():
+    return 2
"""


def _finding(**kw):
    base = {"id": "F1", "severity": "major", "lens": "correctness", "file": "src/orders.py", "line": 44,
            "title": "Refund pays twice", "explanation": "pay() is called twice.", "suggestion": "Call it once."}
    base.update(kw)
    return base


@pytest.fixture
def gate_env(tmp_path):
    fac = tmp_path / "proj" / ".factory"
    (fac / "gates").mkdir(parents=True)
    shutil.copy(COMMON, fac / "gates" / "_common.py")
    shutil.copy(GATE, fac / "gates" / GATE.name)
    ws = tmp_path / "proj" / "app"
    (ws / "src").mkdir(parents=True)
    (ws / "src" / "orders.py").write_text("\n".join(f"line {i}" for i in range(1, 61)) + "\n", encoding="utf-8")
    (ws / "src" / "util.py").write_text("a = 1\nb = 2\n", encoding="utf-8")
    run = tmp_path / "run"
    run.mkdir()
    (run / "review.diff").write_text(DIFF, encoding="utf-8")

    def go(findings_doc=None, *, diff=True):
        if findings_doc is not None:
            (run / "findings.json").write_text(json.dumps(findings_doc), encoding="utf-8")
        if not diff and (run / "review.diff").exists():
            (run / "review.diff").unlink()
        ctx = {"run_id": "R", "workspace": str(ws), "run_dir": str(run), "inputs": {}, "vars": {}, "artifacts": {}}
        env = {**os.environ, "SWARM_GATE_CONTEXT": json.dumps(ctx), "PYTHONPATH": ""}
        proc = subprocess.run([sys.executable, str(fac / "gates" / GATE.name)], env=env, capture_output=True, text=True, timeout=60)
        assert proc.stdout.strip(), proc.stderr
        return json.loads(proc.stdout.strip().splitlines()[-1])

    return go


def _doc(findings, verdict="request_changes", summary="Adds refunds; one defect."):
    return {"target": "pull request #7", "verdict": verdict, "summary": summary, "findings": findings}


def test_gate_requires_the_findings_file(gate_env):
    v = gate_env()
    assert not v["passed"] and "no findings" in v["reason"]


def test_gate_passes_a_sound_review(gate_env):
    v = gate_env(_doc([
        _finding(),
        _finding(id="F2", severity="minor", lens="maintainability", file="src/new_mod.py", line=4, suggestion=""),
        _finding(id="F3", severity="nit", lens="tests", file="src/util.py", line=2, suggestion=""),  # context, in the workspace
        _finding(id="F4", severity="minor", lens="performance", file="src/orders.py", line=None),  # whole file
    ], verdict="comment"))
    assert v["passed"], v["reason"]
    assert v["detail"]["by_severity"] == {"blocker": 0, "major": 1, "minor": 2, "nit": 1}
    assert v["vars"]["review_verdict"] == "comment"


def test_gate_accepts_an_empty_review(gate_env):
    v = gate_env(_doc([], verdict="approve", summary="Small, tested, sound."))
    assert v["passed"], v["reason"]


@pytest.mark.parametrize("bad, words", [
    (_finding(severity="critical"), "severity"),
    (_finding(lens="vibes"), "lens"),
    (_finding(title=""), "no title"),
    (_finding(suggestion=""), "without a suggestion"),
    (_finding(file="src/ghost.py"), "neither in the reviewed diff nor in the workspace"),
    (_finding(file="src/new_mod.py", line=90), "outside the diff"),
    (_finding(line=0), "not a line"),
    (_finding(line="twelve"), "not a number"),
    (_finding(file=""), "cites no file"),
])
def test_gate_refuses_bad_findings(gate_env, bad, words):
    v = gate_env(_doc([bad]))
    assert not v["passed"] and words in v["reason"], v["reason"]


def test_gate_refuses_shape_problems(gate_env):
    v = gate_env([_finding()])
    assert not v["passed"] and "bare list" in v["reason"]
    v = gate_env(_doc([_finding(), _finding()]))
    assert not v["passed"] and "used twice" in v["reason"]
    v = gate_env(_doc([_finding(severity="blocker")], verdict="approve"))
    assert not v["passed"] and "approve with 1 blocker" in v["reason"]
    v = gate_env(_doc([], verdict="lgtm", summary=""))
    assert not v["passed"] and "verdict" in v["reason"] and "summary" in v["reason"]


def test_gate_without_a_saved_diff_checks_the_workspace(gate_env):
    v = gate_env(_doc([_finding(line=12)]), diff=False)
    assert v["passed"] and "workspace only" in v["reason"]
    v = gate_env(_doc([_finding(file="src/new_mod.py", line=2)]), diff=False)
    assert not v["passed"]


# ---------------------------------------------------------------------------
# Branch per work: a real temporary repository
# ---------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          capture_output=True, text=True, check=True).stdout


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-q", "-b", "main")
    (path / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", "init")
    return path


@pytest.fixture
def world(tmp_path, monkeypatch):
    froot = tmp_path / "proj" / ".factory"
    (froot / "runs").mkdir(parents=True)
    monkeypatch.setenv("FACTORY_ROOT", str(froot))
    monkeypatch.delenv("SWARM_RUNS", raising=False)
    from swarm import factory

    factory.reload()
    repo = _repo(tmp_path / "proj" / "app")
    data = froot / "runs" / "modules" / "feature-branch-per-work"
    yield {"root": froot, "repo": repo, "data": data}
    factory.reload()


def _run(w, run_id: str, title: str, *, status="completed", commits=(), uncommitted=None, process="tdd"):
    from swarm import branches

    plan = branches.prepare(w["repo"], run_id, title)
    d = w["root"] / "runs" / run_id
    d.mkdir(parents=True)
    branches.save(d, plan)
    (d / "run_state.json").write_text(json.dumps({
        "run_id": run_id, "status": status, "title": title, "process_id": process, "team_id": "software",
        "created_at": "2026-12-14T10:00:00+00:00", "finished_at": None if status == "running" else "2026-12-14T10:30:00+00:00",
        "inputs": {"task": title}, "workspace": str(plan.workspace), "run_dir": str(d),
    }), encoding="utf-8")
    for name, text, msg in commits:
        (plan.workspace / name).write_text(text, encoding="utf-8")
        _git(plan.workspace, "add", "-A")
        _git(plan.workspace, "commit", "-qm", msg)
    if uncommitted:
        (plan.workspace / uncommitted[0]).write_text(uncommitted[1], encoding="utf-8")
    return d, plan


def test_branches_list_states_and_order(world):
    _run(world, "RUN-A", "Add search", commits=[("search.py", "def s(): ...\n", "Add search"), ("app.py", "x = 2\n", "Use x = 2")])
    _run(world, "RUN-B", "Read only exploration")
    _run(world, "RUN-C", "Still going", status="running", commits=[("c.py", "c = 1\n", "Start c")])
    _run(world, "RUN-D", "Left uncommitted", uncommitted=("d.py", "d = 1\n"))
    items = core.all_branches(world["data"])
    by = {b["run_id"]: b for b in items}
    assert by["RUN-A"]["state"] == "waiting" and by["RUN-A"]["waiting"]
    assert by["RUN-D"]["state"] == "waiting" and by["RUN-D"]["totals"]["uncommitted"]
    assert by["RUN-B"]["state"] == "empty" and by["RUN-C"]["state"] == "running"
    assert [b["state"] for b in items][:2] == ["waiting", "waiting"]
    a = by["RUN-A"]
    r = a["repos"][0]
    assert r["branch"] == "factory/run-a-add-search" and r["base_branch"] == "main" and r["current_branch"] == "main"
    assert [c["subject"] for c in r["commit_list"]] == ["Use x = 2", "Add search"]
    assert set(r["files"]) == {"app.py", "search.py"} and r["additions"] >= 2 and r["worktree_exists"]
    assert a["can_merge"] and not a["can_pr"] and not r["has_origin"]  # no remote: no pull request
    assert core.summary(items) == {"waiting": 2, "empty": 1, "running": 1}


def test_merge_discard_pr_and_cleanup(world):
    da, plan_a = _run(world, "RUN-A", "Add search", commits=[("search.py", "def s(): ...\n", "Add search")])
    _run(world, "RUN-B", "Throw away", commits=[("tmp.py", "t = 1\n", "Try something")])
    _run(world, "RUN-E", "Nothing")
    _run(world, "RUN-R", "Running", status="running", commits=[("r.py", "r = 1\n", "r")])

    with pytest.raises(core.ActionError) as e:
        core.merge("RUN-R", world["data"])
    assert e.value.status == 409
    with pytest.raises(core.ActionError) as e:
        core.merge("NOPE", world["data"])
    assert e.value.status == 404

    # Open PR without a remote: nothing pushed, reported, still waiting.
    res = core.open_pr("RUN-A", world["data"])
    assert not res["ok"] and res["results"][0]["result"] == "no remote to push to" and res["branch"]["state"] == "waiting"

    # The person's own uncommitted edit blocks the merge.
    (world["repo"] / "app.py").write_text("x = 1  # mine\n", encoding="utf-8")
    assert not core.describe(da, world["data"])["can_merge"]
    res = core.merge("RUN-A", world["data"])
    assert not res["ok"] and res["results"][0]["result"].startswith("refused")
    _git(world["repo"], "checkout", "--", "app.py")

    res = core.merge("RUN-A", world["data"])
    assert res["ok"] and res["results"][0]["result"] == "merged" and res["branch"]["state"] == "merged"
    assert (world["repo"] / "search.py").exists()

    res = core.discard("RUN-B", world["data"])
    assert res["ok"] and res["branch"]["state"] == "discarded"
    assert res["branch"]["totals"]["commits"] == 1 and not res["branch"]["can_discard"]  # what was thrown away stays visible
    assert "factory/run-b" not in _git(world["repo"], "branch")

    out = core.cleanup(world["data"])
    assert {x["run_id"] for x in out["removed"]} == {"RUN-A", "RUN-E"}
    by = {b["run_id"]: b for b in core.all_branches(world["data"])}
    assert by["RUN-A"]["state"] == "merged" and by["RUN-A"]["totals"]["worktrees"] == 0
    assert by["RUN-E"]["state"] == "empty" and not any(r["branch_exists"] for r in by["RUN-E"]["repos"])
    assert by["RUN-R"]["state"] == "running" and by["RUN-R"]["totals"]["worktrees"] == 1  # untouched
    assert not plan_a.workspace.exists()
    assert core.cleanup(world["data"]) == {"removed": []}


# ---------------------------------------------------------------------------
# Routes and CLI through the kernel engine
# ---------------------------------------------------------------------------

SERVER_SCRIPT = r"""
import json, sys
from fastapi import FastAPI
from fastapi.testclient import TestClient
from swarm import modules
reg = modules.load(force=True)
assert not reg.errors, reg.errors
app = FastAPI()
for m in reg.all():
    for r in m.routers:
        app.include_router(r, prefix=f"/api/m/{m.id}")
c = TestClient(app)
out = {}
B = "/api/m/feature-branch-per-work"
out["list"] = c.get(B + "/branches").json()
out["waiting"] = c.get(B + "/branches?waiting=true").json()
out["one"] = c.get(B + "/runs/RUN-A").json()
out["missing"] = c.get(B + "/runs/NOPE").status_code
out["pr"] = c.post(B + "/runs/RUN-A/pr", json={}).json()
out["merge"] = c.post(B + "/runs/RUN-A/merge", json={}).json()
out["running"] = [c.post(B + "/runs/RUN-R/discard").status_code, c.post(B + "/runs/RUN-R/discard").json()]
out["discard"] = c.post(B + "/runs/RUN-B/discard").json()
out["cleanup"] = c.post(B + "/cleanup").json()
C = "/api/m/workflow-code-review"
out["findings"] = c.get(C + "/runs/CR-1/findings").json()
out["markdown"] = c.get(C + "/runs/CR-1/findings?format=markdown").json()
out["no_findings"] = c.get(C + "/runs/RUN-A/findings").json()
out["reviews"] = c.get(C + "/reviews").json()
out["pulls"] = c.get(C + "/pulls").status_code
out["refs"] = c.get(C + "/refs").json()
print(json.dumps(out))
"""


def _kernel(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(["uv", "run", "--quiet", "--project", str(KERNEL), *args], env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=300, check=False)


def test_routes_and_cli(world):
    _run(world, "RUN-A", "Add search", commits=[("search.py", "def s(): ...\n", "Add search")])
    _run(world, "RUN-B", "Throw away", commits=[("tmp.py", "t = 1\n", "Try")])
    _run(world, "RUN-R", "Running", status="running", commits=[("r.py", "r = 1\n", "r")])
    cr = world["root"] / "runs" / "CR-1"
    cr.mkdir()
    (cr / "run_state.json").write_text(json.dumps({"run_id": "CR-1", "status": "completed", "process_id": "code_review",
                                                   "inputs": {"task": "Review pull request #7."}, "created_at": "2026-12-14T09:00:00+00:00"}), encoding="utf-8")
    (cr / "findings.json").write_text(json.dumps(_doc([_finding(id="F2", severity="nit", suggestion=""), _finding(severity="blocker")])), encoding="utf-8")

    (world["root"] / "factory.yaml").write_text(yaml.safe_dump({"id": "t", "workspaces": [{"id": "app", "path": "app"}]}), encoding="utf-8")
    env = {**os.environ, "FACTORY_ROOT": str(world["root"]), "FACTORY_MODULES_DIR": str(ROOT / "modules"),
           "FACTORY_MODULES_ONLY": "feature-branch-per-work,workflow-code-review"}
    env.pop("SWARM_RUNS", None)

    # CLI first: list (human and JSON), then findings.
    p = _kernel(["factory", "branches"], env)
    assert p.returncode == 0, p.stderr[-2000:]
    assert "RUN-A  Waiting for your decision  Add search" in p.stdout and "factory/run-a-add-search" in p.stdout
    p = _kernel(["factory", "branches", "--json", "--waiting"], env)
    assert p.returncode == 0, p.stderr[-2000:]
    assert [b["run_id"] for b in json.loads(p.stdout)["items"]] == ["RUN-A", "RUN-B"]
    p = _kernel(["factory", "findings", "CR-1"], env)
    assert p.returncode == 0 and "**Verdict: Request changes**" in p.stdout and "### Blocker (1)" in p.stdout, p.stdout + p.stderr[-1500:]
    p = _kernel(["factory", "reviews", "--json"], env)
    assert json.loads(p.stdout)["items"][0]["run_id"] == "CR-1"
    p = _kernel(["factory", "branch", "discard", "RUN-R"], env)
    assert p.returncode == 1 and "still running" in p.stdout

    # Routes.
    p = _kernel(["python", "-c", SERVER_SCRIPT], env)
    assert p.returncode == 0, p.stderr[-3000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert [b["run_id"] for b in out["list"]["items"]][:2] == ["RUN-A", "RUN-B"] and out["list"]["counts"]["running"] == 1
    assert {b["run_id"] for b in out["waiting"]["items"]} == {"RUN-A", "RUN-B"}
    assert out["one"]["isolated"] and out["one"]["branch"]["repos"][0]["commit_list"][0]["subject"] == "Add search"
    assert out["missing"] == 404
    assert out["pr"]["ok"] is False and out["pr"]["results"][0]["result"] == "no remote to push to"
    assert out["merge"]["ok"] and out["merge"]["branch"]["state"] == "merged"
    assert out["running"][0] == 409 and "still running" in out["running"][1]["detail"]
    assert out["discard"]["branch"]["state"] == "discarded"
    assert [x["run_id"] for x in out["cleanup"]["removed"]] == ["RUN-A"]
    f = out["findings"]
    assert f["exists"] and f["is_review"] and f["verdict"] == "request_changes" and f["counts"] == {"blocker": 1, "major": 0, "minor": 0, "nit": 1}
    assert [x["id"] for x in f["findings"]] == ["F1", "F2"]  # ranked by severity
    assert "`src/orders.py:44`" in out["markdown"]["markdown"]
    assert out["no_findings"]["exists"] is False and out["no_findings"]["is_review"] is False
    assert out["reviews"]["items"][0]["verdict"] == "request_changes"
    assert out["pulls"] == 200
    assert out["refs"]["repos"][0]["current"] == "main" and not any(n.startswith("factory/") for n in out["refs"]["repos"][0]["branches"])

    # CLI actions after the routes: merge is already done, cleanup has nothing left.
    p = _kernel(["factory", "branch", "merge", "RUN-A"], env)
    assert p.returncode == 0 and "already merged" in p.stdout, p.stdout + p.stderr[-1500:]
    p = _kernel(["factory", "branch", "cleanup"], env)
    assert p.returncode == 0 and "Nothing to clean up." in p.stdout
