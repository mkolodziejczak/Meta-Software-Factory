"""Loops and conditions across steps, in prose: judges, verdicts, for-each."""

from __future__ import annotations

import json
import re
from pathlib import Path

from swarm.events import EventBus, EventKind
from swarm.org import ProcessSpec, TeamLibrary, compose
from swarm.playbook import JUDGE, verdict_in
from swarm.providers.base import AgentRequest, AgentResponse, Usage
from swarm.runner import Runner, create_run, prepare_inputs
from swarm.spec import ForeachPhase, HarnessSpec, Step, UntilPhase

ROOT = Path(__file__).resolve().parent / "fixtures" / "library"


def _proc() -> ProcessSpec:
    return ProcessSpec(id="p", name="P", steps=[
        Step(id="survey", title="Survey the docs"),
        Step(id="summarise", title="Summarise one document", for_each="document in the reference material", for_each_concurrency=2),
        Step(id="deep", title="Deep dive", only_if="more than 10 issues were found"),
        Step(id="polish", title="Polish", repeat_until="the reviewer is satisfied", repeat_times=4),
        Step(id="drill", title="Drill", repeat_times=2),
    ])


def test_flow_compiles_to_judges_loops_and_conditions():
    spec = compose(TeamLibrary(ROOT / "teams").get("solo"), _proc())
    ids = [p.id for p in spec.phases]
    assert ids == ["survey", "summarise_items", "summarise_each", "deep_if", "deep", "polish_loop", "drill_loop"]
    assert JUDGE in spec.agents and spec.agents[JUDGE].allowed_tools == ["Read", "Glob", "Grep"]
    each = spec.phases[2]
    assert isinstance(each, ForeachPhase) and each.over == "flow.summarise.items" and each.concurrency == 2 and each.shared_workspace_ok
    assert spec.artifacts["handoff_summarise"].path.endswith("_{item}.md")
    deep = spec.phases[4]
    assert deep.when == "flow.deep.result"
    loop = spec.phases[5]
    assert isinstance(loop, UntilPhase) and loop.until == "flow.polish.done" and loop.max_rounds == 4
    assert [b.id for b in loop.body] == ["polish", "polish_check"] and loop.body[1].when == "not flow.polish.decided"
    drill = spec.phases[6]
    assert isinstance(drill, UntilPhase) and drill.until == "false" and drill.max_rounds == 2 and [b.id for b in drill.body] == ["drill"]
    assert "VERDICT: done" in loop.body[0].context.extra
    assert spec.validate_graph() == []


def test_verdict_parsing():
    assert verdict_in("…\nVERDICT: done\n") == (True, "")
    assert verdict_in("notes\nverdict: again — tests still red") == (False, "tests still red")
    assert verdict_in("no verdict here") is None


class Fake:
    """Plays every role: writes notes; as the judge, answers from the question; polishes twice then declares done."""

    id = "fake"; label = "Fake"; api_key_env: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.polish_rounds = 0

    def run(self, request: AgentRequest, *, on_message=None, cancel=None) -> AgentResponse:
        self.prompts.append(request.prompt)
        outputs = dict(re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt))
        for art_id, path in outputs.items():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            if art_id.startswith("flow_"):
                if "Enumerate:" in request.prompt:
                    Path(path).write_text(json.dumps({"items": [{"id": "a", "title": "A.md", "path": "docs/A.md"}, {"id": "b", "title": "B.md", "path": "docs/B.md"}], "reason": "two docs"}), encoding="utf-8")
                elif "runs only if" in request.prompt:
                    Path(path).write_text(json.dumps({"result": False, "reason": "the survey found 3 issues"}), encoding="utf-8")
                else:  # verdict judge (only reached when the owner gave no VERDICT line)
                    Path(path).write_text(json.dumps({"done": False, "reason": "judge says not yet"}), encoding="utf-8")
            else:
                text = f"note for {art_id}"
                m = re.search(r"THIS work item.*?```json\n(.*?)\n```", request.prompt, re.DOTALL)
                if m:
                    text += " · item " + json.loads(m.group(1))["id"]
                if art_id == "handoff_polish":
                    self.polish_rounds += 1
                    text += f" · round {self.polish_rounds}\n" + ("VERDICT: done — good enough" if self.polish_rounds == 2 else "VERDICT: again — still rough")
                Path(path).write_text(text, encoding="utf-8")
        return AgentResponse(output="ok", success=True, usage=Usage())


def test_flow_runs_end_to_end(tmp_path: Path, monkeypatch):
    base = compose(TeamLibrary(ROOT / "teams").get("solo"), _proc())
    spec = HarnessSpec.model_validate({**base.model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}), "billing": {"subscription_only": False}, "defaults": {**base.defaults.model_dump(), "provider": "fake", "model": "x"}})
    fake = Fake()
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)
    ws = tmp_path / "ws"; ws.mkdir()
    state = create_run(spec, tmp_path, workspace=ws, inputs={"task": "t"}, runs_root=tmp_path / "runs")
    prepare_inputs(spec, state)
    events = []
    bus = EventBus(); bus.subscribe(events.append)
    final = Runner(spec, tmp_path, state, bus).run()
    assert final.status == "completed", final.error

    kinds = {(e.kind, e.phase_id, e.item, e.round) for e in events if e.kind in (EventKind.PHASE_FINISHED, EventKind.PHASE_SKIPPED)}
    # for each: two item sessions, each with its own note.
    assert (EventKind.PHASE_FINISHED, "summarise", "a", None) in kinds and (EventKind.PHASE_FINISHED, "summarise", "b", None) in kinds
    assert (tmp_path / "runs" / final.run_id / "handoffs" / "02_summarise_a.md").read_text(encoding="utf-8").endswith("item a")
    # only if: the judge said false → the step was skipped by condition.
    assert (EventKind.PHASE_SKIPPED, "deep", None, None) in kinds
    assert not any(p for p in fake.prompts if "This step was run because" in p)
    # repeat until: owner's VERDICT ended it after round 2 of 4; no judge session was needed.
    rounds = [e for e in events if e.kind == EventKind.ROUND_FINISHED and e.phase_id == "polish_loop"]
    assert [r.data["converged"] for r in rounds] == [False, True]
    assert (EventKind.PHASE_SKIPPED, "polish_check", None, 1) in kinds  # judge skipped: owner already decided
    assert fake.polish_rounds == 2
    # fixed count: exactly 2 rounds.
    assert len([e for e in events if e.kind == EventKind.ROUND_FINISHED and e.phase_id == "drill_loop"]) == 2
    # Sessions: survey, items-judge, 2 items, if-judge, polish×2, drill×2 = 9
    assert len(fake.prompts) == 9
