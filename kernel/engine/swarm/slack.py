"""Slack, both ways — Socket Mode in, the bot's Web API out.

Slack cannot reach a studio on 127.0.0.1, so the studio opens an outbound
websocket instead (Socket Mode): no tunnel and no public URL. Inbound messages
are routed by the thread they are in:

    a question's thread        → the reply is the answer (approvals: approve / reject / revise: …)
    a delivered note's thread  → the next turn of a thread with that run's agent or team
    a studio thread's thread   → the next turn of that thread
    a DM or an @mention        → a new thread with the agent it names, or the default agent

Everything here is a no-op without the tokens, so a webhook-only setup is unchanged.

    SLACK_APP_TOKEN       xapp-…  app-level token, scope connections:write (Socket Mode)
    SLACK_BOT_TOKEN       xoxb-…  bot token: chat:write, reactions:write, channels:history,
                                  groups:history, im:history, app_mentions:read
    SLACK_CHANNEL         the channel id the studio posts to (C0123…), or a member id (U…) for DMs
    SLACK_ALLOWED_USERS   comma-separated user ids whose messages are acted on (U0123…);
                          inbound stays off until it is set, so nobody else in a shared
                          workspace can answer or approve for you
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import urllib.error
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable

ENV_APP = "SLACK_APP_TOKEN"
ENV_BOT = "SLACK_BOT_TOKEN"
ENV_CHANNEL = "SLACK_CHANNEL"
ENV_USERS = "SLACK_ALLOWED_USERS"
ENV_API = "SLACK_API_URL"  # tests point this at a fake


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def bot_ready() -> bool:
    """Can the studio post as the bot (and so learn each message's ts)?"""
    return bool(_env(ENV_BOT) and _env(ENV_CHANNEL))


def allowed_users() -> set[str]:
    return {u.strip() for u in _env(ENV_USERS).split(",") if u.strip()}


def inbound_ready() -> bool:
    return bool(_env(ENV_APP) and _env(ENV_BOT) and allowed_users())


def missing_for_inbound() -> list[str]:
    return [n for n in (ENV_APP, ENV_BOT, ENV_CHANNEL, ENV_USERS) if not _env(n)]


# --------------------------------------------------------------------------- Web API


def api(method: str, token: str | None = None, timeout_s: float = 15.0, **params: Any) -> dict[str, Any]:
    """POST one Slack Web API method. Returns Slack's JSON (``ok`` false on any failure)."""
    base = (_env(ENV_API) or "https://slack.com/api").rstrip("/")
    token = token or _env(ENV_BOT)
    req = urllib.request.Request(
        f"{base}/{method}", data=json.dumps(params).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310 — Slack, or the test fake
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": f"http {exc.code}"}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


PART_LIMIT = 3500  # Slack splits longer messages itself and reports only the last part's ts


def split_for_slack(body: str, limit: int = PART_LIMIT) -> list[str]:
    """A long message → parts that Slack will not split further, broken at paragraphs, else at
    lines, else hard."""
    parts: list[str] = []
    rest = body
    while len(rest) > limit:
        cut = rest.rfind("\n\n", 0, limit)
        if cut < limit // 2:
            cut = rest.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        parts.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip("\n")
    if rest.strip() or not parts:
        parts.append(rest)
    return parts


def post_parts(text: str, *, title: str | None = None, thread_ts: str | None = None, channel: str | None = None) -> tuple[bool, str, list[str], str | None]:
    """Post as the bot, in as many messages as it takes. Returns (ok, detail, every part's ts, channel).

    A reply can come under any of the parts, so callers route each ts. The channel is the one
    Slack reports back, which is where replies will come from: posting to a member id (U…)
    lands in the bot's DM with them (D…)."""
    from swarm.notify import to_mrkdwn

    body = to_mrkdwn(text)
    if title:
        body = f"*{title.strip()}*\n{body}"
    where = channel or _env(ENV_CHANNEL)
    stamps: list[str] = []
    for part in split_for_slack(body):
        params: dict[str, Any] = {"channel": where, "text": part, "mrkdwn": True}
        if thread_ts:
            params["thread_ts"] = thread_ts
        r = api("chat.postMessage", **params)
        if not r.get("ok"):
            return False, f"Slack refused: {r.get('error', 'unknown error')}", stamps, where if stamps else None
        where = str(r.get("channel") or where)
        if r.get("ts"):
            stamps.append(str(r["ts"]))
    return True, "posted", stamps, where or None


def post(text: str, *, title: str | None = None, thread_ts: str | None = None, channel: str | None = None) -> tuple[bool, str, str | None, str | None]:
    """Post as the bot. Returns (ok, detail, ts of the first part, channel)."""
    ok, detail, stamps, where = post_parts(text, title=title, thread_ts=thread_ts, channel=channel)
    return ok, detail, (stamps[0] if stamps else None), where


def react(channel: str, ts: str, name: str = "eyes") -> None:
    api("reactions.add", channel=channel, timestamp=ts, name=name)


_bot_user: dict[str, str] = {}


def bot_user_id() -> str:
    if "id" not in _bot_user:
        r = api("auth.test")
        _bot_user["id"] = str(r.get("user_id") or "") if r.get("ok") else ""
    return _bot_user["id"]


# --------------------------------------------------------------------------- routing


@dataclass
class Inbound:
    """One human message the studio should act on."""

    channel: str
    ts: str
    thread_ts: str | None
    user: str
    text: str
    direct: bool  # a DM, or the bot was @mentioned


MENTION = re.compile(r"<@[A-Z0-9_]+(?:\|[^>]*)?>")


def parse(event: dict[str, Any], *, bot_user: str = "", allowed: set[str] | None = None) -> Inbound | None:
    """A Slack event → an Inbound, or None if it is not ours to act on.

    Ignored: other bots (and our own posts, or we would loop), edits and deletions,
    anyone not on the allowed list, empty text."""
    if event.get("type") not in ("message", "app_mention"):
        return None
    if event.get("bot_id") or event.get("subtype"):
        return None
    user = str(event.get("user") or "")
    if not user or user == bot_user:
        return None
    if allowed is not None and user not in allowed:
        return None
    raw = str(event.get("text") or "")
    direct = event.get("type") == "app_mention" or event.get("channel_type") == "im" or bool(bot_user and f"<@{bot_user}>" in raw)
    text = MENTION.sub("", raw).strip()
    if not text:
        return None
    thread = event.get("thread_ts")
    return Inbound(channel=str(event.get("channel") or ""), ts=str(event.get("ts") or ""),
                   thread_ts=str(thread) if thread and thread != event.get("ts") else None, user=user, text=text, direct=direct)


DECISION = re.compile(r"^\s*(approve|approved|yes|reject|rejected|no|revise)\b[\s:,-]*(.*)$", re.IGNORECASE | re.DOTALL)


def decision_of(text: str) -> tuple[str, str]:
    """An approval reply → (decision, note). "revise: use the staging bucket" → ("revise", "use…")."""
    m = DECISION.match(text)
    if not m:
        return "", text.strip()
    word = m.group(1).lower()
    d = "approve" if word in ("approve", "approved", "yes") else "reject" if word in ("reject", "rejected", "no") else "revise"
    return d, m.group(2).strip()


# The directory shows ids as `code`, so a copied id may keep its backticks (or bold stars).
AGENT_PREFIX = re.compile(r"^\s*[`*]*@?([a-z][a-z0-9_]{1,63})[`*]*\s*[:,]\s*[`*]*\s*(.+)$", re.DOTALL | re.IGNORECASE)
HELP_WORDS = {"help", "?", "who", "list", "agents", "teams"}


def addressed_agent(text: str, known: set[str]) -> tuple[str | None, str]:
    """ "example_assistant: when am I free?" → ("example_assistant", "when am I free?") when that agent
    exists. Ids are lowercase; "Assistant: …" finds `assistant` too."""
    m = AGENT_PREFIX.match(text)
    if m and m.group(1).lower() in known:
        return m.group(1).lower(), m.group(2).strip()
    return None, text


def asks_for_help(text: str) -> bool:
    """A DM that only says "help" (or "who", "list"…) wants the directory, not an agent."""
    return text.strip().strip(".!").lower() in HELP_WORDS


def directory(agents: dict[str, str], teams: dict[str, str]) -> str:
    """Who can be messaged, by id and name: the reply to "help" and to a message naming no one."""
    def block(title: str, items: dict[str, str]) -> str:
        if not items:
            return f"*{title}:* none yet"
        return f"*{title}:*\n" + "\n".join(f"• `{i}` ({name})" if name and name != i else f"• `{i}`" for i, name in sorted(items.items()))
    example = next(iter(sorted(agents) or sorted(teams)), "my_agent")
    return (f"{block('Agents', agents)}\n{block('Teams', teams)}\n\nStart a message with one of these ids, "
            f"e.g. `{example}: …`, or set a default agent in Settings.")


# --------------------------------------------------------------------------- Socket Mode


@dataclass
class SocketClient:
    """Holds one Socket Mode connection open, acks every envelope, hands events on.

    ``handler`` runs in a worker thread so a slow launch never delays an ack
    (Slack retries anything not acked within three seconds)."""

    handler: Callable[[dict[str, Any]], None]
    app_token: str = ""
    max_backoff_s: float = 60.0
    _stop: threading.Event = field(default_factory=threading.Event)
    _seen: OrderedDict[str, None] = field(default_factory=OrderedDict)
    connected: bool = False
    last_error: str = ""

    def stop(self) -> None:
        self._stop.set()

    def _dedupe(self, key: str) -> bool:
        """True the first time a message is seen (Slack redelivers on retries)."""
        if key in self._seen:
            return False
        self._seen[key] = None
        while len(self._seen) > 2000:
            self._seen.popitem(last=False)
        return True

    async def _open_url(self) -> str:
        r = await asyncio.to_thread(api, "apps.connections.open", self.app_token or _env(ENV_APP))
        if not r.get("ok") or not r.get("url"):
            raise ConnectionError(f"apps.connections.open: {r.get('error', 'no url')}")
        return str(r["url"])

    async def run(self) -> None:
        from websockets.asyncio.client import connect

        backoff = 1.0
        while not self._stop.is_set():
            try:
                url = await self._open_url()
                async with connect(url, open_timeout=15, ping_interval=30) as ws:
                    self.connected, self.last_error, backoff = True, "", 1.0
                    async for raw in ws:
                        if self._stop.is_set():
                            break
                        msg = json.loads(raw)
                        if msg.get("envelope_id"):
                            await ws.send(json.dumps({"envelope_id": msg["envelope_id"]}))
                        if msg.get("type") == "disconnect":
                            break  # Slack is rotating the connection; open a new one
                        if msg.get("type") == "events_api":
                            ev = (msg.get("payload") or {}).get("event") or {}
                            key = f"{ev.get('channel')}:{ev.get('ts')}"  # a mention arrives as message AND app_mention
                            if self._dedupe(key):
                                threading.Thread(target=self._safe_handle, args=(ev,), daemon=True).start()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — log, back off, reconnect
                self.last_error = f"{type(exc).__name__}: {exc}"
            finally:
                self.connected = False
            if self._stop.is_set():
                break
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, self.max_backoff_s)

    def _safe_handle(self, ev: dict[str, Any]) -> None:
        try:
            self.handler(ev)
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"handler: {type(exc).__name__}: {exc}"
