"""Module workflow-docs-to-tasks: the split check, the install merge, the board engine.

The gates run as the engine runs them (a subprocess with SWARM_GATE_CONTEXT) inside a temporary
factory laid out like a generated one. The engine is loaded through the kernel's module loader
against that factory, with the launch function replaced: no agent ever runs here. The HTTP
routes need FastAPI, which lives in the kernel engine's environment; when this environment does
not have it, those tests run there (one subprocess).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
MOD = REPO / "modules" / "workflow-docs-to-tasks"
MID = "workflow-docs-to-tasks"
if str(REPO / "kernel" / "engine") not in sys.path:
    sys.path.append(str(REPO / "kernel" / "engine"))

AUTH = """# Accounts

## Sign up
People create an account with an email address and a password of at least 12 characters.
A confirmation email is sent; the account is usable only after confirming.

## Sign in
A confirmed user signs in with email and password and gets a session cookie.
After 5 failed attempts within 10 minutes, sign-in is refused for 15 minutes.
"""
BILLING = """# Billing

## Plans
Two plans: Free (3 projects) and Team (unlimited projects, 9 euro per seat per month).

## Invoices
An invoice PDF is emailed on the first day of every month.
"""
GLOSSARY = "# Glossary\n\nSeat: one person with access to a workspace.\n"


# ---------------------------------------------------------------------------
# A temporary factory and project
# ---------------------------------------------------------------------------


@pytest.fixture
def froot(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    root = proj / ".factory"
    (proj / "docs").mkdir(parents=True)
    (proj / "docs" / "auth.md").write_text(AUTH, encoding="utf-8")
    (proj / "docs" / "billing.md").write_text(BILLING, encoding="utf-8")
    (proj / "docs" / "glossary.md").write_text(GLOSSARY, encoding="utf-8")
    (root / "gates").mkdir(parents=True)
    shutil.copy(REPO / "modules" / "core" / "gates" / "_common.py", root / "gates")
    for g in (MOD / "gates").glob("*.py"):
        shutil.copy(g, root / "gates")
    shutil.copytree(MOD / "engine", root / "modules" / MID / "engine", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(MOD / "module.yaml", root / "modules" / MID / "module.yaml")
    shutil.copytree(MOD / "harnesses" / "docs_to_tasks", root / "harnesses" / "docs_to_tasks")
    (root / "processes" / "tdd").mkdir(parents=True)
    (root / "processes" / "tdd" / "process.yaml").write_text(
        "id: tdd\nname: Test-first (TDD)\ndescription: Tests first.\ndefault_team: software\nsteps: []\n", encoding="utf-8")
    (root / "processes" / "implement_first").mkdir(parents=True)
    (root / "processes" / "implement_first" / "process.yaml").write_text(
        "id: implement_first\nname: Implement first\ndescription: Build then test.\ndefault_team: software\nsteps: []\n", encoding="utf-8")
    (root / "factory.yaml").write_text(json.dumps({
        "id": "acme", "name": "Acme", "workspaces": [{"id": "app", "path": ".", "shape": "backend"}],
        "modules": [{"id": "core"}, {"id": MID}], "features": [], "answers": {MID: {"granularity": "normal", "auto_done": False}},
    }), encoding="utf-8")
    monkeypatch.setenv("FACTORY_ROOT", str(root))
    monkeypatch.setenv("SWARM_RUNS", str(root / "runs"))
    yield root
    monkeypatch.delenv("FACTORY_ROOT")


def gate_ctx(root: Path, run_dir: Path, **inputs) -> dict:
    proj = root.parent
    docs = sorted(str(p.resolve()) for p in (proj / "docs").glob("*.md"))
    return {"run_id": "DOCS-TEST", "workspace": str(proj), "run_dir": str(run_dir), "phase_id": "check_split",
            "inputs": {"docs_path": str((proj / "docs").resolve()), "granularity": "normal", **inputs},
            "vars": {}, "artifacts": {}, "doc_paths": docs, "item": None, "round": None}


def run_gate(root: Path, name: str, ctx: dict) -> dict:
    env = {**os.environ, "SWARM_GATE_CONTEXT": json.dumps(ctx), "FACTORY_ROOT": str(root), "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([sys.executable, str(root / "gates" / name)], env=env, capture_output=True, text=True,
                       encoding="utf-8", timeout=60, check=False)
    lines = [ln for ln in p.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"{name} printed no verdict: {p.stdout}\n{p.stderr}"
    return json.loads(lines[-1])


def good_split() -> dict:
    return {
        "epics": [{"id": "AUTH", "title": "Accounts", "description": "Sign up and sign in."},
                  {"id": "BILL", "title": "Billing", "description": "Plans and invoices."}],
        "tasks": [
            {"id": "AUTH-1", "title": "Sign up with email and password",
             "description": "Add the sign-up endpoint and form: email plus a password of at least 12 characters, then send a confirmation email.",
             "acceptance_criteria": ["Posting a new email and a 12-character password creates an unconfirmed account",
                                     "A password shorter than 12 characters is refused with a clear message"],
             "doc_refs": [{"path": "docs/auth.md", "section": "Sign up"}], "depends_on": [], "estimate": "M",
             "labels": ["backend", "api"], "epic": "AUTH", "suggested_workflow": "tdd"},
            {"id": "AUTH-2", "title": "Sign in and lock out after failed attempts",
             "description": "Add sign-in for confirmed users with a session cookie, and refuse sign-in for 15 minutes after 5 failures in 10 minutes.",
             "acceptance_criteria": ["A confirmed user with the right password gets a session cookie",
                                     "The sixth attempt within 10 minutes after 5 failures is refused"],
             "doc_refs": [{"path": "docs/auth.md", "section": "Sign in"}], "depends_on": ["AUTH-1"], "estimate": "M",
             "labels": ["backend"], "epic": "AUTH", "suggested_workflow": "tdd"},
            {"id": "BILL-1", "title": "Free and Team plans with project limits",
             "description": "Model the two plans and enforce the project limit of the Free plan; the Team plan is priced per seat each month.",
             "acceptance_criteria": ["A Free account cannot create a fourth project", "A Team account can create more than three projects"],
             "doc_refs": [{"path": "docs/billing.md", "section": "Plans"}], "depends_on": ["AUTH-1"], "estimate": "L",
             "labels": ["backend"], "epic": "BILL", "suggested_workflow": None},
        ],
        "coverage": [{"path": "docs/auth.md", "section": "Sign up", "tasks": ["AUTH-1"]}],
        "not_actionable": [{"path": "docs/glossary.md", "reason": "definitions only"}],
        "open_questions": [{"question": "Which payment provider sends the invoices?", "doc_ref": {"path": "docs/billing.md", "section": "Invoices"}}],
    }


def write_split(run_dir: Path, data: dict) -> None:
    (run_dir / "docs_to_tasks").mkdir(parents=True, exist_ok=True)
    (run_dir / "docs_to_tasks" / "tasks.json").write_text(json.dumps(data), encoding="utf-8")


# ---------------------------------------------------------------------------
# Module shape
# ---------------------------------------------------------------------------


def test_module_yaml_and_harness_shape():
    import yaml

    meta = yaml.safe_load((MOD / "module.yaml").read_text(encoding="utf-8"))
    assert meta["id"] == MID and meta["category"] == "workflow" and "core" in meta["requires"]
    assert {q["id"] for q in meta["questions"]} == {"granularity", "auto_done"}
    h = yaml.safe_load((MOD / "harnesses" / "docs_to_tasks" / "harness.yaml").read_text(encoding="utf-8"))
    ids = [p["id"] for p in h["phases"]]
    assert ids == ["inventory", "plan", "check_split", "review", "check_review", "install"]
    checks = [p for p in h["phases"] if p["id"] in ("check_split", "check_review")]
    assert all(p["on_fail"] == "retry_previous" and p["max_retries"] >= 1 for p in checks)
    assert {i["name"] for i in h["inputs"]} == {"docs_path", "granularity", "notes"}


# ---------------------------------------------------------------------------
# Gates
# ---------------------------------------------------------------------------


def test_scan_lists_documents_sections_and_workflows(froot, tmp_path):
    run = tmp_path / "run"
    v = run_gate(froot, "docs_to_tasks_scan.py", gate_ctx(froot, run))
    assert v["passed"], v
    inv = json.loads((run / "docs_to_tasks" / "inventory.json").read_text(encoding="utf-8"))
    paths = [d["path"] for d in inv["documents"]]
    assert paths == ["docs/auth.md", "docs/billing.md", "docs/glossary.md"]
    assert [s["title"] for s in inv["documents"][0]["sections"]] == ["Accounts", "Sign up", "Sign in"]
    assert [w["id"] for w in inv["workflows"]] == ["implement_first", "tdd"]  # never itself
    assert "Sign in (line" in (run / "docs_to_tasks" / "inventory.md").read_text(encoding="utf-8")


def test_scan_fails_without_documentation(froot, tmp_path):
    ctx = gate_ctx(froot, tmp_path / "run", docs_path=str(tmp_path / "nothing"))
    ctx["doc_paths"] = []
    v = run_gate(froot, "docs_to_tasks_scan.py", ctx)
    assert not v["passed"] and "no documentation" in v["reason"]


def test_validate_passes_a_good_split(froot, tmp_path):
    run = tmp_path / "run"
    write_split(run, good_split())
    v = run_gate(froot, "docs_to_tasks_validate.py", gate_ctx(froot, run))
    assert v["passed"], v
    assert v["detail"]["tasks"] == 3


def test_validate_lists_every_problem_of_an_invalid_split(froot, tmp_path):
    run = tmp_path / "run"
    data = good_split()
    t = data["tasks"]
    t[0]["acceptance_criteria"] = []
    t[1]["description"] = "Do sign in."
    t[1]["estimate"] = "XL"
    t[2]["id"] = "AUTH-1"  # duplicate
    t[2]["suggested_workflow"] = "made_up"
    write_split(run, data)
    v = run_gate(froot, "docs_to_tasks_validate.py", gate_ctx(froot, run))
    assert not v["passed"]
    probs = "\n".join(v["detail"]["problems"])
    assert "at least one testable acceptance criterion" in probs
    assert "description too vague" in probs
    assert "estimate must be S, M or L" in probs
    assert "must be unique: AUTH-1" in probs
    assert "'made_up' is not one of this factory's workflows" in probs
    assert json.loads((run / "docs_to_tasks" / "validation.json").read_text(encoding="utf-8"))["passed"] is False


def test_validate_refuses_cyclic_and_unknown_dependencies(froot, tmp_path):
    run = tmp_path / "run"
    data = good_split()
    data["tasks"][0]["depends_on"] = ["AUTH-2"]  # AUTH-1 -> AUTH-2 -> AUTH-1
    data["tasks"][2]["depends_on"] = ["PAY-9"]
    write_split(run, data)
    v = run_gate(froot, "docs_to_tasks_validate.py", gate_ctx(froot, run))
    assert not v["passed"]
    probs = "\n".join(v["detail"]["problems"])
    assert "cycle" in probs and "AUTH-1" in probs and "AUTH-2" in probs
    assert "depends on PAY-9, which is not a task" in probs


def test_validate_refuses_missing_doc_refs_and_uncovered_documents(froot, tmp_path):
    run = tmp_path / "run"
    data = good_split()
    data["tasks"][2]["doc_refs"] = [{"path": "docs/payments.md", "section": "Plans"}]  # no such file
    data["not_actionable"] = []
    write_split(run, data)
    v = run_gate(froot, "docs_to_tasks_validate.py", gate_ctx(froot, run))
    assert not v["passed"]
    probs = "\n".join(v["detail"]["problems"])
    assert "'docs/payments.md' is not a file" in probs
    assert "neither covered" in probs and "billing.md" in probs and "glossary.md" in probs


def test_validate_fine_granularity_refuses_large_tasks(froot, tmp_path):
    run = tmp_path / "run"
    write_split(run, good_split())
    v = run_gate(froot, "docs_to_tasks_validate.py", gate_ctx(froot, run, granularity="fine"))
    assert not v["passed"] and "BILL-1: estimated L" in v["reason"]


def test_validate_fails_when_nothing_was_written(froot, tmp_path):
    v = run_gate(froot, "docs_to_tasks_validate.py", gate_ctx(froot, tmp_path / "run"))
    assert not v["passed"] and "was not written" in v["reason"]


def board_file(root: Path) -> dict:
    return json.loads((root / "knowledge" / "board" / "board.json").read_text(encoding="utf-8"))


def test_install_is_idempotent_and_never_touches_started_cards(froot, tmp_path):
    run = tmp_path / "run"
    data = good_split()
    write_split(run, data)
    v = run_gate(froot, "docs_to_tasks_install.py", gate_ctx(froot, run))
    assert v["passed"], v
    assert sorted(v["detail"]["added"]) == ["AUTH-1", "AUTH-2", "BILL-1"]
    b = board_file(froot)
    assert [c["id"] for c in b["cards"]] == ["AUTH-1", "AUTH-2", "BILL-1"]
    assert {c["column"] for c in b["cards"]} == {"backlog"}
    assert b["cards"][0]["doc_refs"] == [{"path": "docs/auth.md", "section": "Sign up"}]
    assert b["cards"][0]["acceptance_criteria"][0] == {"text": data["tasks"][0]["acceptance_criteria"][0], "done": False}
    assert [e["id"] for e in b["epics"]] == ["AUTH", "BILL"]
    assert b["open_questions"][0]["text"].startswith("Which payment provider")
    assert b["imports"][-1]["report"] == {"added": 3, "updated": 0, "unchanged": 0, "kept_started": 0}

    # The same split again: nothing changes, nothing is duplicated.
    v = run_gate(froot, "docs_to_tasks_install.py", gate_ctx(froot, run))
    assert v["passed"] and v["detail"]["unchanged"] == ["AUTH-1", "AUTH-2", "BILL-1"] and not v["detail"]["added"]
    assert len(board_file(froot)["cards"]) == 3

    # A person ticks a criterion and starts AUTH-1; the docs change; the split is re-run.
    b = board_file(froot)
    b["cards"][1]["acceptance_criteria"][0]["done"] = True  # AUTH-2, not started
    b["cards"][0]["column"] = "in_progress"
    b["cards"][0]["runs"] = [{"run_id": "TDD-1", "workflow": "tdd", "status": "running"}]
    (froot / "knowledge" / "board" / "board.json").write_text(json.dumps(b), encoding="utf-8")
    data["tasks"][0]["title"] = "Sign up, confirm by email"
    data["tasks"][1]["acceptance_criteria"].append("A locked-out user is told when they can try again")
    write_split(run, data)
    v = run_gate(froot, "docs_to_tasks_install.py", gate_ctx(froot, run))
    assert v["passed"], v
    assert v["detail"]["kept_started"] == ["AUTH-1"] and v["detail"]["updated"] == ["AUTH-2"]
    b = board_file(froot)
    a1, a2 = b["cards"][0], b["cards"][1]
    assert a1["title"] == "Sign up with email and password" and a1["column"] == "in_progress"
    assert [c["done"] for c in a2["acceptance_criteria"]] == [True, False, False]


# ---------------------------------------------------------------------------
# Engine (loaded by the kernel's module loader, launch replaced)
# ---------------------------------------------------------------------------


@pytest.fixture
def engine(froot, monkeypatch):
    from swarm import factory, modules

    factory.reload()
    modules.load(force=True)
    eng = sys.modules["factory_modules." + MID.replace("-", "_")]
    launched: list[dict] = []

    def fake_launch(body):
        launched.append(body)
        rid = f"RUN-{len(launched)}"
        d = froot / "runs" / rid
        d.mkdir(parents=True, exist_ok=True)
        (d / "run_state.json").write_text(json.dumps({"run_id": rid, "status": "running"}), encoding="utf-8")
        return {"run_id": rid, "status": "running"}

    monkeypatch.setattr(eng, "launch_run", fake_launch)
    eng._linked.clear()
    eng.launched = launched
    yield eng
    factory.reload()
    modules.load(force=True)


def seed(eng, *cards):
    B = eng.B
    root = eng.root()

    def add(b):
        for c in cards:
            col = c.pop("column", "backlog")
            B.add_card(b, c, col)

    B.update(root, add)


def finish(eng, run_id: str, status: str, error: str = ""):
    p = eng.runs_dir() / run_id / "run_state.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"run_id": run_id, "status": status, "error": error or None}), encoding="utf-8")
    kind = {"completed": "run.finished", "failed": "run.failed", "cancelled": "run.cancelled"}[status]

    class E:  # what the bus hands a listener
        pass

    e = E()
    e.kind, e.run_id, e.message = kind, run_id, error
    eng.on_event(e)


def test_engine_registers_settings_and_cli(engine):
    from swarm import modules

    ctx = modules.REGISTRY.modules[MID]
    assert set(ctx.settings_schema) == {"autopilot", "max_parallel", "auto_done"}
    assert ctx.settings_schema["autopilot"]["default"] is False
    assert [c.name for c in ctx.commands] == ["board"]


def test_board_crud(engine):
    B, root = engine.B, engine.root()
    a = B.update(root, lambda b: B.add_card(b, {"title": "Write the importer", "acceptance_criteria": ["Imports a CSV of 10 rows"]}))
    assert a["id"] == "CARD-1" and a["column"] == "backlog"
    b2 = B.update(root, lambda b: B.add_card(b, {"title": "Show imported rows", "depends_on": ["CARD-1"]}, "ready"))
    with pytest.raises(ValueError, match="cycle"):
        B.update(root, lambda b: B.edit_card(b, "CARD-1", {"depends_on": [b2["id"]]}))
    B.update(root, lambda b: B.edit_card(b, "CARD-1", {"labels": "csv, import", "estimate": "s", "blocked": True, "blocked_reason": "waiting for a sample file"}))
    c = B.find(B.load(root), "CARD-1")
    assert c["labels"] == ["csv", "import"] and c["estimate"] == "S" and c["blocked"]
    B.update(root, lambda b: B.move_card(b, "CARD-1", "ready", 0))
    board = B.load(root)
    assert [x["id"] for x in board["cards"] if x["column"] == "ready"] == ["CARD-1", "CARD-2"]
    assert "ready" in B.find(board, "CARD-1")["timestamps"]
    B.update(root, lambda b: B.delete_card(b, "CARD-1"))
    board = B.load(root)
    assert [x["id"] for x in board["cards"]] == ["CARD-2"] and board["cards"][0]["depends_on"] == []
    with pytest.raises(KeyError):
        B.update(root, lambda b: B.move_card(b, "NOPE", "done"))


def test_start_refuses_unmet_dependencies_unless_forced(engine):
    seed(engine, {"id": "A-1", "title": "Create the projects table", "column": "ready"},
         {"id": "A-2", "title": "List projects on the dashboard", "depends_on": ["A-1"], "column": "ready",
          "acceptance_criteria": ["The dashboard lists every project of the account"], "doc_refs": [{"path": "docs/auth.md", "section": "Sign in"}],
          "suggested_workflow": "tdd"})
    with pytest.raises(engine.Refused, match="depends on A-1"):
        engine.start_card("A-2")
    assert engine.launched == []
    out = engine.start_card("A-2", force=True)
    body = engine.launched[0]
    assert body["process_id"] == "tdd" and body["team_id"] == "software" and body["title"].startswith("A-2: ")
    assert "The dashboard lists every project" in body["inputs"]["task"] and 'docs/auth.md, section "Sign in"' in body["inputs"]["task"]
    card = out["card"]
    assert card["column"] == "in_progress" and card["runs"][0]["run_id"] == "RUN-1"
    with pytest.raises(engine.Refused, match="already being worked on"):
        engine.start_card("A-2", force=True)


def test_start_uses_the_first_process_when_nothing_is_suggested(engine):
    seed(engine, {"id": "X-1", "title": "Something to do", "column": "ready"})
    out = engine.start_card("X-1")
    assert out["run"]["workflow"] == "implement_first"  # the factory's first workflow, by id order
    with pytest.raises(engine.LaunchError, match="no workflow 'nope'"):
        seed(engine, {"id": "X-2", "title": "Another thing", "column": "ready"})
        engine.start_card("X-2", workflow="nope")


def test_finished_runs_move_the_card(engine):
    seed(engine, {"id": "R-1", "title": "First task to run", "column": "ready"}, {"id": "R-2", "title": "Second task to run", "column": "ready"})
    engine.start_card("R-1")
    engine.start_card("R-2")
    finish(engine, "RUN-1", "completed")
    board = engine.B.load(engine.root())
    r1, r2 = engine.B.find(board, "R-1"), engine.B.find(board, "R-2")
    assert r1["column"] == "review" and r1["runs"][0]["status"] == "completed" and r1["failed"] is None
    finish(engine, "RUN-2", "failed", "gate regression_floor failed: 2 new failures")
    r2 = engine.B.find(engine.B.load(engine.root()), "R-2")
    assert r2["column"] == "ready" and r2["failures"] == 1
    assert r2["failed"]["error"].startswith("gate regression_floor failed") and r2["runs"][0]["status"] == "failed"
    # Started again, the failure flag clears; an unrelated run's event changes nothing.
    engine.start_card("R-2")
    assert engine.B.find(engine.B.load(engine.root()), "R-2")["failed"] is None
    finish(engine, "OTHER-1", "completed")


def test_auto_done_moves_straight_to_done(engine):
    from swarm import modules

    modules.save_module_settings(MID, {"auto_done": True})
    seed(engine, {"id": "D-1", "title": "A task that completes", "column": "ready"})
    engine.start_card("D-1")
    finish(engine, "RUN-1", "completed")
    assert engine.B.find(engine.B.load(engine.root()), "D-1")["column"] == "done"


def test_reconcile_catches_a_missed_end(engine):
    seed(engine, {"id": "M-1", "title": "A task whose end was missed", "column": "ready"})
    engine.start_card("M-1")
    (engine.runs_dir() / "RUN-1" / "run_state.json").write_text(json.dumps({"status": "failed", "error": "boom"}), encoding="utf-8")
    assert engine.reconcile() == 1
    c = engine.B.find(engine.B.load(engine.root()), "M-1")
    assert c["column"] == "ready" and c["failed"]["error"] == "boom"


def test_autopilot_starts_ready_cards_in_order_within_its_limit(engine):
    from swarm import modules

    seed(engine,
         {"id": "P-0", "title": "Already done before", "column": "done"},
         {"id": "P-1", "title": "Waits for an unfinished card", "depends_on": ["P-9"], "column": "ready"},
         {"id": "P-2", "title": "Blocked by a person", "column": "ready", "blocked": True},
         {"id": "P-3", "title": "Depends on a done card", "depends_on": ["P-0"], "column": "ready"},
         {"id": "P-4", "title": "Nothing in the way", "column": "ready"},
         {"id": "P-5", "title": "Also free, but over the limit", "column": "ready"},
         {"id": "P-6", "title": "Backlog is not for the autopilot", "column": "backlog"},
         {"id": "P-9", "title": "Not done yet", "column": "backlog"})
    assert engine.autopilot_tick() == []  # off by default
    modules.save_module_settings(MID, {"autopilot": True, "max_parallel": 2})
    assert engine.autopilot_tick() == ["P-3", "P-4"]
    assert engine.autopilot_tick() == []  # two running: full
    finish(engine, "RUN-1", "completed")
    assert engine.autopilot_tick() == ["P-5"]
    runs = engine.B.find(engine.B.load(engine.root()), "P-5")["runs"]
    assert runs[0]["by"] == "autopilot"


def test_autopilot_stops_after_a_card_fails_twice(engine):
    from swarm import modules

    seed(engine, {"id": "F-1", "title": "A task that keeps failing", "column": "ready"})
    modules.save_module_settings(MID, {"autopilot": True, "max_parallel": 1})
    assert engine.autopilot_tick() == ["F-1"]
    finish(engine, "RUN-1", "failed", "tests failed")
    assert engine.autopilot_tick() == ["F-1"]
    finish(engine, "RUN-2", "failed", "tests failed again")
    s = engine.autopilot_state()
    assert s["enabled"] is False and "F-1 failed 2 times" in s["stopped_reason"]
    modules.save_module_settings(MID, {"autopilot": True})
    assert engine.autopilot_tick() == []  # the card is left to a person


def test_autopilot_stops_when_a_launch_is_refused(engine, monkeypatch):
    from swarm import modules

    def refuse(body):
        raise engine.LaunchError(422, "the weekly budget is spent")

    monkeypatch.setattr(engine, "launch_run", refuse)
    seed(engine, {"id": "B-1", "title": "A task over budget", "column": "ready"})
    modules.save_module_settings(MID, {"autopilot": True})
    assert engine.autopilot_tick() == []
    s = engine.autopilot_state()
    assert not s["enabled"] and "weekly budget" in s["stopped_reason"]


def test_server_launch_adapter_reads_the_servers_answer(engine, monkeypatch):
    """The in-process launch: the kernel's `_launch` answers with the run's detail (state, spec, …),
    and refuses with an HTTPException carrying status_code and detail."""
    import types

    calls = []

    class Refusal(Exception):
        def __init__(self, status_code, detail):
            self.status_code, self.detail = status_code, detail

    def _launch(body):
        calls.append(body)
        if body["inputs"].get("task", "").startswith("Board card NO-1"):
            raise Refusal(422, {"problems": ["the weekly budget is spent"]})
        return {"state": {"run_id": "TDD-ABC12345", "status": "pending"}, "spec": {}, "children": []}

    srv = types.SimpleNamespace(_launch=_launch, LaunchRun=lambda **kw: kw)
    pkg = types.ModuleType("server")
    pkg.app = srv
    monkeypatch.setitem(sys.modules, "server", pkg)
    monkeypatch.setitem(sys.modules, "server.app", srv)
    monkeypatch.setattr(engine, "launch_run", engine._server_launch)
    seed(engine, {"id": "OK-1", "title": "A card the server starts", "column": "ready"},
         {"id": "NO-1", "title": "A card the server refuses", "column": "ready"})
    out = engine.start_card("OK-1")
    assert out["run"]["run_id"] == "TDD-ABC12345" and out["card"]["runs"][0]["status"] == "pending"
    assert calls[0]["process_id"] == "implement_first" and calls[0]["workspace"] == ""
    with pytest.raises(engine.LaunchError, match="weekly budget"):
        engine.start_card("NO-1")
    assert engine.B.find(engine.B.load(engine.root()), "NO-1")["column"] == "ready"


def test_doc_reader_serves_workspace_docs_only(engine, froot):
    d = engine.read_doc("docs/auth.md", "Sign in")
    assert d["text"].startswith("# Accounts") and d["section_text"].startswith("## Sign in") and "Sign up" not in d["section_text"]
    with pytest.raises(PermissionError):
        engine.read_doc(str(froot / "factory.yaml"))
    with pytest.raises(FileNotFoundError):
        engine.read_doc("docs/none.md")


def test_cli_board(engine, capsys):
    import argparse

    p = argparse.ArgumentParser()
    engine._cli_setup(p)
    run = lambda *argv: engine._cli_run(p.parse_args(list(argv)))  # noqa: E731
    assert run("add", "--title", "Export the report as CSV", "--criterion", "The CSV has one row per project", "--doc", "docs/billing.md#Plans", "--estimate", "S") == 0
    assert run("move", "CARD-1", "In progress") == 0
    assert run("list") == 0
    out = capsys.readouterr().out
    assert "added CARD-1 to Backlog" in out and "moved CARD-1 to In progress" in out and "In progress (1)" in out
    assert run("show", "CARD-1") == 0
    assert 'docs/billing.md, section "Plans"' in capsys.readouterr().out
    assert run("move", "CARD-1", "sideways") == 1
    assert run("autopilot", "on", "--max", "3") == 0
    assert "autopilot on, up to 3" in capsys.readouterr().out
    assert run("show", "NOPE") == 2


# ---------------------------------------------------------------------------
# HTTP routes (FastAPI): here when available, else in the kernel engine's environment
# ---------------------------------------------------------------------------

try:
    import fastapi  # noqa: F401
    HAVE_FASTAPI = True
except ImportError:
    HAVE_FASTAPI = False


@pytest.mark.skipif(HAVE_FASTAPI or os.environ.get("DTT_IN_KERNEL") == "1", reason="routes run in this environment")
def test_routes_in_the_kernel_environment():
    if not shutil.which("uv"):
        pytest.skip("uv is not installed")
    env = {**os.environ, "DTT_IN_KERNEL": "1"}
    env.pop("VIRTUAL_ENV", None)
    p = subprocess.run(["uv", "run", "--project", str(REPO / "kernel" / "engine"), "--extra", "dev", "python", "-m", "pytest",
                        str(Path(__file__)), "-k", "routes_", "-q", "--noconftest", "-p", "no:cacheprovider"],
                       cwd=str(REPO / "kernel" / "engine"), env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=600, check=False)
    assert p.returncode == 0, p.stdout[-4000:] + p.stderr[-2000:]
    assert " passed" in p.stdout


@pytest.fixture
def client(engine):
    if not HAVE_FASTAPI:
        pytest.skip("FastAPI is not in this environment")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from swarm import modules

    app = FastAPI()
    for r in modules.REGISTRY.modules[MID].routers:
        app.include_router(r, prefix=f"/api/m/{MID}")
    return TestClient(app)


def test_routes_board_lifecycle(client, engine):
    base = f"/api/m/{MID}"
    r = client.post(f"{base}/cards", json={"title": "Create the projects table", "column": "ready", "estimate": "S"})
    assert r.status_code == 200 and r.json()["id"] == "CARD-1"
    r = client.post(f"{base}/cards", json={"title": "List projects", "depends_on": ["CARD-1"], "column": "ready"})
    assert r.json()["id"] == "CARD-2"
    assert client.post(f"{base}/cards", json={"title": ""}).status_code == 400
    b = client.get(f"{base}/board").json()
    assert [c["id"] for c in b["columns"]] == ["backlog", "ready", "in_progress", "review", "done"]
    assert b["counts"]["ready"] == 2 and b["cards"][1]["unmet"] == ["CARD-1"]
    assert client.patch(f"{base}/cards/CARD-2", json={"labels": ["web"], "acceptance_criteria": [{"text": "Shows every project", "done": True}]}).status_code == 200
    assert client.patch(f"{base}/cards/CARD-2", json={"run_id": "x"}).status_code == 400
    r = client.post(f"{base}/cards/CARD-2/start", json={})
    assert r.status_code == 409 and "depends on CARD-1" in r.json()["detail"]["problems"][0]
    r = client.post(f"{base}/cards/CARD-1/start", json={"workflow": "tdd"})
    assert r.status_code == 200 and r.json()["run"]["workflow"] == "tdd"
    assert client.get(f"{base}/cards/CARD-1").json()["column"] == "in_progress"
    finish(engine, "RUN-1", "completed")
    assert client.get(f"{base}/cards/CARD-1").json()["column"] == "review"
    assert client.post(f"{base}/cards/CARD-1/move", json={"column": "done"}).status_code == 200
    assert client.get(f"{base}/board").json()["cards"][1]["unmet"] == []
    assert client.post(f"{base}/cards/CARD-1/move", json={"column": "nowhere"}).status_code == 400
    assert client.get(f"{base}/cards/NOPE").status_code == 404
    assert client.delete(f"{base}/cards/CARD-2").status_code == 200
    assert len(client.get(f"{base}/board").json()["cards"]) == 1


def test_routes_import_doc_and_autopilot(client, engine):
    base = f"/api/m/{MID}"
    r = client.post(f"{base}/import", json={"docs_path": "docs"})
    assert r.status_code == 200 and r.json()["granularity"] == "normal"
    body = engine.launched[-1]
    assert body["harness_id"] == "docs_to_tasks" and body["isolation"] == "none" and body["inputs"]["docs_path"] == "docs"
    assert client.get(f"{base}/board").json()["imports"][0]["run_id"] == r.json()["run_id"]
    assert client.post(f"{base}/import", json={"docs_path": "missing"}).status_code == 422
    d = client.get(f"{base}/doc", params={"path": "docs/billing.md", "section": "Invoices"}).json()
    assert d["section_text"].startswith("## Invoices")
    assert client.get(f"{base}/doc", params={"path": "docs/none.md"}).status_code == 404
    assert client.put(f"{base}/autopilot", json={"enabled": True, "max_parallel": 3}).json()["max_parallel"] == 3
    assert client.get(f"{base}/autopilot").json()["enabled"] is True
    assert client.put(f"{base}/autopilot", json={"max_parallel": 99}).status_code == 400
