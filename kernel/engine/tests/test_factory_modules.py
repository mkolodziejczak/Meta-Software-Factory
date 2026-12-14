"""The factory config and the module seams: loading, routes, CLI commands, events, prompts,
settings, and deterministic checks on prose process steps."""

from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

import pytest
import yaml

from swarm import factory, modules


MODULE_CODE = textwrap.dedent('''
    from fastapi import APIRouter

    SEEN = []

    def register(ctx):
        r = APIRouter()

        @r.get("/hello")
        def hello():
            return {"module": ctx.id, "greeting": ctx.answer("greeting", "hi")}

        ctx.add_router(r)

        def setup(p):
            p.add_argument("name")

        def run(args):
            print(f"hello {args.name}")
            return 0

        ctx.add_command("hello", "say hello", setup, run)
        ctx.on_event(lambda e: SEEN.append(e))
        ctx.add_prompt_section(lambda **kw: "## From the hello module\\nBe kind.")
        ctx.set_settings({"loud": {"type": "bool", "default": False, "label": "Shout"}})
''')


@pytest.fixture
def froot(tmp_path, monkeypatch):
    root = tmp_path / "proj" / ".factory"
    (root / "modules" / "hello" / "engine").mkdir(parents=True)
    (root / "modules" / "hello" / "module.yaml").write_text("id: hello\ntitle: Hello\nversion: 1.0.0\n", encoding="utf-8")
    (root / "modules" / "hello" / "engine" / "__init__.py").write_text(MODULE_CODE, encoding="utf-8")
    (root / "modules" / "broken").mkdir()
    (root / "modules" / "broken" / "module.yaml").write_text("id: broken\n", encoding="utf-8")
    (root / "modules" / "broken" / "engine").mkdir()
    (root / "modules" / "broken" / "engine" / "__init__.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    (root / "rules").mkdir()
    (root / "rules" / "go.md").write_text("# Go\nUse gofmt.\n", encoding="utf-8")
    (root / "knowledge").mkdir()
    (root / "knowledge" / "project.md").write_text("# Project\n", encoding="utf-8")
    (tmp_path / "proj" / "api").mkdir()
    (root / "factory.yaml").write_text(yaml.safe_dump({
        "id": "acme", "name": "Acme factory",
        "workspaces": [{"id": "api", "path": "api", "shape": "backend", "stack": ["go"]}],
        "modules": [{"id": "hello", "version": "1.0.0"}],
        "features": ["chat"],
        "answers": {"hello": {"greeting": "ahoy"}},
        "port": 8799,
    }), encoding="utf-8")
    monkeypatch.setenv("FACTORY_ROOT", str(root))
    factory.reload()
    modules.load(force=True)
    yield root
    monkeypatch.delenv("FACTORY_ROOT")
    factory.reload()
    modules.load(force=True)


def test_config_features_and_workspaces(froot):
    cfg = factory.config()
    assert cfg.name == "Acme factory" and cfg.port == 8799
    assert factory.has("chat") and not factory.has("slack")
    assert cfg.default_workspace() == (froot.parent / "api").resolve()
    assert cfg.answer("hello", "greeting") == "ahoy"


def test_kernel_alone_has_every_feature(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_ROOT", str(tmp_path))
    try:
        cfg = factory.reload()
        assert cfg.id == "kernel" and all(cfg.has(f) for f in factory.KERNEL_FEATURES)
        assert cfg.default_workspace() is None
    finally:
        monkeypatch.delenv("FACTORY_ROOT")
        factory.reload()


def test_modules_load_and_a_broken_one_is_reported_not_fatal(froot):
    reg = modules.REGISTRY
    assert set(reg.modules) == {"hello", "broken"}
    assert "boom" in reg.errors["broken"]
    desc = {d["id"]: d for d in reg.describe()}
    assert desc["hello"]["commands"] == ["hello"] and desc["hello"]["version"] == "1.0.0"


def test_router_mounts_and_reads_answers(froot):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    for m in modules.REGISTRY.all():
        for r in m.routers:
            app.include_router(r, prefix=f"/api/m/{m.id}")
    res = TestClient(app).get("/api/m/hello/hello").json()
    assert res == {"module": "hello", "greeting": "ahoy"}


def test_events_reach_listeners_and_errors_are_contained(froot):
    mod = sys.modules["factory_modules.hello"]
    modules.REGISTRY.emit({"kind": "x"})
    assert mod.SEEN == [{"kind": "x"}]


def test_cli_command_from_module(froot, capsys):
    from swarm.cli import main

    assert main(["hello", "world"]) == 0
    assert "hello world" in capsys.readouterr().out


def test_info_command(froot, capsys):
    from swarm.cli import main

    assert main(["info"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["id"] == "acme" and data["loaded_modules"][0]["id"] == "hello"


def test_settings_defaults_save_and_reject_unknown(froot):
    assert modules.module_settings()["hello"] == {"loud": False}
    assert modules.save_module_settings("hello", {"loud": True}) == {"loud": True}
    assert modules.module_setting("hello", "loud") is True
    with pytest.raises(ValueError):
        modules.save_module_settings("hello", {"volume": 11})


def test_standards_and_module_sections_reach_the_prompt(froot):
    from swarm.prompt import factory_standards

    text = factory_standards()
    assert "go.md" in text and "project.md" in text and "Be kind." in text


def test_step_check_becomes_a_retrying_gate(froot):
    from swarm.org import ProcessSpec, TeamLibrary, compose
    from swarm.spec import GatePhase

    (froot / "gates").mkdir()
    proc = ProcessSpec.model_validate({
        "id": "p", "name": "P",
        "steps": [
            {"id": "build", "title": "Build", "check": "build_floor.py"},
            {"id": "fix", "title": "Fix", "repeat_until": "clean", "repeat_times": 3, "check": ["a.py", "b.py"]},
        ],
    })
    team = TeamLibrary(Path(__file__).resolve().parent / "fixtures" / "library" / "teams").get("solo")
    spec = compose(team, proc)
    ids = [p.id for p in spec.phases]
    assert ids[:2] == ["build", "build_gates"]
    gate = spec.phases[1]
    assert isinstance(gate, GatePhase) and gate.on_fail == "retry_previous" and gate.max_retries == 2
    assert Path(gate.args[0]) == froot / "gates" / "build_floor.py" and gate.run.endswith("gate_chain.py")
    loop = next(p for p in spec.phases if p.id == "fix_loop")
    body = loop.body
    assert [p.id for p in body][:2] == ["fix", "fix_gates"]
    assert [Path(a).name for a in body[1].args] == ["a.py", "b.py"] and body[1].on_fail == "retry_previous"


def test_gate_chain_stops_at_first_failure_and_merges_vars(tmp_path):
    import os
    import subprocess

    ok = tmp_path / "ok.py"
    ok.write_text("import json; print(json.dumps({'passed': True, 'reason': 'fine', 'vars': {'a': 1}}))\n", encoding="utf-8")
    bad = tmp_path / "bad.py"
    bad.write_text("import json; print(json.dumps({'passed': False, 'reason': 'broken'}))\n", encoding="utf-8")
    never = tmp_path / "never.py"
    never.write_text("raise SystemExit('should not run')\n", encoding="utf-8")
    chain = Path(__file__).resolve().parents[1] / "swarm" / "gate_chain.py"
    out = subprocess.run([sys.executable, str(chain), str(ok), str(bad), str(never)], capture_output=True, text=True, env=os.environ.copy()).stdout
    v = json.loads(out.strip().splitlines()[-1])
    assert v["passed"] is False and v["reason"] == "bad: broken" and v["vars"] == {"a": 1}
    out = subprocess.run([sys.executable, str(chain), str(ok), str(ok)], capture_output=True, text=True).stdout
    assert json.loads(out.strip().splitlines()[-1])["passed"] is True
