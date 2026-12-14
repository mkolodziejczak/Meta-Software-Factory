"""Connector credentials for standing agents, and which agents use them.

One file — ``engine/.env`` — loaded by the studio at startup and by ``swarm login``.
The variables reach an agent's MCP servers through ``${VAR}`` references in
``agents/<id>/mcp.json``: every coding agent's session is given exactly the variables its
servers reference (``providers/mcp.py``), and nothing else. Which agents need a variable
is read from those files, so a server of your own can use any variable name.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"

# Variables the studio knows how to describe: (variable, what it unlocks, optional).
# Anything else an agent's mcp.json references is listed too, without a description.
KNOWN: list[tuple[str, str, bool]] = [
    ("SWARM_SLACK_WEBHOOK", "Slack: recipe results and `swarm notify` land here (Settings can override)", True),
    ("GOOGLE_OAUTH_CLIENT_ID", "Google Workspace OAuth client", False),
    ("GOOGLE_OAUTH_CLIENT_SECRET", "Google Workspace OAuth client secret", False),
    ("USER_GOOGLE_EMAIL", "the Google account the agents read", False),
    ("GITHUB_PERSONAL_ACCESS_TOKEN", "GitHub fine-grained token, read-only", False),
    ("SLACK_MCP_XOXP_TOKEN", "Slack reading (optional)", True),
    ("SWARM_WEB_SEARCH_KEY", "Web search for Copilot CLI and Pi, which have none of their own (Brave or Tavily key)", True),
    ("SWARM_WEB_SEARCH_PROVIDER", "brave (default) or tavily", True),
    ("SLACK_APP_TOKEN", "Slack two-way: app-level token (xapp-…) for Socket Mode", True),
    ("SLACK_BOT_TOKEN", "Slack two-way: bot token (xoxb-…); posts as the bot so replies find their thread", True),
    ("SLACK_CHANNEL", "Slack two-way: the channel id the studio posts to", True),
    ("SLACK_ALLOWED_USERS", "Slack two-way: user ids whose replies are acted on (comma-separated)", True),
]
_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def load() -> Path | None:
    """Load engine/.env into the environment (existing variables win). Returns the path if it exists."""
    if ENV_FILE.exists():
        load_dotenv(ENV_FILE, override=False)
        return ENV_FILE
    return None


def referenced(agents_root: str | Path | None = None) -> dict[str, list[str]]:
    """variable → the standing agents whose mcp.json references it."""
    from swarm.agents_lib import AgentLibrary

    lib = AgentLibrary(agents_root)
    out: dict[str, list[str]] = {}
    for a in lib.list():
        mcp = lib.mcp_path(a)
        if not mcp or not Path(mcp).exists():
            continue
        for name in sorted(set(_VAR.findall(Path(mcp).read_text(encoding="utf-8", errors="replace")))):
            out.setdefault(name, []).append(a.id)
    return out


def status(agents_root: str | Path | None = None) -> list[dict[str, object]]:
    refs = referenced(agents_root)
    rows = [(name, about, optional) for name, about, optional in KNOWN]
    rows += [(name, "", False) for name in sorted(refs) if name not in {k for k, _, _ in KNOWN}]
    return [
        {
            "name": name, "about": about, "optional": optional,
            "agents": ["studio"] if name.startswith(("SWARM_SLACK", "SLACK_APP", "SLACK_BOT", "SLACK_CHANNEL", "SLACK_ALLOWED")) else refs.get(name, []),
            "set": bool(os.environ.get(name, "").strip()),
        }
        for name, about, optional in rows
    ]
