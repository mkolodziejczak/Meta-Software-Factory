"""SQLite persistence for the studio: runs, events, and nothing else.

Harness specs live on disk in the library (see ``registry.py``); run state
lives in each run directory as JSON. The database exists for the two things a
directory of files is bad at — querying events across thousands of rows for
the monitor, and listing runs without opening every state file.

WAL mode + one writer connection per process is enough: event volume is a few
hundred rows a minute per agent, not a firehose.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from swarm.events import Event

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id        TEXT PRIMARY KEY,
    harness_id    TEXT NOT NULL,
    parent_run_id TEXT,
    status        TEXT NOT NULL,
    workspace     TEXT,
    run_dir       TEXT,
    created_at    TEXT NOT NULL,
    started_at    TEXT,
    finished_at   TEXT,
    cost_usd      REAL DEFAULT 0,
    error         TEXT,
    inputs        TEXT
);
CREATE INDEX IF NOT EXISTS runs_created ON runs(created_at DESC);
CREATE INDEX IF NOT EXISTS runs_parent ON runs(parent_run_id);

CREATE TABLE IF NOT EXISTS events (
    id            TEXT PRIMARY KEY,
    run_id        TEXT NOT NULL,
    seq           INTEGER NOT NULL,
    ts            TEXT NOT NULL,
    kind          TEXT NOT NULL,
    level         TEXT NOT NULL,
    phase_id      TEXT,
    phase_path    TEXT,
    round         INTEGER,
    item          TEXT,
    agent_id      TEXT,
    agent_session TEXT,
    message       TEXT,
    data          TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS events_run_seq ON events(run_id, seq);
CREATE INDEX IF NOT EXISTS events_kind ON events(run_id, kind);

-- Chat-style history: a conversation with a standing agent or a team; each
-- agent turn is backed by a run.
CREATE TABLE IF NOT EXISTS conversations (
    conv_id     TEXT PRIMARY KEY,
    who         TEXT NOT NULL,          -- "agent:<id>" | "team:<id>"
    process_id  TEXT,
    title       TEXT,
    workspace   TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS conv_who ON conversations(who, updated_at DESC);

CREATE TABLE IF NOT EXISTS turns (
    turn_id     TEXT PRIMARY KEY,
    conv_id     TEXT NOT NULL,
    seq         INTEGER NOT NULL,
    role        TEXT NOT NULL,          -- "user" | "agent"
    text        TEXT,
    run_id      TEXT,
    status      TEXT,                   -- agent turns: pending | done | failed
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS turns_conv ON turns(conv_id, seq);

-- Questions an agent asked the person, and the answers. The run directory's
-- questions/<qid>.json stays authoritative; this is the queryable projection.
CREATE TABLE IF NOT EXISTS questions (
    qid         TEXT PRIMARY KEY,
    run_id      TEXT NOT NULL,
    phase_id    TEXT,
    asked_by    TEXT,
    kind        TEXT NOT NULL,          -- question | approval
    text        TEXT NOT NULL,
    options     TEXT,                   -- JSON array
    status      TEXT NOT NULL,          -- open | answered | expired | cancelled
    answer      TEXT,
    decision    TEXT,
    asked_at    TEXT NOT NULL,
    answered_at TEXT,
    slack_ts    TEXT
);
CREATE INDEX IF NOT EXISTS questions_status ON questions(status, asked_at DESC);
CREATE INDEX IF NOT EXISTS questions_run ON questions(run_id);

-- Everything that wants your attention, in one list.
CREATE TABLE IF NOT EXISTS inbox (
    key         TEXT PRIMARY KEY,       -- q:<qid> | run:<run_id> | sched:<recipe>:<slot>
    kind        TEXT NOT NULL,          -- question | approval | failed | delivered | schedule
    title       TEXT NOT NULL,
    body        TEXT,
    who         TEXT,                   -- the agent or team it came from
    run_id      TEXT,
    created_at  TEXT NOT NULL,
    read_at     TEXT,
    resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS inbox_created ON inbox(created_at DESC);

-- Slack threads the studio started, so a reply in one finds what it is about.
CREATE TABLE IF NOT EXISTS slack_threads (
    channel     TEXT NOT NULL,
    ts          TEXT NOT NULL,          -- the thread's parent message
    kind        TEXT NOT NULL,          -- question | run | conv
    ref         TEXT NOT NULL,          -- qid | run_id | conv_id
    created_at  TEXT NOT NULL,
    PRIMARY KEY (channel, ts)
);
CREATE INDEX IF NOT EXISTS slack_ref ON slack_threads(kind, ref);
"""


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(SCHEMA)
        # Additive migrations: columns the first schema did not have.
        have = {r["name"] for r in self._conn.execute("PRAGMA table_info(runs)").fetchall()}
        for col in ("team_id", "process_id", "title", "continues"):
            if col not in have:
                self._conn.execute(f"ALTER TABLE runs ADD COLUMN {col} TEXT")
        if "pinned" not in have:
            self._conn.execute("ALTER TABLE runs ADD COLUMN pinned INTEGER DEFAULT 0")
        self._conn.commit()

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def insert_event(self, e: Event) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO events (id, run_id, seq, ts, kind, level, phase_id, phase_path, round, item, "
                "agent_id, agent_session, message, data) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    e.id, e.run_id, e.seq, e.ts, e.kind.value, e.level, e.phase_id,
                    json.dumps(e.phase_path), e.round, e.item, e.agent_id, e.agent_session,
                    e.message, json.dumps(e.data, default=str),
                ),
            )
            self._conn.commit()

    def events(
        self,
        run_id: str,
        *,
        after_seq: int = 0,
        limit: int = 2000,
        kinds: list[str] | None = None,
        exclude_kinds: list[str] | None = None,
        agent_id: str | None = None,
        phase_id: str | None = None,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM events WHERE run_id = ? AND seq > ?"
        params: list[Any] = [run_id, after_seq]
        if kinds:
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            params += kinds
        if exclude_kinds:
            sql += f" AND kind NOT IN ({','.join('?' * len(exclude_kinds))})"
            params += exclude_kinds
        if agent_id:
            sql += " AND agent_id = ?"
            params.append(agent_id)
        if phase_id:
            sql += " AND phase_id = ?"
            params.append(phase_id)
        sql += " ORDER BY seq ASC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [_row_to_event(r) for r in rows]

    def last_seq(self, run_id: str) -> int:
        with self._lock:
            row = self._conn.execute("SELECT MAX(seq) AS m FROM events WHERE run_id = ?", (run_id,)).fetchone()
        return int(row["m"] or 0)

    def run_stats(self, run_ids: list[str]) -> dict[str, dict[str, int]]:
        """Per-run counts of the kinds the run list shows, in one query."""
        if not run_ids:
            return {}
        out: dict[str, dict[str, int]] = {}
        with self._lock:
            q = ",".join("?" * len(run_ids))
            rows = self._conn.execute(
                f"SELECT run_id, kind, COUNT(*) AS n FROM events WHERE run_id IN ({q}) "
                "AND kind IN ('agent.started','agent.tool_use','ratelimit.wait','agent.retry','phase.failed') GROUP BY run_id, kind",
                run_ids,
            ).fetchall()
            for r in rows:
                out.setdefault(r["run_id"], {})[r["kind"]] = int(r["n"])
            subs = self._conn.execute(
                f"SELECT run_id, COUNT(*) AS n FROM events WHERE run_id IN ({q}) AND kind='agent.tool_use' "
                "AND json_extract(data, '$.tool') IN ('Agent','Task') GROUP BY run_id",
                run_ids,
            ).fetchall()
            for r in subs:
                out.setdefault(r["run_id"], {})["subagents"] = int(r["n"])
            kids = self._conn.execute(
                f"SELECT parent_run_id, COUNT(*) AS n FROM runs WHERE parent_run_id IN ({q}) GROUP BY parent_run_id", run_ids
            ).fetchall()
            for r in kids:
                out.setdefault(r["parent_run_id"], {})["consults"] = int(r["n"])
        return out

    def event_counts(self, run_id: str) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT kind, COUNT(*) AS n FROM events WHERE run_id = ? GROUP BY kind", (run_id,)
            ).fetchall()
        return {r["kind"]: int(r["n"]) for r in rows}

    # ------------------------------------------------------------------
    # Runs
    # ------------------------------------------------------------------

    def upsert_run(self, s: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO runs (run_id, harness_id, parent_run_id, status, workspace, run_dir, created_at, started_at, "
                "finished_at, cost_usd, error, inputs, team_id, process_id, title, continues) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(run_id) DO UPDATE SET status=excluded.status, started_at=excluded.started_at, "
                "finished_at=excluded.finished_at, cost_usd=excluded.cost_usd, error=excluded.error, "
                "team_id=COALESCE(excluded.team_id, runs.team_id), process_id=COALESCE(excluded.process_id, runs.process_id), "
                "title=COALESCE(excluded.title, runs.title), continues=COALESCE(excluded.continues, runs.continues)",
                (
                    s["run_id"], s["harness_id"], s.get("parent_run_id"), s["status"], s.get("workspace"),
                    s.get("run_dir"), s["created_at"], s.get("started_at"), s.get("finished_at"),
                    float(s.get("total_cost_usd", 0) or 0), s.get("error"), json.dumps(s.get("inputs", {}), default=str),
                    s.get("team_id"), s.get("process_id"), s.get("title"), s.get("continues"),
                ),
            )
            self._conn.commit()

    def runs(self, *, limit: int = 100, harness_id: str | None = None, include_children: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM runs WHERE 1=1"
        params: list[Any] = []
        if harness_id:
            sql += " AND harness_id = ?"
            params.append(harness_id)
        if not include_children:
            sql += " AND parent_run_id IS NULL"
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [_row_to_run(r) for r in rows]

    def run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        return _row_to_run(row) if row else None

    def children(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM runs WHERE parent_run_id = ? ORDER BY created_at ASC", (run_id,)
            ).fetchall()
        return [_row_to_run(r) for r in rows]

    # ------------------------------------------------------------------
    # Conversations
    # ------------------------------------------------------------------

    def conversations(self, who: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        sql = "SELECT c.*, (SELECT COUNT(*) FROM turns t WHERE t.conv_id = c.conv_id) AS turn_count FROM conversations c"
        params: list[Any] = []
        if who:
            sql += " WHERE who = ?"
            params.append(who)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def threads_of(self, run_ids: list[str]) -> dict[str, dict[str, Any]]:
        """The thread each of these runs replied in: run_id -> {conv_id, who, title}."""
        if not run_ids:
            return {}
        marks = ",".join("?" * len(run_ids))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT t.run_id, c.conv_id, c.who, c.title FROM turns t JOIN conversations c ON c.conv_id = t.conv_id WHERE t.run_id IN ({marks})",
                run_ids,
            ).fetchall()
        return {r["run_id"]: {"conv_id": r["conv_id"], "who": r["who"], "title": r["title"]} for r in rows}

    def conversation(self, conv_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM conversations WHERE conv_id = ?", (conv_id,)).fetchone()
            if not row:
                return None
            turns = [dict(t) for t in self._conn.execute("SELECT * FROM turns WHERE conv_id = ? ORDER BY seq", (conv_id,)).fetchall()]
        d = dict(row)
        d["turns"] = turns
        return d

    def create_conversation(self, conv_id: str, who: str, process_id: str | None, title: str | None, workspace: str | None, now: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO conversations (conv_id, who, process_id, title, workspace, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                (conv_id, who, process_id, title, workspace, now, now),
            )
            self._conn.commit()

    def add_turn(self, turn_id: str, conv_id: str, role: str, text: str | None, run_id: str | None, status: str | None, now: str) -> int:
        with self._lock:
            seq = int(self._conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM turns WHERE conv_id = ?", (conv_id,)).fetchone()[0])
            self._conn.execute(
                "INSERT INTO turns (turn_id, conv_id, seq, role, text, run_id, status, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (turn_id, conv_id, seq, role, text, run_id, status, now),
            )
            self._conn.execute("UPDATE conversations SET updated_at = ? WHERE conv_id = ?", (now, conv_id))
            self._conn.commit()
        return seq

    def finish_turn(self, run_id: str, text: str, status: str, now: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE turns SET text = ?, status = ? WHERE run_id = ? AND role = 'agent'", (text, status, run_id))
            row = self._conn.execute("SELECT conv_id FROM turns WHERE run_id = ? AND role = 'agent'", (run_id,)).fetchone()
            if row:
                self._conn.execute("UPDATE conversations SET updated_at = ? WHERE conv_id = ?", (now, row["conv_id"]))
            self._conn.commit()

    def rename_conversation(self, conv_id: str, title: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE conversations SET title = ? WHERE conv_id = ?", (title, conv_id))
            self._conn.commit()

    def delete_conversation(self, conv_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM turns WHERE conv_id = ?", (conv_id,))
            self._conn.execute("DELETE FROM conversations WHERE conv_id = ?", (conv_id,))
            self._conn.commit()

    # ------------------------------------------------------------------
    # Questions and the inbox
    # ------------------------------------------------------------------

    def upsert_question(self, q: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """INSERT INTO questions (qid, run_id, phase_id, asked_by, kind, text, options, status,
                                          answer, decision, asked_at, answered_at, slack_ts)
                   VALUES (:qid, :run_id, :phase_id, :asked_by, :kind, :text, :options, :status,
                           :answer, :decision, :asked_at, :answered_at, :slack_ts)
                   ON CONFLICT(qid) DO UPDATE SET
                     status=excluded.status, answer=excluded.answer, decision=excluded.decision,
                     answered_at=excluded.answered_at, slack_ts=COALESCE(excluded.slack_ts, questions.slack_ts)""",
                {
                    "qid": q["id"], "run_id": q.get("run_id") or "", "phase_id": q.get("phase_id"),
                    "asked_by": q.get("asked_by"), "kind": q.get("kind", "question"), "text": q.get("text", ""),
                    "options": json.dumps(q.get("options") or []), "status": q.get("status", "open"),
                    "answer": q.get("answer") or "", "decision": q.get("decision") or "",
                    "asked_at": q.get("asked_at") or "", "answered_at": q.get("answered_at"),
                    "slack_ts": q.get("slack_ts"),
                },
            )
            self._conn.commit()

    def question(self, qid: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM questions WHERE qid = ?", (qid,)).fetchone()
        return _question_row(row) if row else None

    def questions(self, *, status: str | None = None, run_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        sql = "SELECT * FROM questions"
        where, args = [], []
        if status:
            where.append("status = ?")
            args.append(status)
        if run_id:
            where.append("run_id = ?")
            args.append(run_id)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY asked_at DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [_question_row(r) for r in rows]

    def upsert_inbox(self, item: dict[str, Any]) -> None:
        """Insert or refresh one item. An existing row keeps its read/resolved marks."""
        with self._lock:
            self._conn.execute(
                """INSERT INTO inbox (key, kind, title, body, who, run_id, created_at, read_at, resolved_at)
                   VALUES (:key, :kind, :title, :body, :who, :run_id, :created_at, NULL, :resolved_at)
                   ON CONFLICT(key) DO UPDATE SET
                     kind=excluded.kind, title=excluded.title, body=excluded.body,
                     resolved_at=COALESCE(excluded.resolved_at, inbox.resolved_at)""",
                {
                    "key": item["key"], "kind": item["kind"], "title": item["title"][:300],
                    "body": item.get("body") or "", "who": item.get("who") or "",
                    "run_id": item.get("run_id") or "", "created_at": item.get("created_at") or "",
                    "resolved_at": item.get("resolved_at"),
                },
            )
            self._conn.commit()

    def inbox(self, *, state: str = "open", limit: int = 200) -> list[dict[str, Any]]:
        sql = "SELECT * FROM inbox"
        if state == "open":
            sql += " WHERE resolved_at IS NULL"
        elif state == "unread":
            sql += " WHERE read_at IS NULL"
        sql += " ORDER BY created_at DESC LIMIT ?"
        with self._lock:
            rows = self._conn.execute(sql, (limit,)).fetchall()
        return [dict(r) for r in rows]

    def inbox_counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT
                     SUM(CASE WHEN read_at IS NULL THEN 1 ELSE 0 END) AS unread,
                     SUM(CASE WHEN resolved_at IS NULL AND kind IN ('question','approval') THEN 1 ELSE 0 END) AS needs_you
                   FROM inbox"""
            ).fetchone()
        return {"unread": int(rows["unread"] or 0), "needs_you": int(rows["needs_you"] or 0)}

    def mark_inbox(self, key: str, *, read: str | None = None, resolved: str | None = None) -> None:
        with self._lock:
            if read is not None:
                self._conn.execute("UPDATE inbox SET read_at = COALESCE(read_at, ?) WHERE key = ?", (read, key))
            if resolved is not None:
                self._conn.execute(
                    "UPDATE inbox SET resolved_at = ?, read_at = COALESCE(read_at, ?) WHERE key = ?",
                    (resolved, resolved, key),
                )
            self._conn.commit()

    def mark_inbox_all_read(self, now: str) -> int:
        with self._lock:
            cur = self._conn.execute("UPDATE inbox SET read_at = ? WHERE read_at IS NULL", (now,))
            self._conn.commit()
            return cur.rowcount

    def set_pinned(self, run_id: str, pinned: bool) -> None:
        with self._lock:
            self._conn.execute("UPDATE runs SET pinned = ? WHERE run_id = ?", (1 if pinned else 0, run_id))
            self._conn.commit()

    def continuations(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM runs WHERE continues = ? ORDER BY created_at ASC", (run_id,)).fetchall()
        return [_row_to_run(r) for r in rows]

    # ------------------------------------------------------------------
    # Slack threads
    # ------------------------------------------------------------------

    def map_slack(self, channel: str, ts: str, kind: str, ref: str, now: str) -> None:
        with self._lock:
            self._conn.execute(
                """INSERT INTO slack_threads (channel, ts, kind, ref, created_at) VALUES (?,?,?,?,?)
                   ON CONFLICT(channel, ts) DO UPDATE SET kind=excluded.kind, ref=excluded.ref""",
                (channel, ts, kind, ref, now),
            )
            self._conn.commit()

    def slack_thread(self, channel: str, ts: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM slack_threads WHERE channel = ? AND ts = ?", (channel, ts)).fetchone()
        return dict(row) if row else None

    def slack_for(self, kind: str, ref: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM slack_threads WHERE kind = ? AND ref = ? ORDER BY created_at DESC, ts ASC LIMIT 1", (kind, ref)).fetchone()
        return dict(row) if row else None

    def conversation_for_run(self, run_id: str) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT conv_id FROM turns WHERE run_id = ? AND role = 'agent'", (run_id,)).fetchone()
        return row["conv_id"] if row else None

    def delete_run(self, run_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM events WHERE run_id = ?", (run_id,))
            self._conn.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))
            # Its questions go with it: nothing left in the Inbox asking about a run that is gone.
            self._conn.execute("DELETE FROM questions WHERE run_id = ?", (run_id,))
            self._conn.execute("DELETE FROM inbox WHERE run_id = ?", (run_id,))
            self._conn.commit()


def _question_row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["id"] = d["qid"]
    try:
        d["options"] = json.loads(d.get("options") or "[]")
    except (TypeError, ValueError):
        d["options"] = []
    return d


def _row_to_event(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["phase_path"] = json.loads(d.get("phase_path") or "[]")
    d["data"] = json.loads(d.get("data") or "{}")
    return d


def _row_to_run(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["inputs"] = json.loads(d.get("inputs") or "{}")
    return d
