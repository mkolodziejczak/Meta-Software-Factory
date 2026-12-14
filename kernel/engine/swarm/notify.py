"""Outbound notifications — Slack incoming webhook.

The only way a read-only agent reaches the outside world on purpose: `swarm notify`
posts to the webhook configured in Settings, and a scheduled recipe can deliver its
final note the same way. Everything else an agent "sends" stays in its notes.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

ENV_WEBHOOK = "SWARM_SLACK_WEBHOOK"
MAX_CHARS = 39000  # Slack rejects text blocks above ~40k


def webhook_url() -> str:
    return os.environ.get(ENV_WEBHOOK, "").strip()


def to_mrkdwn(text: str) -> str:
    """Markdown → Slack mrkdwn, the few conversions that matter for a note."""
    out = []
    for line in text.splitlines():
        m = re.match(r"^\s{0,3}#{1,6}\s+(.*)$", line)
        if m:
            out.append(f"*{m.group(1).strip()}*")
            continue
        line = re.sub(r"\*\*(.+?)\*\*", r"*\1*", line)
        line = re.sub(r"(?<![\w*])__(.+?)__", r"_\1_", line)
        line = re.sub(r"^(\s*)[-*]\s+", r"\1• ", line)
        line = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"<\2|\1>", line)
        out.append(line)
    s = "\n".join(out).strip()
    return s[: MAX_CHARS - 1] + "…" if len(s) > MAX_CHARS else s


def post_slack(text: str, *, title: str | None = None, url: str | None = None, timeout_s: float = 15.0) -> tuple[bool, str]:
    """Post one message. Returns (ok, detail). Never raises."""
    url = (url or webhook_url()).strip()
    if not url:
        return False, "Slack is not configured (Settings → Notifications → Slack webhook URL)"
    body = to_mrkdwn(text)
    if title:
        body = f"*{title.strip()}*\n{body}"
    if not body.strip():
        return False, "nothing to send"
    payload = json.dumps({"text": body, "mrkdwn": True}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310 — the user's own webhook
            status = resp.status
            reply = resp.read().decode("utf-8", errors="replace")[:200]
    except urllib.error.HTTPError as exc:
        return False, f"Slack refused ({exc.code}): {exc.read().decode('utf-8', errors='replace')[:200]}"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return False, f"could not reach Slack: {exc}"
    return (200 <= status < 300), f"{status} {reply}".strip()
