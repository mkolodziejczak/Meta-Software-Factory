"""The shared agent library — agents that exist independently of any harness.

    agents/
      assistant/
        agent.yaml      id, home, instructions, provider, mcp…
        mcp.json        (optional) MCP servers this agent gets
        memory/         (optional) seed memory copied to `home` on first run

A shared agent has a HOME: a folder that is its workspace whenever it runs —
its memory, its summaries, its data. Harness teams reference it by id instead
of redefining it, and talk to it through channels: ``consult`` (it answers,
never acts) or ``delegate`` (it may act within its remit). Both are served by
``swarm ask`` / ``swarm tell``, which run a session of the agent in its home.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator

from swarm.spec import _check_id
from swarm.state import replace_retrying

AGENT_FILENAME = "agent.yaml"


def default_root() -> Path:
    env = os.getenv("SWARM_AGENTS")
    if env:
        return Path(env)
    from swarm import factory  # noqa: PLC0415

    return factory.root() / "agents"


class SharedAgent(BaseModel):
    id: str
    label: str | None = None
    description: str = Field(default="", description="One line the referencing lead reads: what this agent knows and does")
    home: str = Field(description="Its workspace whenever it runs: memory, summaries, data. ~ is expanded")
    instructions: str = ""
    provider: str | None = None
    model: str | None = None
    tools: list[str] | None = None
    # "bypass" = the CLI may use any tool without asking. "default" = ONLY the tools
    # listed above are allowed and everything else is refused — the way to make an
    # agent read-only towards the world (list Read/Glob/Grep/WebSearch/WebFetch, its
    # MCP servers, `Bash(swarm *)`, and Write/Edit for its own home).
    permission_mode: str | None = Field(default=None, pattern="^(bypass|accept_edits|default|plan)$")
    mcp_config: str | None = Field(default=None, description="MCP servers file, relative to the agent dir")
    settings: str | None = None
    rules: list[str] = Field(default_factory=list)
    # What a `delegate` channel may ask it to do. Shown to the delegating lead so
    # it does not ask for things outside the remit.
    remit: str = ""
    # Extra priming in prose — what to check or re-read at the start of every
    # session beyond the automatic memory + journal digest ("look at today's
    # calendar first", "re-read the open threads list").
    prime: str = ""
    # How much of the home's memory and journal to put in front of the agent.
    prime_memory_chars: int = 12000
    prime_journal_entries: int = 8
    color: str | None = None
    icon: str | None = None

    @field_validator("id")
    @classmethod
    def _id_shape(cls, v: str) -> str:
        return _check_id(v, "agent id")

    @property
    def display(self) -> str:
        return self.label or self.id

    def home_path(self) -> Path:
        return Path(os.path.expandvars(os.path.expanduser(self.home)))


class AgentLibrary:
    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root) if root else default_root()
        self.root.mkdir(parents=True, exist_ok=True)

    def dir_for(self, agent_id: str) -> Path:
        return self.root / agent_id

    def list(self) -> list[SharedAgent]:
        out: list[SharedAgent] = []
        for child in sorted(self.root.iterdir()):
            p = child / AGENT_FILENAME
            if p.exists():
                try:
                    out.append(SharedAgent.model_validate(yaml.safe_load(p.read_text(encoding="utf-8")) or {}))
                except Exception:  # noqa: BLE001 — one broken agent must not hide the rest
                    continue
        return out

    def get(self, agent_id: str) -> SharedAgent | None:
        p = self.dir_for(agent_id) / AGENT_FILENAME
        if not p.exists():
            return None
        return SharedAgent.model_validate(yaml.safe_load(p.read_text(encoding="utf-8")) or {})

    def save(self, agent: SharedAgent) -> SharedAgent:
        d = self.dir_for(agent.id)
        d.mkdir(parents=True, exist_ok=True)
        data = agent.model_dump(mode="json", exclude_none=True)
        tmp = d / (AGENT_FILENAME + ".tmp")
        tmp.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")
        replace_retrying(tmp, d / AGENT_FILENAME)  # Windows: a reader holding the file makes a bare replace fail
        return agent

    def delete(self, agent_id: str) -> None:
        d = self.dir_for(agent_id)
        if d.exists():
            shutil.rmtree(d)

    def ensure_home(self, agent: SharedAgent) -> Path:
        """Create the home on first use; seed it from the agent dir's memory/ if present."""
        home = agent.home_path()
        first = not home.exists()
        home.mkdir(parents=True, exist_ok=True)
        seed = self.dir_for(agent.id) / "memory"
        if first and seed.is_dir():
            shutil.copytree(seed, home / "memory", dirs_exist_ok=True)
        (home / "memory").mkdir(exist_ok=True)
        return home

    def mcp_path(self, agent: SharedAgent) -> str | None:
        if not agent.mcp_config:
            return None
        return str((self.dir_for(agent.id) / agent.mcp_config).resolve())


# ---------------------------------------------------------------------------
# Continuity: prime at session start, journal at session end
# ---------------------------------------------------------------------------

JOURNAL = "journal.jsonl"
SESSIONS_DIR = "sessions"


def journal_entries(home: Path, last: int | None = None) -> list[dict[str, Any]]:
    p = home / JOURNAL
    if not p.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out[-last:] if last else out


def journal_append(home: Path, entry: dict[str, Any]) -> None:
    """Called by the engine when a session of this agent ends. The agent's own
    notes are welcome; this is the record that exists even when it wrote none."""
    home.mkdir(parents=True, exist_ok=True)
    with open(home / JOURNAL, "a", encoding="utf-8", newline="") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def save_session_note(home: Path, run_id: str, text: str) -> Path:
    d = home / SESSIONS_DIR
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{run_id}.md"
    p.write_text(text, encoding="utf-8")
    return p


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rstrip() + f"\n… (clipped, {len(text) - limit} more chars — read the file)"


def prime_digest(agent: SharedAgent, home: Path) -> str:
    """Everything a session should know before it starts: the memory files,
    the journal of past sessions, and the agent's own priming instructions.

    Assembled by the engine, not the agent, so a session never starts blind —
    even one whose predecessor forgot to write anything down.
    """
    return prime_home(home, prime=agent.prime, memory_chars=agent.prime_memory_chars, journal_n=agent.prime_journal_entries)


def prime_team_digest(team_id: str, home: Path) -> str:
    """The same digest for a team's home, read by the team's lead."""
    return prime_home(home, team=team_id)


def prime_home(home: Path, *, prime: str = "", memory_chars: int = 12000, journal_n: int = 8, team: str | None = None) -> str:
    if team:
        parts: list[str] = [
            f"## The {team} team's memory and its past runs (primed by the engine)",
            f"This team keeps a home at `{home}`, read right now. Its `memory/` is what the team knows across runs; "
            f"every run is journaled automatically in `{JOURNAL}` with its final note in `{SESSIONS_DIR}/<run>.md`. "
            "Every session that runs part of this team's work reads it — the lead, and a sub-team lead running a step; "
            "brief the roles you hand work to with what concerns them.",
        ]
    else:
        parts = [
            "## Your memory and your past sessions (primed by the engine)",
            f"Your home is `{home}`. Everything below is read from it right now; the files are yours to update. "
            f"Durable facts go in `memory/`; every session is journaled automatically in `{JOURNAL}` with its full note in `{SESSIONS_DIR}/<run>.md`.",
        ]
    if prime.strip():
        parts.append("### Before anything else\n" + prime.strip())

    mem_dir = home / "memory"
    budget = max(memory_chars, 1000)
    used = 0
    if mem_dir.is_dir():
        files = sorted(p for p in mem_dir.rglob("*") if p.is_file() and p.suffix.lower() in (".md", ".txt", ".json", ".yaml", ".yml"))
        # Small files first so one big dump cannot crowd out profile.md; each
        # file gets a fair share of the budget, no file more than 6k.
        files.sort(key=lambda p: p.stat().st_size)
        if files:
            parts.append("### memory/")
            per_file = min(6000, max(budget // max(len(files), 1), 1000))
            for f in files:
                if used >= budget:
                    parts.append(f"- `{f.relative_to(home)}` (not shown — memory budget reached; read it if relevant)")
                    continue
                try:
                    body = f.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if not body.strip():
                    continue
                room = budget - used
                clipped = _clip(body, min(room, per_file))
                used += len(clipped)
                parts.append(f"#### `{f.relative_to(home)}`\n{clipped}")

    entries = journal_entries(home, last=journal_n)
    if entries:
        noun = "run" if team else "session"
        whose = "the team's" if team else "your"
        parts.append(f"### Journal — {whose} last {len(entries)} {noun}{'s' if len(entries) != 1 else ''} (newest last)")
        for e in entries:
            when = str(e.get("ts", ""))[:16].replace("T", " ")
            kind = e.get("kind", "task")
            status = e.get("status", "")
            task = str(e.get("task", "")).strip().splitlines()[0][:140] if e.get("task") else "(no task text)"
            summary = _clip(str(e.get("summary", "")), 700)
            who = (e.get("for") or {}).get("who")
            for_whom = f" · for {who}" if who and kind in ("consult", "delegate") else ""
            parts.append(f"- **{when}** · {kind}{for_whom} · {status} · `{e.get('run_id', '')}`\n  Task: {task}\n  Outcome: {summary or '(no note)'}")
        parts.append(f"Older {noun}s are in `{JOURNAL}`; full notes in `{SESSIONS_DIR}/`.")
    else:
        parts.append("### Journal\n" + ("This is the team's first recorded run." if team else "This is your first recorded session in this home."))

    summaries = sorted((home / "summaries").glob("*.md")) if (home / "summaries").is_dir() else []
    if summaries:
        latest = summaries[-1]
        try:
            parts.append(f"### Latest summary you wrote — `{latest.relative_to(home)}`\n{_clip(latest.read_text(encoding='utf-8', errors='replace'), 3000)}")
        except OSError:
            pass
    if team:
        parts.append(
            f"### Keeping continuity\nBefore you finish: update `{home / 'memory'}` with what the next run of this team should know "
            "(decisions, conventions, open items, what worked); the journal entry for this run is written for you. "
            "Do not paste the whole journal back into memory."
        )
    else:
        parts.append(
            "### Keeping continuity\nBefore you finish: update `memory/` with anything durable you learned (facts, preferences, decisions, "
            "commitments); the journal entry for this session is written for you. Do not paste the whole journal back into memory."
        )
    return "\n\n".join(parts)


def resolve_ref(ref: str) -> SharedAgent | None:
    """Look a referenced agent up in the default library. Used at compile time."""
    try:
        return AgentLibrary().get(ref)
    except Exception:  # noqa: BLE001
        return None


def describe_for_channel(agent: SharedAgent, kind: str) -> str:
    """The sentence a referencing role gets about how to reach this agent."""
    who = f"**{agent.id}**" + (f" ({agent.label})" if agent.label and agent.label != agent.id else "")
    what = f" — {agent.description}" if agent.description else ""
    if kind == "delegate":
        remit = f" Its remit: {agent.remit.strip()}" if agent.remit.strip() else ""
        return (
            f"You may delegate to {who}{what}. It is an external agent with its own memory and tools. "
            f"Ask it a question with `swarm ask {agent.id} \"<question>\"` (it answers, does not act) or hand it a task with "
            f"`swarm tell {agent.id} \"<task>\"` (it may act — create, send, change things — within its remit).{remit} "
            "Run these in your shell; the reply is printed. Quote what it said when you rely on it."
        )
    return (
        f"You may consult {who}{what}. It is an external agent with its own memory and tools. "
        f"Ask with `swarm ask {agent.id} \"<question>\"` in your shell; the reply is printed. It ANSWERS ONLY — it will "
        "not act on your behalf, and you must not ask it to. Quote what it said when you rely on it."
    )


def consult_rules(kind: str) -> list[str]:
    if kind == "delegate":
        return [
            "You have been handed a TASK by another agent. Act within your remit and report exactly what you did and what you did not.",
            "Read your memory first; update it afterwards with anything worth remembering.",
        ]
    return [
        "You are being CONSULTED: answer the question from your memory and your tools. Do NOT change, create, send or delete anything.",
        "If a good answer would require an action, describe the action and stop — do not take it.",
        "Read your memory first. You may note the question in your memory; change nothing else.",
        "If only the person can answer, ask them with `swarm ask user` — that is allowed: the question reaches them through the asker's run, and you continue with their answer.",
        "Answer plainly and completely; the asker is another agent that will quote you.",
    ]


def to_dict(agent: SharedAgent) -> dict[str, Any]:
    return agent.model_dump(mode="json")
