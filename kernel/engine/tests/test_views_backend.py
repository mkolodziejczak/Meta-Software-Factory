"""The factory app's backend: code changes of a run, spend and quality, enforced budgets."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from swarm import budget, changes, insights
from swarm.events import EventBus
from swarm.org import ProcessSpec, TeamLibrary, compose
from swarm.providers.base import AgentRequest, AgentResponse, Usage
from swarm.runner import Runner, create_run, prepare_inputs
from swarm.spec import HarnessSpec, Step

ROOT = Path(__file__).resolve().parent / "fixtures" / "library"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, text=True, check=True).stdout


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "ws"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "app.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (repo / "keep.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    return repo


def test_changes_snapshot_is_read_only_and_diff_shows_only_the_runs_work(tmp_path):
    repo = _repo(tmp_path)
    (repo / "keep.py").write_text("x = 2  # edited before the run\n", encoding="utf-8")  # pre-existing dirt
    (repo / "scratch.txt").write_text("mine\n", encoding="utf-8")  # pre-existing untracked
    before = _git(repo, "status", "--porcelain")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    changes.snapshot(repo, run_dir)
    assert _git(repo, "status", "--porcelain") == before  # untouched
    assert _git(repo, "stash", "list") == ""  # `stash create` never stashes
    # The run's work: an edit, a new file, a factory file, and a commit.
    (repo / "app.py").write_text("def f():\n    return 2\n\n\ndef g():\n    return 3\n", encoding="utf-8")
    (repo / "new.py").write_text("y = 1\n", encoding="utf-8")
    (repo / "CLAUDE.local.md").write_text("factory\n", encoding="utf-8")
    (repo / "committed.py").write_text("z = 1\n", encoding="utf-8")
    _git(repo, "add", "committed.py")
    _git(repo, "commit", "-qm", "run commit")
    [rc] = changes.changes(run_dir)
    files = {f.path: f for f in rc.files}
    assert set(files) == {"app.py", "new.py", "committed.py"}  # not keep.py (pre-existing), not scratch.txt, not the factory file
    assert files["app.py"].status == "modified" and files["app.py"].additions >= 3
    assert files["new.py"].status == "added"
    assert [c["subject"] for c in rc.commits] == ["run commit"]
    assert "CLAUDE.local.md" not in rc.diff and "return 3" in rc.diff
    assert changes.summary(run_dir)["files"] == 3


def test_changes_finds_repositories_below_a_parent_workspace(tmp_path):
    parent = tmp_path / "project"
    for name in ("api", "web"):
        r = parent / name
        r.mkdir(parents=True)
        _git(r, "init", "-q")
        (r / "a.txt").write_text("a\n", encoding="utf-8")
        _git(r, "add", "-A")
        _git(r, "commit", "-qm", "i")
    (parent / ".factory" / "x").mkdir(parents=True)
    assert [p.name for p in changes.find_repos(parent)] == ["api", "web"]


def _write_run(root: Path, rid: str, *, created: datetime, costs: list[tuple[str, str, float]], gates: list[tuple[str, bool, str]], status="completed", process="tdd"):
    d = root / rid
    d.mkdir(parents=True)
    (d / "run_state.json").write_text(json.dumps({"run_id": rid, "harness_id": f"software__{process}", "harness_dir": "x", "workspace": "x", "run_dir": str(d),
                                                  "status": status, "process_id": process, "team_id": "software", "created_at": created.isoformat(), "title": rid}), encoding="utf-8")
    lines = []
    for i, (agent, provider, usd) in enumerate(costs):
        lines.append({"kind": "cost.sample", "ts": (created + timedelta(minutes=i)).isoformat(), "agent_id": agent, "phase_id": "s",
                      "data": {"provider": provider, "cost_usd": usd, "input_tokens": 100, "output_tokens": 10}})
    for i, (phase, passed, reason) in enumerate(gates):
        lines.append({"kind": "gate.verdict", "ts": (created + timedelta(minutes=10 + i)).isoformat(), "phase_id": phase, "data": {"passed": passed, "reason": reason}})
    (d / "events.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    return d


def test_spend_and_quality_aggregate_by_unit_role_workflow_and_gate(tmp_path):
    root = tmp_path / "runs"
    now = datetime.now(timezone.utc)
    _write_run(root, "R1", created=now - timedelta(hours=2), costs=[("lead", "claude", 1.5), ("reviewer", "claude", 0.5)],
               gates=[("implement_gates", False, "regression_floor: 1 NEW test failure(s)"), ("implement_gates", True, "regression_floor: build green")])
    _write_run(root, "R2", created=now - timedelta(hours=1), costs=[("lead", "codex", 0.0)], gates=[("setup_gates", True, "build_floor: ok; baseline: 0")], process="issue_sdlc")
    _write_run(root, "OLD", created=now - timedelta(days=40), costs=[("lead", "claude", 9.0)], gates=[])
    s = insights.spend(now - timedelta(days=7), root=root)
    assert round(s["total"]["usd"], 2) == 2.0 and s["total"]["sessions"] == 3
    assert {p["key"]: p["sessions"] for p in s["by_provider"]} == {"claude": 2, "codex": 1}  # codex counted in tokens, not dollars
    assert {w["key"] for w in s["by_workflow"]} == {"tdd", "issue_sdlc"}
    assert s["by_role"][0]["key"] == "lead" and s["top_runs"][0]["run_id"] == "R1"
    assert len(s["series"]) in (7, 8)  # a window starting mid-day spans 8 calendar days
    q = insights.quality(now - timedelta(days=7), root=root)
    gates = {g["gate"]: g for g in q["gates"]}
    assert gates["regression_floor"]["failed"] == 1 and gates["regression_floor"]["passed"] == 1
    assert gates["regression_floor"]["last_failures"][0]["run_id"] == "R1"
    assert q["runs"] == 2


def test_budget_check_uses_limits_and_approved_extensions(tmp_path):
    root = tmp_path / "runs"
    root.mkdir()
    (root / "settings.json").write_text(json.dumps({"budget_run_usd": 1.0, "budget_action": "pause"}), encoding="utf-8")

    class S:
        total_cost_usd = 1.2
        vars: dict = {}
    hit = budget.check(S, root)
    assert hit["scope"] == "run" and hit["ceiling"] == 1.0
    S.vars = {"_budget_allow": {"run": 1.0}}
    assert budget.check(S, root) is None
    (root / "settings.json").write_text(json.dumps({}), encoding="utf-8")
    S.vars = {}
    assert budget.check(S, root) is None


class CostlyFake:
    id = "fake"; label = "Fake"; api_key_env: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.sessions = 0

    def run(self, request: AgentRequest, *, on_message=None, cancel=None) -> AgentResponse:
        self.sessions += 1
        for art_id, path in re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(f"note {art_id}", encoding="utf-8")
        return AgentResponse(output="ok", success=True, usage=Usage(cost_usd=0.8))


def test_budget_pauses_before_the_next_session_and_resumes_on_approval(tmp_path, monkeypatch):
    from swarm import questions

    proc = ProcessSpec(id="p", name="P", steps=[Step(id="one", title="One"), Step(id="two", title="Two"), Step(id="three", title="Three")])
    base = compose(TeamLibrary(ROOT / "teams").get("solo"), proc)
    spec = HarnessSpec.model_validate({**base.model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}), "billing": {"subscription_only": False},
                                       "defaults": {**base.defaults.model_dump(), "provider": "fake", "model": "x"}})
    fake = CostlyFake()
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "settings.json").write_text(json.dumps({"budget_run_usd": 1.0}), encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()
    state = create_run(spec, tmp_path, workspace=ws, inputs={"task": "t"}, runs_root=runs)
    prepare_inputs(spec, state)
    final = Runner(spec, tmp_path, state, EventBus()).run()
    # One session ($0.80) fits; the second ($1.60) would start over the $1 limit -> paused before it.
    assert final.status == "paused" and fake.sessions == 2
    [q] = questions.open_questions(final.run_dir, budget.PHASE)
    assert q.kind == "approval" and "[budget]" in q.text
    questions.answer(final.run_dir, q.id, "approve", decision="approve")
    final = Runner(spec, tmp_path, runner_mod.RunState.load(final.run_dir), EventBus()).run()
    assert final.status == "completed", final.error
    assert final.vars["_budget_allow"]["run"] == 1.0


def test_budget_reject_stops_the_run(tmp_path, monkeypatch):
    from swarm import questions

    proc = ProcessSpec(id="p", name="P", steps=[Step(id="one", title="One"), Step(id="two", title="Two")])
    base = compose(TeamLibrary(ROOT / "teams").get("solo"), proc)
    spec = HarnessSpec.model_validate({**base.model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}), "billing": {"subscription_only": False},
                                       "defaults": {**base.defaults.model_dump(), "provider": "fake", "model": "x"}})
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: CostlyFake())
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "settings.json").write_text(json.dumps({"budget_run_usd": 0.5}), encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()
    state = create_run(spec, tmp_path, workspace=ws, inputs={"task": "t"}, runs_root=runs)
    prepare_inputs(spec, state)
    final = Runner(spec, tmp_path, state, EventBus()).run()
    assert final.status == "paused"
    [q] = questions.open_questions(final.run_dir, budget.PHASE)
    questions.answer(final.run_dir, q.id, "no", decision="reject")
    final = Runner(spec, tmp_path, runner_mod.RunState.load(final.run_dir), EventBus()).run()
    assert final.status == "failed" and "spending limit" in (final.error or "")


def test_workflow_limit_and_warning_once(tmp_path):
    root = tmp_path / "runs"
    root.mkdir()
    (root / "settings.json").write_text(json.dumps({"budget_workflows": {"tdd": 2.0}, "budget_warn_pct": 50}), encoding="utf-8")

    class S:
        process_id = "tdd"
        harness_id = "software__tdd"
        total_cost_usd = 1.2
        vars: dict = {}
    w = budget.warnings(S, root)
    assert len(w) == 1 and w[0]["scope"] == "workflow:tdd"
    S.vars = {"_budget_warned": [w[0]["key"]]}
    assert budget.warnings(S, root) == []  # warned once
    S.total_cost_usd = 2.1
    hit = budget.check(S, root)
    assert hit["scope"] == "workflow:tdd" and hit["ceiling"] == 2.0
    S.process_id = "other"
    S.harness_id = "software__other"
    assert budget.check(S, root) is None


def test_pipeline_recipe_launches_the_pipeline(server, monkeypatch):
    from swarm.recipes import RecipeSpec

    seen = {}
    monkeypatch.setattr(server, "_launch", lambda body, on_done=None: seen.setdefault("body", body) or {"ok": True})
    r = RecipeSpec(id="weekly_deps", name="Weekly dependency updates", harness_id="dependency_updates", inputs={"granularity": "normal"})
    server._run_recipe(r, None, "C:/ws", trigger="schedule")
    b = seen["body"]
    assert b.harness_id == "dependency_updates" and b.team_id is None and "task" not in b.inputs
    assert b.inputs["_recipe"] == "weekly_deps" and b.inputs["granularity"] == "normal"
    assert r.who == "pipeline:dependency_updates"
