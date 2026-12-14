"""Branch per work: worktrees, the original checkout untouched, commit at the end, merge, discard,
gate paths remapped, and the agent told where it works."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from swarm import branches


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, text=True, check=True).stdout


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-q", "-b", "main")
    (path / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", "init")
    return path


@pytest.fixture
def froot(tmp_path, monkeypatch):
    root = tmp_path / "proj" / ".factory"
    root.mkdir(parents=True)
    monkeypatch.setenv("FACTORY_ROOT", str(root))
    from swarm import factory

    factory.reload()
    yield root
    monkeypatch.delenv("FACTORY_ROOT")
    factory.reload()


def test_single_repo_worktree_commit_merge(froot, tmp_path):
    repo = _repo(tmp_path / "proj" / "app")
    (repo / "app.py").write_text("x = 1  # my own uncommitted edit\n", encoding="utf-8")
    plan = branches.prepare(repo, "RUN-1", "Add a feature")
    assert plan is not None and plan.workspace == (froot / "worktrees" / "RUN-1").resolve()
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    branches.save(run_dir, plan)
    # The run edits the worktree only.
    (plan.workspace / "app.py").write_text("x = 2\n", encoding="utf-8")
    (plan.workspace / "new.py").write_text("y = 1\n", encoding="utf-8")
    assert (repo / "app.py").read_text(encoding="utf-8") == "x = 1  # my own uncommitted edit\n"
    assert _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    done = branches.commit_all(run_dir, "factory: Add a feature")
    assert done and done[0]["files"] == 2
    st = branches.status(run_dir)
    r = st["repos"][0]
    assert r["commits"] == 1 and set(r["files"]) == {"app.py", "new.py"} and not r["merged"]
    # The person's own dirt blocks the merge; once committed elsewhere it merges.
    res = branches.merge(run_dir, message="merge")
    assert res[0]["result"].startswith("refused")
    _git(repo, "checkout", "--", "app.py")
    res = branches.merge(run_dir, message="merge")
    assert res[0]["result"] == "merged"
    assert (repo / "new.py").exists() and branches.status(run_dir)["repos"][0]["merged"]
    branches.discard(run_dir)
    assert not plan.workspace.exists()
    assert "factory/run-1" not in _git(repo, "branch")


def test_parent_workspace_with_two_repos(froot, tmp_path):
    parent = tmp_path / "proj"
    api = _repo(parent / "api")
    web = _repo(parent / "web")
    plan = branches.prepare(parent, "RUN-2", "Cross-repo change")
    assert plan is not None and {Path(r["repo"]).name for r in plan.repos} == {"api", "web"}
    assert (plan.workspace / "api" / "app.py").exists() and (plan.workspace / "web" / "app.py").exists()
    run_dir = tmp_path / "run2"
    run_dir.mkdir()
    branches.save(run_dir, plan)
    assert branches.remap(str(api / "src"), run_dir) == str(plan.workspace / "api" / "src")
    assert branches.remap(str(tmp_path / "elsewhere"), run_dir) == str(tmp_path / "elsewhere")
    text = branches.prompt_section(run_dir)
    assert "own branch" in text and str(web) in text
    branches.discard(run_dir)


def test_no_repository_means_no_branch(froot, tmp_path):
    ws = tmp_path / "plain"
    ws.mkdir()
    assert branches.prepare(ws, "RUN-3", "x") is None


def test_gate_toolkit_runs_commands_in_the_worktree(froot, tmp_path, monkeypatch):
    import importlib.util
    import sys

    common = Path(__file__).resolve().parents[3] / "modules" / "core" / "gates" / "_common.py"
    spec = importlib.util.spec_from_file_location("gate_common_test", common)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["gate_common_test"] = mod
    spec.loader.exec_module(mod)
    repo = _repo(tmp_path / "proj" / "svc")
    plan = branches.prepare(repo, "RUN-4", "t")
    run_dir = tmp_path / "run4"
    run_dir.mkdir()
    branches.save(run_dir, plan)
    status = tmp_path / "bs.json"
    status.write_text(json.dumps({"repos": [{"repo": "svc", "cwd": str(repo), "build_command": ["python", "-c", "1"]}]}), encoding="utf-8")
    ctx = {"run_dir": str(run_dir), "artifacts": {"build_status": str(status)}, "workspace": str(plan.workspace)}
    cmds = mod.build_commands(ctx)
    assert cmds[0]["cwd"] == str(plan.workspace)
    branches.discard(run_dir)


def test_a_run_on_its_branch_ends_committed_and_the_agent_knows(froot, tmp_path, monkeypatch):
    import re

    from swarm.events import EventBus
    from swarm.org import ProcessSpec, TeamLibrary, compose
    from swarm.providers.base import AgentResponse, Usage
    from swarm.runner import Runner, create_run, prepare_inputs
    from swarm.spec import HarnessSpec, Step

    prompts = []

    class Writer:
        id = "fake"; label = "Fake"; api_key_env: tuple[str, ...] = ()

        def run(self, request, *, on_message=None, cancel=None):
            prompts.append(request.prompt)
            Path(request.cwd if hasattr(request, "cwd") and request.cwd else plan.workspace, "feature.py").write_text("def f(): ...\n", encoding="utf-8")
            for art, path in re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt):
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                Path(path).write_text("note", encoding="utf-8")
            return AgentResponse(output="ok", success=True, usage=Usage())

    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: Writer())
    repo = _repo(tmp_path / "proj" / "app")
    lib = Path(__file__).resolve().parent / "fixtures" / "library"
    base = compose(TeamLibrary(lib / "teams").get("solo"), ProcessSpec(id="p", name="P", steps=[Step(id="one", title="One")]))
    spec = HarnessSpec.model_validate({**base.model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}), "billing": {"subscription_only": False},
                                       "defaults": {**base.defaults.model_dump(), "provider": "fake", "model": "x"}})
    plan = branches.prepare(repo, "RUN-5", "write a feature")
    state = create_run(spec, tmp_path, workspace=plan.workspace, inputs={"task": "write a feature"}, runs_root=tmp_path / "runs", run_id="RUN-5")
    branches.save(state.run_dir, plan)
    prepare_inputs(spec, state)
    final = Runner(spec, tmp_path, state, EventBus()).run()
    assert final.status == "completed", final.error
    assert "You work on your own branch" in prompts[0]
    assert not (repo / "feature.py").exists()  # the person's checkout is untouched
    st = branches.status(final.run_dir)
    assert st["repos"][0]["commits"] == 1 and "feature.py" in st["repos"][0]["files"]
    branches.discard(final.run_dir)
