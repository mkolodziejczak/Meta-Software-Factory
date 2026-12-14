"""The metafactory app's engine helpers (modules/metafactory/engine): portfolio and factory
detail read from a factory's folder, the live preview of a profile, what a module does in words,
presets, harvest branches, the kernel page, version bumps. And every preset in
metafactory/presets/ resolves, assembles and composes in the kernel."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml

from msf import gitops
from msf.assemble import assemble
from msf.catalog import Catalog, repo_root
from msf.model import Profile

ENGINE = repo_root() / "modules" / "metafactory" / "engine"
if str(repo_root() / "kernel" / "engine") not in sys.path:
    sys.path.append(str(repo_root() / "kernel" / "engine"))  # swarm.insights (stdlib only)


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"mf_engine_{name}", ENGINE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pf = _load("portfolio")
pv = _load("preview")
ro = _load("repo_ops")

FIXTURES = Path(__file__).parent / "fixtures" / "profiles"
PRESETS = sorted((repo_root() / "metafactory" / "presets").glob("*.yaml"))


@pytest.fixture(scope="module")
def catalog(tmp_path_factory) -> Catalog:
    dst = tmp_path_factory.mktemp("cat") / "catalog"
    shutil.copytree(repo_root() / "modules", dst, ignore=shutil.ignore_patterns("__pycache__"))
    return Catalog.load(dst)


def _profile(**kw) -> dict:
    base = dict(name="acme", title="Acme", situation="brownfield",
                workspaces=[{"id": "api", "path": ".", "shape": "backend", "stack": ["go"]}],
                workflows=["tdd"], gates=["build-floor", "regression-floor"], ux=["tool-summaries"])
    base.update(kw)
    return base


def _git(*args, cwd):
    subprocess.run(["git", *gitops.IDENT, *args], cwd=cwd, check=True, capture_output=True)


# ---------------------------------------------------------------------------
# Presets
# ---------------------------------------------------------------------------


def test_there_are_universal_presets():
    names = {p.stem for p in PRESETS}
    assert len(PRESETS) >= 8
    for p in PRESETS:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        assert data["name"] == p.stem
        assert data.get("title") and len(data.get("description", "")) > 40, p.name


@pytest.mark.parametrize("path", PRESETS, ids=[p.stem for p in PRESETS])
def test_preset_resolves_previews_assembles_and_composes(path, tmp_path):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    prof = Profile.model_validate(data)
    cat = Catalog.load()
    mods = [m.id for m in cat.resolve(prof)]
    assert "core" in mods
    prev = pv.preview(data, cat)
    assert prev["ok"], prev.get("error")
    assert any(w["kind"] == "workflow" for w in prev["workflows"])
    # Only the "pick your stack" hint is allowed: no check that lands nowhere, no missing anchor.
    assert all("has no stack" in w for w in prev["warnings"]), prev["warnings"]
    out = tmp_path / "f"
    res = assemble(prof, out)
    assert (out / "factory.lock").exists() and res.modules
    script = (
        "import json\n"
        "from swarm import factory\n"
        "from swarm.org import TeamLibrary, ProcessLibrary, compose, problems_for\n"
        "from swarm.registry import Library\n"
        "r = factory.root(); t = TeamLibrary(r/'teams'); p = ProcessLibrary(r/'processes'); bad = {}\n"
        "for pr in p.list():\n"
        "    team = t.get(pr.default_team or 'software')\n"
        "    if team is None: bad[pr.id] = 'no team'; continue\n"
        "    probs = problems_for(team, pr)\n"
        "    if probs: bad[pr.id] = probs; continue\n"
        "    g = compose(team, pr).validate_graph()\n"
        "    if g: bad[pr.id] = g\n"
        "for e in Library(r/'harnesses').list():\n"
        "    if e.problems: bad['harness:'+e.id] = e.problems\n"
        "print(json.dumps(bad))\n"
    )
    proc = subprocess.run(["uv", "run", "--quiet", "--project", str(repo_root() / "kernel" / "engine"), "python", "-c", script],
                          env={**os.environ, "FACTORY_ROOT": str(out)}, capture_output=True, text=True, encoding="utf-8", check=False)
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert json.loads(proc.stdout.strip().splitlines()[-1]) == {}


def test_presets_list_with_saved_profiles(tmp_path):
    repo = tmp_path / "repo"
    (repo / "metafactory" / "presets").mkdir(parents=True)
    shutil.copy(PRESETS[0], repo / "metafactory" / "presets" / PRESETS[0].name)
    ro.save_profile(repo, "My Team's Setup", _profile(name="mine"))
    items = ro.presets(repo, Catalog.load())
    assert [i["source"] for i in items] == ["preset", "saved"]
    saved = items[1]
    assert saved["id"] == "my-team-s-setup" and saved["summary"]["ok"] and "Test-first (TDD)" in saved["summary"]["workflows"]
    assert ro.delete_profile(repo, "my-team-s-setup") and len(ro.presets(repo, Catalog.load())) == 1


# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------


def test_preview_shows_workflows_with_their_checks_per_step(catalog):
    data = yaml.safe_load((FIXTURES / "py-api.yaml").read_text(encoding="utf-8"))
    p = pv.preview(data, catalog)
    assert p["ok"], p.get("error")
    tdd = next(w for w in p["workflows"] if w["id"] == "tdd")
    steps = {s["id"]: s for s in tdd["steps"]}
    assert [c["script"] for c in steps["setup"]["checks"]][:1] == ["build_floor.py"]
    assert steps["setup"]["checks"][0]["module"] == "gate-build-floor"
    assert "regression_floor.py" in [c["script"] for c in steps["implement"]["checks"]]
    configure = next(w for w in p["workflows"] if w["id"] == "configure")
    assert configure["kind"] == "pipeline" and any(s.get("check") for s in configure["steps"])
    software = next(t for t in p["teams"] if t["id"] == "software")
    assert {"lead", "implementer"} <= {r["id"] for r in software["roles"]}
    assert p["file_count"] > 100 and not p["warnings"]
    assert any(g["script"] == "build_floor.py" for g in p["gates"])
    again = pv.preview(data, catalog)
    assert again["cached"] and again["key"] == p["key"]


def test_preview_attributes_inserted_steps_and_roles(catalog):
    p = pv.preview(_profile(workspaces=[{"id": "web", "path": ".", "shape": "frontend", "stack": ["typescript"]}], gates=["build-floor", "web-e2e"]), catalog)
    assert p["ok"], p.get("error")
    tdd = next(w for w in p["workflows"] if w["id"] == "tdd")
    added = {s["id"]: s["added_by"] for s in tdd["steps"] if s["added_by"]}
    assert "gate-web-e2e" in added.values()
    roles = {r["id"]: r["added_by"] for t in p["teams"] for r in t["roles"]}
    assert "gate-web-e2e" in roles.values()


def test_preview_warns_and_errors_in_words(catalog, tmp_path):
    p = pv.preview(_profile(workflows=[], gates=["build-floor"], situation="greenfield"), catalog)
    assert p["ok"]
    assert any("No team workflow" in w for w in p["warnings"])
    assert not any("lands on no step" in w for w in p["warnings"])  # said once, not per check
    # A check aimed at a step no chosen workflow has is named.
    root = tmp_path / "cat"
    shutil.copytree(catalog.root, root)
    (root / "gate-odd").mkdir()
    (root / "gate-odd" / "module.yaml").write_text(
        "id: gate-odd\ntitle: Odd check\ncategory: quality-gate\nrequires: [core]\n"
        "inserts:\n  - into: 'process:*'\n    add_check: build_floor.py\n    to_steps: [deploy]\n", encoding="utf-8")
    odd = pv.preview(_profile(gates=["odd"]), Catalog.load(root))
    assert any("Odd check: its check build_floor.py lands on no step" in w for w in odd["warnings"]), odd["warnings"]
    bad = pv.preview(_profile(workflows=["no-such"]), catalog)
    assert not bad["ok"] and "no-such" in bad["error"]
    invalid = pv.preview({"name": "Not Valid"}, catalog)
    assert not invalid["ok"]


# ---------------------------------------------------------------------------
# What a module does
# ---------------------------------------------------------------------------


def test_module_effects_in_plain_words(catalog):
    texts = [e["text"] for e in pv.effects(catalog.get("gate-build-floor"), catalog)]
    assert "Runs build_floor.py after the setup step of every workflow" in texts
    core = " | ".join(e["text"] for e in pv.effects(catalog.get("core"), catalog))
    assert "Adds the team “Software Team” with the roles" in core and "Adds the rule “" in core
    assert "Switches on" in core
    e2e = " | ".join(e["text"] for e in pv.effects(catalog.get("gate-web-e2e"), catalog))
    assert "Adds the role" in e2e and "to the Software Team" in e2e
    tdd = " | ".join(e["text"] for e in pv.effects(catalog.get("workflow-tdd"), catalog))
    assert "Adds the workflow “Test-first (TDD)”" in tdd


def test_bump_module_version(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    (d / "module.yaml").write_text("id: m\nversion: 0.1.9\ntitle: M\n", encoding="utf-8")
    assert ro.bump_module(d) == {"from": "0.1.9", "to": "0.1.10"}
    assert ro.bump_module(d, "minor") == {"from": "0.1.10", "to": "0.2.0"}
    assert "version: 0.2.0" in (d / "module.yaml").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Portfolio and factory detail
# ---------------------------------------------------------------------------


def _fake_run(factory: Path, rid: str, *, status: str = "completed", usd: float = 1.25, gate_passed: bool = True) -> None:
    run = factory / "runs" / rid
    run.mkdir(parents=True)
    now = datetime.now(timezone.utc)
    st = {"run_id": rid, "run_dir": str(run), "harness_id": "software__tdd", "team_id": "software", "process_id": "tdd", "title": "Add search",
          "inputs": {}, "status": status, "created_at": (now - timedelta(hours=2)).isoformat(), "started_at": (now - timedelta(hours=2)).isoformat(),
          "finished_at": (now - timedelta(hours=1)).isoformat(), "phases": {}, "total_cost_usd": usd}
    (run / "run_state.json").write_text(json.dumps(st), encoding="utf-8")
    events = [
        {"ts": (now - timedelta(hours=2)).isoformat(), "kind": "cost.sample", "agent_id": "lead", "phase_id": "implement", "data": {"provider": "claude", "cost_usd": usd, "input_tokens": 10, "output_tokens": 5}},
        {"ts": (now - timedelta(hours=1)).isoformat(), "kind": "gate.verdict", "phase_id": "setup_gates", "data": {"passed": gate_passed, "reason": "build_floor: ok", "detail": {"check": "build_floor"}}},
    ]
    (run / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")


@pytest.fixture
def factory(catalog, tmp_path) -> Path:
    out = tmp_path / "proj" / ".factory"
    assemble(Profile.model_validate(_profile()), out, catalog)
    gitops.init(out, "generated")
    return out


def test_portfolio_reads_runs_spend_checks_drift_and_local_changes(catalog, factory):
    _fake_run(factory, "SOFTWA-1", usd=1.25)
    _fake_run(factory, "SOFTWA-2", usd=0.75, gate_passed=False)
    rules = factory / "rules" / "go.md"
    rules.write_text(rules.read_text(encoding="utf-8") + "\nLocal rule.\n", encoding="utf-8")
    entries = [{"id": "acme", "name": "Acme", "kind": "factory", "path": str(factory)}, {"id": "gone", "name": "Gone", "kind": "factory", "path": str(factory.parent / "nope")}]
    res = pf.portfolio(entries, catalog, probe_app=False)
    row = next(r for r in res["factories"] if r["key"] == "acme")
    assert row["runs"]["runs_7d"] == 2 and row["runs"]["last_run"]["title"] == "Add search"
    assert abs(row["runs"]["spend_7d"]["usd"] - 2.0) < 1e-9
    assert row["runs"]["checks_30d"] == {"passed": 1, "failed": 1}
    assert not row["drift"]["behind"]
    assert row["local"]["pending"] == 1 and row["local"]["mappable"] == 1
    assert row["port"] == 8710 and row["project"] == str(factory.parent.resolve()) and row["configured"] is False
    assert res["totals"]["factories"] == 1 and res["totals"]["missing"] == 1 and res["totals"]["to_harvest"] == 1
    assert not next(r for r in res["factories"] if r["key"] == "gone")["exists"]
    # Reading never commits: the change is still uncommitted in the factory.
    assert gitops.dirty(factory)
    changes = pf.local_changes(factory, diffs=True)
    assert changes[0]["path"] == "rules/go.md" and changes[0]["target"] == "modules/stack-go/rules/go.md" and "+Local rule." in changes[0]["diff"]
    # The catalog moves on: the factory is behind on that module.
    src = catalog.root / "core" / "knowledge" / "README.md"
    original = src.read_text(encoding="utf-8")
    try:
        src.write_text(original + "\nCatalog improvement.\n", encoding="utf-8")
        d = pf.drift(factory, pf.Hashes(Catalog.load(catalog.root)))
        assert d["behind"] and [m["id"] for m in d["modules"]] == ["core"]
    finally:
        src.write_text(original, encoding="utf-8")


def test_factory_detail(catalog, factory):
    _fake_run(factory, "SOFTWA-1")
    d = pf.detail({"id": "acme", "name": "Acme", "path": str(factory), "key": "acme"}, catalog)
    assert d["recent_runs"][0]["run_id"] == "SOFTWA-1" and d["spend_30d"]["total"]["usd"] == 1.25
    assert any(m["id"] == "stack-go" and m["status"] == "current" for m in d["module_list"])
    assert d["history"] and d["config"]["workspaces"][0]["exists"]


def test_new_untracked_file_and_harvested_marker(factory):
    (factory / "rules" / "team-notes.md").write_text("# Team notes\n", encoding="utf-8")
    changes = {c["path"]: c for c in pf.local_changes(factory, diffs=True)}
    assert changes["rules/team-notes.md"]["status"] == "A" and "+# Team notes" in changes["rules/team-notes.md"]["diff"]
    with (factory / "changelog.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"event": "harvest", "branch": "harvest/x", "applied": ["rules/team-notes.md"]}) + "\n")
    assert pf.local_changes(factory)[0]["harvested_in"] == "harvest/x"


def test_keys_are_unique():
    rows = pf.keyed([{"id": "a", "path": "/x/a"}, {"id": "a", "path": "/y/a"}, {"id": "b", "path": "/z"}])
    keys = [r["key"] for r in rows]
    assert len(set(keys)) == 3 and keys[2] == "b"


def test_probe_tells_this_factory_from_another(factory):
    payload = {"factory": {"id": "acme", "name": "Acme", "root": str(factory)}}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        assert pf.probe(port, factory)["running"] is True
        payload["factory"] = {"id": "other", "name": "Other", "root": str(factory.parent)}
        res = pf.probe(port, factory)
        assert res["running"] is False and res["other"] == "Other"
    finally:
        srv.shutdown()
    assert pf.probe(None, factory)["running"] is False


# ---------------------------------------------------------------------------
# Harvest branches and the kernel page
# ---------------------------------------------------------------------------


@pytest.fixture
def repo(tmp_path) -> Path:
    r = tmp_path / "repo"
    (r / "modules" / "m").mkdir(parents=True)
    (r / "modules" / "m" / "module.yaml").write_text("id: m\nversion: 0.1.0\n", encoding="utf-8")
    (r / "kernel").mkdir()
    (r / "kernel" / "VERSION").write_text("0.2.0\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    _git("add", "-A", cwd=r)
    _git("commit", "-qm", "init", cwd=r)
    for name in ("one", "two"):
        wt = r / ".msf" / "harvest" / f"harvest-{name}"
        _git("worktree", "add", "-q", "-b", f"harvest/{name}", str(wt), "HEAD", cwd=r)
        (wt / "modules" / "m" / "module.yaml").write_text("id: m\nversion: 0.1.1\n", encoding="utf-8")
        _git("commit", "-qam", f"Harvest from /factories/{name}/.factory", cwd=wt)
    return r


def test_harvest_branches_listed_with_commits_and_files(repo):
    h = ro.harvests(repo)
    assert h["base"] == "main"
    one = next(x for x in h["harvests"] if x["branch"] == "harvest/one")
    assert one["source"] == "/factories/one/.factory" and one["commits"][0]["subject"].startswith("Harvest from")
    assert one["files"] == [{"path": "modules/m/module.yaml", "status": "modified", "additions": 1, "deletions": 1, "binary": False}]
    assert one["tests"] is None and not one["mergeable"]
    assert "+version: 0.1.1" in ro.harvest_diff(repo, "harvest/one")


def test_merge_needs_passing_tests_on_the_latest_commit(repo):
    assert "Run the catalog tests" in ro.merge_harvest(repo, "harvest/one")["error"]
    one = ro.find_harvest(repo, "harvest/one")
    ro.record_tests(repo, "harvest/one", "0" * 40, True, "1 passed")  # an older commit
    assert not ro.find_harvest(repo, "harvest/one")["mergeable"]
    ro.record_tests(repo, "harvest/one", one["head"], False, "1 failed")
    assert not ro.find_harvest(repo, "harvest/one")["mergeable"]
    ro.record_tests(repo, "harvest/one", one["head"], True, "1 passed")
    res = ro.merge_harvest(repo, "harvest/one")
    assert res == {"merged": True, "into": "main"}
    assert "version: 0.1.1" in (repo / "modules" / "m" / "module.yaml").read_text(encoding="utf-8")


def test_merge_refuses_a_dirty_checkout_and_discard_removes(repo):
    two = ro.find_harvest(repo, "harvest/two")
    ro.record_tests(repo, "harvest/two", two["head"], True, "ok")
    (repo / "modules" / "m" / "module.yaml").write_text("id: m\nversion: 9.9.9\n", encoding="utf-8")
    assert "uncommitted" in ro.merge_harvest(repo, "harvest/two")["error"]
    assert ro.discard_harvest(repo, "harvest/two")["discarded"]
    assert not Path(two["path"]).exists()
    assert "harvest/two" not in [x["branch"] for x in ro.harvests(repo)["harvests"]]
    assert "harvest/two" not in ro.tests_state(repo)


def test_jobs_run_commands_in_a_clean_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("VIRTUAL_ENV", "/somewhere/.venv")
    monkeypatch.setenv("FACTORY_ROOT", "/a/factory")
    code, lines = ro.stream([sys.executable, "-c", "import os; print(os.environ.get('VIRTUAL_ENV'), os.environ.get('FACTORY_ROOT'), os.environ.get('PATH') is not None)"], tmp_path, lambda _l: None)
    assert code == 0 and lines[-1] == "None None True"


def test_kernel_info_groups_factories_by_kernel(repo, factory):
    lock = json.loads((factory / "factory.lock").read_text(encoding="utf-8"))
    reg = [{"id": "acme", "key": "acme", "name": "Acme", "path": str(factory)}, {"id": "gone", "key": "gone", "path": str(repo / "nope")}]
    info = ro.kernel_info(repo, reg, {"version": "0.2.0", "hash": lock["kernel"]["hash"]})
    assert info["version"] == "0.2.0" and info["changes"][0]["subject"] == "init"
    assert info["by_version"] == [{"version": lock["kernel"]["version"], "hash": lock["kernel"]["hash"], "current": True,
                                   "factories": [{"key": "acme", "name": "Acme", "kind": "factory"}]}]


def test_upgrade_preview_lists_incoming_and_overlap(catalog, factory, tmp_path):
    cat = Catalog.load(catalog.root)
    assert ro.upgrade_preview(factory, cat, [], log=lambda *_: None)["status"] == "up-to-date"
    rules = factory / "rules" / "development-practices.md"
    rules.write_text(rules.read_text(encoding="utf-8") + "\nLocal.\n", encoding="utf-8")
    src = catalog.root / "core" / "rules" / "development-practices.md"
    original = src.read_text(encoding="utf-8")
    try:
        src.write_text(original + "\nCatalog.\n", encoding="utf-8")
        cat2 = Catalog.load(catalog.root)
        res = ro.upgrade_preview(factory, cat2, pf.local_changes(factory), log=lambda *_: None)
        assert res["status"] == "dry-run"
        assert {"path": "rules/development-practices.md", "change": "changed", "origin": "module:core:rules/development-practices.md"} in res["incoming"]
        assert res["overlap"] == ["rules/development-practices.md"]
        assert "Local." in rules.read_text(encoding="utf-8")  # nothing changed in the factory
    finally:
        src.write_text(original, encoding="utf-8")
