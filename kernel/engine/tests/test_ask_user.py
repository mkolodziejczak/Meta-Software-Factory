"""Asking the person: the run parks, costs nothing, and resumes mid-thought."""

from __future__ import annotations

import re
import threading
from pathlib import Path

from swarm import questions as q_mod
from swarm.events import EventBus, EventKind
from swarm.org import TeamLibrary, compose
from swarm.providers.base import AgentRequest, AgentResponse, Usage
from swarm.runner import Runner, create_run, prepare_inputs
from swarm.spec import HarnessSpec

ROOT = Path(__file__).resolve().parent / "fixtures" / "library"


# ---------------------------------------------------------------- the store

def test_question_round_trip(tmp_path):
    q = q_mod.ask(tmp_path, "  Monthly or annual?  ", run_id="R1", phase_id="frame", asked_by="lead", options=["monthly", " ", "annual"])
    assert q.id.startswith("q-") and q.open and q.text == "Monthly or annual?"
    assert q.options == ["monthly", "annual"]  # blanks dropped
    assert [x.id for x in q_mod.open_questions(tmp_path, "frame")] == [q.id]
    assert q_mod.open_questions(tmp_path, "other") == []

    answered = q_mod.answer(tmp_path, q.id, "annual — it bills sooner")
    assert answered and answered.status == "answered" and answered.answered_by == "user"
    assert q_mod.open_questions(tmp_path) == []
    assert "annual — it bills sooner" in (tmp_path / q_mod.DIRNAME / q_mod.LOG_NAME).read_text(encoding="utf-8")
    # answering twice is a no-op, not a crash
    again = q_mod.answer(tmp_path, q.id, "something else")
    assert again and again.answer == "annual — it bills sooner"


def test_answer_section_reads_as_an_answer(tmp_path):
    q = q_mod.ask(tmp_path, "Re-authorise Google?", kind="approval")
    q_mod.answer(tmp_path, q.id, "done, token refreshed", decision="approve")
    text = q_mod.answer_section(q_mod.answered_questions(tmp_path))
    assert "You asked me" in text and "My decision: approve" in text and "Carry on from where you stopped" in text


def test_wait_for_answer_returns_as_soon_as_it_lands(tmp_path):
    q = q_mod.ask(tmp_path, "now or later?")
    threading.Timer(0.3, lambda: q_mod.answer(tmp_path, q.id, "now")).start()
    got = q_mod.wait_for_answer(tmp_path, q.id, timeout_s=5, poll_s=0.1)
    assert got is not None and got.status == "answered" and got.answer == "now"


def test_wait_for_answer_gives_up(tmp_path):
    q = q_mod.ask(tmp_path, "no one is listening")
    got = q_mod.wait_for_answer(tmp_path, q.id, timeout_s=0.3, poll_s=0.1)
    assert got is not None and got.status == "open"


# ---------------------------------------------------------------- the brief

def test_only_session_owners_are_told_how_to_ask():
    spec = compose(TeamLibrary(ROOT / "teams").get("product_org"), None)
    assert "## Asking me" in (spec.agents["lead"].instructions or "")
    assert "## Asking me" in (spec.agents["qa_lead"].instructions or "")  # leads a sub-team
    assert "## Asking me" not in (spec.agents["tester"].instructions or "")  # reports to its lead
    assert "swarm ask user" in (spec.agents["lead"].instructions or "")


# ---------------------------------------------------------------- the run

class Asker:
    """Asks on its first session, then does the work once it has the answer."""

    id = "fake"; label = "Fake"; api_key_env: tuple[str, ...] = ()
    supports_resume = True

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.sessions: list[str | None] = []

    def run(self, request: AgentRequest, *, on_message=None, cancel=None) -> AgentResponse:
        self.prompts.append(request.prompt)
        self.sessions.append(request.resume_session)
        run_dir = Path(re.search(r"run artifacts dir: `([^`]+)`", request.prompt).group(1))
        if "My answer" not in request.prompt:
            # First time through: ask, write nothing else, stop.
            q_mod.ask(run_dir, "Monthly or annual?", run_id="r", phase_id="run", asked_by="lead", options=["monthly", "annual"])
            return AgentResponse(output="asked", success=True, session_id="S1", usage=Usage())
        for art_id, path in re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text("decided: " + request.prompt.split("**My answer:**")[1].strip()[:40], encoding="utf-8")
        return AgentResponse(output="done", success=True, session_id="S1", usage=Usage())


def _spec(tmp_path):
    base = compose(TeamLibrary(ROOT / "teams").get("solo"), None)
    return HarnessSpec.model_validate({
        **base.model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}),
        "billing": {"subscription_only": False},
        "defaults": {**base.defaults.model_dump(), "provider": "fake", "model": "x"},
    })


def test_a_question_parks_the_run_then_the_answer_resumes_it(tmp_path, monkeypatch):
    import swarm.runner as runner_mod

    fake = Asker()
    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)
    spec = _spec(tmp_path)
    ws = tmp_path / "ws"; ws.mkdir()
    state = create_run(spec, tmp_path, workspace=ws, inputs={"task": "talk to the customer"}, runs_root=tmp_path / "runs")
    prepare_inputs(spec, state)
    events: list = []
    bus = EventBus(); bus.subscribe(events.append)

    parked = Runner(spec, tmp_path, state, bus).run()

    # --- parked, not failed
    assert parked.status == "paused"
    assert parked.paused_on and parked.paused_on.startswith("q-")
    assert parked.phases["run"].status == "waiting"
    assert parked.phases["run"].detail.get("question") == parked.paused_on
    assert any(e.kind == EventKind.RUN_PAUSED for e in events)
    asked = [e for e in events if e.kind == EventKind.QUESTION_ASKED]
    assert asked and asked[0].data["question"]["options"] == ["monthly", "annual"]
    assert not any(e.kind == EventKind.RUN_FINISHED or e.kind == EventKind.RUN_FAILED for e in events)
    assert len(fake.prompts) == 1

    # --- answer it, resume: the SAME session continues, and the answer is in the prompt
    q = q_mod.open_questions(parked.run_dir)[0]
    q_mod.answer(parked.run_dir, q.id, "annual — it bills sooner")
    events.clear()
    final = Runner(spec, tmp_path, parked, bus).run()

    assert final.status == "completed"
    assert len(fake.prompts) == 2 and fake.sessions == [None, "S1"]
    assert "My answer" in fake.prompts[1] and "bills sooner" in fake.prompts[1]
    note = Path(final.artifact("handoff_final")).read_text(encoding="utf-8")
    assert "annual" in note


def test_an_unanswered_question_leaves_the_run_resumable(tmp_path, monkeypatch):
    """A parked run can be resumed without an answer; it simply parks again."""
    import swarm.runner as runner_mod

    fake = Asker()
    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)
    spec = _spec(tmp_path)
    ws = tmp_path / "ws"; ws.mkdir()
    state = create_run(spec, tmp_path, workspace=ws, inputs={"task": "t"}, runs_root=tmp_path / "runs")
    prepare_inputs(spec, state)
    bus = EventBus()
    first = Runner(spec, tmp_path, state, bus).run()
    assert first.status == "paused"
    again = Runner(spec, tmp_path, first, bus).run()
    assert again.status == "paused"  # still waiting, no work lost
    assert len(q_mod.open_questions(again.run_dir)) == 2  # the agent asked once per attempt


# ---------------------------------------------------------------- delivery

class Scripted:
    """A provider whose every session runs `script(request, n, run_dir)`; records prompts and sessions."""

    id = "fake"; label = "Fake"; api_key_env: tuple[str, ...] = ()
    supports_resume = True

    def __init__(self, script) -> None:
        self.script = script
        self.prompts: list[str] = []
        self.sessions: list[str | None] = []

    def run(self, request: AgentRequest, *, on_message=None, cancel=None) -> AgentResponse:
        self.prompts.append(request.prompt)
        self.sessions.append(request.resume_session)
        run_dir = Path(re.search(r"run artifacts dir: `([^`]+)`", request.prompt).group(1))
        ok = self.script(request, len(self.prompts), run_dir)
        if ok:
            for _art, path in re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt):
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                Path(path).write_text("note", encoding="utf-8")
        return AgentResponse(output="ok" if ok else "boom", success=ok, session_id="S1", usage=Usage())


def _run_with(tmp_path, monkeypatch, provider):
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: provider)
    spec = _spec(tmp_path)
    ws = tmp_path / "ws"; ws.mkdir(exist_ok=True)
    state = create_run(spec, tmp_path, workspace=ws, inputs={"task": "t"}, runs_root=tmp_path / "runs")
    prepare_inputs(spec, state)
    return spec, state


def _asks_first(req, n, run_dir):
    if n == 1:
        q_mod.ask(run_dir, "colour?", run_id="r", phase_id="run", options=["red", "blue"])
    return True


def test_an_answer_is_delivered_once(tmp_path, monkeypatch):
    fake = Scripted(_asks_first)
    spec, state = _run_with(tmp_path, monkeypatch, fake)
    parked = Runner(spec, tmp_path, state, EventBus()).run()
    q = q_mod.open_questions(parked.run_dir)[0]
    q_mod.answer(parked.run_dir, q.id, "red")
    runner = Runner(spec, tmp_path, parked, EventBus())
    assert runner.run().status == "completed"
    assert "My answer" in fake.prompts[1]
    assert q_mod.get(parked.run_dir, q.id).delivered
    # a later turn of the same step (a loop round, a re-run) is not told again
    section, ids = runner._answer_section(spec.phases[0])
    assert section == {} and ids == []


def test_an_answer_given_while_the_session_works_continues_it(tmp_path, monkeypatch):
    """The agent asked without --wait and stopped; the person answered before it did."""
    def script(req, n, run_dir):
        if n == 1:
            q = q_mod.ask(run_dir, "colour?", run_id="r", phase_id="run")
            q_mod.answer(run_dir, q.id, "magenta")  # lands while the session is still running
        return True

    fake = Scripted(script)
    spec, state = _run_with(tmp_path, monkeypatch, fake)
    events: list = []
    bus = EventBus(); bus.subscribe(events.append)
    final = Runner(spec, tmp_path, state, bus).run()
    assert final.status == "completed"
    assert len(fake.prompts) == 2 and fake.sessions == [None, "S1"]  # same conversation, continued
    assert "magenta" in fake.prompts[1]
    assert not any(e.kind == EventKind.RUN_PAUSED for e in events)


def test_a_failed_session_is_not_remembered_for_resume(tmp_path, monkeypatch):
    fake = Scripted(lambda req, n, run_dir: False)
    spec, state = _run_with(tmp_path, monkeypatch, fake)
    final = Runner(spec, tmp_path, state, EventBus()).run()
    assert final.status == "failed"
    assert final.sessions == {}


def test_a_resume_does_not_announce_settled_questions_again(tmp_path, monkeypatch):
    spec, state = _run_with(tmp_path, monkeypatch, Scripted(_asks_first))
    parked = Runner(spec, tmp_path, state, EventBus()).run()
    q_mod.answer(parked.run_dir, q_mod.open_questions(parked.run_dir)[0].id, "red")
    events: list = []
    bus = EventBus(); bus.subscribe(events.append)
    Runner(spec, tmp_path, parked, bus).run()
    assert not any(e.kind == EventKind.QUESTION_ASKED for e in events)


def test_a_consulted_agents_question_moves_up_to_the_caller(tmp_path, monkeypatch):
    from swarm.cli import _hand_question_up

    spec = _spec(tmp_path)
    ws = tmp_path / "ws"; ws.mkdir()
    caller = create_run(spec, tmp_path, workspace=ws, inputs={"task": "t"}, runs_root=tmp_path / "runs", run_id="CALLER")
    child = create_run(spec, tmp_path, workspace=ws, inputs={"task": "c"}, runs_root=tmp_path / "runs", run_id="ASK-HELPER")
    asked = q_mod.ask(child.run_dir, "Light or dark?", options=["light", "dark"])
    child.update(status="paused", paused_on=asked.id)
    monkeypatch.setenv("SWARM_RUN_ID", "CALLER")
    monkeypatch.setenv("SWARM_RUNS", str(tmp_path / "runs"))
    monkeypatch.setenv("SWARM_PHASE_ID", "run")
    monkeypatch.setenv("SWARM_ROLE", "lead")

    events: list = []
    bus = EventBus(); bus.subscribe(events.append)
    up = _hand_question_up(child, "helper", bus)

    assert up is not None and up.options == ["light", "dark"] and up.phase_id == "run"
    assert up.asked_by == "helper (consulted by lead)"
    assert [q.id for q in q_mod.open_questions(caller.run_dir)] == [up.id]
    assert q_mod.open_questions(child.run_dir) == []  # one question in the Inbox, not two
    assert child.status == "completed"
    assert any(e.kind == EventKind.QUESTION_CLOSED for e in events)


def test_ask_user_accepts_repeated_option(tmp_path, monkeypatch):
    from swarm.cli import main

    (tmp_path / "R1").mkdir()
    monkeypatch.setenv("SWARM_RUN_ID", "R1")
    monkeypatch.setenv("SWARM_RUNS", str(tmp_path))
    assert main(["ask", "user", "Pick one", "--option", "a|b", "--option", "c"]) == 0
    [q] = q_mod.all_questions(tmp_path / "R1")
    assert q.options == ["a|b", "c"]  # a pipe inside --option is just a character


def test_asking_the_same_question_again_gets_the_earlier_answer(tmp_path, monkeypatch):
    """A fresh session (a CLI that cannot resume) re-reads the task and asks again: it gets the answer, not a new card."""
    import os
    import subprocess
    import sys

    run_dir = tmp_path / "R1"
    run_dir.mkdir()
    env = {**os.environ, "SWARM_RUNS": str(tmp_path), "SWARM_RUN_ID": "R1", "SWARM_PHASE_ID": "run", "SWARM_ROLE": "lead"}

    def ask(*extra):
        return subprocess.run([sys.executable, "-m", "swarm.cli", "ask", "user", "Which colour for the logo?", "--option", "red", "--option", "blue", *extra],
                              capture_output=True, text=True, env=env, cwd=Path(__file__).resolve().parents[1])

    first = ask()
    assert "recorded" in first.stdout
    again = ask()  # still open: no second question
    assert "already waiting" in again.stdout and len(q_mod.all_questions(run_dir)) == 1
    q = q_mod.all_questions(run_dir)[0]
    q_mod.answer(run_dir, q.id, "blue")
    after = ask()  # answered: the answer comes straight back
    assert after.returncode == 0 and "You already asked this" in after.stdout and after.stdout.strip().endswith("blue")
    assert len(q_mod.all_questions(run_dir)) == 1
    other = subprocess.run([sys.executable, "-m", "swarm.cli", "ask", "user", "And the font?"], capture_output=True, text=True, env=env,
                           cwd=Path(__file__).resolve().parents[1])
    assert "recorded" in other.stdout and len(q_mod.all_questions(run_dir)) == 2


class KeepsWorking(Asker):
    """Asks, then keeps working instead of stopping (it never saw "stop now"): the engine must stop it."""

    def __init__(self) -> None:
        super().__init__()
        self.stopped = False

    def run(self, request: AgentRequest, *, on_message=None, cancel=None) -> AgentResponse:
        if "My answer" in request.prompt:
            return super().run(request, on_message=on_message, cancel=cancel)
        self.prompts.append(request.prompt)
        self.sessions.append(request.resume_session)
        run_dir = Path(re.search(r"run artifacts dir: `([^`]+)`", request.prompt).group(1))
        q_mod.ask(run_dir, "Monthly or annual?", run_id="r", phase_id="run", asked_by="lead", options=["monthly", "annual"])
        import time

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:  # "working" on, until something stops it
            if cancel is not None and cancel.is_set():
                self.stopped = True
                from swarm.providers.base import RetryCode

                return AgentResponse(output="cancelled", success=False, session_id="S1", retry_code=RetryCode.CANCELLED, usage=Usage())
            time.sleep(0.05)
        return AgentResponse(output="worked on regardless", success=True, session_id="S1", usage=Usage())


def test_a_session_that_asks_and_keeps_working_is_stopped_and_parked(tmp_path, monkeypatch):
    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "QUESTION_POLL_S", 0.1)
    monkeypatch.setattr(q_mod, "STOP_GRACE_S", 0.5)
    fake = KeepsWorking()
    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: fake)
    spec = _spec(tmp_path)
    ws = tmp_path / "ws"; ws.mkdir()
    state = create_run(spec, tmp_path, workspace=ws, inputs={"task": "talk to the customer"}, runs_root=tmp_path / "runs")
    prepare_inputs(spec, state)
    events: list = []
    bus = EventBus(); bus.subscribe(events.append)
    parked = Runner(spec, tmp_path, state, bus).run()
    assert fake.stopped, "the engine stopped the session"
    assert parked.status == "paused" and parked.paused_on
    assert any("kept working" in (e.message or "") for e in events)
    q_mod.answer(parked.run_dir, q_mod.open_questions(parked.run_dir)[0].id, "annual")
    final = Runner(spec, tmp_path, parked, bus).run()
    assert final.status == "completed" and fake.sessions == [None, "S1"]  # the same session, resumed


def test_overdue_counts_from_the_wait(tmp_path):
    import time
    from datetime import datetime, timedelta, timezone

    q = q_mod.ask(tmp_path, "Now?", phase_id="run")
    assert q_mod.overdue(tmp_path, "run", now=time.time() + 30, grace_s=60) == []
    assert [x.id for x in q_mod.overdue(tmp_path, "run", now=time.time() + 90, grace_s=60)] == [q.id]
    q.wait_until = (datetime.now(timezone.utc) + timedelta(seconds=300)).isoformat()
    q_mod.save(tmp_path, q)
    assert q_mod.overdue(tmp_path, "run", now=time.time() + 90, grace_s=60) == []  # still within its --wait
    assert q_mod.overdue(tmp_path, "other", now=time.time() + 999, grace_s=60) == []  # another step's
