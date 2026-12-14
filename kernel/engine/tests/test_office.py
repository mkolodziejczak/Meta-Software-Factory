"""Slack delivery, cron schedules and read-only standing agents."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from swarm import notify, schedule
from swarm.agents_lib import AgentLibrary, SharedAgent
from swarm.org import TeamLibrary, compose
from swarm.playbook import shell_is_swarm_only
from swarm.recipes import RecipeLibrary, RecipeSpec

ROOT = Path(__file__).resolve().parent / "fixtures" / "library"


# ---------------------------------------------------------------- notify

def test_markdown_becomes_mrkdwn():
    md = "# Morning\n\n**Today**: two meetings\n- [doc](https://x.y/z)\n- second"
    out = notify.to_mrkdwn(md)
    assert out.splitlines()[0] == "*Morning*"
    assert "*Today*: two meetings" in out
    assert "• <https://x.y/z|doc>" in out and "• second" in out


def test_post_slack_refuses_without_webhook(monkeypatch):
    monkeypatch.delenv(notify.ENV_WEBHOOK, raising=False)
    ok, detail = notify.post_slack("hello")
    assert not ok and "not configured" in detail


def test_post_slack_posts_json(monkeypatch):
    sent = {}

    class Resp:
        status = 200

        def read(self):
            return b"ok"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout):
        sent["url"] = req.full_url
        sent["body"] = json.loads(req.data.decode("utf-8"))
        return Resp()

    monkeypatch.setattr(notify.urllib.request, "urlopen", fake_urlopen)
    ok, detail = notify.post_slack("**hi**", title="Briefing", url="https://hooks.slack.com/services/T/B/x")
    assert ok and detail.startswith("200")
    assert sent["url"].startswith("https://hooks.slack.com/") and sent["body"]["text"] == "*Briefing*\n*hi*"


# ---------------------------------------------------------------- schedule

def test_cron_next_and_describe():
    assert schedule.valid("0 7 * * 1-5") and not schedule.valid("every morning")
    assert schedule.describe("0 7 * * 1-5") == "weekdays at 07:00"
    assert schedule.describe("30 9 * * 2") == "Tuesdays at 09:30"
    # Monday 2026-09-14 06:00 Warsaw → next 07:00 the same day (05:00 UTC in CEST)
    after = datetime(2026, 9, 14, 4, 0, tzinfo=timezone.utc)
    nxt = schedule.next_fire("0 7 * * 1-5", after, "Europe/Warsaw")
    assert nxt == datetime(2026, 9, 14, 5, 0, tzinfo=timezone.utc)


def test_due_fires_once_per_slot_and_skips_stale_ones():
    tz = "Europe/Warsaw"
    scheds = {"brief": "0 7 * * 1-5", "weekly": "0 9 * * 2"}
    # Monday 07:03 Warsaw
    now = datetime(2026, 9, 14, 5, 3, tzinfo=timezone.utc)
    d = schedule.due(scheds, {}, now, tz)
    assert [x.id for x in d] == ["brief"]  # weekly's last slot (last Tuesday) is older than the grace
    fired = {"brief": d[0].at.isoformat()}
    assert schedule.due(scheds, fired, now + timedelta(minutes=5), tz) == []  # same slot, already honoured
    # next day 07:00 → fires again
    assert [x.id for x in schedule.due(scheds, fired, now + timedelta(days=1), tz)] == ["brief"]
    # a slot missed by more than the grace is not replayed
    late = datetime(2026, 9, 14, 14, 0, tzinfo=timezone.utc)  # 16:00 Warsaw
    assert schedule.due(scheds, {}, late, tz) == []


# ---------------------------------------------------------------- read-only agents

def test_permission_mode_flows_from_agent_to_lead_session(tmp_path, monkeypatch):
    lib = AgentLibrary(tmp_path / "agents")
    lib.save(SharedAgent(id="reader", home=str(tmp_path / "home"), permission_mode="default", tools=["Read", "Glob", "mcp__gmail", "Bash(swarm:*)"]))
    monkeypatch.setattr("swarm.agents_lib.default_root", lambda: tmp_path / "agents")
    from swarm.org import agent_team

    spec = compose(agent_team(lib.get("reader")), None)
    lead = spec.agents["lead"]
    assert lead.permission_mode == "default"
    assert "mcp__gmail" in lead.allowed_tools and "Bash(swarm:*)" in lead.allowed_tools


def test_recipe_schedule_fields_round_trip(tmp_path):
    lib = RecipeLibrary(tmp_path)
    lib.save(RecipeSpec(id="r", name="R", agent_id="assistant", task="go", schedule="0 7 * * 1-5", deliver="slack"))
    r = lib.get("r")
    assert r.schedule == "0 7 * * 1-5" and r.deliver == "slack" and r.schedule_enabled


# ---------------------------------------------------------------- a read-only team

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_a_read_only_lead_makes_the_whole_run_swarm_only():
    """A subagent runs in the lead's session, so the lead's allowlist is everyone's."""
    spec = compose(TeamLibrary(FIXTURES / "teams").get("watchers"), None)
    assert spec.agents["lead"].permission_mode == "default"
    assert shell_is_swarm_only(spec.playbook)
    for rid, a in spec.agents.items():
        shell = [t for t in (a.allowed_tools or []) if t.startswith("Bash")]
        assert shell == ["Bash(swarm:*)"], (rid, shell)
        assert "## Your shell" in (a.instructions or ""), rid
        assert "refused before it starts" in (a.instructions or ""), rid
    # A team led by an ordinary role is untouched: general shell, no note.
    other = compose(TeamLibrary(ROOT / "teams").get("product_org"), None)
    assert not shell_is_swarm_only(other.playbook)
    assert all("## Your shell" not in (a.instructions or "") for a in other.agents.values())
    assert all("Bash" in (a.allowed_tools or []) for a in other.agents.values())


def test_the_board_protocol_does_not_ask_for_a_shell_append():
    from swarm.board import BOARD_PROTOCOL

    assert "file-writing tool" in BOARD_PROTOCOL and "append only" in BOARD_PROTOCOL
