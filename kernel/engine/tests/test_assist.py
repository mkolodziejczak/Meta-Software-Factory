"""The editors' assistant: its sandbox, `swarm check`, and the proposal read back."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from swarm import assist
from swarm.playbook import compile_playbook, role_agent
from swarm.providers.limits import shell_rule


def _library(tmp: Path) -> dict[str, Path]:
    roots = {k: tmp / "lib" / f for k, f in assist.FOLDERS.items()}
    for r in roots.values():
        r.mkdir(parents=True)
    (roots["team"] / "office").mkdir()
    (roots["team"] / "office" / "team.yaml").write_text(yaml.safe_dump({
        "id": "office", "name": "Office",
        "roles": [{"id": "lead", "instructions": "Run the office."}, {"id": "writer", "description": "writes", "instructions": "Write."}],
    }), encoding="utf-8")
    (roots["process"] / "review").mkdir()
    (roots["process"] / "review" / "process.yaml").write_text(yaml.safe_dump({
        "id": "review", "name": "Review", "default_team": "office", "steps": [{"id": "s1", "title": "Read it"}],
    }), encoding="utf-8")
    (roots["agent"] / "helper").mkdir()
    (roots["agent"] / "helper" / "agent.yaml").write_text(yaml.safe_dump({"id": "helper", "home": "~/h"}), encoding="utf-8")
    (roots["agent"] / "helper" / "mcp.json").write_text("{}", encoding="utf-8")  # not a definition: stays out
    (roots["agent"] / "helper" / "memory").mkdir()
    (roots["agent"] / "helper" / "memory" / "secret.md").write_text("private", encoding="utf-8")
    (roots["recipe"] / "daily.yaml").write_text(yaml.safe_dump({"id": "daily", "name": "Daily", "team_id": "office"}), encoding="utf-8")
    return roots


def test_sandbox_holds_definitions_only(tmp_path: Path) -> None:
    roots = _library(tmp_path)
    conv = tmp_path / "conv"
    target = assist.prepare(conv, roots, "team", "office", {"id": "office", "name": "Office (unsaved edit)", "roles": [{"id": "lead"}], "problems": ["x"]})
    lib = conv / "library"
    assert target == lib / "teams" / "office" / "team.yaml"
    assert (lib / "processes" / "review" / "process.yaml").exists()
    assert (lib / "agents" / "helper" / "agent.yaml").exists()
    assert (lib / "recipes" / "daily.yaml").exists()
    assert not (lib / "agents" / "helper" / "mcp.json").exists()
    assert not (lib / "agents" / "helper" / "memory").exists()
    assert (lib / "ASSISTANT.md").exists() and (lib / "schema" / "process.json").exists()
    on_disk = yaml.safe_load(target.read_text(encoding="utf-8"))
    assert on_disk["name"] == "Office (unsaved edit)"  # what the editor holds, not the saved file
    assert "problems" not in on_disk  # the studio's derived fields are not part of the file


def test_check_reports_what_the_editor_would(tmp_path: Path) -> None:
    roots = _library(tmp_path)
    conv = tmp_path / "conv"
    target = assist.prepare(conv, roots, "process", "review", yaml.safe_load((roots["process"] / "review" / "process.yaml").read_text()))
    _, problems = assist.check(target)
    assert problems == []
    data = yaml.safe_load(target.read_text(encoding="utf-8"))
    data["id"] = "renamed"
    data["steps"].append({"id": "s1", "title": ""})
    target.write_text(yaml.safe_dump(data), encoding="utf-8")
    _, problems = assist.check(target)
    assert any("id must stay 'review'" in p for p in problems)
    assert any("used twice" in p for p in problems)
    target.write_text("steps: [", encoding="utf-8")
    assert "not valid YAML" in assist.check(target)[1][0]


def test_recipe_check_uses_the_sandbox_library(tmp_path: Path) -> None:
    roots = _library(tmp_path)
    target = assist.prepare(tmp_path / "conv", roots, "recipe", "daily", {"id": "daily", "name": "Daily", "team_id": "nope", "schedule": "every day"})
    _, problems = assist.check(target)
    assert any("team 'nope' not found" in p for p in problems)
    assert any("not a cron expression" in p for p in problems)


def test_proposal_is_what_the_agent_left(tmp_path: Path) -> None:
    roots = _library(tmp_path)
    conv = tmp_path / "conv"
    base = yaml.safe_load((roots["team"] / "office" / "team.yaml").read_text())
    target = assist.prepare(conv, roots, "team", "office", base)
    assert assist.proposal(conv, "team", "office")["changed"] is False
    data = yaml.safe_load(target.read_text(encoding="utf-8"))
    data["roles"].append({"id": "reviewer", "description": "checks the sources", "instructions": "Check every source.", "reports_to": "writer"})
    target.write_text(yaml.safe_dump(data), encoding="utf-8")
    out = assist.proposal(conv, "team", "office")
    assert out["changed"] is True and out["problems"] == []
    assert [r["id"] for r in out["definition"]["roles"]] == ["lead", "writer", "reviewer"]
    json.dumps(out)  # stored as JSON for the editor
    assert (roots["team"] / "office" / "team.yaml").read_text().count("reviewer") == 0  # the real library is untouched


def test_session_is_sandboxed_on_every_cli() -> None:
    spec = assist.spec_for("team", "office", "teams/office/team.yaml")
    compile_playbook(spec)
    lead = role_agent(spec, spec.playbook, spec.playbook.role("lead"), delegates=False)
    assert spec.defaults.permission_mode == "default"  # writes confined to the workspace (the sandbox) and the run
    assert shell_rule(lead.allowed_tools, "default") == ("prefixes", ["swarm check"])
    assert "teams/office/team.yaml" in (lead.instructions or "")
