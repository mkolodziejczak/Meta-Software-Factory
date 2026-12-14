

def test_codex_and_relative_reset_wording():
    """Codex CLI's own messages (from its binary, 0.163.0) and the 'try again in …' form."""
    from datetime import datetime, timezone

    from swarm.rate_limit import detect, parse_reset_time

    now = datetime(2026, 10, 19, 14, 0, tzinfo=timezone.utc)
    assert detect("Usage limit reached. You've reached your usage limit. Increase your limits to continue using codex.", "", "")
    assert not detect("You're out of credits. Add credits to continue using Codex.", "", "")  # billing: not a wait
    assert parse_reset_time("Try again in 2 hours 13 minutes.", now) == datetime(2026, 10, 19, 16, 13, tzinfo=timezone.utc)
    assert parse_reset_time("try again in 45 minutes", now) == datetime(2026, 10, 19, 14, 45, tzinfo=timezone.utc)
    at = parse_reset_time("Try again at 3:04 PM.", now)
    assert at is not None and (at.hour, at.minute) == (15, 4) and at > now


def test_a_limit_like_failure_that_is_not_recognised_is_reported_with_its_text():
    from swarm.agent_runner import _report_unrecognised_limit
    from swarm.providers.base import AgentResponse

    seen: list[tuple] = []
    emit = lambda kind, msg, **kw: seen.append((msg, kw))  # noqa: E731
    _report_unrecognised_limit(AgentResponse(output="Copilot CLI error: You have used all your premium requests this month", success=False), emit)
    assert seen and "premium requests this month" in seen[0][0] and seen[0][1]["unrecognised_limit"]
    seen.clear()
    _report_unrecognised_limit(AgentResponse(output="Copilot CLI error: file not found", success=False), emit)
    assert seen == []
