"""The message bus: channels gate delivery; the lead may open channels; tailing."""

from __future__ import annotations

from pathlib import Path

import pytest

from swarm.mail import Channel, Mailbox, NotAllowed
from swarm.org import ProcessSpec, TeamSpec, compose
from swarm.playbook import bus_channels, seed_channels
from swarm.spec import Role, Step, Channel as SpecChannel


def team() -> TeamSpec:
    return TeamSpec(
        id="t", name="T",
        roles=[
            Role(id="lead", reports_to=None),
            Role(id="architect", instructions="plan", description="plans"),
            Role(id="implementer", instructions="build", description="builds", may_consult=["architect"]),
            Role(id="reviewer", instructions="review", description="reviews"),
        ],
        channels=[SpecChannel(**{"from": "reviewer", "to": "implementer", "kind": "consult", "note": "clarify findings"})],
    )


def test_channels_are_derived_from_the_team():
    spec = compose(team(), None)
    chans = {(a, b): k for a, b, k, _ in bus_channels(spec.playbook)}
    assert chans[("reviewer", "implementer")] == "consult"  # explicit channel
    assert chans[("implementer", "architect")] == "consult"  # may_consult
    assert chans[("architect", "lead")] == "report"  # reports_to
    assert ("architect", "implementer") not in chans


def test_bus_prose_only_for_roles_with_channels():
    spec = compose(team(), None)
    impl = spec.agents["implementer"].instructions
    assert "swarm msg ask --as implementer" in impl and "→ **architect**" in impl
    assert "Bash" in spec.agents["implementer"].allowed_tools
    arch = spec.agents["architect"].instructions
    assert "← **implementer**: may ask you questions" in arch
    lead = spec.agents["lead"].instructions
    assert "swarm channel open" in lead and "reviewer → implementer (consult)" in lead


def test_send_is_gated_by_channels(tmp_path: Path):
    spec = compose(team(), None)
    box = Mailbox(tmp_path)
    seed_channels(spec, box)
    assert sorted(box.roles()) == ["architect", "implementer", "lead", "reviewer"]
    # implementer → architect: allowed by may_consult
    q = box.send("implementer", "architect", "which table?", kind="question")
    # architect → implementer: no channel, but replying is allowed
    a = box.send("architect", "implementer", "the users table", kind="answer", reply_to=q.id)
    assert a.thread == q.id
    # architect → reviewer: nothing
    with pytest.raises(NotAllowed) as exc:
        box.send("architect", "reviewer", "hi")
    assert "no channel from architect to reviewer" in str(exc.value)
    # anyone → lead, lead → anyone
    box.send("architect", "lead", "done")
    box.send("lead", "reviewer", "start")
    # only the lead may open channels
    with pytest.raises(NotAllowed):
        box.open_channel("architect", "architect", "reviewer")
    box.open_channel("lead", "architect", "reviewer", kind="consult", note="runtime")
    box.send("architect", "reviewer", "now allowed")


def test_inbox_wait_and_tail(tmp_path: Path):
    box = Mailbox(tmp_path)
    box.seed_channels([Channel(sender="a", to="b", kind="consult")], ["lead", "a", "b"])
    q = box.send("a", "b", "q1", kind="question")
    inbox = box.inbox("b")
    assert [m.id for m in inbox] == [q.id]
    assert box.inbox("b") == []  # marked read
    assert box.wait("a", sender="b", reply_to=q.id, timeout_s=0.2) is None
    r = box.send("b", "a", "a1", kind="answer", reply_to=q.id)
    got = box.wait("a", sender="b", reply_to=q.id, timeout_s=1)
    assert got is not None and got.id == r.id
    msgs, off = box.tail(0)
    assert [m.id for m in msgs] == [q.id, r.id] and off > 0
    more, off2 = box.tail(off)
    assert more == [] and off2 == off


def test_notice_board_is_on_by_default_and_ambient(tmp_path: Path):
    spec = compose(team(), None)
    box = Mailbox(tmp_path)
    seed_channels(spec, box)
    assert box.board_enabled()
    # Anyone may post — even roles with no channel at all.
    n = box.post("reviewer", "I'm changing the auth module; hands off until 15:00")
    # Board posts are not inbox mail: a wait for an answer is not satisfied by a notice.
    assert box.inbox("architect") == []
    assert [m.id for m in box.board("architect")] == [n.id]
    assert box.board("architect") == []  # read once
    assert box.board("reviewer") == []  # your own posts are not "news" to you
    # Prose: every internal role gets the board section, channel-less ones included.
    for rid in ("lead", "architect", "implementer", "reviewer"):
        assert "swarm msg board --as " + rid in spec.agents[rid].instructions
        assert "Bash" in spec.agents[rid].allowed_tools
    assert "notice board" in spec.phases[0].context.extra or "predefined roles" not in spec.phases[0].context.extra


def test_notice_board_can_be_switched_off(tmp_path: Path):
    t = team().model_copy(update={"shared_board": False})
    spec = compose(t, None)
    box = Mailbox(tmp_path)
    seed_channels(spec, box)
    assert not box.board_enabled()
    with pytest.raises(NotAllowed) as exc:
        box.post("reviewer", "hi all")
    assert "no shared notice board" in str(exc.value)
    box.post("lead", "the lead may still announce")  # lead → everyone is always fine
    assert "swarm msg board" not in spec.agents["implementer"].instructions


def test_solo_lead_is_told_to_brief_subagents_about_the_board():
    from swarm.org import TeamLibrary

    solo = TeamLibrary(Path(__file__).resolve().parent / "fixtures" / "library" / "teams").get("solo")
    spec = compose(solo, None)
    extra = spec.phases[0].context.extra
    assert "Tell every subagent you spawn its role name and that the run has a notice board" in extra


def test_solo_lead_knows_it_can_open_channels_for_invented_roles():
    from swarm.org import TeamLibrary

    solo = TeamLibrary(Path(__file__).resolve().parent / "fixtures" / "library" / "teams").get("solo")
    lead = compose(solo, None).agents["lead"].instructions
    assert "the roles on this bus are the ones YOU invent" in lead
    assert "swarm channel open builder tester --both" in lead
    assert "put this in each one's spawn prompt" in lead  # a snippet to paste into ad-hoc subagent briefs
    assert "relay the question yourself" in lead
    assert "whoever you report to" not in lead.split("## Messaging other roles directly")[1]
    # A defined team's lead gets the generic version, not the ad-hoc one.
    software = compose(TeamLibrary(Path(__file__).resolve().parent / "fixtures" / "library" / "teams").get("software"), None).agents["lead"].instructions
    assert "YOU invent" not in software and "swarm channel open <a> <b> --both" in software


def test_sub_team_channels_go_through_their_leads():
    from swarm.org import TeamLibrary

    org = TeamLibrary(Path(__file__).resolve().parent / "fixtures" / "library" / "teams").get("product_org")
    spec = compose(org, None)
    chans = {(a, b): (k, n) for a, b, k, n in bus_channels(spec.playbook)}
    # dev → analysis (consult) becomes dev_lead → ba_lead, with the origin noted.
    assert chans[("dev_lead", "ba_lead")][0] == "consult" and "between dev and analysis" in chans[("dev_lead", "ba_lead")][1]
    assert chans[("qa_lead", "dev_lead")][0] == "consult"
    assert chans[("dev_lead", "qa_lead")][0] == "report"
    # Role-to-role channels stay as declared; reports_to edges are report channels.
    assert chans[("backend_dev", "frontend_dev")][0] == "consult"
    assert chans[("tester", "qa_lead")][0] == "report"
    # Members do not get their sub-team's channel directly.
    assert ("backend_dev", "ba_lead") not in chans
    # The dev lead is briefed on both sides of its lines.
    dev_lead = spec.agents["dev_lead"].instructions
    assert "→ **ba_lead**" in dev_lead and "← **qa_lead**" in dev_lead


def test_bus_events_reach_the_monitor(tmp_path: Path, monkeypatch):
    """A message written by a role during a session shows up as message.sent."""
    import re

    from swarm.events import EventBus, EventKind
    from swarm.providers.base import AgentRequest, AgentResponse, Usage
    from swarm.runner import Runner, create_run, prepare_inputs
    from swarm.spec import HarnessSpec

    class Fake:
        id = "fake"; label = "Fake"; api_key_env: tuple[str, ...] = ()

        def run(self, request: AgentRequest, *, on_message=None, cancel=None):
            for _, path in re.findall(r"- (\w+): write it to `([^`]+)`", request.prompt):
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                Path(path).write_text("done", encoding="utf-8")
            # The "lead" opens a channel and a role sends a message — as the CLI would.
            m = re.search(r"SWARM_RUN_ID=(\S+)", request.prompt)
            box = Mailbox(Path(request.env["SWARM_RUNS"]) / request.env["SWARM_RUN_ID"])
            box.open_channel("lead", "implementer", "reviewer", kind="consult")
            box.send("implementer", "reviewer", "is finding #2 blocking?", kind="question")
            return AgentResponse(output="ok", success=True, usage=Usage())

    import swarm.runner as runner_mod

    monkeypatch.setattr(runner_mod, "get_provider", lambda pid: Fake())
    base = compose(team(), ProcessSpec(id="p", name="P", steps=[Step(id="s", title="S")]))
    spec = HarnessSpec.model_validate({**base.model_dump(by_alias=True, exclude={"agents", "artifacts", "phases"}), "billing": {"subscription_only": False}, "defaults": {"provider": "fake", "model": "x"}})
    ws = tmp_path / "ws"; ws.mkdir()
    state = create_run(spec, tmp_path, workspace=ws, inputs={"task": "t"}, runs_root=tmp_path / "runs")
    prepare_inputs(spec, state)
    events = []
    bus = EventBus(); bus.subscribe(events.append)
    final = Runner(spec, tmp_path, state, bus).run()
    assert final.status == "completed", final.error
    kinds = [e.kind for e in events]
    assert EventKind.CHANNEL_OPENED in kinds and EventKind.MESSAGE_SENT in kinds
    msg = next(e for e in events if e.kind == EventKind.MESSAGE_SENT)
    assert msg.data["sender"] == "implementer" and msg.data["to"] == "reviewer" and msg.data["msg_kind"] == "question"
