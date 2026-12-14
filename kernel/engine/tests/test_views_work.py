"""The Work screens' backend (server/views_work.py): work items, a run's agent sessions with their
prompt and transcript, its conversation, and the Inbox with context."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)


def _ts(s: int) -> str:
    return (T0 + timedelta(seconds=s)).isoformat()


def _ev(seq: int, kind: str, *, agent: str | None = None, phase: str | None = None, data: dict | None = None, message: str = "", run_id: str = "R-1") -> dict:
    return {"id": f"e{seq}", "seq": seq, "ts": _ts(seq), "kind": kind, "run_id": run_id, "harness_id": "software__tdd", "level": "info",
            "phase_id": phase, "phase_path": [], "round": None, "item": None, "agent_id": agent, "agent_session": None, "parent_run_id": None,
            "message": message, "data": data or {}}


def _run(root: Path, rid: str, *, status: str = "completed", title: str = "Add a search box", created: int = 0, events: list[dict] | None = None,
         artifacts: dict | None = None, process: str = "tdd") -> Path:
    d = root / rid
    d.mkdir(parents=True)
    st = {"run_id": rid, "harness_id": f"software__{process}", "harness_dir": "x", "workspace": str(root), "run_dir": str(d), "status": status,
          "team_id": "software", "process_id": process, "title": title, "created_at": _ts(created), "started_at": _ts(created + 1),
          "finished_at": _ts(created + 100) if status not in ("running", "paused") else None, "inputs": {"task": title},
          "total_cost_usd": 1.5, "artifacts": artifacts or {}, "phases": {}}
    (d / "run_state.json").write_text(json.dumps(st), encoding="utf-8")
    if events:
        (d / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    return d


@pytest.fixture
def srv(server, tmp_path, monkeypatch):
    monkeypatch.setattr(server, "RUNS_DIR", tmp_path / "runs")
    (tmp_path / "runs").mkdir()
    return server


def _session_events(d: Path) -> list[dict]:
    transcript = d / "agents" / "plan" / "lead.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text("{}\n", encoding="utf-8")
    transcript.with_suffix(".prompt.md").write_text("# You are the lead\nPlan the work.", encoding="utf-8")
    return [
        _ev(1, "run.started"),
        _ev(2, "agent.started", agent="lead", phase="plan", message="Claude Code · ", data={"provider": "claude", "model": "", "transcript": str(transcript)}),
        _ev(3, "agent.message", agent="lead", phase="plan", data={"text": "Reading the code first."}),
        _ev(4, "agent.tool_use", agent="lead", phase="plan", message="Bash ls", data={"tool": "Bash", "tool_use_id": "t1", "input": {"command": "ls"}}),
        _ev(5, "agent.tool_result", agent="lead", phase="plan", data={"tool_use_id": "t1", "output": "app.py", "is_error": False}),
        _ev(6, "agent.tool_use", agent="lead", phase="plan", data={"tool": "Task", "tool_use_id": "t2", "input": {"subagent_type": "architect", "description": "Design the API", "prompt": "Design the search API"}}),
        _ev(7, "agent.tool_result", agent="lead", phase="plan", data={"tool_use_id": "t2", "output": "Use GET /search?q=", "is_error": False}),
        _ev(8, "message.sent", data={"sender": "lead", "to": "*", "msg_kind": "notice", "text": "Baseline is green."}),
        _ev(9, "message.sent", data={"sender": "architect", "to": "reviewer", "msg_kind": "message", "text": "Please check the API shape."}),
        _ev(10, "cost.sample", agent="lead", phase="plan", data={"provider": "claude", "cost_usd": 0.4, "input_tokens": 10, "cache_read_tokens": 90, "output_tokens": 20, "turns": 3}),
        _ev(11, "agent.finished", agent="lead", phase="plan", data={"duration_s": 9.5, "output": "The plan is ready."}),
        _ev(12, "artifact.written", phase="plan", data={"artifact": "handoff_plan", "path": str(d / "handoffs" / "01_plan.md")}),
        _ev(13, "agent.message", agent="lead", phase="plan", run_id="CHILD-1", data={"text": "not this run"}),
    ]


def test_work_items_filter_count_and_search(srv, tmp_path):
    root = tmp_path / "runs"
    _run(root, "R-1", status="completed", title="Add a search box", created=0)
    _run(root, "R-2", status="failed", title="Fix the login bug", created=200)
    _run(root, "R-3", status="running", title="Write the docs", created=400)
    _run(root, "R-4", status="cancelled", title="Try a thing", created=600)
    from server import views_work

    res = views_work.work_items()
    assert [i["run_id"] for i in res["items"]] == ["R-4", "R-3", "R-2", "R-1"]  # newest first
    assert res["counts"] == {"all": 4, "active": 1, "done": 1, "failed": 2}
    assert {w["id"] for w in res["workflows"]} == {"tdd"}
    assert all("changes" in i and "pinned" in i for i in res["items"])
    assert [i["run_id"] for i in views_work.work_items(status="failed")["items"]] == ["R-4", "R-2"]
    assert [i["run_id"] for i in views_work.work_items(status="active")["items"]] == ["R-3"]
    assert [i["run_id"] for i in views_work.work_items(q="LOGIN")["items"]] == ["R-2"]
    assert views_work.work_items(workflow="nope")["items"] == []
    # Counts describe everything, whatever the filter shows.
    assert views_work.work_items(status="done")["counts"]["all"] == 4


def test_sessions_carry_cost_tokens_and_the_exact_prompt_and_transcript(srv, tmp_path):
    d = _run(tmp_path / "runs", "R-1")
    (d / "events.jsonl").write_text("\n".join(json.dumps(e) for e in _session_events(d)) + "\n", encoding="utf-8")
    from server import views_work

    [s] = views_work.run_sessions("R-1")
    assert s["role"] == "lead" and s["step"] == "plan" and s["status"] == "passed"
    assert s["usd"] == pytest.approx(0.4) and s["input_tokens"] == 100 and s["output_tokens"] == 20
    assert s["tool_calls"] == 2 and s["duration_s"] == 9.5 and s["has_prompt"] and s["provider_label"] == "Claude Code"
    one = views_work.run_session("R-1", 0)
    assert one["prompt"].startswith("# You are the lead")
    kinds = [e["kind"] for e in one["entries"]]
    assert kinds == ["text", "tool", "tool"]  # results are folded into their tool call; other runs' events left out
    assert one["entries"][1]["output"] == "app.py" and one["entries"][1]["input"] == {"command": "ls"}
    with pytest.raises(Exception):
        views_work.run_session("R-1", 5)


def test_conversation_pairs_delegations_with_replies_and_keeps_notices_and_handoffs(srv, tmp_path):
    root = tmp_path / "runs"
    d = _run(root, "R-1")
    (d / "events.jsonl").write_text("\n".join(json.dumps(e) for e in _session_events(d)) + "\n", encoding="utf-8")
    from server import views_work

    conv = views_work.run_conversation("R-1")
    kinds = [(m["kind"], m["from"], m["to"]) for m in conv["messages"]]
    assert ("delegate", "lead", "architect") in kinds and ("reply", "architect", "lead") in kinds
    assert ("notice", "lead", "everyone") in kinds and ("message", "architect", "reviewer") in kinds
    assert ("handoff", "lead", "next step") in kinds or any(k[0] == "handoff" for k in kinds)
    delegate = next(m for m in conv["messages"] if m["kind"] == "delegate")
    assert delegate["pending"] is False and delegate["title"] == "Design the API" and delegate["body"] == "Design the search API"
    assert {p["id"] for p in conv["participants"]} >= {"lead", "architect", "reviewer"}


def test_inbox_items_bring_the_run_and_for_approvals_the_note_to_decide_on(srv, tmp_path):
    root = tmp_path / "runs"
    note = root / "R-1" / "handoffs" / "02_plan.md"
    later = root / "R-1" / "handoffs" / "03_tests.md"
    d = _run(root, "R-1", status="paused", artifacts={"handoff_plan": str(note), "handoff_tests": str(later)})
    note.parent.mkdir(parents=True)
    note.write_text("# The plan\nTouch app.py only.", encoding="utf-8")
    later.write_text("# Tests\nNewer, but not what was asked about.", encoding="utf-8")
    srv.db.upsert_question({"id": "Q1", "run_id": "R-1", "phase_id": "plan", "asked_by": "lead", "kind": "approval", "text": "Go ahead with this plan?",
                            "options": [], "status": "open", "asked_at": _ts(50)})
    srv.db.upsert_inbox({"key": "q:Q1", "kind": "approval", "title": "lead asks: Go ahead with this plan?", "body": "Go ahead with this plan?",
                         "who": "software", "run_id": "R-1", "created_at": _ts(50)})
    srv.db.upsert_inbox({"key": "run:R-9", "kind": "failed", "title": "Gone — failed", "body": "boom", "who": "software", "run_id": "R-9", "created_at": _ts(10)})
    from server import views_work

    res = views_work.inbox_items(state="open")
    assert res["needs_you"] == 1 and res["unread"] == 2
    a = next(i for i in res["items"] if i["key"] == "q:Q1")
    assert a["needs_you"] and a["question"]["kind"] == "approval"
    assert a["run"]["title"] == "Add a search box" and a["run"]["status"] == "paused"
    assert a["context"]["step"] == "plan" and "Touch app.py only." in a["context"]["excerpt"]
    gone = next(i for i in res["items"] if i["key"] == "run:R-9")
    assert gone["run"] is None and not gone["needs_you"]  # a deleted run still shows its card
    with pytest.raises(Exception):
        views_work.inbox_items(state="bogus")
    assert d.exists()


def test_routes_are_mounted_under_api_v(srv, tmp_path):
    from fastapi.testclient import TestClient

    _run(tmp_path / "runs", "R-1")
    c = TestClient(srv.app)
    assert c.get("/api/v/work/items").json()["counts"]["all"] == 1
    assert c.get("/api/v/runs/R-1/sessions").json() == []
    assert c.get("/api/v/runs/R-1/conversation").json()["messages"] == []
    assert c.get("/api/v/runs/NOPE/sessions").status_code == 404
    assert "items" in c.get("/api/v/inbox/items?state=all").json()


def test_a_helpers_reply_loses_the_coding_agents_framing():
    from server.views_work import clean_reply

    raw = ("  <tools-used-before-summary>Edit</tools-used-before-summary>\n  \n[Subagent hand-back] The text below is the final report. "
           "The report follows:\n  T2 is finished.\n  \n  **What changed**: one file.\nagentId: abc123")
    assert clean_reply(raw) == "T2 is finished.\n\n**What changed**: one file."
    assert clean_reply("Plain answer") == "Plain answer"
