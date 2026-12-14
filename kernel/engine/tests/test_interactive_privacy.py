"""Interactive rendering for each coding agent, privacy of everything rendered, and running a
gate by hand."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import yaml

from swarm import factory, interactive, modules, privacy

TEAM = {
    "id": "software", "name": "Software",
    "roles": [
        {"id": "lead", "label": "Lead", "reports_to": None},
        {"id": "reviewer", "label": "Reviewer", "description": "Attacks the build", "instructions": "Prove each requirement is NOT met."},
    ],
}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def setup(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    repo = proj / "api"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "README.md").write_text("api\n", encoding="utf-8")
    (repo / "AGENTS.md").write_text("# Project rules\nUse tabs.\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    root = proj / ".factory"
    (root / "teams" / "software").mkdir(parents=True)
    (root / "teams" / "software" / "team.yaml").write_text(yaml.safe_dump(TEAM), encoding="utf-8")
    (root / "skills" / "factory-guide").mkdir(parents=True)
    (root / "skills" / "factory-guide" / "SKILL.md").write_text("---\nname: factory-guide\ndescription: d\n---\nbody\n", encoding="utf-8")
    (root / "rules").mkdir()
    (root / "rules" / "go.md").write_text("# go\n", encoding="utf-8")
    (root / "gates").mkdir()
    (root / "gates" / "hello.py").write_text(
        "import json, os\nctx = json.loads(os.environ['SWARM_GATE_CONTEXT'])\n"
        "print(json.dumps({'passed': ctx['workspace'].endswith('api'), 'reason': 'ws ' + ctx['workspace']}))\n", encoding="utf-8")
    (root / "factory.yaml").write_text(yaml.safe_dump({"id": "p", "name": "P", "workspaces": [{"id": "api", "path": "api"}]}), encoding="utf-8")
    monkeypatch.setenv("FACTORY_ROOT", str(root))
    factory.reload()
    modules.load(force=True)
    yield root, repo
    monkeypatch.delenv("FACTORY_ROOT")
    factory.reload()
    modules.load(force=True)


@pytest.mark.parametrize("cli", interactive.CLIS)
def test_render_is_invisible_to_git_and_cleanable(setup, cli):
    root, repo = setup
    plan = interactive.plan(repo, cli)
    assert plan.files and plan.copies
    written = interactive.apply(plan, cli)
    assert written
    assert _git(repo, "status", "--porcelain", "--untracked-files=all").strip() == ""
    rep = privacy.check_repo(repo)
    assert rep.ok, rep
    assert (repo / "AGENTS.md").read_text(encoding="utf-8").startswith("# Project rules")  # never touched
    removed = interactive.clean(repo, cli)
    assert removed and not (repo / interactive.MANIFEST).exists()
    leftovers = [d.name for d in repo.iterdir() if d.name not in (".git", "README.md", "AGENTS.md")]
    assert leftovers == [], leftovers
    assert _git(repo, "status", "--porcelain", "--untracked-files=all").strip() == ""


def test_codex_override_carries_the_projects_agents_md(setup):
    _, repo = setup
    plan = interactive.plan(repo, "codex")
    text = plan.files["AGENTS.override.md"]
    assert text.startswith("# Project rules") and "software factory" in text.lower()
    assert ".codex/agents/factory-reviewer.toml" in plan.files


def test_pi_does_not_write_agents_md_when_project_has_one(setup):
    _, repo = setup
    plan = interactive.plan(repo, "pi")
    assert "AGENTS.md" not in plan.files and plan.notes


def test_lead_is_not_rendered_and_roles_are_prefixed(setup):
    _, repo = setup
    plan = interactive.plan(repo, "claude")
    agents = [k for k in plan.files if k.startswith(".claude/agents/")]
    assert agents == [".claude/agents/factory-reviewer.md"]


def test_tracked_factory_file_is_reported(setup):
    _, repo = setup
    privacy.exclude(repo)
    (repo / "CLAUDE.local.md").write_text("x", encoding="utf-8")
    _git(repo, "add", "-f", "CLAUDE.local.md")
    rep = privacy.check_repo(repo)
    assert rep.tracked == ["CLAUDE.local.md"] and not rep.ok
    assert privacy.staged_factory_paths(repo) == ["CLAUDE.local.md"]


def test_hook_installs_and_refuses_factory_commits(setup):
    _, repo = setup
    assert privacy.install_hook(repo) == "installed"
    (repo / "x.txt").write_text("x", encoding="utf-8")
    (repo / "CLAUDE.local.md").write_text("x", encoding="utf-8")
    _git(repo, "add", "-f", "x.txt", "CLAUDE.local.md")
    res = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "m"], capture_output=True, text=True)
    assert res.returncode != 0 and "CLAUDE.local.md" in res.stderr


def test_gate_command_runs_in_the_factory_workspace(setup, capsys):
    from swarm.cli import main

    assert main(["gate", "hello"]) == 0
    assert "PASS hello.py" in capsys.readouterr().out
    assert main(["gate", "nope"]) == 2


def test_doctor_reports_and_fixes_exclusions(setup, capsys):
    from swarm.cli import main

    rc = main(["doctor"])
    out = capsys.readouterr().out
    assert "not excluded" in out and rc == 1
    main(["doctor", "--fix"])
    out = capsys.readouterr().out
    assert "excluded=yes" in out
