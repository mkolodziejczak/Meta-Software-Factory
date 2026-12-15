"""Changing an existing factory's modules, and scaffolding new modules."""

from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest
import yaml

from msf import gitops
from msf.assemble import assemble
from msf.catalog import Catalog, repo_root
from msf.lifecycle import ChangeError, change, changed_profile, plan_change
from msf.model import Profile
from msf.scaffold import PARTS, ScaffoldError, new_module


@pytest.fixture
def catalog(tmp_path) -> Catalog:
    dst = tmp_path / "catalog"
    shutil.copytree(repo_root() / "modules", dst, ignore=shutil.ignore_patterns("__pycache__"))
    return Catalog.load(dst)


def _profile(**kw) -> Profile:
    base = dict(name="acme", situation="brownfield", workspaces=[{"id": "api", "path": "api", "shape": "backend", "stack": ["python"]}],
                workflows=["tdd"], gates=["build-floor", "regression-floor"])
    base.update(kw)
    return Profile.model_validate(base)


def _factory(catalog, tmp_path, **kw):
    out = tmp_path / "proj" / ".factory"
    assemble(_profile(**kw), out, catalog)
    gitops.init(out, "generated")
    return out


def _tdd_checks(out):
    tdd = yaml.safe_load((out / "processes" / "tdd" / "process.yaml").read_text(encoding="utf-8"))
    return {s["id"]: s.get("check", []) for s in tdd["steps"]}


def test_profile_edits_follow_how_modules_were_chosen(catalog):
    p = _profile()
    p2 = changed_profile(p, catalog, add=["ux-tool-summaries", "workflow-code-review", "autonomy-approvals"], remove=["gate-regression-floor"])
    assert "tool-summaries" in p2.ux and "code-review" in p2.workflows and p2.approvals
    assert "regression-floor" not in p2.gates
    # Chosen by the project (stack), not a selector: excluded instead.
    p3 = changed_profile(p, catalog, remove=["stack-python"])
    assert "stack-python" in p3.exclude and "stack-python" not in [m.id for m in catalog.resolve(p3)]
    with pytest.raises(ChangeError, match="part of every factory"):
        changed_profile(p, catalog, remove=["core"])
    with pytest.raises(ChangeError, match="required by"):
        changed_profile(p, catalog, remove=["workflow-explore"])  # brownfield needs it
    with pytest.raises(ChangeError, match="no module"):
        changed_profile(p, catalog, add=["nope"])
    with pytest.raises(ChangeError, match="not in this factory"):
        changed_profile(p, catalog, remove=["ux-themes"])


def test_add_and_remove_keep_local_changes(catalog, tmp_path):
    out = _factory(catalog, tmp_path)
    rules = out / "rules" / "development-practices.md"
    rules.write_text(rules.read_text(encoding="utf-8") + "\nOur own rule.\n", encoding="utf-8")
    plan = plan_change(out, add=["ux-tool-summaries"], remove=["gate-regression-floor"], catalog=catalog)
    assert plan["added"] == ["ux-tool-summaries"] and plan["removed"] == ["gate-regression-floor"]
    res = change(out, add=["ux-tool-summaries"], remove=["gate-regression-floor"], rebuild=False, catalog=catalog, log=lambda *_: None)
    assert res["status"] == "changed", res
    assert (out / "modules" / "ux-tool-summaries" / "engine" / "__init__.py").exists()
    assert "regression_floor.py" not in _tdd_checks(out)["implement"]
    assert "Our own rule." in rules.read_text(encoding="utf-8")
    lock = json.loads((out / "factory.lock").read_text(encoding="utf-8"))
    ids = [m["id"] for m in lock["modules"]]
    assert "ux-tool-summaries" in ids and "gate-regression-floor" not in ids
    assert res["restart_needed"] is True
    # Removing it again deletes its files.
    res = change(out, remove=["ux-tool-summaries"], rebuild=False, catalog=catalog, log=lambda *_: None)
    assert res["status"] == "changed" and not (out / "modules" / "ux-tool-summaries").exists()
    log = (out / "changelog.jsonl").read_text(encoding="utf-8")
    assert '"event": "change"' in log


def test_removing_a_module_the_factory_changed_reports_a_conflict(catalog, tmp_path):
    out = _factory(catalog, tmp_path, ux=["tool-summaries"])
    eng = out / "modules" / "ux-tool-summaries" / "engine" / "__init__.py"
    eng.write_text(eng.read_text(encoding="utf-8") + "\n# local improvement\n", encoding="utf-8")
    res = change(out, remove=["ux-tool-summaries"], rebuild=False, catalog=catalog, log=lambda *_: None)
    assert res["status"] == "conflicts" and any("ux-tool-summaries" in c for c in res["conflicts"])
    assert "# local improvement" in eng.read_text(encoding="utf-8")  # nothing applied
    res = change(out, remove=["ux-tool-summaries"], prefer="upstream", rebuild=False, catalog=catalog, log=lambda *_: None)
    assert res["status"] == "changed" and not eng.exists()


def test_missing_answers_stop_the_change(catalog, tmp_path):
    mod = catalog.root / "extra-asks"
    (mod / "rules").mkdir(parents=True)
    (mod / "module.yaml").write_text("id: extra-asks\ntitle: Asks\ncategory: extra\nsummary: s\nrequires: [core]\n"
                                     "questions:\n  - {id: size, label: Team size, kind: int, required: true}\n", encoding="utf-8")
    (mod / "rules" / "asks.md").write_text("# Asks\n", encoding="utf-8")
    cat = Catalog.load(catalog.root)
    out = _factory(cat, tmp_path)
    res = change(out, add=["extra-asks"], rebuild=False, catalog=cat, log=lambda *_: None)
    assert res["status"] == "needs-answers" and "size" in res["missing_answers"][0]
    res = change(out, add=["extra-asks"], answers={"extra-asks": {"size": 3}}, rebuild=False, catalog=cat, log=lambda *_: None)
    assert res["status"] == "changed" and (out / "rules" / "asks.md").exists()


def test_scaffolded_module_with_every_part_is_valid_and_generates(tmp_path):
    root = tmp_path / "catalog"
    shutil.copytree(repo_root() / "modules", root, ignore=shutil.ignore_patterns("__pycache__"))
    tests = tmp_path / "tests"
    tests.mkdir()
    res = new_module("release-notes", category="workflow", title="Release notes", summary="Drafts release notes from finished work.",
                     parts=list(PARTS), root=root, tests_dir=tests)
    assert res["id"] == "workflow-release-notes" and (tests / "test_mod_release_notes.py").exists()
    cat = Catalog.load(root)
    assert "workflow-release-notes" not in cat.problems
    with pytest.raises(ScaffoldError, match="already exists"):
        new_module("release-notes", category="workflow", root=root, tests_dir=tests)
    with pytest.raises(ScaffoldError, match="category"):
        new_module("x", category="nope", root=root, tests_dir=tests)
    out = tmp_path / "f"
    prof = _profile(workflows=["tdd", "release-notes"])
    assemble(prof, out, cat)
    assert (out / "processes" / "release_notes" / "process.yaml").exists()
    assert (out / "harnesses" / "release_notes_pipeline" / "harness.yaml").exists()
    assert (out / "studio" / "src" / "modules" / "workflow-release-notes" / "index.tsx").exists()
    script = (
        "import json\n"
        "from swarm import factory\n"
        "from swarm.org import TeamLibrary, ProcessLibrary, compose, problems_for\n"
        "from swarm.registry import Library\n"
        "from swarm import modules\n"
        "r = factory.root(); t = TeamLibrary(r/'teams'); bad = {}\n"
        "p = ProcessLibrary(r/'processes').get('release_notes')\n"
        "team = t.get(p.default_team)\n"
        "bad['process'] = problems_for(team, p) or compose(team, p).validate_graph()\n"
        "bad['pipeline'] = [e.problems for e in Library(r/'harnesses').list() if e.id == 'release_notes_pipeline'][0]\n"
        "reg = modules.load(force=True)\n"
        "bad['engine'] = reg.errors.get('workflow-release-notes')\n"
        "bad['commands'] = [c.name for m, c in reg.commands() if m.id == 'workflow-release-notes']\n"
        "print(json.dumps(bad))\n"
    )
    env = {**os.environ, "FACTORY_ROOT": str(out)}
    proc = subprocess.run(["uv", "run", "--quiet", "--project", str(repo_root() / "kernel" / "engine"), "python", "-c", script],
                          env=env, capture_output=True, text=True, encoding="utf-8", check=False)
    assert proc.returncode == 0, proc.stderr[-2000:]
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    assert data == {"process": [], "pipeline": [], "engine": None, "commands": ["release-notes"]}
