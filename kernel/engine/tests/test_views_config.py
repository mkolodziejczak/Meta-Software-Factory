"""The configuration screens' endpoints (server/views_config.py): gates, codebase freshness,
upgrade status, interactive files and a backlog item's blockers."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from swarm import factory
from swarm.backlog import Backlog


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def froot(tmp_path, monkeypatch):
    """A factory inside a project repository, with a lock, gates, rules and a codebase map."""
    project = tmp_path / "project"
    project.mkdir()
    _git(project, "init", "-q")
    (project / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(project, "add", "-A")
    _git(project, "commit", "-qm", "init")
    root = project / ".factory"
    (root / "gates").mkdir(parents=True)
    (root / "gates" / "build_floor.py").write_text('# /// script\n# ///\n"""Build floor: every surface\'s build\ncommand must exit 0."""\n', encoding="utf-8")
    (root / "gates" / "smoke.py").write_text('"""Cold smoke"""\n', encoding="utf-8")
    (root / "gates" / "_common.py").write_text("X = 1\n", encoding="utf-8")
    (root / "rules").mkdir()
    (root / "rules" / "python.md").write_text("# Python\n", encoding="utf-8")
    (root / "rules" / "mine.md").write_text("# Mine\n", encoding="utf-8")
    (root / "rules" / "crlf.md").write_bytes(b"# Same\r\nline\r\n")  # a checkout with core.autocrlf
    cb = root / "knowledge" / "codebase"
    cb.mkdir(parents=True)
    (cb / "ARCHITECTURE.md").write_text("<!-- generated -->\n# Architecture\n\nLayers.\n", encoding="utf-8")
    head = _git(project, "rev-parse", "HEAD").strip()
    (cb / "freshness.json").write_text(json.dumps({"generated_at": "2026-12-01T00:00:00+00:00", "run_id": "EXPLOR-1", "depth": "quick",
                                                   "repos": [{"id": "project", "path": ".", "sha": head, "branch": "main"}], "partitions": [{"id": "p"}]}), encoding="utf-8")
    sha = lambda s: hashlib.sha256(s.encode()).hexdigest()  # noqa: E731
    catalog = tmp_path / "catalog"
    (catalog / "kernel").mkdir(parents=True)
    (catalog / "kernel" / "VERSION").write_text("0.3.0\n", encoding="utf-8")
    (catalog / "modules" / "core").mkdir(parents=True)
    (catalog / "modules" / "core" / "module.yaml").write_text("id: core\nversion: 0.2.0\n", encoding="utf-8")
    (catalog / "modules" / "stack-python").mkdir(parents=True)
    (catalog / "modules" / "stack-python" / "module.yaml").write_text("id: stack-python\nversion: 0.1.0\n", encoding="utf-8")
    (root / "factory.lock").write_text(json.dumps({
        "generated_at": "2026-11-01T00:00:00+00:00", "kernel": {"version": "0.1.0", "hash": "k"},
        "modules": [{"id": "core", "version": "0.1.0"}, {"id": "stack-python", "version": "0.1.0"}],
        "files": {
            "rules/python.md": {"sha256": sha("# Python (original)\n"), "origin": "module:stack-python"},
            "gates/build_floor.py": {"sha256": _sha_file(root / "gates" / "build_floor.py"), "origin": "module:core"},
            "gates/gone.py": {"sha256": "x", "origin": "module:core"},
            "rules/crlf.md": {"sha256": sha("# Same\nline\n"), "origin": "module:core"},
            "knowledge/project.md": {"sha256": "x", "origin": "generated"},
        },
    }), encoding="utf-8")
    (root / "factory.yaml").write_text(yaml.safe_dump({
        "id": "t", "name": "T", "workspaces": [{"id": "project", "path": ".", "shape": "library", "stack": ["python"]}],
        "features": ["chat", "backlog", "standing_agents"], "metafactory": {"repo": str(catalog)},
    }), encoding="utf-8")
    monkeypatch.setenv("FACTORY_ROOT", str(root))
    factory.reload()
    yield root
    monkeypatch.delenv("FACTORY_ROOT")
    factory.reload()


def _sha_file(f: Path) -> str:
    return hashlib.sha256(f.read_bytes()).hexdigest()


@pytest.fixture
def client(server):
    return TestClient(server.app)


def test_gates_lists_scripts_with_what_they_check_but_not_helpers(froot, client):
    got = client.get("/api/v/config/gates").json()
    assert [g["name"] for g in got] == ["build_floor.py", "smoke.py"]
    bf = got[0]
    assert bf["title"] == "Build floor" and bf["summary"] == "Every surface's build command must exit 0." and bf["origin"] == "module:core"
    assert bf["pipelines"] == ["builder"] and bf["workflows"] == []  # the fixture builder pipeline runs it
    assert got[1]["title"] == "Smoke" and got[1]["summary"] == "Cold smoke" and got[1]["origin"] == "local"


def test_codebase_map_is_fresh_then_stale_after_a_commit(froot, client):
    got = client.get("/api/v/config/codebase").json()
    assert [d["path"] for d in got["docs"]] == ["ARCHITECTURE.md"] and got["docs"][0]["title"] == "Architecture"
    f = got["freshness"]
    assert f["run_id"] == "EXPLOR-1" and f["partitions"] == 1 and f["stale"] is False
    project = froot.parent
    (project / "app.py").write_text("x = 2\n", encoding="utf-8")
    _git(project, "commit", "-qam", "change")
    f = client.get("/api/v/config/codebase").json()["freshness"]
    assert f["stale"] is True
    r = f["repos"][0]
    assert r["commits_since"] == 1 and r["changed_files"] == ["app.py"] and r["changed_count"] == 1


def test_codebase_without_a_map(froot, client):
    import shutil

    shutil.rmtree(froot / "knowledge" / "codebase")
    got = client.get("/api/v/config/codebase").json()
    assert got["docs"] == [] and got["freshness"] is None


def test_upgrade_status_counts_local_changes_and_newer_catalog_versions(froot, client):
    got = client.get("/api/v/config/upgrade").json()
    local = got["local"]
    assert [m["path"] for m in local["modified"]] == ["rules/python.md"]  # edited since generation
    assert [m["path"] for m in local["deleted"]] == ["gates/gone.py"]
    added = [m["path"] for m in local["added"]]
    assert "rules/mine.md" in added and "gates/smoke.py" in added and "gates/build_floor.py" not in added
    assert all(not p.startswith("knowledge/") for p in added) and "knowledge/project.md" not in [m["path"] for m in local["deleted"]]
    assert got["local_count"] == len(local["modified"]) + len(local["deleted"]) + len(local["added"])
    assert got["kernel"] == {"installed": "0.1.0", "catalog": "0.3.0", "newer": True}
    mods = {m["id"]: m for m in got["modules"]}
    assert mods["core"]["newer"] is True and mods["stack-python"]["newer"] is False
    assert got["updates"] == 2 and got["metafactory"]["reachable"] is True


def test_upgrade_status_without_a_metafactory(froot, client):
    cfg = yaml.safe_load((froot / "factory.yaml").read_text(encoding="utf-8"))
    cfg["metafactory"] = {}
    (froot / "factory.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
    factory.reload()
    got = client.get("/api/v/config/upgrade").json()
    assert got["metafactory"]["reachable"] is False and got["kernel"]["catalog"] is None and got["updates"] == 0


def test_interactive_lists_rendered_files_per_coding_agent(froot, client):
    project = froot.parent
    (project / ".factory-interactive.json").write_text(json.dumps({"claude": ["CLAUDE.local.md", ".claude/agents/factory-reviewer.md"]}), encoding="utf-8")
    got = client.get("/api/v/config/interactive").json()
    [ws] = got["workspaces"]
    assert ws["files"]["claude"] == ["CLAUDE.local.md", ".claude/agents/factory-reviewer.md"] and ws["git"] is True
    assert "claude" in got["clis"]


def test_blocked_by_sets_status_and_validates(server, client, tmp_path, monkeypatch):
    home = tmp_path / "agent-home"
    bl = Backlog(home)
    a = bl.add("Ship the export")
    b = bl.add("Get the API key")
    monkeypatch.setattr(server, "_backlog_owners", lambda: [{"owner": "agent:helper", "name": "Helper", "icon": None, "home": home}])
    r = client.put(f"/api/v/config/backlog/agent:helper/{a.id}/blocked-by", json={"blocked_by": [b.id]})
    assert r.status_code == 200
    item = next(i for i in r.json()["items"] if i["id"] == a.id)
    assert item["blocked_by"] == [b.id] and item["status"] == "blocked"
    r = client.put(f"/api/v/config/backlog/agent:helper/{a.id}/blocked-by", json={"blocked_by": []})
    item = next(i for i in r.json()["items"] if i["id"] == a.id)
    assert item["blocked_by"] == [] and item["status"] == "todo"
    assert client.put(f"/api/v/config/backlog/agent:helper/{a.id}/blocked-by", json={"blocked_by": ["b-nope"]}).status_code == 422
    assert client.put(f"/api/v/config/backlog/agent:helper/{a.id}/blocked-by", json={"blocked_by": [a.id]}).status_code == 422
    assert client.put("/api/v/config/backlog/agent:nobody/x/blocked-by", json={"blocked_by": []}).status_code == 404


def test_modules_lists_every_installed_module_with_its_own_description(froot, client):
    cfg = yaml.safe_load((froot / "factory.yaml").read_text(encoding="utf-8"))
    cfg["modules"] = [{"id": "core", "version": "0.1.0"}, {"id": "stack-python", "version": "0.1.0"}]
    (froot / "factory.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
    (froot / "modules" / "core").mkdir(parents=True)
    (froot / "modules" / "core" / "module.yaml").write_text("id: core\nversion: 0.1.0\ntitle: Core\ncategory: core\nsummary: Every factory has it.\ndescription: |\n  - Teams\n", encoding="utf-8")
    factory.reload()
    got = {m["id"]: m for m in client.get("/api/v/config/modules").json()}
    assert list(got) == ["core", "stack-python"]
    assert got["core"]["title"] == "Core" and got["core"]["summary"] == "Every factory has it." and "Teams" in got["core"]["description"]
    assert got["stack-python"]["title"] == "stack-python" and got["stack-python"]["version"] == "0.1.0" and got["stack-python"]["loaded"] is False
