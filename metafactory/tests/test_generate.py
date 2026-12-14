"""Generation, resolution, inserts, the lock, privacy placement, upgrade and harvest — on a copy
of the real catalog so tests can change it."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from msf import gitops, privacy
from msf.assemble import GenerateError, assemble
from msf.catalog import Catalog, CatalogError, repo_root
from msf.lifecycle import apply_harvest, drift, harvest, upgrade
from msf.model import Profile


@pytest.fixture
def catalog(tmp_path) -> Catalog:
    dst = tmp_path / "catalog"
    shutil.copytree(repo_root() / "modules", dst, ignore=shutil.ignore_patterns("__pycache__"))
    return Catalog.load(dst)


def profile(**kw) -> Profile:
    base = dict(name="acme", title="Acme", situation="brownfield",
                workspaces=[{"id": "api", "path": "api", "shape": "backend", "stack": ["go"]}],
                workflows=["tdd"], gates=["build-floor", "regression-floor"], ux=["tool-summaries"])
    base.update(kw)
    return Profile.model_validate(base)


def test_resolution_follows_profile_and_requires(catalog):
    ids = [m.id for m in catalog.resolve(profile())]
    assert ids[0] == "core"
    for m in ("shape-backend", "stack-go", "situation-brownfield", "workflow-explore", "workflow-tdd", "gate-build-floor", "gate-regression-floor", "ux-tool-summaries"):
        assert m in ids
    assert ids.index("workflow-explore") < ids.index("situation-brownfield")  # dependencies first


def test_multi_repo_and_fullstack_are_implied(catalog):
    p = profile(workspaces=[{"id": "api", "path": "api", "shape": "backend", "stack": ["python"]},
                            {"id": "web", "path": "web", "shape": "frontend", "stack": ["typescript", "react"]}])
    ids = [m.id for m in catalog.resolve(p)]
    assert "shape-multi-repo" in ids and "shape-fullstack" in ids and "stack-react" in ids


def test_unknown_selection_and_bad_exclusion_are_errors(catalog):
    with pytest.raises(CatalogError):
        catalog.resolve(profile(workflows=["nope"]))
    with pytest.raises(CatalogError):
        catalog.resolve(profile(exclude=["core"]))


def test_assemble_places_content_applies_inserts_and_locks(catalog, tmp_path):
    out = tmp_path / "proj" / ".factory"
    res = assemble(profile(), out, catalog)
    assert (out / "engine" / "swarm" / "runner.py").exists() and (out / "studio" / "src" / "App.tsx").exists()
    assert (out / "teams" / "software" / "team.yaml").exists() and (out / "processes" / "tdd" / "process.yaml").exists()
    assert (out / "rules" / "go.md").exists() and (out / "gates" / "regression_floor.py").exists()
    assert (out / "modules" / "ux-tool-summaries" / "engine" / "__init__.py").exists()
    assert (out / "studio" / "src" / "modules" / "ux-tool-summaries" / "index.tsx").exists()
    gen = (out / "studio" / "src" / "modules.generated.ts").read_text(encoding="utf-8")
    assert './modules/ux-tool-summaries/index' in gen
    tdd = yaml.safe_load((out / "processes" / "tdd" / "process.yaml").read_text(encoding="utf-8"))
    steps = {s["id"]: s for s in tdd["steps"]}
    assert "regression_floor.py" in steps["implement"].get("check", [])
    assert "privacy_check.py" in steps["report"].get("check", [])
    cfg = yaml.safe_load((out / "factory.yaml").read_text(encoding="utf-8"))
    assert cfg["id"] == "acme" and {"chat", "recipes"} <= set(cfg["features"])
    assert [m["id"] for m in cfg["modules"]] == [m.id for m in res.modules]
    lock = json.loads((out / "factory.lock").read_text(encoding="utf-8"))
    assert lock["files"]["engine/swarm/runner.py"]["origin"] == "kernel:engine/swarm/runner.py"
    assert lock["files"]["processes/tdd/process.yaml"]["origin"] == "module:workflow-tdd:processes/tdd/process.yaml"
    assert "gate-regression-floor" in lock["files"]["processes/tdd/process.yaml"]["modified_by"]
    assert not any(k.startswith(("teams/solo/../", "runs/")) for k in lock["files"])


def test_generation_is_deterministic(catalog, tmp_path):
    a = assemble(profile(), tmp_path / "a", catalog).lock
    b = assemble(profile(), tmp_path / "b", catalog).lock
    assert {k: v.sha256 for k, v in a.files.items()} == {k: v.sha256 for k, v in b.files.items()}


def test_clashing_content_is_refused(catalog, tmp_path):
    clash = catalog.root / "extra-clash"
    (clash / "rules").mkdir(parents=True)
    (clash / "module.yaml").write_text("id: extra-clash\ntitle: Clash\ncategory: extra\nsummary: s\nrequires: [core]\n", encoding="utf-8")
    (clash / "rules" / "development-practices.md").write_text("x", encoding="utf-8")
    cat = Catalog.load(catalog.root)
    with pytest.raises(GenerateError, match="development-practices.md"):
        assemble(profile(extras=["clash"]), tmp_path / "f", cat)


def test_required_question_and_templates(catalog, tmp_path):
    mod = catalog.root / "extra-asks"
    (mod / "templates" / "knowledge").mkdir(parents=True)
    (mod / "module.yaml").write_text(
        "id: extra-asks\ntitle: Asks\ncategory: extra\nsummary: s\nrequires: [core]\n"
        "questions:\n  - {id: team_size, label: Team size, kind: int, required: true}\n", encoding="utf-8")
    (mod / "templates" / "knowledge" / "team-{{ factory.id }}.md.j2").write_text("Team of {{ a.team_size }} for {{ stacks | join(',') }}\n", encoding="utf-8")
    cat = Catalog.load(catalog.root)
    with pytest.raises(GenerateError, match="team_size"):
        assemble(profile(extras=["asks"]), tmp_path / "f1", cat)
    assemble(profile(extras=["asks"], answers={"extra-asks": {"team_size": 4}}), tmp_path / "f2", cat)
    assert (tmp_path / "f2" / "knowledge" / "team-acme.md").read_text(encoding="utf-8") == "Team of 4 for go\n"


def test_privacy_patterns_come_from_the_kernel():
    import ast

    src = (repo_root() / "kernel" / "engine" / "swarm" / "privacy.py").read_text(encoding="utf-8")
    kernel = next(ast.literal_eval(n.value) for n in ast.parse(src).body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "PATTERNS")
    assert privacy.PATTERNS == kernel


def test_place_excludes_factory_in_project_repo(catalog, tmp_path):
    proj = tmp_path / "proj"
    (proj / "api").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(proj)], check=True)
    out = proj / ".factory"
    assemble(profile(workspaces=[{"id": "api", "path": "api", "shape": "backend", "stack": ["go"]}]), out, catalog)
    privacy.place(out, [proj / "api"])
    status = subprocess.run(["git", "-C", str(proj), "status", "--porcelain", "--untracked-files=all"], capture_output=True, text=True).stdout
    assert ".factory" not in status


def _factory(catalog, tmp_path):
    out = tmp_path / "proj" / ".factory"
    assemble(profile(), out, catalog)
    gitops.init(out, "generated")
    return out


def test_upgrade_merges_catalog_change_with_local_change(catalog, tmp_path):
    out = _factory(catalog, tmp_path)
    # Local specialisation in the factory.
    rules = out / "rules" / "development-practices.md"
    rules.write_text(rules.read_text(encoding="utf-8") + "\n## Local\nOur own rule.\n", encoding="utf-8")
    assert not drift(out, catalog)["behind"]
    # The catalog improves a different file of the same module.
    src = catalog.root / "core" / "knowledge" / "README.md"
    src.write_text(src.read_text(encoding="utf-8") + "\nCatalog improvement.\n", encoding="utf-8")
    cat2 = Catalog.load(catalog.root)
    assert drift(out, cat2)["behind"]
    res = upgrade(out, catalog=cat2, rebuild=False, log=lambda *_: None)
    assert res["status"] == "upgraded", res
    assert "Our own rule." in rules.read_text(encoding="utf-8")
    assert "Catalog improvement." in (out / "knowledge" / "README.md").read_text(encoding="utf-8")
    assert gitops.git(out, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    assert upgrade(out, catalog=cat2, rebuild=False, log=lambda *_: None)["status"] == "up-to-date"


def test_upgrade_conflict_is_reported_and_undone(catalog, tmp_path):
    out = _factory(catalog, tmp_path)
    f = out / "rules" / "development-practices.md"
    f.write_text("# Development practices\n\nLOCAL VERSION\n", encoding="utf-8")
    src = catalog.root / "core" / "rules" / "development-practices.md"
    src.write_text("# Development practices\n\nCATALOG VERSION\n", encoding="utf-8")
    res = upgrade(out, catalog=Catalog.load(catalog.root), rebuild=False, log=lambda *_: None)
    assert res["status"] == "conflicts" and "rules/development-practices.md" in res["conflicts"]
    assert "LOCAL VERSION" in f.read_text(encoding="utf-8")
    assert not gitops.git(out, "diff", "--name-only", "--diff-filter=U").strip()
    res = upgrade(out, catalog=Catalog.load(catalog.root), prefer="local", rebuild=False, log=lambda *_: None)
    assert res["status"] == "upgraded" and "LOCAL VERSION" in f.read_text(encoding="utf-8")


def test_harvest_maps_changes_to_their_sources(catalog, tmp_path):
    out = _factory(catalog, tmp_path)
    (out / "rules" / "go.md").write_text((out / "rules" / "go.md").read_text(encoding="utf-8") + "\nNew Go rule.\n", encoding="utf-8")
    (out / "engine" / "swarm" / "factory.py").write_text((out / "engine" / "swarm" / "factory.py").read_text(encoding="utf-8") + "\n# kernel tweak\n", encoding="utf-8")
    (out / "knowledge" / "project.md").write_text("project secrets\n", encoding="utf-8")
    proc = out / "processes" / "tdd" / "process.yaml"
    proc.write_text(proc.read_text(encoding="utf-8") + "\n# tweak\n", encoding="utf-8")
    h = harvest(out)
    by = {c["path"]: c for c in h["changes"]}
    assert by["rules/go.md"]["target"] == "modules/stack-go/rules/go.md" and by["rules/go.md"]["mappable"]
    assert by["engine/swarm/factory.py"]["target"] == "kernel/engine/swarm/factory.py"
    assert "knowledge/project.md" not in by  # project knowledge never harvested
    assert by["processes/tdd/process.yaml"]["category"] == "insert-modified" and not by["processes/tdd/process.yaml"]["mappable"]


def test_harvest_apply_uses_a_separate_worktree(catalog, tmp_path, monkeypatch):
    # A throwaway repo stands in for the metafactory repository.
    fake = tmp_path / "repo"
    shutil.copytree(catalog.root, fake / "modules")
    (fake / "kernel").mkdir()
    subprocess.run(["git", "init", "-q", str(fake)], check=True)
    gitops.git(fake, "add", "-A")
    gitops.git(fake, "commit", "-qm", "init")
    monkeypatch.setattr("msf.lifecycle.repo_root", lambda: fake)
    out = _factory(catalog, tmp_path)
    (out / "rules" / "go.md").write_text((out / "rules" / "go.md").read_text(encoding="utf-8") + "\nNew Go rule.\n", encoding="utf-8")
    res = apply_harvest(out, files=["rules/go.md"], log=lambda *_: None)
    assert res["applied"] == ["rules/go.md"] and res["bumped"] == ["stack-go"]
    wt = Path(res["worktree"])
    assert "New Go rule." in (wt / "modules" / "stack-go" / "rules" / "go.md").read_text(encoding="utf-8")
    assert "version: 0.1.1" in (wt / "modules" / "stack-go" / "module.yaml").read_text(encoding="utf-8")
    assert "New Go rule." not in (fake / "modules" / "stack-go" / "rules" / "go.md").read_text(encoding="utf-8")  # checkout untouched


PROFILES = sorted((Path(__file__).parent / "fixtures" / "profiles").glob("*.yaml"))


@pytest.mark.parametrize("path", PROFILES, ids=[p.stem for p in PROFILES])
def test_fixture_profiles_assemble_and_compose(path, tmp_path):
    """Every kind of project assembles, and every process composes with its team in the kernel."""
    prof = Profile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    out = tmp_path / "f"
    res = assemble(prof, out)
    assert res.modules
    script = (
        "import json,sys\n"
        "from swarm import factory\n"
        "from swarm.org import TeamLibrary, ProcessLibrary, compose, problems_for\n"
        "from swarm.registry import Library\n"
        "r = factory.root(); t = TeamLibrary(r/'teams'); p = ProcessLibrary(r/'processes'); bad = {}\n"
        "for pr in p.list():\n"
        "    team = t.get(pr.default_team or 'software')\n"
        "    if team is None: bad[pr.id] = 'no team'; continue\n"
        "    probs = problems_for(team, pr)\n"
        "    if probs: bad[pr.id] = probs; continue\n"
        "    spec = compose(team, pr); g = spec.validate_graph()\n"
        "    if g: bad[pr.id] = g\n"
        "for e in Library(r/'harnesses').list():\n"
        "    if e.problems: bad['harness:'+e.id] = e.problems\n"
        "print(json.dumps(bad))\n"
    )
    import os

    env = {**os.environ, "FACTORY_ROOT": str(out)}
    proc = subprocess.run(["uv", "run", "--quiet", "--project", str(repo_root() / "kernel" / "engine"), "python", "-c", script],
                          env=env, capture_output=True, text=True, encoding="utf-8", check=False)
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert json.loads(proc.stdout.strip().splitlines()[-1]) == {}
