"""Slack both ways: parsing, routing by thread, and the Socket Mode client against a fake."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from swarm import slack

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ME, BOT = "U_ME", "U_BOT"


# ------------------------------------------------------------------ parsing


def ev(text: str, **kw) -> dict:
    return {"type": "message", "user": ME, "text": text, "channel": "C1", "ts": "100.1", **kw}


def test_parse_ignores_bots_edits_strangers_and_ourselves():
    allowed = {ME}
    assert slack.parse(ev("hi", bot_id="B1"), bot_user=BOT, allowed=allowed) is None
    assert slack.parse(ev("hi", subtype="message_changed"), bot_user=BOT, allowed=allowed) is None
    assert slack.parse(ev("hi", user=BOT), bot_user=BOT, allowed=allowed) is None
    assert slack.parse(ev("hi", user="U_COWORKER"), bot_user=BOT, allowed=allowed) is None
    assert slack.parse({"type": "reaction_added", "user": ME}, bot_user=BOT, allowed=allowed) is None
    assert slack.parse(ev(f"<@{BOT}>"), bot_user=BOT, allowed=allowed) is None  # nothing left to say


def test_parse_threads_mentions_and_dms():
    m = slack.parse(ev(f"<@{BOT}> what is on today?"), bot_user=BOT, allowed={ME})
    assert m and m.text == "what is on today?" and m.direct and m.thread_ts is None
    m = slack.parse(ev("blue", thread_ts="90.0"), bot_user=BOT, allowed={ME})
    assert m and m.thread_ts == "90.0" and not m.direct
    m = slack.parse(ev("hello", channel_type="im"), bot_user=BOT, allowed={ME})
    assert m and m.direct
    # a thread's parent message carries thread_ts == ts: it is not "in" a thread
    assert slack.parse(ev("x", thread_ts="100.1"), bot_user=BOT, allowed={ME}).thread_ts is None


def test_decisions_and_addressed_agents():
    assert slack.decision_of("approve") == ("approve", "")
    assert slack.decision_of("Yes, go ahead") == ("approve", "go ahead")
    assert slack.decision_of("revise: use the staging bucket") == ("revise", "use the staging bucket")
    assert slack.decision_of("reject - too risky") == ("reject", "too risky")
    assert slack.decision_of("maybe later") == ("", "maybe later")
    assert slack.addressed_agent("example_assistant: when am I free?", {"example_assistant"}) == ("example_assistant", "when am I free?")
    assert slack.addressed_agent("note: buy milk", {"example_assistant"}) == (None, "note: buy milk")
    # an id copied from the directory keeps its backticks
    assert slack.addressed_agent("`research:` dig into this", {"research"}) == ("research", "dig into this")
    assert slack.addressed_agent("`research`: dig into this", {"research"}) == ("research", "dig into this")


def test_long_messages_are_split_where_slack_would_not_split_them_again():
    body = "\n\n".join(f"Paragraph {i}: " + "x" * 900 for i in range(10))
    parts = slack.split_for_slack(body)
    assert len(parts) > 1 and all(len(p) <= slack.PART_LIMIT for p in parts)
    assert "\n\n".join(parts) == body
    assert slack.split_for_slack("y" * 8000) == ["y" * 3500, "y" * 3500, "y" * 1000]
    assert slack.split_for_slack("short") == ["short"]


def test_inbound_needs_the_allowed_users(monkeypatch):
    monkeypatch.setenv(slack.ENV_APP, "xapp-1")
    monkeypatch.setenv(slack.ENV_BOT, "xoxb-1")
    monkeypatch.delenv(slack.ENV_USERS, raising=False)
    assert not slack.inbound_ready() and slack.ENV_USERS in slack.missing_for_inbound()
    monkeypatch.setenv(slack.ENV_USERS, f"{ME}, U_OTHER")
    assert slack.inbound_ready() and slack.allowed_users() == {ME, "U_OTHER"}


# ------------------------------------------------------------------ Socket Mode client, against fakes


class _FakeWebAPI(BaseHTTPRequestHandler):
    calls: list[tuple[str, dict]] = []
    ws_url = ""

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        method = self.path.rsplit("/", 1)[-1]
        type(self).calls.append((method, {**body, "_auth": self.headers.get("Authorization")}))
        reply = {"ok": True}
        if method == "apps.connections.open":
            reply["url"] = type(self).ws_url
        elif method == "chat.postMessage":
            reply["ts"] = f"200.{len(type(self).calls)}"
            # As Slack does: a post to a member id lands in the bot's DM with them.
            reply["channel"] = "D" + body["channel"][1:] if str(body.get("channel", "")).startswith("U") else body.get("channel")
        elif method == "auth.test":
            reply["user_id"] = BOT
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):  # quiet
        pass


@pytest.fixture
def fake_api(monkeypatch):
    _FakeWebAPI.calls = []
    httpd = HTTPServer(("127.0.0.1", 0), _FakeWebAPI)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setenv(slack.ENV_API, f"http://127.0.0.1:{httpd.server_port}/api")
    yield _FakeWebAPI
    httpd.shutdown()


def test_socket_client_acks_dedupes_and_reconnects(fake_api, monkeypatch):
    from websockets.asyncio.server import serve

    acks: list[str] = []
    connections = 0
    handled: list[dict] = []
    done = threading.Event()

    async def socket(ws):
        nonlocal connections
        connections += 1
        await ws.send(json.dumps({"type": "hello"}))
        if connections == 1:
            env = {"envelope_id": "e1", "type": "events_api", "payload": {"event": ev("first")}}
            await ws.send(json.dumps(env))
            await ws.send(json.dumps({**env, "envelope_id": "e1-retry"}))  # Slack redelivering the same message
            await ws.send(json.dumps({"type": "disconnect", "envelope_id": "d1"}))
        else:
            await ws.send(json.dumps({"envelope_id": "e2", "type": "events_api", "payload": {"event": ev("second", ts="101.1")}}))
        async for raw in ws:
            acks.append(json.loads(raw)["envelope_id"])

    def handler(e: dict) -> None:
        handled.append(e)
        if len(handled) == 2:
            done.set()

    async def main():
        async with serve(socket, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            fake_api.ws_url = f"ws://127.0.0.1:{port}/"
            client = slack.SocketClient(handler=handler, app_token="xapp-test", max_backoff_s=0.1)
            task = asyncio.create_task(client.run())
            for _ in range(100):
                if done.is_set():
                    break
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.2)
            client.stop()
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    asyncio.run(main())
    assert [e["text"] for e in handled] == ["first", "second"]  # the redelivery was not handled twice
    assert {"e1", "e1-retry", "d1", "e2"} <= set(acks)  # everything acked, duplicates too
    assert connections == 2  # reconnected after "disconnect"
    opens = [c for c in fake_api.calls if c[0] == "apps.connections.open"]
    assert opens and opens[0][1]["_auth"] == "Bearer xapp-test"


# ------------------------------------------------------------------ routing in the server


@pytest.fixture
def routed(server, monkeypatch, fake_api):
    from swarm.agents_lib import AgentLibrary

    monkeypatch.setenv(slack.ENV_APP, "xapp-1")
    monkeypatch.setenv(slack.ENV_BOT, "xoxb-1")
    monkeypatch.setenv(slack.ENV_CHANNEL, "C1")
    monkeypatch.setenv(slack.ENV_USERS, ME)
    slack._bot_user.clear()
    monkeypatch.setattr(server, "agents_lib", AgentLibrary(FIXTURES / "agents"))
    sent: list[tuple[str, str]] = []
    answered: list[tuple[str, str, str]] = []
    monkeypatch.setattr(server, "send_message", lambda cid, body: sent.append((cid, body.text)))
    monkeypatch.setattr(server, "answer_question", lambda qid, body: answered.append((qid, body.answer, body.decision)))
    return server, sent, answered


def _posts(api):
    return [c[1]["text"] for c in api.calls if c[0] == "chat.postMessage"]


def test_a_question_goes_out_as_the_bot_and_a_thread_reply_answers_it(routed, fake_api):
    server, _, answered = routed
    from swarm.events import Event

    server.db.upsert_run({"run_id": "R1", "harness_id": "solo", "harness_dir": "", "workspace": "", "run_dir": "", "status": "paused", "inputs": {}, "created_at": "2026-10-16T09:00:00+00:00", "phases": {}})
    q = {"id": "q-1", "run_id": "R1", "phase_id": "run", "asked_by": "lead", "kind": "question", "text": "Monthly or annual?", "options": ["monthly", "annual"], "status": "open", "asked_at": "2026-10-16T09:00:00+00:00"}
    server._on_question_event(Event(kind="question.asked", run_id="R1", harness_id="solo", data={"question": q}))
    post = [c for c in fake_api.calls if c[0] == "chat.postMessage"][-1][1]
    assert post["channel"] == "C1" and "Reply in this thread" in post["text"] and "• monthly" in post["text"]
    ts = server.db.question("q-1")["slack_ts"]
    assert ts and server.db.slack_thread("C1", ts)["ref"] == "q-1"

    assert server.on_slack_event(ev("annual", thread_ts=ts, ts="300.1")) == "answered"
    assert answered == [("q-1", "annual", "")]
    assert any(c[0] == "reactions.add" and c[1]["timestamp"] == "300.1" for c in fake_api.calls)
    # someone else in the workspace cannot answer
    assert server.on_slack_event(ev("monthly", thread_ts=ts, ts="300.2", user="U_COWORKER")) == "ignored"


def test_questions_as_dms_when_the_channel_is_a_member_id(routed, fake_api, monkeypatch):
    server, _, answered = routed
    from swarm.events import Event

    monkeypatch.setenv(slack.ENV_CHANNEL, ME)  # SLACK_CHANNEL=U…: questions come as DMs
    server.db.upsert_run({"run_id": "R2", "harness_id": "solo", "harness_dir": "", "workspace": "", "run_dir": "", "status": "paused", "inputs": {}, "created_at": "2026-10-16T09:00:00+00:00", "phases": {}})
    q = {"id": "q-dm", "run_id": "R2", "phase_id": "run", "asked_by": "lead", "kind": "question", "text": "Which day?", "options": [], "status": "open", "asked_at": "2026-10-16T09:00:00+00:00"}
    server._on_question_event(Event(kind="question.asked", run_id="R2", harness_id="solo", data={"question": q}))
    ts = server.db.question("q-dm")["slack_ts"]
    dm = "D" + ME[1:]
    assert server.db.slack_thread(dm, ts)["ref"] == "q-dm"  # recorded where the reply will come from
    assert server.on_slack_event(ev("Thursday", channel=dm, channel_type="im", thread_ts=ts, ts="400.1")) == "answered"
    assert answered == [("q-dm", "Thursday", "")]


def test_approvals_need_a_clear_decision(routed, fake_api):
    server, _, answered = routed
    server.db.upsert_question({"id": "q-2", "run_id": "R1", "phase_id": "run", "asked_by": "lead", "kind": "approval", "text": "Deploy?", "options": [], "status": "open", "asked_at": "2026-10-16T09:00:00+00:00"})
    server.db.map_slack("C1", "50.0", "question", "q-2", "2026-10-16T09:00:00+00:00")
    assert server.on_slack_event(ev("hmm", thread_ts="50.0")) == "approval-unclear"
    assert server.on_slack_event(ev("revise", thread_ts="50.0", ts="301")) == "approval-unclear"
    assert server.on_slack_event(ev("revise: use the staging bucket", thread_ts="50.0", ts="302")) == "answered"
    assert answered == [("q-2", "use the staging bucket", "revise")]
    assert any("approve" in t and "revise" in t for t in _posts(fake_api))


def test_a_reply_to_a_delivered_note_continues_with_that_agent(routed, tmp_path):
    server, sent, _ = routed
    from swarm.state import RunState

    run_dir = tmp_path / "runs" / "BRIEF-1"
    run_dir.mkdir(parents=True)
    note = run_dir / "final.md"
    note.write_text("Today: two meetings, one deadline.", encoding="utf-8")
    RunState(run_id="BRIEF-1", harness_id="assistant", harness_dir=str(tmp_path), workspace=str(tmp_path), run_dir=str(run_dir),
             team_id="agent:assistant", status="completed", artifacts={"handoff_final": str(note)}, inputs={"task": "brief me"}).save()
    server.db.upsert_run({"run_id": "BRIEF-1", "harness_id": "assistant", "harness_dir": "", "workspace": str(tmp_path), "run_dir": str(run_dir), "status": "completed", "team_id": "agent:assistant", "inputs": {}, "created_at": "2026-10-16T09:00:00+00:00", "phases": {}})
    server.db.map_slack("C1", "60.0", "run", "BRIEF-1", "2026-10-16T09:00:00+00:00")
    assert server.on_slack_event(ev("move the second meeting?", thread_ts="60.0", ts="303")) == "continued-run"
    cid, text = sent[-1]
    conv = server.db.conversation(cid)
    assert conv["who"] == "agent:assistant" and text == "move the second meeting?"
    assert conv["turns"][0]["text"] == "Today: two meetings, one deadline."  # the note it is a reply to
    assert server.db.slack_thread("C1", "60.0")["kind"] == "conv"
    # the next reply in that thread is the next turn of the same conversation
    assert server.on_slack_event(ev("and the deadline?", thread_ts="60.0", ts="304")) == "conversation"
    assert sent[-1] == (cid, "and the deadline?")


def test_a_process_run_delivers_its_last_steps_note_in_full(routed, tmp_path):
    server, _, _ = routed
    from swarm.state import RunState

    run_dir = tmp_path / "runs" / "SCAN-1"
    (run_dir / "handoffs").mkdir(parents=True)
    frame, report = run_dir / "handoffs" / "01_frame.md", run_dir / "handoffs" / "05_report.md"
    frame.write_text("Framed the scan.", encoding="utf-8")
    report.write_text("# Report\n" + "a long finding. " * 600, encoding="utf-8")  # ~9.6k: past the event log's clip
    st = RunState(run_id="SCAN-1", harness_id="scan", harness_dir=str(tmp_path), workspace=str(tmp_path), run_dir=str(run_dir),
                  status="completed", artifacts={"handoff_frame": str(frame), "handoff_report": str(report)}, inputs={"task": "scan"})
    assert server._answer_of(st) == report.read_text(encoding="utf-8").strip()


def test_a_reply_in_an_answered_question_thread_is_not_a_dead_end(routed, fake_api, tmp_path):
    server, sent, _ = routed
    from swarm.state import RunState

    run_dir = tmp_path / "runs" / "R9"
    run_dir.mkdir(parents=True)
    note = run_dir / "final.md"
    note.write_text("Picked blue.", encoding="utf-8")
    RunState(run_id="R9", harness_id="solo", harness_dir=str(tmp_path), workspace=str(tmp_path), run_dir=str(run_dir),
             team_id="solo", status="running", artifacts={"handoff_final": str(note)}, inputs={"task": "pick"}).save()
    row = {"run_id": "R9", "harness_id": "solo", "harness_dir": "", "workspace": str(tmp_path), "run_dir": str(run_dir), "status": "running", "team_id": "solo", "inputs": {}, "created_at": "2026-10-16T09:00:00+00:00", "phases": {}}
    server.db.upsert_run(row)
    server.db.upsert_question({"id": "q-9", "run_id": "R9", "phase_id": "run", "asked_by": "lead", "kind": "question", "text": "Colour?", "options": [], "status": "answered", "answer": "blue", "asked_at": "2026-10-16T09:00:00+00:00"})
    server.db.map_slack("C1", "70.0", "question", "q-9", "2026-10-16T09:00:00+00:00")
    # while the run is still working: say so
    assert server.on_slack_event(ev("what did you pick?", thread_ts="70.0", ts="501")) == "question-closed"
    assert "still working" in _posts(fake_api)[-1]
    # once it has finished: continue with its team, starting from its note
    server.db.upsert_run({**row, "status": "completed"})
    assert server.on_slack_event(ev("what did you pick?", thread_ts="70.0", ts="502")) == "continued-run"
    cid, text = sent[-1]
    conv = server.db.conversation(cid)
    assert conv["who"] == "team:solo" and text == "what did you pick?" and conv["turns"][0]["text"] == "Picked blue."
    assert server.on_slack_event(ev("and why?", thread_ts="70.0", ts="503")) == "conversation"


def test_an_answer_given_in_the_studio_is_noted_in_the_slack_thread(routed, fake_api):
    server, _, _ = routed
    from swarm.questions import Question

    server.db.map_slack("C1", "80.0", "question", "q-10", "2026-10-16T09:00:00+00:00")
    server._note_answer_in_slack("q-10", Question(id="q-10", text="Colour?", status="answered", answer="red"))
    post = [c for c in fake_api.calls if c[0] == "chat.postMessage"][-1][1]
    assert post["channel"] == "C1" and post["thread_ts"] == "80.0" and post["text"] == "Answered in the studio: red"
    server.db.map_slack("C1", "81.0", "question", "q-11", "2026-10-16T09:00:00+00:00")
    server._note_answer_in_slack("q-11", Question(id="q-11", text="Deploy?", kind="approval", status="answered", decision="revise", answer="use staging"))
    assert _posts(fake_api)[-1] == "Decided in the studio: *revise*: use staging"
    # no Slack thread for the question: nothing is posted
    before = len(fake_api.calls)
    server._note_answer_in_slack("q-none", Question(id="q-none", text="x", status="answered", answer="y"))
    assert len(fake_api.calls) == before


def test_an_answer_from_slack_is_not_echoed_back(routed, fake_api, monkeypatch):
    server, _, _ = routed
    vias: list[str] = []
    monkeypatch.setattr(server, "answer_question", lambda qid, body: vias.append(body.via))
    server.db.upsert_question({"id": "q-12", "run_id": "R1", "phase_id": "run", "asked_by": "lead", "kind": "question", "text": "Colour?", "options": [], "status": "open", "asked_at": "2026-10-16T09:00:00+00:00"})
    server.db.map_slack("C1", "90.0", "question", "q-12", "2026-10-16T09:00:00+00:00")
    assert server.on_slack_event(ev("green", thread_ts="90.0", ts="601")) == "answered"
    assert vias == ["slack"]  # so answer_question does not post "Answered in the studio" into the same thread


def test_swarm_notify_goes_out_as_the_bot_and_a_reply_reaches_the_run(routed, fake_api, tmp_path):
    server, sent, _ = routed
    from swarm.state import RunState

    run_dir = tmp_path / "runs" / "R20"
    run_dir.mkdir(parents=True)
    note = run_dir / "final.md"
    note.write_text("Briefing: the 10:00 moved to 11:00.", encoding="utf-8")
    RunState(run_id="R20", harness_id="assistant", harness_dir=str(tmp_path), workspace=str(tmp_path), run_dir=str(run_dir),
             team_id="agent:assistant", status="running", artifacts={"handoff_final": str(note)}, inputs={"task": "brief"}).save()
    row = {"run_id": "R20", "harness_id": "assistant", "harness_dir": "", "workspace": str(tmp_path), "run_dir": str(run_dir), "status": "running", "team_id": "agent:assistant", "inputs": {}, "created_at": "2026-10-16T09:00:00+00:00", "phases": {}}
    server.db.upsert_run(row)
    out = server.notify(server.NotifyBody(text="Your 10:00 moved to 11:00.", title="Heads up", run_id="R20"))
    assert out["via"] == "bot"
    post = [c for c in fake_api.calls if c[0] == "chat.postMessage"][-1]
    assert post[1]["channel"] == "C1" and "10:00 moved" in post[1]["text"]
    m = server.db.slack_for("run", "R20")
    assert m["channel"] == "C1"
    ts = m["ts"]
    # while the run is still going a reply says so; once it is over, it continues with the agent
    assert server.on_slack_event(ev("can I move it back?", thread_ts=ts, ts="700.1")) == "run-still-working"
    server.db.upsert_run({**row, "status": "completed"})
    assert server.on_slack_event(ev("can I move it back?", thread_ts=ts, ts="700.2")) == "continued-run"
    assert server.db.conversation(sent[-1][0])["who"] == "agent:assistant"


def test_a_reply_under_any_part_of_a_long_note_reaches_its_run(routed, fake_api, tmp_path):
    server, sent, _ = routed
    from swarm.state import RunState

    run_dir = tmp_path / "runs" / "R21"
    run_dir.mkdir(parents=True)
    note = run_dir / "final.md"
    note.write_text("Scan done.", encoding="utf-8")
    RunState(run_id="R21", harness_id="opportunities_team", harness_dir=str(tmp_path), workspace=str(tmp_path), run_dir=str(run_dir),
             team_id="agent:assistant", status="completed", artifacts={"handoff_final": str(note)}, inputs={"task": "scan"}).save()
    server.db.upsert_run({"run_id": "R21", "harness_id": "assistant", "harness_dir": "", "workspace": str(tmp_path), "run_dir": str(run_dir),
                          "status": "completed", "team_id": "agent:assistant", "inputs": {}, "created_at": "2026-10-16T09:00:00+00:00", "phases": {}})
    report = "\n\n".join(f"Finding {i}: " + "detail " * 120 for i in range(12))  # ~10k characters
    before = len(fake_api.calls)
    server.notify(server.NotifyBody(text=report, title="Opportunity scan", run_id="R21"))
    posts = [c[1] for c in fake_api.calls[before:] if c[0] == "chat.postMessage"]
    assert len(posts) >= 3 and posts[0]["text"].startswith("*Opportunity scan*")
    stamps = [f"200.{i + 1}" for i, c in enumerate(fake_api.calls) if c[0] == "chat.postMessage" and i >= before]
    assert server.db.slack_for("run", "R21")["ts"] == stamps[0]  # the thread to reply in is the first part
    for k, ts in enumerate(stamps):
        assert server.on_slack_event(ev("tell me more", thread_ts=ts, ts=f"710.{k}")) == "continued-run"


def test_swarm_notify_without_the_bot_uses_the_webhook(server, monkeypatch):
    from swarm import notify as notify_mod

    for k in (slack.ENV_BOT, slack.ENV_CHANNEL):
        monkeypatch.delenv(k, raising=False)
    hooks: list[str] = []
    monkeypatch.setattr(notify_mod, "post_slack", lambda text, title=None, **k: (hooks.append(text), (True, "posted"))[1])
    assert server.notify(server.NotifyBody(text="hello", run_id=""))["via"] == "webhook" and hooks == ["hello"]


def test_the_notify_command_goes_through_the_studio_and_falls_back_to_the_webhook(monkeypatch, capsys):
    import argparse
    from swarm import cli, notify as notify_mod

    got: list[dict] = []

    class Studio(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *a):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Studio)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    hooks: list[str] = []
    monkeypatch.setattr(notify_mod, "post_slack", lambda text, title=None, **k: (hooks.append(text), (True, "posted"))[1])
    args = argparse.Namespace(file=None, text=["meeting", "moved"], title="Heads up")
    monkeypatch.setenv("SWARM_SERVER_URL", f"http://127.0.0.1:{httpd.server_port}")
    monkeypatch.setenv("SWARM_RUN_ID", "R20")
    assert cli.cmd_notify(args) == 0
    assert got == [{"text": "meeting moved", "title": "Heads up", "run_id": "R20"}] and hooks == []
    httpd.shutdown()
    httpd.server_close()
    # the studio is down: straight to the webhook
    assert cli.cmd_notify(args) == 0 and hooks == ["meeting moved"]


@pytest.fixture
def with_teams(routed, monkeypatch, tmp_path):
    from swarm.org import Role, TeamLibrary, TeamSpec

    server = routed[0]
    lib = TeamLibrary(tmp_path / "teams")
    lib.save(TeamSpec(id="research", name="Research", roles=[Role(id="lead", label="Lead", reports_to=None)]))
    lib.save(TeamSpec(id="planners", name="Planners", memory=True, home=str(tmp_path / "planners_home"),
                      roles=[Role(id="lead", label="Lead", reports_to=None)]))
    monkeypatch.setattr(server, "teams_lib", lib)
    return lib


def test_a_dm_can_start_a_thread_with_a_team(routed, fake_api, with_teams, tmp_path):
    server, sent, _ = routed
    assert server.on_slack_event(ev("research: anything new on grants?", channel_type="im", ts="410")) == "new-conversation"
    cid, text = sent[-1]
    assert text == "anything new on grants?" and server.db.conversation(cid)["who"] == "team:research"
    # a team that remembers works in its own home
    assert server.on_slack_event(ev("planners: plan next week", channel_type="im", ts="411")) == "new-conversation"
    conv = server.db.conversation(sent[-1][0])
    assert conv["who"] == "team:planners" and conv["workspace"] == str(tmp_path / "planners_home")
    # naming nothing answers with the directory: agents and teams, by id and name
    assert server.on_slack_event(ev("hello?", channel_type="im", ts="412")) == "no-agent"
    reply = _posts(fake_api)[-1]
    assert reply.startswith("Who is this for?") and "• `research` (Research)" in reply and "• `planners` (Planners)" in reply
    # "help" asks for the same directory, and starts nothing
    before = len(sent)
    assert server.on_slack_event(ev("Help", channel_type="im", ts="413")) == "help"
    assert "*Teams:*" in _posts(fake_api)[-1] and len(sent) == before
    # ids are matched whatever the case
    assert server.on_slack_event(ev("Research: and grants in Poland?", channel_type="im", ts="414")) == "new-conversation"
    assert server.db.conversation(sent[-1][0])["who"] == "team:research" and sent[-1][1] == "and grants in Poland?"


def test_a_dm_naming_an_id_shared_by_an_agent_and_a_team_asks_which(routed, fake_api, with_teams):
    from swarm.org import Role, TeamSpec

    server, sent, _ = routed
    with_teams.save(TeamSpec(id="assistant", name="Clash", roles=[Role(id="lead", label="Lead", reports_to=None)]))  # by hand, on disk
    before = len(sent)
    assert server.on_slack_event(ev("assistant: hi", channel_type="im", ts="420")) == "ambiguous"
    assert "both a standing agent and a team" in _posts(fake_api)[-1] and len(sent) == before
    assert server.get_settings()["id_clashes"] == ["assistant"]


def test_agents_and_teams_cannot_take_each_others_ids(routed, with_teams):
    from fastapi import HTTPException

    server = routed[0]
    with pytest.raises(HTTPException) as e:
        server.create_team(server.NewItem(id="assistant", name="Clash"))
    assert e.value.status_code == 409 and "standing agent" in str(e.value.detail)
    team = with_teams.get("research").model_dump(mode="json")
    with pytest.raises(HTTPException) as e:
        server.save_team("assistant", {**team, "id": "assistant"})
    assert e.value.status_code == 409
    agent = server.agents_lib.get("assistant").model_dump(mode="json")
    with pytest.raises(HTTPException) as e:
        server.save_agent("research", {**agent, "id": "research"})
    assert e.value.status_code == 409 and "team" in str(e.value.detail)
    # editing an existing team or agent is never blocked
    assert server.save_team("research", team)["id"] == "research"


def test_a_dm_names_its_agent_or_uses_the_default(routed, fake_api, monkeypatch):
    server, sent, _ = routed
    assert server.on_slack_event(ev("what is on today?", channel_type="im", ts="400")) == "no-agent"
    assert "assistant" in _posts(fake_api)[-1]
    assert server.on_slack_event(ev("assistant: what is on today?", channel_type="im", ts="401")) == "new-conversation"
    cid, text = sent[-1]
    assert text == "what is on today?" and server.db.conversation(cid)["who"] == "agent:assistant"
    assert server.db.slack_thread("C1", "401")["ref"] == cid
    monkeypatch.setattr(server.settings, "default_chat_agent", "assistant")
    assert server.on_slack_event(ev("and tomorrow?", channel_type="im", ts="402")) == "new-conversation"
    # a plain channel message that is not for the bot is left alone
    assert server.on_slack_event(ev("lunch?", ts="403")) == "ignored"


def test_a_slack_thread_gets_the_agents_reply(routed, fake_api, tmp_path):
    server, _, _ = routed
    from swarm.state import RunState

    server.db.create_conversation("C-1", "agent:assistant", None, None, None, "2026-10-16T09:00:00+00:00")
    server.db.add_turn("T-1", "C-1", "agent", None, "CHAT-1", "pending", "2026-10-16T09:00:00+00:00")
    server.db.map_slack("C1", "70.0", "conv", "C-1", "2026-10-16T09:00:00+00:00")
    note = tmp_path / "final.md"
    note.write_text("You are free on Friday afternoon.", encoding="utf-8")
    st = RunState(run_id="CHAT-1", harness_id="assistant", harness_dir=str(tmp_path), workspace=str(tmp_path), run_dir=str(tmp_path),
                  status="completed", inputs={"task": "when am I free?", "_chat": True}, artifacts={"handoff_final": str(note)})
    server._after_run(st)
    post = [c for c in fake_api.calls if c[0] == "chat.postMessage"][-1][1]
    assert post["thread_ts"] == "70.0" and "Friday afternoon" in post["text"]


def test_a_failed_post_is_noted_on_the_run_and_the_question_still_works(routed, fake_api, monkeypatch):
    server, _, _ = routed
    from swarm.events import Event

    monkeypatch.setattr(slack, "post_parts", lambda *a, **k: (False, "Slack refused: channel_not_found", [], None))
    notes: list[str] = []
    monkeypatch.setattr(server, "_note", lambda run_id, hid, message, **kw: notes.append(message))
    server.db.upsert_run({"run_id": "R2", "harness_id": "solo", "harness_dir": "", "workspace": "", "run_dir": "", "status": "paused", "inputs": {}, "created_at": "2026-10-16T09:00:00+00:00", "phases": {}})
    q = {"id": "q-9", "run_id": "R2", "phase_id": "run", "asked_by": "lead", "kind": "question", "text": "Which?", "options": [], "status": "open", "asked_at": "2026-10-16T09:00:00+00:00"}
    server._on_question_event(Event(kind="question.asked", run_id="R2", harness_id="solo", data={"question": q}))
    assert any("not pushed to Slack" in n and "channel_not_found" in n for n in notes)
    assert server.db.question("q-9")["status"] == "open" and not server.db.question("q-9").get("slack_ts")
    assert [r for r in server.db.inbox(state="open") if r["key"] == "q:q-9"]  # the Inbox still has it


def test_a_slack_thread_turn_that_pauses_says_so_in_the_thread(routed, fake_api, tmp_path):
    server, _, _ = routed
    from swarm import questions as q_mod
    from swarm.state import RunState

    server.db.create_conversation("C-2", "agent:assistant", None, None, None, "2026-10-16T09:00:00+00:00")
    server.db.add_turn("T-2", "C-2", "agent", None, "CHAT-2", "pending", "2026-10-16T09:00:00+00:00")
    server.db.map_slack("C1", "80.0", "conv", "C-2", "2026-10-16T09:00:00+00:00")
    q = q_mod.ask(tmp_path, "Book the 9:40 or the 11:10 train?", run_id="CHAT-2", phase_id="run", asked_by="lead", options=["9:40", "11:10"])
    st = RunState(run_id="CHAT-2", harness_id="assistant", harness_dir=str(tmp_path), workspace=str(tmp_path), run_dir=str(tmp_path),
                  status="paused", paused_on=q.id, inputs={"task": "plan the trip", "_chat": True})
    server._after_run(st)
    post = [c for c in fake_api.calls if c[0] == "chat.postMessage"][-1][1]
    assert post["thread_ts"] == "80.0" and "Waiting for your answer" in post["text"] and "9:40" in post["text"]
