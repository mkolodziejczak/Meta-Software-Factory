"""Modules workflow-dependency-updates and extra-adr: their gates with fake tools and fake
contexts, their engine routes and CLI against a temporary factory, and how they compose."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml

from msf.assemble import assemble
from msf.catalog import repo_root
from msf.model import Profile

ROOT = repo_root()
DEPS = ROOT / "modules" / "workflow-dependency-updates"
ADR = ROOT / "modules" / "extra-adr"
CORE_GATES = ROOT / "modules" / "core" / "gates"
KERNEL_ENGINE = ROOT / "kernel" / "engine"


# ---------------------------------------------------------------------------
# Helpers: a factory folder with gates, fake tools on PATH, running a gate
# ---------------------------------------------------------------------------

def make_factory(tmp: Path, *mods: Path) -> Path:
    f = tmp / "proj" / ".factory"
    (f / "gates").mkdir(parents=True)
    (f / "knowledge").mkdir()
    shutil.copy(CORE_GATES / "_common.py", f / "gates")
    for m in mods:
        for g in (m / "gates").glob("*.py"):
            shutil.copy(g, f / "gates")
    return f


FAKE = r'''
import json, sys
tool, args = sys.argv[1], sys.argv[2:]
CANNED = json.loads(open(sys.argv[0].replace("fake.py", "canned.json"), encoding="utf-8").read())
key = tool + " " + " ".join(a for a in args if not a.startswith("-"))
for k, v in CANNED.items():
    if key.startswith(k):
        out = v["out"]
        print(out if isinstance(out, str) else json.dumps(out))
        sys.exit(v.get("code", 0))
print("unknown command: " + key, file=sys.stderr)
sys.exit(2)
'''


def fake_tools(tmp: Path, canned: dict) -> dict[str, str]:
    """A bin folder with npm, uv, go… that print canned answers; returns the env for gates."""
    b = tmp / "fakebin"
    b.mkdir()
    (b / "fake.py").write_text(FAKE, encoding="utf-8")
    (b / "canned.json").write_text(json.dumps(canned), encoding="utf-8")
    for tool in {k.split()[0] for k in canned}:
        if os.name == "nt":
            (b / f"{tool}.cmd").write_text(f'@"{sys.executable}" "{b / "fake.py"}" {tool} %*\r\n', encoding="utf-8")
        else:
            p = b / tool
            p.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{b / "fake.py"}" {tool} "$@"\n', encoding="utf-8")
            p.chmod(0o755)
    system = os.environ.get("SystemRoot", r"C:\Windows") + r"\System32" if os.name == "nt" else "/usr/bin:/bin"
    return {**os.environ, "PATH": str(b) + os.pathsep + system}


def run_gate(factory: Path, name: str, ctx: dict, env: dict | None = None) -> dict:
    full = {"run_id": "RUN-1", "workspace": "", "run_dir": "", "inputs": {}, "vars": {}, "artifacts": {}, "item": None, "item_id": None, "round": None, **ctx}
    e = dict(env or os.environ)
    if env is None:  # no tool of this machine may answer
        e["PATH"] = os.environ.get("SystemRoot", r"C:\Windows") + r"\System32" if os.name == "nt" else "/usr/bin:/bin"
    e["SWARM_GATE_CONTEXT"] = json.dumps(full)
    proc = subprocess.run([sys.executable, str(factory / "gates" / name)], env=e, capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in proc.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"{name} printed no verdict:\n{proc.stdout}\n{proc.stderr}"
    return json.loads(lines[-1])


# ---------------------------------------------------------------------------
# Dependency scan with fake tools
# ---------------------------------------------------------------------------

NPM_OUTDATED = {
    "lodash": {"current": "4.17.20", "wanted": "4.17.21", "latest": "4.17.21", "type": "dependencies"},
    "react": {"current": "18.2.0", "wanted": "18.3.1", "latest": "19.0.0", "type": "dependencies"},
    "vitest": {"current": "1.0.0", "wanted": "1.6.0", "latest": "2.1.0", "type": "devDependencies"},
    "zod": {"current": "3.22.0", "wanted": "3.22.0", "latest": "4.0.0", "type": "dependencies"},
}
NPM_AUDIT = {"vulnerabilities": {
    "lodash": {"severity": "high", "via": [{"source": 1, "name": "lodash", "title": "Prototype pollution", "url": "https://github.com/advisories/GHSA-aaaa-bbbb-cccc",
                                          "severity": "high", "range": "<4.17.21"}], "fixAvailable": {"name": "lodash", "version": "4.17.21", "isSemVerMajor": False}},
    "minimist": {"severity": "critical", "via": [{"source": 2, "name": "minimist", "title": "Prototype pollution", "url": "https://github.com/advisories/GHSA-dddd-eeee-ffff",
                                                "severity": "critical", "range": "<1.2.6"}], "fixAvailable": {"name": "minimist", "version": "1.2.6", "isSemVerMajor": False}},
    "some-wrapper": {"severity": "high", "via": ["minimist"], "fixAvailable": True},
}}
UV_OUTDATED = [{"name": "requests", "version": "2.28.0", "latest_version": "2.32.3"},
               {"name": "urllib3", "version": "1.26.0", "latest_version": "2.2.0"},
               {"name": "pytest", "version": "7.4.0", "latest_version": "8.3.0"}]
GO_LIST = "\n".join(json.dumps(m) for m in [
    {"Path": "example.com/svc", "Main": True},
    {"Path": "github.com/acme/router", "Version": "v1.8.0", "Update": {"Path": "github.com/acme/router", "Version": "v1.9.1"}},
    {"Path": "golang.org/x/text", "Version": "v0.3.0", "Update": {"Path": "golang.org/x/text", "Version": "v0.14.0"}, "Indirect": True},
])
CANNED = {
    "npm outdated": {"out": NPM_OUTDATED, "code": 1},
    "npm audit": {"out": NPM_AUDIT, "code": 1},
    "uv pip list": {"out": UV_OUTDATED},
    "go list": {"out": GO_LIST},
}


@pytest.fixture
def scanned(tmp_path):
    f = make_factory(tmp_path, DEPS)
    ws = tmp_path / "proj" / "app"
    ws.mkdir(parents=True)
    (ws / "package.json").write_text(json.dumps({"dependencies": {"lodash": "^4.17.20", "react": "^18.2.0", "zod": "3.22.0"},
                                                 "devDependencies": {"vitest": "^1.0.0"}}), encoding="utf-8")
    (ws / "package-lock.json").write_text(json.dumps({"lockfileVersion": 3, "packages": {"node_modules/lodash": {"version": "4.17.20"},
                                                                                         "node_modules/react": {"version": "18.2.0"}}}), encoding="utf-8")
    (ws / "pyproject.toml").write_text('[project]\nname = "app"\ndependencies = ["requests>=2.28"]\n\n[dependency-groups]\ndev = ["pytest>=7"]\n', encoding="utf-8")
    (ws / "svc").mkdir()
    (ws / "svc" / "go.mod").write_text("module example.com/svc\n\ngo 1.22\n\nrequire github.com/acme/router v1.8.0\n", encoding="utf-8")
    (ws / "node_modules").mkdir()  # never scanned as a surface
    (ws / "node_modules" / "package.json").write_text("{}", encoding="utf-8")
    run = tmp_path / "runs" / "RUN-1"
    run.mkdir(parents=True)
    env = fake_tools(tmp_path, CANNED)
    v = run_gate(f, "deps_scan.py", {"workspace": str(ws), "run_dir": str(run)}, env)
    return f, ws, run, env, v


def test_scan_normalises_every_tool(scanned):
    f, ws, run, env, v = scanned
    assert v["passed"], v
    data = json.loads((run / "outdated.json").read_text(encoding="utf-8"))
    pk = {(p["ecosystem"], p["name"]): p for p in data["packages"]}
    assert set(pk) == {("npm", "lodash"), ("npm", "react"), ("npm", "vitest"), ("npm", "zod"), ("python", "requests"), ("python", "pytest"),
                       ("go", "github.com/acme/router")}  # urllib3 is transitive, the go indirect too
    assert pk[("npm", "lodash")].items() >= {"current": "4.17.20", "latest": "4.17.21", "wanted": "4.17.21", "update": "patch", "dev": False}.items()
    assert pk[("npm", "react")]["update"] == "major" and pk[("npm", "react")]["wanted"] == "18.3.1"
    assert pk[("npm", "vitest")]["dev"] is True
    assert pk[("npm", "zod")]["wanted"] is None  # wanted == current is no step
    assert pk[("python", "requests")]["update"] == "minor" and pk[("python", "pytest")]["dev"] is True
    assert pk[("go", "github.com/acme/router")]["update"] == "minor" and pk[("go", "github.com/acme/router")]["surface"] == "svc"
    assert pk[("npm", "lodash")]["advisories"] == ["https://github.com/advisories/GHSA-aaaa-bbbb-cccc"] and pk[("npm", "lodash")]["fixed_in"] == "4.17.21"
    advs = {a["package"] for a in data["advisories"]}
    assert advs == {"lodash", "minimist"}  # the wrapper is vulnerable only through minimist
    assert data["counts"]["by_update"] == {"patch": 1, "minor": 2, "major": 4}
    assert any("pip-audit" in n for n in data["notes"]) and any("govulncheck" in n for n in data["notes"])
    assert {s["surface"] for s in data["surfaces"]} == {"app", "svc"}
    assert (run / "deps" / "scan.md").read_text(encoding="utf-8").startswith("# Dependency scan")
    assert v["vars"]["deps_outdated"] == 7


def test_scan_without_tools_reports_instead_of_failing(tmp_path):
    f = make_factory(tmp_path, DEPS)
    ws = tmp_path / "proj" / "app"
    ws.mkdir(parents=True)
    (ws / "Cargo.toml").write_text('[package]\nname = "x"\n', encoding="utf-8")
    run = tmp_path / "run"
    run.mkdir()
    v = run_gate(f, "deps_scan.py", {"workspace": str(ws), "run_dir": str(run)})
    assert v["passed"] and "no outdated-dependency tool could run" in v["reason"]
    assert any("cargo" in n for n in json.loads((run / "outdated.json").read_text(encoding="utf-8"))["notes"])
    empty = tmp_path / "empty"
    empty.mkdir()
    v = run_gate(f, "deps_scan.py", {"workspace": str(empty), "run_dir": str(run)})
    assert not v["passed"] and "no dependency manifests" in v["reason"]


def test_plan_puts_security_first_and_honours_the_policy(scanned):
    f, ws, run, env, _ = scanned
    (f / "knowledge" / "dependency_updates.json").write_text(json.dumps({"ignore": ["vitest"], "allow_major": False, "max_batches": 8}), encoding="utf-8")
    v = run_gate(f, "deps_plan.py", {"workspace": str(ws), "run_dir": str(run)}, env)
    assert v["passed"], v
    plan = json.loads((run / "batches.json").read_text(encoding="utf-8"))
    items = plan["items"]
    assert [b["kind"] for b in items] == ["security", "minor", "minor", "minor"]
    sec = items[0]
    assert {e["name"]: e["target"] for e in sec["packages"]} == {"lodash": "4.17.21", "minimist": "1.2.6"}
    assert next(e for e in sec["packages"] if e["name"] == "minimist")["transitive"] is True
    npm_minor = next(b for b in items if b["kind"] == "minor" and b["ecosystem"] == "npm")
    assert {e["name"]: e["target"] for e in npm_minor["packages"]} == {"react": "18.3.1"}  # within range; 19 held back
    reasons = {s["name"]: s["reason"] for s in plan["skipped"]}
    assert "ignore list" in reasons["vitest"] and "majors are off" in reasons["zod"] and "held back" in reasons["react"] and "majors are off" in reasons["pytest"]
    assert all(b["id"].startswith(f"{i:02d}-") for i, b in enumerate(items, 1)) and len({b["id"] for b in items}) == len(items)
    assert v["vars"]["deps_batches"] == 4 and items[0]["hint"].startswith("npm install")


def _lib():
    sys.path.insert(0, str(CORE_GATES))
    sys.path.insert(0, str(DEPS / "gates"))
    import _deps_lib  # noqa: PLC0415

    return _deps_lib


def P(name, cur, latest, update, wanted=None, eco="npm", surface="web", **kw):  # noqa: N802
    return {"ecosystem": eco, "tool": "npm", "surface": surface, "path": "/p", "name": name, "current": cur, "latest": latest, "wanted": wanted,
            "update": update, "dev": False, "advisories": [], "fixed_in": None, **kw}


def test_plan_grouping_cases():
    lib = _lib()
    pol = {"ignore": ["@types/*", "next@major"], "allow_major": True, "max_batches": 3, "include_dev": True}
    data = {"packages": [P("a", "1.0.0", "1.0.1", "patch"), P("b", "1.0.0", "1.2.0", "minor"), P("@types/node", "18.0.0", "20.0.0", "major"),
                         P("next", "13.0.0", "14.0.0", "major"), P("next-auth", "4.0.0", "5.0.0", "major"), P("vue", "2.0.0", "3.0.0", "major"),
                         P("flask", "2.0.0", "2.1.0", "minor", eco="python", surface="api"),
                         P("jwt", "1.0.0", "2.0.0", "major", advisories=["GHSA-1"], fixed_in="2.0.0")], "advisories": []}
    plan = lib.plan_batches(data, pol)
    kinds = [(b["kind"], [e["name"] for e in b["packages"]]) for b in plan["items"]]
    # security major goes first and alone; then patch+minor per ecosystem and surface; majors each alone
    assert kinds[0] == ("security", ["jwt"]) and kinds[1] == ("minor", ["a", "b"]) and kinds[2] == ("minor", ["flask"])
    over = {s["name"]: s["reason"] for s in plan["skipped"]}
    assert "ignore list (@types/*)" in over["@types/node"] and "ignore list (next@major)" in over["next"]
    assert "limit of 3 batches" in over["next-auth"] and "limit of 3 batches" in over["vue"]
    assert plan["items"][0]["risk"] == "high" and plan["items"][1]["risk"] == "low"
    # majors off: a security fix that needs a major is still planned, flagged; ordinary majors skipped
    plan = lib.plan_batches(data, {**pol, "allow_major": False, "max_batches": 10, "ignore": []})
    assert plan["items"][0]["packages"][0]["needs_major"] is True
    assert not any(b["kind"] == "major" for b in plan["items"])
    # dev dependencies left alone when the policy says so, unless they carry an advisory
    plan = lib.plan_batches({"packages": [P("x", "1.0.0", "1.1.0", "minor", dev=True)], "advisories": []}, {**pol, "include_dev": False})
    assert not plan["items"] and "development dependency" in plan["skipped"][0]["reason"]
    # versions
    assert lib.update_kind("0.3.1", "0.4.0") == "major" and lib.update_kind("v1.2.3", "v1.2.9") == "patch" and lib.update_kind("1.0", "1.1") == "minor"
    assert lib.update_kind(None, "2.0.0") == "major" and lib.compare("4.17.21", "4.17.3") == 1


# ---------------------------------------------------------------------------
# A batch: start (snapshot), verify, revert, settle
# ---------------------------------------------------------------------------

def _batch(ws: Path, bid: str, target: str = "4.17.21") -> dict:
    return {"id": bid, "title": "Patch and minor updates", "kind": "minor", "risk": "low", "ecosystem": "npm", "tool": "npm", "surface": "app",
            "path": str(ws), "packages": [{"name": "lodash", "current": "4.17.20", "target": target, "update": "patch", "dev": False, "advisories": []}]}


def test_batch_verify_revert_and_settle(tmp_path):
    f = make_factory(tmp_path, DEPS)
    ws = tmp_path / "proj" / "app"
    ws.mkdir(parents=True)
    lock = ws / "package-lock.json"
    pj = ws / "package.json"
    pj.write_text(json.dumps({"dependencies": {"lodash": "^4.17.20"}}), encoding="utf-8")
    lock.write_text(json.dumps({"lockfileVersion": 3, "packages": {"node_modules/lodash": {"version": "4.17.20"}}}), encoding="utf-8")
    run = tmp_path / "run"
    run.mkdir()
    b1, b2 = _batch(ws, "01-minor-npm"), _batch(ws, "02-minor-npm", target="4.17.22")
    (run / "batches.json").write_text(json.dumps({"items": [b1, b2], "skipped": []}), encoding="utf-8")
    ctx = {"workspace": str(ws), "run_dir": str(run)}

    v = run_gate(f, "deps_batch_start.py", {**ctx, "item": b1, "item_id": b1["id"]})
    assert v["passed"] and len(v["detail"]["files"]) == 2
    bdir = run / "deps" / "batches" / b1["id"]
    # the updater claims success but changed nothing
    (bdir / "result.json").write_text(json.dumps({"status": "updated", "packages": [{"name": "lodash", "to": "4.17.21"}]}), encoding="utf-8")
    v = run_gate(f, "deps_verify.py", {**ctx, "item": b1, "item_id": b1["id"]})
    assert not v["passed"] and "no manifest or lockfile changed" in v["reason"]
    # ... then does it
    lock.write_text(json.dumps({"lockfileVersion": 3, "packages": {"node_modules/lodash": {"version": "4.17.21"}}}), encoding="utf-8")
    v = run_gate(f, "deps_verify.py", {**ctx, "item": b1, "item_id": b1["id"]})
    assert v["passed"], v
    assert json.loads((bdir / "state.json").read_text(encoding="utf-8"))["status"] == "updated"

    # batch 2 changes the lockfile, but not to its target, and its checks give up (the engine records why)
    v = run_gate(f, "deps_batch_start.py", {**ctx, "item": b2, "item_id": b2["id"]})
    lock.write_text(json.dumps({"lockfileVersion": 3, "packages": {"node_modules/lodash": {"version": "4.17.21-broken"}}}), encoding="utf-8")
    (run / "run_state.json").write_text(json.dumps({"phases": {"update[02-minor-npm]": {"phase_id": "update", "item": "02-minor-npm", "status": "failed",
                                                                                     "error": "gate batch_floor still failing after 2 retries: 1 NEW test failure"}}}), encoding="utf-8")
    v = run_gate(f, "deps_settle.py", {**ctx, "artifacts": {"batches": str(run / "batches.json")}})
    assert v["passed"] and v["vars"] == {"deps_updated": 1, "deps_reverted": 1}
    assert json.loads(lock.read_text(encoding="utf-8"))["packages"]["node_modules/lodash"]["version"] == "4.17.21"  # back to batch 1's result
    res = json.loads((run / "deps" / "results.json").read_text(encoding="utf-8"))
    st = {b["id"]: b for b in res["batches"]}
    assert st["01-minor-npm"]["status"] == "updated" and st["02-minor-npm"]["status"] == "reverted"
    assert "NEW test failure" in st["02-minor-npm"]["reason"]


def test_batch_skipped_must_be_fully_reverted(tmp_path):
    f = make_factory(tmp_path, DEPS)
    ws = tmp_path / "proj" / "app"
    ws.mkdir(parents=True)
    (ws / "package.json").write_text(json.dumps({"dependencies": {"lodash": "^4.17.20"}}), encoding="utf-8")
    run = tmp_path / "run"
    run.mkdir()
    b = _batch(ws, "01-minor-npm")
    ctx = {"workspace": str(ws), "run_dir": str(run), "item": b, "item_id": b["id"]}
    run_gate(f, "deps_batch_start.py", ctx)
    bdir = run / "deps" / "batches" / b["id"]
    (ws / "package.json").write_text(json.dumps({"dependencies": {"lodash": "^4.17.21"}}), encoding="utf-8")
    (bdir / "result.json").write_text(json.dumps({"status": "skipped", "reason": "breaks the importer"}), encoding="utf-8")
    v = run_gate(f, "deps_verify.py", ctx)
    assert not v["passed"] and "still differ" in v["reason"]
    st = json.loads((bdir / "state.json").read_text(encoding="utf-8"))
    for fl in st["files"]:
        shutil.copy(fl["copy"], fl["path"])
    v = run_gate(f, "deps_verify.py", ctx)
    assert v["passed"] and "skipped and fully reverted" in v["reason"]
    # held back with a reason counts as done
    run_gate(f, "deps_batch_start.py", {**ctx, "item_id": "02-x", "item": {**b, "id": "02-x"}})
    (ws / "package.json").write_text(json.dumps({"dependencies": {"lodash": "^4.17.20", "x": "1"}}), encoding="utf-8")
    (run / "deps" / "batches" / "02-x" / "result.json").write_text(json.dumps({"status": "updated", "packages": [{"name": "lodash", "held_back": "needs a decision"}]}), encoding="utf-8")
    v = run_gate(f, "deps_verify.py", {**ctx, "item_id": "02-x", "item": {**b, "id": "02-x"}})
    assert v["passed"] and "1 held back" in v["reason"]


# ---------------------------------------------------------------------------
# ADR check
# ---------------------------------------------------------------------------

def nygard(n: int, title: str, status: str = "Accepted", extra: str = "", full: bool = True, dated: str = "2026-01-05") -> str:
    tail = "\n## Alternatives considered\n\n- Something else: no.\n\n## Links\n\n- spec\n" if full else ""
    return f"# {n}. {title}\n\nDate: {dated}\n\n## Status\n\n{status}\n{extra}\n## Context\n\nForces.\n\n## Decision\n\nWe will {title.lower()}.\n\n## Consequences\n\nSome.\n{tail}"


def adr_factory(tmp: Path, template: str = "nygard") -> tuple[Path, Path]:
    f = make_factory(tmp, ADR)
    (f / "gates" / "adr_config.json").write_text(json.dumps({"location": "factory", "template": template, "factory_adr_dir": "knowledge/adr"}), encoding="utf-8")
    d = f / "knowledge" / "adr"
    d.mkdir()
    return f, d


def check(f: Path, tmp: Path) -> dict:
    run = tmp / "run"
    run.mkdir(exist_ok=True)
    return run_gate(f, "adr_check.py", {"run_dir": str(run), "workspace": str(tmp)})


def test_adr_check_good_and_bad(tmp_path):
    f, d = adr_factory(tmp_path)
    (d / "README.md").write_text("# ADRs\n\n<!-- adr-index:start -->\n<!-- adr-index:end -->\n", encoding="utf-8")
    (d / "0001-record-decisions.md").write_text(nygard(1, "Record decisions"), encoding="utf-8")
    (d / "0002-use-sqlite.md").write_text(nygard(2, "Use SQLite", "Superseded\n\nSuperseded by [3. Use PostgreSQL](0003-use-postgresql.md)\n"), encoding="utf-8")
    (d / "0003-use-postgresql.md").write_text(nygard(3, "Use PostgreSQL", "Accepted\n\nSupersedes [2. Use SQLite](0002-use-sqlite.md)\n"), encoding="utf-8")
    (d / "0004-cache-in-redis.md").write_text(nygard(4, "Cache in Redis", "Proposed"), encoding="utf-8")
    v = check(f, tmp_path)
    assert v["passed"], v
    assert v["vars"] == {"adr_count": 4, "adr_proposed": 1}
    assert "| [0003](0003-use-postgresql.md) | Use PostgreSQL | Accepted |" in (d / "README.md").read_text(encoding="utf-8")

    # a proposed one may change freely; an accepted one only in status and links
    (d / "0004-cache-in-redis.md").write_text(nygard(4, "Cache in Redis", "Proposed").replace("Forces.", "Other forces."), encoding="utf-8")
    assert check(f, tmp_path)["passed"]
    (d / "0003-use-postgresql.md").write_text(nygard(3, "Use PostgreSQL", "Accepted\n\nSupersedes [2. Use SQLite](0002-use-sqlite.md)\n\nRelates to [4. Cache](0004-cache-in-redis.md)\n"), encoding="utf-8")
    assert check(f, tmp_path)["passed"]  # a new link is fine
    good3 = (d / "0003-use-postgresql.md").read_text(encoding="utf-8")
    (d / "0003-use-postgresql.md").write_text(good3.replace("We will use postgresql.", "We will use MySQL."), encoding="utf-8")
    v = check(f, tmp_path)
    assert not v["passed"] and "only its status and links may change" in v["reason"]
    (d / "0003-use-postgresql.md").write_text(good3.replace("\nAccepted\n", "\nProposed\n"), encoding="utf-8")
    v = check(f, tmp_path)
    assert not v["passed"] and "never reopened" in v["reason"]
    (d / "0003-use-postgresql.md").write_text(good3, encoding="utf-8")
    assert check(f, tmp_path)["passed"]

    cases = {
        "0006-gap.md": (nygard(6, "Gap", "Proposed"), "gaps: 0005"),
        "0005-bad-status.md": (nygard(5, "Bad status", "Maybe"), "is not one of"),
        "0005-wrong-number.md": (nygard(7, "Wrong number", "Proposed"), "the title says 7"),
        "0005-dangling.md": (nygard(5, "Dangling", "Superseded"), "does not say by which"),
        "0005-broken-link.md": (nygard(5, "Broken link", "Proposed\n\nSupersedes [9. Nope](0009-nope.md)\n"), "does not point to an ADR"),
        "0005-incomplete.md": (nygard(5, "Incomplete", "Proposed", full=False), "missing section(s) Alternatives considered, Links"),
        "0005-bad-date.md": (nygard(5, "Bad date", "Proposed", dated="05/01/2026"), "is not YYYY-MM-DD"),
        "notes.md": ("# notes\n", "not named like an ADR"),
        "0001-duplicate.md": (nygard(1, "Duplicate", "Proposed"), "is used by 2 files"),
        "0005-unfilled.md": (nygard(5, "Unfilled", "Proposed").replace("Forces.", "What is the issue that motivates this decision? The forces."), "placeholder text"),
    }
    for name, (text, expect) in cases.items():
        (d / name).write_text(text, encoding="utf-8")
        v = check(f, tmp_path)
        assert not v["passed"] and expect in v["reason"] + json.dumps(v["detail"].get("problems")), (name, v["reason"])
        (d / name).unlink()
    (d / "0001-record-decisions.md").unlink()
    v = check(f, tmp_path)
    assert not v["passed"] and "deleted" in v["reason"]


def test_adr_check_madr(tmp_path):
    f, d = adr_factory(tmp_path, "madr")
    madr = "---\nstatus: {s}\ndate: 2026-02-01\n---\n\n# {t}\n\n## Context and Problem Statement\n\nWhy.\n\n## Considered Options\n\n- A\n- B\n\n## Decision Outcome\n\nChosen option: A.\n\n### Consequences\n\n- Good.\n{x}"
    (d / "0001-use-a.md").write_text(madr.format(s="superseded by ADR-0002", t="Use A", x="\n## More Information\n\n- Superseded by [2. Use B](0002-use-b.md)\n"), encoding="utf-8")
    (d / "0002-use-b.md").write_text(madr.format(s="accepted", t="Use B", x=""), encoding="utf-8")
    v = check(f, tmp_path)
    assert v["passed"], v
    (d / "0003-nygard.md").write_text(nygard(3, "Nygard", "Proposed"), encoding="utf-8")
    v = check(f, tmp_path)
    assert not v["passed"] and "this project uses madr" in v["reason"]


# ---------------------------------------------------------------------------
# Engine routes and CLI against a temporary factory
# ---------------------------------------------------------------------------

def engine_factory(tmp: Path, location: str = "factory") -> Path:
    proj = tmp / "proj"
    ws = proj / "app"
    ws.mkdir(parents=True)
    f = make_factory(tmp, ADR, DEPS)
    for m in (ADR, DEPS):
        dst = f / "modules" / m.name
        dst.mkdir(parents=True)
        shutil.copy(m / "module.yaml", dst)
        shutil.copytree(m / "engine", dst / "engine", ignore=shutil.ignore_patterns("__pycache__"))
    (f / "factory.yaml").write_text(yaml.safe_dump({"id": "t", "name": "T", "workspaces": [{"id": "app", "path": "app"}],
                                                    "modules": [{"id": "extra-adr"}, {"id": "workflow-dependency-updates"}],
                                                    "answers": {"extra-adr": {"location": location, "template": "nygard"}}}), encoding="utf-8")
    (f / "gates" / "adr_config.json").write_text(json.dumps({"location": location, "template": "nygard", "project_adr_dir": "app/docs/adr",
                                                            "factory_adr_dir": "knowledge/adr"}), encoding="utf-8")
    (f / "knowledge" / "decision-record-template.md").write_text((ADR / "gates" / "_adr_lib.py").read_text(encoding="utf-8").split('"nygard": """', 1)[1].split('""",', 1)[0], encoding="utf-8")
    return f


ENGINE_SCRIPT = textwrap.dedent('''
    import json, sys, argparse
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from swarm import modules
    reg = modules.load()
    assert not reg.errors, reg.errors
    app = FastAPI()
    for m in reg.all():
        for r in m.routers:
            app.include_router(r, prefix=f"/api/m/{m.id}")
    c = TestClient(app)
    out = {}
    def cli(*argv):
        m, cmd = next((m, c_) for m, c_ in reg.commands() if c_.name == argv[0])
        p = argparse.ArgumentParser(); cmd.setup(p)
        return cmd.run(p.parse_args(list(argv[1:])))
    out["new1"] = c.post("/api/m/extra-adr/adrs", json={"title": "Use PostgreSQL for order data"}).json()
    out["empty"] = c.post("/api/m/extra-adr/adrs", json={"title": "  "}).status_code
    out["cli_new"] = cli("adr", "new", "Use", "MySQL", "instead")
    out["list"] = c.get("/api/m/extra-adr/adrs").json()
    out["one"] = c.get("/api/m/extra-adr/adrs/2").json()
    out["missing"] = c.get("/api/m/extra-adr/adrs/9").status_code
    def filled(t):
        return (t.replace("What is the issue that motivates this decision?", "Why.")
                 .replace('What we will do, in full sentences and active voice: "We will ...".', "We will use MySQL.")
                 .replace("What becomes easier and what becomes harder because of this decision: risks, costs, follow-up work.", "Some.")
                 .replace("**An option**: what it is, and why it was not chosen.", "**SQLite**: one writer."))
    out["accept_unfilled"] = c.post("/api/m/extra-adr/adrs/2/status", json={"status": "Accepted"}).status_code
    out["unfilled"] = c.get("/api/m/extra-adr/adrs/2").json()["unfilled"]
    out["edit_proposed"] = c.put("/api/m/extra-adr/adrs/2", json={"content": filled(out["one"]["content"])}).status_code
    c.put("/api/m/extra-adr/adrs/1", json={"content": filled(c.get("/api/m/extra-adr/adrs/1").json()["content"])})
    out["accept"] = c.post("/api/m/extra-adr/adrs/1/status", json={"status": "Accepted"}).json()
    out["edit_accepted"] = c.put("/api/m/extra-adr/adrs/1", json={"content": "# 1. x\\n"}).status_code
    out["reopen"] = c.post("/api/m/extra-adr/adrs/1/status", json={"status": "Proposed"}).status_code
    out["cli_accept2"] = cli("adr", "accept", "2")
    out["cli_supersede"] = cli("adr", "supersede", "1", "--by", "2")
    out["after"] = c.get("/api/m/extra-adr/adrs").json()
    out["prompt"] = reg.prompt_text(spec=None, state=None, agent=None)
    out["deps_latest"] = c.get("/api/m/workflow-dependency-updates/latest").json()
    out["deps_run"] = c.get("/api/m/workflow-dependency-updates/runs/RUN-1").json()
    out["deps_missing"] = c.get("/api/m/workflow-dependency-updates/runs/NOPE").status_code
    out["cli_deps"] = cli("deps")
    out["cli_show"] = cli("deps", "show", "RUN-1")
    print("@@" + json.dumps(out))
''')


def run_engine(f: Path) -> tuple[dict, str]:
    env = {**os.environ, "FACTORY_ROOT": str(f)}
    env.pop("SWARM_RUNS", None)
    proc = subprocess.run(["uv", "run", "--quiet", "--extra", "dev", "--project", str(KERNEL_ENGINE), "python", "-c", ENGINE_SCRIPT],
                          env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert proc.returncode == 0, proc.stderr[-3000:]
    line = next(ln for ln in proc.stdout.splitlines() if ln.startswith("@@"))
    return json.loads(line[2:]), proc.stdout


@pytest.mark.parametrize("location", ["factory", "project"])
def test_engine_routes_and_cli(tmp_path, location):
    f = engine_factory(tmp_path, location)
    # a dependency-update run, as its gates leave it
    run = f / "runs" / "RUN-1"
    (run / "deps" / "batches" / "01-minor-npm").mkdir(parents=True)
    (run / "run_state.json").write_text(json.dumps({"run_id": "RUN-1", "status": "completed", "harness_id": "dependency_updates", "phases": {}}), encoding="utf-8")
    (run / "outdated.json").write_text(json.dumps({"generated_at": "2026-12-14T07:00:00+00:00", "surfaces": [{"surface": "app", "path": "/w/app", "ecosystems": [
        {"ecosystem": "npm", "tool": "npm", "label": "JavaScript", "manifests": ["package.json"], "outdated": 2, "audited": 1}]}],
        "packages": [P("lodash", "4.17.20", "4.17.21", "patch", surface="app", advisories=["GHSA-1"]), P("react", "18.2.0", "19.0.0", "major", surface="app")],
        "advisories": [{"ecosystem": "npm", "surface": "app", "package": "lodash", "id": "GHSA-1", "severity": "high", "title": "t", "fixed_in": "4.17.21"}],
        "notes": ["app: pip-audit skipped"], "counts": {"outdated": 2, "by_update": {"patch": 1, "minor": 0, "major": 1}, "security": 1, "advisories": 1}}), encoding="utf-8")
    (run / "batches.json").write_text(json.dumps({"items": [{"id": "01-minor-npm", "title": "Patch and minor updates: JavaScript", "kind": "minor", "risk": "low",
                                                             "ecosystem": "npm", "tool": "npm", "surface": "app", "path": "/w/app",
                                                             "packages": [{"name": "lodash", "current": "4.17.20", "target": "4.17.21", "update": "patch", "dev": False, "advisories": []}]}],
                                                  "skipped": [{"ecosystem": "npm", "surface": "app", "name": "react", "current": "18.2.0", "latest": "19.0.0", "update": "major", "reason": "majors are off"}],
                                                  "policy": {"allow_major": False, "max_batches": 8, "ignore": []}}), encoding="utf-8")
    (run / "deps" / "batches" / "01-minor-npm" / "state.json").write_text(json.dumps({"status": "updated", "updated": [{"name": "lodash", "to": "4.17.21"}],
                                                                                       "result": {"breaking_changes": ["none"]}}), encoding="utf-8")
    out, stdout = run_engine(f)
    adr = f / "knowledge" / "adr" if location == "factory" else tmp_path / "proj" / "app" / "docs" / "adr"
    assert Path(out["new1"]["path"]).parent == adr.resolve()
    assert out["new1"]["number"] == 1 and out["new1"]["status"] == "Proposed" and out["new1"]["file"] == "0001-use-postgresql-for-order-data.md"
    assert out["empty"] == 422 and out["cli_new"] == 0 and out["missing"] == 404
    assert out["accept_unfilled"] == 422 and len(out["unfilled"]) == 4
    assert [a["number"] for a in out["list"]["adrs"]] == [1, 2] and out["list"]["location"] == location
    assert out["edit_proposed"] == 200 and "We will use MySQL" in (adr / "0002-use-mysql-instead.md").read_text(encoding="utf-8")
    assert out["accept"]["status"] == "Accepted" and out["edit_accepted"] == 422 and out["reopen"] == 422
    assert out["cli_accept2"] == 0 and out["cli_supersede"] == 0
    after = {a["number"]: a for a in out["after"]["adrs"]}
    assert after[1]["status"] == "Superseded" and after[1]["superseded_by"] == [2] and after[2]["supersedes"] == [1]
    assert out["after"]["problems"] == []
    old = next(adr.glob("0001-*.md")).read_text(encoding="utf-8")
    assert "## Status\n\nSuperseded\n\nSuperseded by [2. Use MySQL instead](0002-use-mysql-instead.md)\n\n## Context\n" in old
    assert "| [0001](0001-use-postgresql-for-order-data.md) | Use PostgreSQL for order data | Superseded by 0002 |" in (adr / "README.md").read_text(encoding="utf-8")
    assert "Decisions in force" in out["prompt"] and "0002 Use MySQL instead (Accepted)" in out["prompt"]
    assert "created" in stdout
    # the gate agrees with what the API did
    assert check(f, tmp_path)["passed"]

    lt = out["deps_latest"]
    # the section shows the state after the run: lodash went to its latest, react's major is still open
    assert lt["scan"]["run"]["run_id"] == "RUN-1" and lt["scan"]["ecosystems"][0].items() >= {"outdated": 1, "patch": 0, "major": 1, "advisories": 1}.items()
    assert lt["scan"]["before"]["outdated"] == 2 and lt["scan"]["outcome"] == {"updated_batches": 1, "updated_packages": 1, "not_updated_batches": 0, "advisories_fixed": None}
    b = out["deps_run"]["batches"]["items"][0]
    assert b["status"] == "updated" and b["packages"][0]["now"] == "4.17.21" and b["breaking_changes"] == ["none"]
    assert out["deps_run"]["batches"]["skipped"][0]["reason"] == "majors are off" and out["deps_missing"] == 404
    assert out["cli_deps"] == 0 and out["cli_show"] == 0 and "[updated] 01-minor-npm" in stdout


# ---------------------------------------------------------------------------
# Composition: the pipeline validates, the step lands after plan
# ---------------------------------------------------------------------------

LIB_SCRIPT = textwrap.dedent('''
    import json
    from swarm import factory
    from swarm.org import TeamLibrary, ProcessLibrary, compose, problems_for
    from swarm.registry import Library
    r = factory.root(); t = TeamLibrary(r/'teams'); p = ProcessLibrary(r/'processes'); bad = {}
    for pr in p.list():
        team = t.get(pr.default_team or 'software')
        probs = problems_for(team, pr)
        if probs: bad[pr.id] = probs; continue
        g = compose(team, pr).validate_graph()
        if g: bad[pr.id] = g
    lib = Library(r/'harnesses')
    for e in lib.list():
        if e.problems: bad['harness:'+e.id] = e.problems
    ids = [e.id for e in lib.list()]
    print(json.dumps({"bad": bad, "harnesses": ids}))
''')


@pytest.mark.parametrize("location", ["factory", "project"])
def test_composes_in_a_factory(tmp_path, location):
    prof = Profile.model_validate({"name": "deps-adr", "title": "Deps and ADR", "situation": "brownfield",
                                   "workspaces": [{"id": "app", "path": "app", "shape": "backend", "stack": ["python"]}],
                                   "workflows": ["tdd", "dependency-updates"], "extras": ["adr"], "approvals": ["plan"],
                                   "answers": {"extra-adr": {"location": location, "template": "madr"},
                                               "workflow-dependency-updates": {"ignore": ["left-pad"], "allow_major": True}}})
    out = tmp_path / "proj" / ".factory"
    assemble(prof, out)
    tdd = yaml.safe_load((out / "processes" / "tdd" / "process.yaml").read_text(encoding="utf-8"))
    ids = [s["id"] for s in tdd["steps"]]
    after_plan = ids[ids.index("plan") + 1: ids.index("tests")]
    assert "record_decisions" in after_plan and set(after_plan) <= {"record_decisions", "approve_plan"}
    step = next(s for s in tdd["steps"] if s["id"] == "record_decisions")
    assert step["check"] == ["adr_check.py"] and step["assign"] == "architect"
    for g in ("deps_scan.py", "deps_plan.py", "deps_verify.py", "_deps_lib.py", "adr_check.py", "_adr_lib.py", "adr_config.json", "regression_floor.py", "smoke.py", "baseline.py"):
        assert (out / "gates" / g).is_file(), g
    cfg = json.loads((out / "gates" / "adr_config.json").read_text(encoding="utf-8"))
    assert cfg["location"] == location and cfg["template"] == "madr" and cfg["project_adr_dir"] == "app/docs/adr"
    assert (out / "knowledge" / "decision-record-template.md").read_text(encoding="utf-8").startswith("---\nstatus: proposed")
    assert (out / "knowledge" / "adr" / "README.md").is_file() == (location == "factory")
    pol = json.loads((out / "knowledge" / "dependency_updates.json").read_text(encoding="utf-8"))
    assert pol["ignore"] == ["left-pad"] and pol["allow_major"] is True and pol["max_batches"] == 8
    assert (out / "recipes" / "weekly_dependency_updates.yaml").is_file() and (out / "rules" / "adr.md").is_file()
    env = {**os.environ, "FACTORY_ROOT": str(out)}
    proc = subprocess.run(["uv", "run", "--quiet", "--project", str(KERNEL_ENGINE), "python", "-c", LIB_SCRIPT], env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert proc.returncode == 0, proc.stderr[-2000:]
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["bad"] == {} and "dependency_updates" in res["harnesses"]
