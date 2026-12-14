"""One agent invocation on ANY provider, resilient to subscription limits, live.

Port of Builder-Harness's ``harness_agent.execute``, generalised over the
provider contract. The behaviour a plain retry helper gets wrong for an
overnight run on a subscription is preserved: hitting a usage limit is a WAIT,
not a failure, and it never consumes a retry attempt.

Every normalised ``StreamMessage`` becomes an ``Event`` as it arrives — text,
tool calls, tool results, cost — and is also handed to ``on_stream`` so the
runner can feed the task board (subagent spawns, todo lists) without this
module knowing what a board is.
"""

from __future__ import annotations

import re

import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from swarm.events import Event, EventBus, EventKind
from swarm.providers.base import (
    AgentRequest,
    AgentResponse,
    CliProvider,
    RetryCode,
    StreamMessage,
    Usage,
    brief,
)
from swarm.rate_limit import (
    RateLimitExit,
    RateLimitSignal,
    backoff_schedule,
    describe_wait,
    detect,
    sleep_until,
)
from swarm.spec import BillingPolicy

RETRYABLE: frozenset[RetryCode] = frozenset(
    {RetryCode.CLI_ERROR, RetryCode.TIMEOUT_ERROR, RetryCode.EXECUTION_ERROR, RetryCode.ERROR_DURING_EXECUTION}
)


class APIKeyBillingError(Exception):
    """The environment would bill per token where the policy forbids it."""


def enforce_billing(policy: BillingPolicy, providers: list[CliProvider], *, env_file: str | Path | None = None) -> None:
    """Refuse to start a run that would bill per token when the policy forbids it.

    ``load_dotenv()`` runs BEFORE the key check — the reverse order checks an
    environment that has not read ``.env`` yet, so a key sitting there passes
    the guard and is then honoured by the CLI. Each provider names the variables
    that mean "API billing" for it (``ANTHROPIC_API_KEY``, ``OPENAI_API_KEY``…).
    """
    load_dotenv(env_file) if env_file is not None else load_dotenv()
    if not policy.subscription_only or policy.allow_api_key:
        return
    offenders = sorted({name for p in providers for name in p.api_key_env if os.environ.get(name)})
    if offenders:
        raise APIKeyBillingError(
            f"{', '.join(offenders)} set in the environment. This harness is subscription-only: with "
            "the key present the run would bill per token. Remove it from .env and the shell, or set "
            "billing.allow_api_key on the harness deliberately."
        )


@dataclass
class AgentContext:
    run_id: str
    harness_id: str
    agent_id: str
    phase_id: str
    phase_path: list[str] = field(default_factory=list)
    round: int | None = None
    item: str | None = None
    parent_run_id: str | None = None
    provider_id: str = "claude"


@dataclass
class AgentResult:
    output: str
    success: bool
    session_id: str | None = None
    retry_code: RetryCode = RetryCode.NONE
    attempts: int = 1
    rate_limit_waits: int = 0
    waited_s: float = 0.0
    usage: Usage = field(default_factory=Usage)
    duration_s: float = 0.0
    transcript: str = ""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _tail(path: str, max_chars: int = 4000) -> str | None:
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return text[-max_chars:] if text else None


_LIMITISH = re.compile(r"rate[\s_-]?limit|quota|\b429\b|too many requests|premium request|usage limit|try again (?:at|in)", re.IGNORECASE)


def _report_unrecognised_limit(response: AgentResponse, emit: Any) -> None:
    """A failure that reads like a usage limit but matched no known message: say so with the text,
    so the wording can be added (rate_limit.py) and the next one waits instead of failing."""
    text = "\n".join(x for x in (response.output, response.stderr) if x)
    m = _LIMITISH.search(text)
    if m:
        start = max(0, m.start() - 160)
        emit(EventKind.LOG, f"this failure may be a usage limit the engine does not recognise yet: {text[start:start + 400]!r}",
             level="warn", unrecognised_limit=True)


def _signal_for(response: AgentResponse, transcript: str) -> RateLimitSignal | None:
    signal = detect(response.output, response.stderr, _tail(transcript))
    if signal is None and response.retry_code == RetryCode.RATE_LIMIT:
        return RateLimitSignal(detected=True, reset_at=None, raw_excerpt=(response.output or "")[:200], source="result")
    return signal


def tool_summary(name: str, inp: Any) -> str:
    """The one argument a human wants to see next to a tool name."""
    if not isinstance(inp, dict):
        return brief(inp, 120) if inp else ""
    for key in ("command", "file_path", "path", "pattern", "url", "query", "description", "arg"):
        if inp.get(key):
            return brief(str(inp[key]), 120)
    return ""


def execute_agent(
    request: AgentRequest,
    ctx: AgentContext,
    bus: EventBus,
    *,
    provider: CliProvider,
    on_limit: str = "wait",
    max_retries: int = 3,
    retry_delays: tuple[int, ...] = (5, 15, 45),
    heartbeat_s: float = 20.0,
    cancel: threading.Event | None = None,
    on_wait_state: Callable[[str | None], None] | None = None,
    on_stream: Callable[[StreamMessage], None] | None = None,
    on_heartbeat: Callable[[], None] | None = None,
    sleeper: Callable[[float], None] = time.sleep,
    clock: Callable[[], datetime] = _utc_now,
) -> AgentResult:
    base: dict[str, Any] = dict(
        run_id=ctx.run_id, harness_id=ctx.harness_id, agent_id=ctx.agent_id, phase_id=ctx.phase_id,
        phase_path=list(ctx.phase_path), round=ctx.round, item=ctx.item, parent_run_id=ctx.parent_run_id,
    )

    def emit(kind: EventKind, message: str = "", level: str = "info", **data: Any) -> None:
        bus.emit(Event(kind=kind, message=message, level=level, data={"provider": ctx.provider_id, **data}, **base))

    last_activity = {"t": time.monotonic(), "what": "starting"}
    session_usage = Usage()

    def on_message(m: StreamMessage) -> None:
        if m.session_id and not base.get("agent_session"):
            base["agent_session"] = m.session_id
        if m.kind == "text":
            last_activity.update(t=time.monotonic(), what=brief(m.text, 120))
            emit(EventKind.AGENT_MESSAGE, brief(m.text, 2000), text=m.text)
        elif m.kind == "thinking":
            emit(EventKind.AGENT_MESSAGE, brief(m.text, 500), level="debug", thinking=True, text=m.text[:8000])
        elif m.kind == "tool_use":
            summary = tool_summary(m.tool or "?", m.input)
            last_activity.update(t=time.monotonic(), what=f"{m.tool} {summary}")
            emit(EventKind.AGENT_TOOL_USE, f"{m.tool} {summary}", tool=m.tool, tool_use_id=m.tool_id, input=m.input)
        elif m.kind == "tool_result":
            emit(
                EventKind.AGENT_TOOL_RESULT, brief(m.output, 200), level="warn" if m.is_error else "debug",
                tool=m.tool, tool_use_id=m.tool_id, is_error=m.is_error, output=brief(m.output, 4000),
            )
        elif m.kind == "result" or (m.kind == "system" and m.usage):
            if m.usage:
                session_usage.add(m.usage)
                u = m.usage
                emit(
                    EventKind.COST_SAMPLE,
                    f"{u.input_tokens + u.cache_read_tokens + u.cache_creation_tokens} in / {u.output_tokens} out / ${u.cost_usd:.2f}",
                    input_tokens=u.input_tokens, output_tokens=u.output_tokens, cache_read_tokens=u.cache_read_tokens,
                    cache_creation_tokens=u.cache_creation_tokens, cost_usd=u.cost_usd, turns=u.turns, duration_ms=u.duration_ms,
                )
        if on_stream is not None:
            on_stream(m)

    hb_stop = threading.Event()
    started_at = time.monotonic()

    def heartbeat() -> None:
        while not hb_stop.wait(heartbeat_s):
            emit(
                EventKind.AGENT_HEARTBEAT, last_activity["what"], level="debug",
                elapsed_s=round(time.monotonic() - started_at, 1), idle_s=round(time.monotonic() - last_activity["t"], 1),
            )
            if on_heartbeat is not None:
                try:
                    on_heartbeat()
                except Exception:  # noqa: BLE001
                    pass

    emit(
        EventKind.AGENT_STARTED, f"{provider.label} · {request.model}", model=request.model, timeout_s=request.timeout_s,
        working_dir=request.working_dir, transcript=request.output_file, prompt_chars=len(request.prompt),
        resume=request.resume_session,
    )
    threading.Thread(target=heartbeat, daemon=True).start()

    backoff: Any = None
    attempts = 0
    waits = 0
    waited_s = 0.0
    response: AgentResponse | None = None
    try:
        notices = provider.notices(request) if hasattr(provider, "notices") else []
    except Exception:  # noqa: BLE001
        notices = []
    for n in notices:
        emit(EventKind.LOG, n, level="warn", notice=True)
    try:
        while True:
            attempts += 1
            response = provider.run(request, on_message=on_message, cancel=cancel)
            if response.retry_code == RetryCode.CANCELLED:
                break

            signal = _signal_for(response, request.output_file)
            if signal is not None:
                waits += 1
                attempts -= 1  # a limit is not an attempt
                target = signal.reset_at
                if target is None:
                    backoff = backoff or backoff_schedule()
                    target = clock() + timedelta(seconds=next(backoff))
                emit(EventKind.RATE_LIMIT_WAIT, describe_wait(signal, target), level="warn", reset_at=target.isoformat(), source=signal.source, excerpt=signal.raw_excerpt)
                if on_wait_state is not None:
                    on_wait_state(target.isoformat())
                if on_limit == "exit":
                    emit(EventKind.RATE_LIMIT_EXIT, "exiting for supervisor relaunch", level="warn", reset_at=target.isoformat())
                    raise RateLimitExit(signal, target, agent_name=ctx.agent_id)
                try:
                    waited_s += sleep_until(
                        target, sleeper=sleeper, clock=clock,
                        on_heartbeat=lambda remaining: emit(EventKind.AGENT_HEARTBEAT, f"rate-limit wait, {remaining / 60:.0f} min remaining", level="debug", waiting=True, remaining_s=remaining),
                    )
                finally:
                    if on_wait_state is not None:
                        on_wait_state(None)
                emit(EventKind.RATE_LIMIT_RESUMED, f"waited {waited_s:.0f}s", waited_s=waited_s)
                continue

            if not response.success:
                _report_unrecognised_limit(response, emit)
            if response.success or response.retry_code == RetryCode.NONE:
                break
            if response.retry_code in RETRYABLE and attempts < max_retries:
                delay = retry_delays[min(attempts - 1, len(retry_delays) - 1)]
                emit(EventKind.AGENT_RETRY, f"{response.retry_code.value}: {response.output}", level="warn", attempt=attempts, delay_s=delay, reason=response.output)
                sleeper(float(delay))
                continue
            break
    finally:
        hb_stop.set()

    assert response is not None
    usage = response.usage if (response.usage.input_tokens or response.usage.output_tokens or response.usage.cost_usd or response.usage.premium_requests) else session_usage
    result = AgentResult(
        output=response.output, success=response.success, session_id=response.session_id or base.get("agent_session"),
        retry_code=response.retry_code, attempts=max(attempts, 1), rate_limit_waits=waits, waited_s=waited_s,
        usage=usage, duration_s=response.duration_s, transcript=request.output_file,
    )
    if result.success:
        emit(EventKind.AGENT_FINISHED, brief(result.output, 300), duration_s=round(result.duration_s, 1), attempts=result.attempts, rate_limit_waits=waits, cost_usd=result.usage.cost_usd, premium_requests=result.usage.premium_requests, output=brief(result.output, 4000))
    else:
        emit(EventKind.AGENT_FAILED, brief(result.output, 300), level="error", retry_code=result.retry_code.value, duration_s=round(result.duration_s, 1), attempts=result.attempts, output=brief(result.output, 4000))
    return result
