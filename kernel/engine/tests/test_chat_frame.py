"""A thread turn is framed as a conversation, not as a work run."""

from __future__ import annotations

from pathlib import Path

from swarm import prompt as prompt_mod
from swarm.agents_lib import AgentLibrary
from swarm.org import TeamLibrary, agent_team, compose
from swarm.runner import create_run, prepare_inputs

ROOT = Path(__file__).resolve().parent / "fixtures" / "library"


def _prompt(spec, tmp_path, inputs) -> str:
    ws = tmp_path / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    state = create_run(spec, tmp_path, workspace=ws, inputs=inputs, runs_root=tmp_path / "runs")
    prepare_inputs(spec, state)
    phase = spec.phases[0]
    agent = spec.agents[phase.agent]
    return prompt_mod.assemble(
        spec=spec, state=state, agent=agent, brief=prompt_mod.read_brief(tmp_path, agent),
        context=phase.context, outputs={"handoff_final": str(tmp_path / "final.md")},
        board_events_path=str(tmp_path / "board.events.jsonl"),
    )


def test_strip_sections_drops_whole_sections():
    md = "# Brief\nkeep me\n\n## Your team\nroster\n### sub\nmore\n\n## Ground rules\n- one\n"
    out = prompt_mod._strip_sections(md, ("Your team",))
    assert "roster" not in out and "### sub" not in out
    assert "keep me" in out and "## Ground rules" in out and "- one" in out


def test_chat_turn_drops_the_work_run_scaffolding(tmp_path):
    spec = compose(TeamLibrary(ROOT / "teams").get("product_org"), None)
    work = _prompt(spec, tmp_path, {"task": "ship it"})
    chat = _prompt(spec, tmp_path / "c", {"task": "what did you find?", "_chat": True})

    # A normal run keeps the machinery…
    assert "## Your team" in work and "## The notice board" in work and "## Task board" in work
    assert "This is a conversation" not in work
    # …a conversation gets none of it, and is told plainly what it is.
    for gone in ("## Your team", "## The notice board", "## Messaging other roles directly", "## Task board"):
        assert gone not in chat, gone
    assert "## This is a conversation, not a work run" in chat
    assert "Do NOT start your usual process" in chat
    # What matters for answering well is still there.
    assert "## Where to write your outputs" in chat and "## Ground rules" in chat


def test_standing_agent_chat_keeps_memory_but_not_the_process_scaffolding(tmp_path):
    agent = AgentLibrary().get("assistant")
    assert agent is not None
    spec = compose(agent_team(agent), None)
    chat = _prompt(spec, tmp_path, {"task": "what is on this week?", "_chat": True})
    assert "## This is a conversation, not a work run" in chat
    assert "## Task board" not in chat and "## The notice board" not in chat
    # its brief keeps the modes paragraph that says a conversation is not a scheduled run
    assert "The two ways I use you" in chat


def test_team_conversation_keeps_the_team_and_has_the_process_as_background(tmp_path):
    spec = compose(TeamLibrary(ROOT / "teams").get("product_org"), None)
    chat = _prompt(spec, tmp_path, {"task": "why did you rank it second?", "_chat": True, "_chat_team": True,
                                     "process_context": "**Review**\n1. **Read it**"})
    # The lead still knows its team — and is told to bring in only whom the question needs.
    assert "## Your team" in chat
    assert "Answer as the team" in chat and "swarm ask <id>" in chat
    assert "Do NOT run the process again" in chat
    assert "## How this work is done (background — do not run these steps now)" in chat
    for gone in ("## The notice board", "## Task board"):
        assert gone not in chat, gone


def test_a_conversation_with_a_process_is_one_session_not_the_steps(server, tmp_path, monkeypatch):
    launched: list = []
    monkeypatch.setattr(server, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(server.scheduler, "launch", lambda state, spec, hdir, **kw: launched.append((state, spec)))
    ws = tmp_path / "ws"
    ws.mkdir()
    server.db.create_conversation("C-P", "team:software", "tdd", None, str(ws), "2026-10-20T09:00:00+00:00")
    server.send_message("C-P", server.ConvSend(text="Why is the second test there?"))
    state, spec = launched[-1]
    assert len(spec.phases) == 1  # one session with the team, whatever the process
    assert state.inputs["_chat_team"] is True
    assert "Test-first" in state.inputs["process_context"] or "test" in state.inputs["process_context"].lower()
    assert server.db.conversation("C-P")["process_id"] == "tdd"  # the conversation still says how the work was done
