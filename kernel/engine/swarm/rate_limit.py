"""Subscription rate-limit detection and waiting for the swarm engine.

The harness runs an uncapped convergence loop overnight against a Claude
Pro/Max SUBSCRIPTION. Hitting the 5-hour usage limit is a NORMAL, expected
event on that plan — it is not a failure. The correct response is to sleep
until the limit resets and carry on, which is the opposite of what the shared
``prompt_claude_code_with_retry`` does (three retries, nine seconds, dead run).

Not to be confused with ``deliberation/headless/adw_modules/managed_adapter.py``
which handles HTTP 429 from the Managed Agents API — a different transport, a
different billing model, and a bounded retry budget.

Everything that touches wall-clock time here is injectable so tests never
actually sleep.
"""

from __future__ import annotations

import re
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

RateLimitSource = Literal["result", "stderr", "assistant"]

BASE_BACKOFF_S = 300
MAX_BACKOFF_S = 3600
RESET_JITTER_S = 60
DEFAULT_HEARTBEAT_S = 300

_EXCERPT_MAX = 200


def _log_event(
    event: str,
    *,
    kind: str | None = None,
    source: str | None = None,
    wait_s: float | None = None,
    reason: str | None = None,
) -> None:
    """Structured stderr line, mirroring managed_adapter's ``_log_event``."""
    parts = [f"[swarm:rate_limit] {event}"]
    if kind is not None:
        parts.append(f"kind={kind}")
    if source is not None:
        parts.append(f"source={source}")
    if wait_s is not None:
        parts.append(f"wait_s={wait_s:.1f}")
    if reason is not None:
        parts.append(f"reason={reason}")
    print(" ".join(parts), file=sys.stderr)


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------

# Phrases that mean "rate limited" on their own, with no corroboration needed.
#
# The first two entries are VERBATIM production formats, not guesses. The
# original corpus here was written from imagination, and the first real limit
# the harness ever hit said "You've hit your session limit · resets 6:20pm
# (Europe/Warsaw)" — which matched nothing below and took a whole run down as
# an "unparseable agent reply". When a new real message appears, add it here
# verbatim AND to the corpus in test_rate_limit.py.
_UNAMBIGUOUS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"hit your session limit", re.IGNORECASE),
    re.compile(r"session limit\s*[·•.\-–—]?\s*resets", re.IGNORECASE),
    re.compile(r"session limit reached", re.IGNORECASE),
    re.compile(r"claude usage limit reached", re.IGNORECASE),
    re.compile(r"usage limit reached", re.IGNORECASE),
    re.compile(r"reached your usage limit", re.IGNORECASE),  # Codex CLI
    re.compile(r"limit will reset at", re.IGNORECASE),
    re.compile(r"5[\s_-]?hour limit", re.IGNORECASE),
    re.compile(r"rate_limit_error", re.IGNORECASE),
    re.compile(r"overloaded_error", re.IGNORECASE),
)

# Bare status codes are NOT sufficient: ordinary test output says things like
# "429 items processed" and "assert 429 == 200". A numeric code only counts as
# a rate-limit signal when limit wording appears on the SAME line.
_STATUS_CODE_RE = re.compile(r"(?<!\d)(429|529)(?!\d)")
_LIMIT_WORDING_RE = re.compile(
    r"rate[\s_-]?limit|usage limit|too many requests|overloaded|"
    r"quota|retry[\s_-]?after|slow down|try again later",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RateLimitSignal:
    """Evidence that the subscription's usage limit was hit."""

    detected: bool
    reset_at: datetime | None
    raw_excerpt: str
    source: RateLimitSource


class RateLimitExit(RuntimeError):
    """Raised INSTEAD of sleeping when the run was started with ``--on-limit exit``.

    Sleeping in-process only survives if the process does. On a laptop that
    suspends, a terminal that closes or a machine that reboots, an in-process
    wait loses the whole run — so the alternative is to persist the reset time,
    exit 75 (EX_TEMPFAIL), and let an external supervisor relaunch.

    Deliberately NOT a subclass of any error the driver already handles broadly:
    being swallowed by a generic handler would turn a resumable pause into a
    permanent failure.
    """

    def __init__(
        self,
        signal: RateLimitSignal,
        reset_at: datetime | None,
        *,
        agent_name: str | None = None,
    ) -> None:
        self.signal = signal
        self.reset_at = reset_at
        self.agent_name = agent_name
        when = reset_at.isoformat() if reset_at else "unknown"
        super().__init__(
            f"subscription rate limit ({signal.source}) during "
            f"{agent_name or 'agent'} — resets at {when}: {signal.raw_excerpt}"
        )


def _excerpt(line: str) -> str:
    trimmed = line.strip()
    return trimmed[:_EXCERPT_MAX]


def _match_line(text: str) -> str | None:
    """Return the first line that constitutes a rate-limit signal, else None."""
    for line in text.splitlines():
        for pattern in _UNAMBIGUOUS_PATTERNS:
            if pattern.search(line):
                return line
        if _STATUS_CODE_RE.search(line) and _LIMIT_WORDING_RE.search(line):
            return line
    return None


def detect(
    result_text: str | None = None,
    stderr: str | None = None,
    assistant_text: str | None = None,
    *,
    now: datetime | None = None,
) -> RateLimitSignal | None:
    """Detect a subscription rate limit across the three output channels.

    Channels are checked in order — result, stderr, assistant — because the
    result message carries the most authoritative wording and is the only one
    that reliably carries a reset time.
    """
    now = now or datetime.now(timezone.utc)
    channels: tuple[tuple[RateLimitSource, str | None], ...] = (
        ("result", result_text),
        ("stderr", stderr),
        ("assistant", assistant_text),
    )
    for source, text in channels:
        if not text:
            continue
        line = _match_line(text)
        if line is None:
            continue
        # Parse against the whole channel: the reset time is often on a
        # different line from the phrase that tripped detection.
        reset_at = parse_reset_time(text, now) or parse_reset_time(line, now)
        return RateLimitSignal(
            detected=True,
            reset_at=reset_at,
            raw_excerpt=_excerpt(line),
            source=source,
        )
    return None


# ---------------------------------------------------------------------------
# Reset-time parsing
# ---------------------------------------------------------------------------

# Claude Code has emitted pipe-delimited unix seconds, e.g. "|1738012345|".
_UNIX_PIPED_RE = re.compile(r"\|(\d{10})\|")
# A bare 10-digit epoch in the 2001-2033 range. Narrow on purpose: a looser
# pattern happily matches phone numbers and pytest durations.
_UNIX_BARE_RE = re.compile(r"(?<!\d)(1\d{9})(?!\d)")

# "resets at 3pm", "resets 6:20pm", "· resets 6:20pm (Europe/Warsaw)" — the
# "at" is optional because the real production message omits it, and an IANA
# timezone may follow in parentheses.
# Codex CLI says "Try again at 3:04 PM" instead.
_RESET_CLOCK_RE = re.compile(
    r"(?:resets?|try again at)\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?"
    r"(?:\s*\(([A-Za-z_]+/[A-Za-z_]+)\))?",
    re.IGNORECASE,
)


# "try again in 2 hours 13 minutes", "try again in 45 minutes", "resets in 3h 5m".
_RESET_IN_RE = re.compile(
    r"(?:try again|resets?)\s+in\s+(?:(\d+)\s*(?:hours?|hrs?|h)\b)?[\s,]*(?:and\s+)?(?:(\d+)\s*(?:minutes?|mins?|m)\b)?",
    re.IGNORECASE,
)


def _from_unix(text: str) -> datetime | None:
    match = _UNIX_PIPED_RE.search(text) or _UNIX_BARE_RE.search(text)
    if not match:
        return None
    try:
        return datetime.fromtimestamp(int(match.group(1)), tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def parse_reset_time(text: str, now: datetime) -> datetime | None:
    """Parse a reset time out of a limit message. None when unparseable.

    Tries a unix timestamp first (unambiguous), then a wall-clock phrase like
    "resets at 3pm", which is resolved in the LOCAL timezone and rolled over to
    tomorrow when the parsed time has already passed.
    """
    if not text:
        return None

    unix = _from_unix(text)
    if unix is not None:
        return unix

    rel = _RESET_IN_RE.search(text)
    if rel and (rel.group(1) or rel.group(2)):
        base = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        return base + timedelta(hours=int(rel.group(1) or 0), minutes=int(rel.group(2) or 0))

    match = _RESET_CLOCK_RE.search(text)
    if not match:
        return None

    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = (match.group(3) or "").lower()

    if meridiem:
        if not 1 <= hour <= 12:
            return None
        if meridiem == "am":
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None

    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    # The production message names its zone — "resets 6:20pm (Europe/Warsaw)".
    # Honour it when present; a clock time is meaningless without knowing whose
    # clock, and assuming local is wrong the moment the account's zone and the
    # machine's differ.
    zone = None
    zone_name = match.group(4)
    if zone_name:
        try:
            from zoneinfo import ZoneInfo  # noqa: PLC0415

            zone = ZoneInfo(zone_name)
        except Exception:  # noqa: BLE001 - unknown zone: fall back to local
            zone = None

    local_now = now.astimezone(zone) if zone else now.astimezone()
    candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= local_now:
        candidate += timedelta(days=1)
    return candidate


# ---------------------------------------------------------------------------
# Waiting
# ---------------------------------------------------------------------------


def backoff_schedule(
    base_s: int = BASE_BACKOFF_S, cap_s: int = MAX_BACKOFF_S
) -> Iterator[int]:
    """Exponential backoff from 5 min to a 60 min cap, yielded INDEFINITELY.

    Used when the limit message carries no parseable reset time. It never
    exhausts: on a subscription, waiting longer is always right and giving up
    always throws away the run.
    """
    delay = base_s
    while True:
        yield min(delay, cap_s)
        delay = min(delay * 2, cap_s)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def sleep_until(
    target: datetime,
    *,
    sleeper: Callable[[float], None] = time.sleep,
    clock: Callable[[], datetime] = _utc_now,
    heartbeat_s: int = DEFAULT_HEARTBEAT_S,
    on_heartbeat: Callable[[float], None] | None = None,
    jitter_s: int = RESET_JITTER_S,
) -> float:
    """Sleep until ``target`` (+jitter) in heartbeat-sized chunks.

    Chunked rather than one long sleep so an unattended overnight run emits a
    liveness signal every 5 minutes instead of looking hung for hours. The
    jitter puts us just past the reset boundary rather than exactly on it.

    ``sleeper``/``clock`` are injectable so tests never really sleep. Returns
    the total number of seconds slept.
    """
    if target.tzinfo is None:
        target = target.replace(tzinfo=timezone.utc)
    deadline = target + timedelta(seconds=jitter_s)

    slept = 0.0
    while True:
        now = clock()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        remaining = (deadline - now).total_seconds()
        if remaining <= 0:
            break
        chunk = min(remaining, float(heartbeat_s))
        sleeper(chunk)
        slept += chunk
        # A clock that does not advance across a sleep would loop forever.
        # Better to return early than to wedge an unattended run.
        after = clock()
        if after.tzinfo is None:
            after = after.replace(tzinfo=timezone.utc)
        if after <= now:
            _log_event("CLOCK_STALLED", kind="rate_limit", reason="clock did not advance")
            break
        if on_heartbeat is not None:
            on_heartbeat(max((deadline - after).total_seconds(), 0.0))
    return slept


def describe_wait(signal: RateLimitSignal, until: datetime) -> str:
    """One-line human summary for logs and state."""
    return (
        f"rate limit ({signal.source}) — waiting until {until.isoformat()}: "
        f"{signal.raw_excerpt}"
    )
