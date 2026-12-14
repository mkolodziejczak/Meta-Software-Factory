"""Swarm Studio server — harness library CRUD, run scheduling, live events.

    GET    /api/harnesses                 library listing with validation problems
    GET    /api/harnesses/{id}            full spec + files
    PUT    /api/harnesses/{id}            save spec (validated, problems returned)
    POST   /api/harnesses                 create (blank or from template)
    POST   /api/harnesses/{id}/duplicate
    DELETE /api/harnesses/{id}
    GET    /api/harnesses/{id}/files/{path}   read a brief / gate
    PUT    /api/harnesses/{id}/files/{path}   write it
    POST   /api/harnesses/{id}/validate   dry-run validate a spec body without saving

    GET    /api/runs                      recent runs (+ children flag)
    POST   /api/runs                      launch {harness_id, workspace, inputs}
    GET    /api/runs/{id}                 state + spec snapshot + children
    POST   /api/runs/{id}/cancel
    POST   /api/runs/{id}/resume
    DELETE /api/runs/{id}
    GET    /api/runs/{id}/events?after=N&kinds=a,b&agent=..&phase=..
    GET    /api/runs/{id}/transcript/{agent_label}   raw JSONL of one agent session
    GET    /api/runs/{id}/artifact?path=...          read an artifact file
    WS     /ws/runs/{id}                  live events (after backfill from ?after=)
    WS     /ws/swarm                      every event from every run — the fleet view

    GET    /api/system                    concurrency, active runs, claude version
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import traceback
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from server import settings as settings_mod
from server.db import Database
from swarm.board import BoardSnapshot
from swarm.events import Event, EventBus, JsonlFileSink
from swarm.providers import list_providers, load_custom
from swarm.rate_limit import RateLimitExit
from swarm.registry import Library, RegistryError, load_spec
from swarm.runner import Runner, create_run, prepare_inputs
from swarm.spec import HarnessSpec
from swarm.state import RunState, utc_now
from swarm import factory as factory_mod
from swarm import modules as modules_mod

from swarm import factory as _factory  # noqa: E402

ROOT = _factory.root()
LIBRARY_DIR = Path(os.getenv("SWARM_LIBRARY", ROOT / "harnesses"))
RUNS_DIR = Path(os.getenv("SWARM_RUNS", ROOT / "runs"))
DB_PATH = Path(os.getenv("SWARM_DB", RUNS_DIR / "swarm.db"))
STUDIO_DIST = Path(os.getenv("SWARM_STUDIO_DIST", ROOT / "studio" / "dist"))
SETTINGS_PATH = Path(os.getenv("SWARM_SETTINGS", RUNS_DIR / "settings.json"))
FACTORY = factory_mod.config()
if not SETTINGS_PATH.exists() and FACTORY.settings:
    # A factory's first start: the defaults it was generated with become its settings.
    try:
        settings_mod.save(SETTINGS_PATH, settings_mod.Settings.model_validate(FACTORY.settings))
    except Exception as _exc:  # noqa: BLE001
        print(f"factory settings ignored: {_exc}", file=sys.stderr)
settings = settings_mod.load(SETTINGS_PATH)
SCHEDULES_PATH = RUNS_DIR / "schedules.json"


from swarm import connectors as connectors_mod  # noqa: E402

connectors_mod.load()


def _apply_settings_env() -> None:
    # Agents reach Slack through `swarm notify`, which reads the webhook from the environment
    # the runner hands every session. Settings win; engine/.env is the fallback.
    if settings.slack_webhook_url.strip():
        os.environ["SWARM_SLACK_WEBHOOK"] = settings.slack_webhook_url.strip()
    # The studio's coding agent, read by every run (and by `swarm` inside a session).
    from swarm import coding_agent  # noqa: PLC0415

    for name, value in ((coding_agent.ENV_PROVIDER, settings.default_provider), (coding_agent.ENV_MODEL, settings.default_model)):
        if value.strip():
            os.environ[name] = value.strip()
        else:
            os.environ.pop(name, None)


_apply_settings_env()
MAX_CONCURRENT_RUNS = int(os.getenv("SWARM_MAX_RUNS", str(settings.max_concurrent_runs)))

app = FastAPI(title=FACTORY.name, version="0.1.0")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)

library = Library(LIBRARY_DIR)
db = Database(DB_PATH)
bus = EventBus()


# ---------------------------------------------------------------------------
# Live fan-out: engine threads → asyncio websockets
# ---------------------------------------------------------------------------


class LiveHub:
    """Bridges the synchronous EventBus onto asyncio queues per subscriber.

    ``emit`` happens on an engine thread; websockets live on the event loop.
    ``loop.call_soon_threadsafe`` is the only safe crossing.
    """

    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self._subs: dict[str, set[asyncio.Queue[str]]] = defaultdict(set)  # run_id or "*"
        self._lock = threading.Lock()

    def on_event(self, e: Event) -> None:
        if self.loop is None:
            return
        payload = e.to_json()
        with self._lock:
            targets = list(self._subs.get(e.run_id, ())) + list(self._subs.get("*", ()))
            # A child run's events also flow to anyone watching the parent.
            if e.parent_run_id:
                targets += list(self._subs.get(e.parent_run_id, ()))
        for q in targets:
            self.loop.call_soon_threadsafe(_offer, q, payload)

    def subscribe(self, key: str) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=5000)
        with self._lock:
            self._subs[key].add(q)
        return q

    def unsubscribe(self, key: str, q: asyncio.Queue[str]) -> None:
        with self._lock:
            self._subs[key].discard(q)


def _offer(q: asyncio.Queue[str], payload: str) -> None:
    try:
        q.put_nowait(payload)
    except asyncio.QueueFull:
        pass  # a slow viewer drops frames; the DB backfill catches it up


hub = LiveHub()
bus.subscribe(db.insert_event)
bus.subscribe(hub.on_event)
MODULES = modules_mod.load()
bus.subscribe(MODULES.emit)


def _on_question_event(e: Event) -> None:
    """Mirror a question into the database and the Inbox, and push it to Slack.

    The run directory's file stays authoritative; this is what makes the question
    answerable from the studio or the phone.
    """
    if e.kind not in ("question.asked", "question.answered", "question.closed"):
        return
    q = (e.data or {}).get("question")
    if not isinstance(q, dict) or not q.get("id"):
        return
    try:
        q = {**q, "run_id": q.get("run_id") or e.run_id}
        # A resumed runner announces the run's questions again; only a question
        # this studio has never seen is new — one Inbox card, one Slack post.
        is_new = db.question(q["id"]) is None
        db.upsert_question(q)
        if q.get("status", "open") != "open":
            db.mark_inbox(f"q:{q['id']}", resolved=utc_now())
        if e.kind != "question.asked" or not is_new or q.get("status", "open") != "open":
            return
        row = db.run(q["run_id"]) or {}
        who = q.get("asked_by") or "an agent"
        title = f"{who} asks: {q['text'][:160]}"
        db.upsert_inbox({
            "key": f"q:{q['id']}", "kind": q.get("kind", "question"), "title": title,
            "body": q.get("text", ""), "who": row.get("team_id") or q.get("asked_by"),
            "run_id": q["run_id"], "created_at": q.get("asked_at") or utc_now(),
        })
        from swarm import slack as slack_mod  # noqa: PLC0415

        opts = q.get("options") or []
        body = q.get("text", "")
        if opts:
            body += "\n\n" + "\n".join(f"- {o}" for o in opts)
        studio = f"{os.environ.get('SWARM_SERVER_URL', 'http://127.0.0.1:8710')}/inbox"
        if slack_mod.inbound_ready():
            how = "*approve*, *reject* or *revise: <what to change>*" if q.get("kind") == "approval" else "your answer"
            body += f"\n\n_Reply in this thread with {how}, or answer in the studio: {studio}_"
        else:
            body += f"\n\n_Answer in the studio: {studio}_"
        ok, detail, stamps, channel = _slack_out(body, title=("Approval needed" if q.get("kind") == "approval" else f"{who} has a question"))
        if ok and stamps and channel:
            _map_slack_parts(channel, stamps, "question", q["id"])
            db.upsert_question({**q, "slack_ts": stamps[0]})
        if not ok:
            _note(q["run_id"], row.get("harness_id") or "", f"question not pushed to Slack: {detail}", level="warn")
    except Exception as exc:  # noqa: BLE001 — a sink must never break a run
        print(f"question hook failed: {exc}", file=sys.stderr)


bus.subscribe(_on_question_event)


def _note(run_id: str, harness_id: str, message: str, *, level: str = "info", **data: Any) -> None:
    """A log line on a run from the studio itself — numbered like the run's own events.

    Written straight to the database it would carry seq 0, which the monitor and
    the events API (``after=0``) never show.
    """
    bus.seed_sequence(run_id, db.last_seq(run_id))
    bus.emit(Event(kind="log", run_id=run_id, harness_id=harness_id, level=level, message=message, data=data))


# ---------------------------------------------------------------------------
# Scheduler: many concurrent runs, capped
# ---------------------------------------------------------------------------


class Scheduler:
    def __init__(self, max_workers: int) -> None:
        self.pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="swarm-run")
        self.max_workers = max_workers
        self.active: dict[str, threading.Event] = {}  # run_id -> cancel flag
        self.queued: list[str] = []
        self._lock = threading.Lock()

    def launch(self, state: RunState, spec: HarnessSpec, harness_dir: Path, *, on_limit: str | None = None, on_done: Any | None = None) -> None:
        cancel = threading.Event()
        with self._lock:
            self.active[state.run_id] = cancel
            self.queued.append(state.run_id)
        db.upsert_run(state.model_dump(mode="json"))

        def work() -> None:
            with self._lock:
                if state.run_id in self.queued:
                    self.queued.remove(state.run_id)
            file_sink = JsonlFileSink(str(Path(state.run_dir) / "events.jsonl"))
            unsub = bus.subscribe(lambda e: file_sink(e) if e.run_id == state.run_id or e.parent_run_id == state.run_id else None)
            try:
                if cancel.is_set():
                    state.finish("cancelled")
                    return
                runner = Runner(spec, harness_dir, state, bus, library=library, cancel=cancel, on_limit=on_limit)
                runner.run()
            except RateLimitExit:
                pass  # state already says waiting_rate_limit; resumable
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc()
                if state.status not in ("failed", "cancelled", "completed"):
                    try:
                        state.finish("failed", error=f"{type(exc).__name__}: {exc}")
                    except Exception:  # noqa: BLE001 — never leave the failure invisible
                        state.status, state.error = "failed", f"{type(exc).__name__}: {exc}"
            finally:
                unsub()
                db.upsert_run(state.model_dump(mode="json"))
                with self._lock:
                    if self.active.get(state.run_id) is cancel:
                        self.active.pop(state.run_id, None)
                try:
                    _after_run(state)
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
                if on_done is not None:
                    try:
                        on_done(state)
                    except Exception:  # noqa: BLE001
                        pass

        self.pool.submit(work)

    def cancel(self, run_id: str) -> bool:
        with self._lock:
            flag = self.active.get(run_id)
        if flag is None:
            return False
        flag.set()
        return True

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "max_concurrent": self.max_workers,
                "active": [r for r in self.active if r not in self.queued],
                "queued": list(self.queued),
            }


scheduler = Scheduler(MAX_CONCURRENT_RUNS)


# ---------------------------------------------------------------------------
# Periodic state sync: run state lives in JSON on disk; mirror cost/status to DB
# ---------------------------------------------------------------------------


def run_cleanup() -> dict[str, Any]:
    """Remove runs past retention (directory + rows). Pinned and live runs stay."""
    if not settings.cleanup_enabled:
        return {"removed": 0, "skipped": "disabled"}
    rows = db.runs(limit=100000, include_children=True)
    active = set(scheduler.snapshot()["active"]) | set(scheduler.snapshot()["queued"])
    expired = [r for r in settings_mod.select_expired(rows, settings) if r["run_id"] not in active]
    # Never remove a run that a still-kept run continues from or that has kept children.
    kept = {r["run_id"] for r in rows} - {r["run_id"] for r in expired}
    protected = {r.get("continues") for r in rows if r["run_id"] in kept and r.get("continues")} | {r.get("parent_run_id") for r in rows if r["run_id"] in kept and r.get("parent_run_id")}
    removed = 0
    for r in expired:
        if r["run_id"] in protected:
            continue
        settings_mod.remove_run_files(r.get("run_dir"))
        db.delete_run(r["run_id"])
        removed += 1
    return {"removed": removed, "checked": len(rows)}


async def _sync_loop() -> None:
    tick = 0
    while True:
        await asyncio.sleep(5)
        tick += 1
        for run_id in list(scheduler.active):
            try:
                st = RunState.load(RUNS_DIR / run_id)
                db.upsert_run(st.model_dump(mode="json"))
            except Exception:  # noqa: BLE001
                continue
        if tick % 12 == 0:  # every minute
            try:
                if factory_mod.has("schedules"):
                    fire_due_recipes()
            except Exception:  # noqa: BLE001
                pass
            try:
                expire_questions()
            except Exception:  # noqa: BLE001
                pass
            try:
                if factory_mod.has("backlog"):
                    backlog_due_lines()
            except Exception:  # noqa: BLE001
                pass
        if tick % 720 == 0:  # hourly
            try:
                run_cleanup()
            except Exception:  # noqa: BLE001
                pass


@app.on_event("shutdown")
def _shutdown() -> None:
    # Agent sessions do not outlive the studio: stop each one with everything it started.
    # Their runs stay as they are and are picked up again when the studio starts.
    from swarm.providers import procs  # noqa: PLC0415

    stopped = procs.stop_all()
    if stopped:
        print(f"stopped {stopped} agent session(s) still running", file=sys.stderr)


@app.on_event("startup")
async def _startup() -> None:
    hub.loop = asyncio.get_running_loop()
    load_custom(LIBRARY_DIR)
    asyncio.create_task(_sync_loop())
    try:
        if factory_mod.has("slack"):
            _start_slack()
    except Exception as exc:  # noqa: BLE001
        print(f"Slack Socket Mode not started: {exc}", file=sys.stderr)
    for m in MODULES.all():
        for fn in m.startup:
            try:
                res = fn()
                if asyncio.iscoroutine(res):
                    asyncio.create_task(res)
            except Exception:  # noqa: BLE001
                MODULES.errors[m.id] = traceback.format_exc(limit=3)
    try:
        run_cleanup()
    except Exception:  # noqa: BLE001
        pass
    # Runs that were "running" when the server last died are stale.
    for r in db.runs(limit=500, include_children=True):
        if r["status"] in ("running", "pending") and r["run_id"] not in scheduler.active:
            try:
                st = RunState.load(r["run_dir"])
                if st.status in ("running", "pending"):
                    st.update(status="failed", error="server restarted mid-run; resume to continue")
                    db.upsert_run(st.model_dump(mode="json"))
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------------------
# Harnesses
# ---------------------------------------------------------------------------


def _entry_json(e) -> dict[str, Any]:
    return {
        "id": e.id,
        "dir": str(e.dir),
        "spec": e.spec.model_dump(mode="json"),
        "problems": e.problems,
        "files": library.list_files(e.id) if (e.dir / "harness.yaml").exists() else [],
    }


@app.get("/api/harnesses")
def list_harnesses() -> list[dict[str, Any]]:
    out = []
    for e in library.list():
        out.append(
            {
                "id": e.id,
                "name": e.spec.name,
                "description": e.spec.description,
                "icon": e.spec.icon,
                "color": e.spec.color,
                "tags": e.spec.tags,
                "kind": "playbook" if e.spec.is_playbook else "pipeline",
                "lead_ref": (e.spec.playbook.role("lead").ref if e.spec.playbook and e.spec.playbook.role("lead") else None),
                "external_roles": [r.id for r in (e.spec.playbook.roles if e.spec.playbook else []) if r.external],
                "steps": len(e.spec.playbook.steps) if e.spec.playbook else 0,
                "roles": len(e.spec.playbook.roles) if e.spec.playbook else 0,
                "phases": len(e.spec.phases),
                "agents": len(e.spec.agents),
                "problems": e.problems,
                "runs": len(db.runs(limit=1000, harness_id=e.id)),
            }
        )
    return out


@app.get("/api/harnesses/{harness_id}")
def get_harness(harness_id: str) -> dict[str, Any]:
    try:
        return _entry_json(library.get(harness_id))
    except RegistryError as exc:
        raise HTTPException(404, str(exc)) from exc


class CreateHarness(BaseModel):
    id: str
    name: str
    description: str = ""
    template: str | None = None  # duplicate an existing harness


@app.post("/api/harnesses")
def create_harness(body: CreateHarness) -> dict[str, Any]:
    if library.dir_for(body.id).exists():
        raise HTTPException(409, f"harness {body.id!r} already exists")
    if body.template:
        e = library.duplicate(body.template, body.id, body.name)
        spec = e.spec.model_copy(update={"description": body.description or e.spec.description})
        library.save(spec)
        return _entry_json(library.get(body.id))
    spec = HarnessSpec(id=body.id, name=body.name, description=body.description)
    return _entry_json(library.save(spec))


@app.put("/api/harnesses/{harness_id}")
def save_harness(harness_id: str, spec: dict[str, Any]) -> dict[str, Any]:
    try:
        parsed = HarnessSpec.model_validate(spec)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, str(exc)) from exc
    if parsed.id != harness_id:
        raise HTTPException(400, "spec id does not match URL")
    return _entry_json(library.save(parsed))


@app.post("/api/harnesses/{harness_id}/validate")
def validate_harness(harness_id: str, spec: dict[str, Any]) -> dict[str, Any]:
    try:
        parsed = HarnessSpec.model_validate(spec)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "problems": [str(exc)]}
    problems = parsed.validate_graph()
    d = library.dir_for(harness_id)
    for a in parsed.agents.values():
        if a.brief and not (d / a.brief).exists():
            problems.append(f"agent {a.id}: brief file {a.brief} does not exist yet")
        if not a.brief and not (a.instructions or "").strip():
            problems.append(f"role {a.id}: has no instructions")
    for p, path in parsed.walk():
        run = getattr(p, "run", None)
        if run and not (d / run).exists():
            problems.append(f"{'/'.join([*path, p.id])}: gate script {run} does not exist yet")
    return {"ok": not problems, "problems": problems}


class Duplicate(BaseModel):
    new_id: str
    new_name: str | None = None


@app.post("/api/harnesses/{harness_id}/duplicate")
def duplicate_harness(harness_id: str, body: Duplicate) -> dict[str, Any]:
    try:
        return _entry_json(library.duplicate(harness_id, body.new_id, body.new_name))
    except RegistryError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.delete("/api/harnesses/{harness_id}")
def delete_harness(harness_id: str) -> dict[str, str]:
    library.delete(harness_id)
    return {"ok": "deleted"}


@app.get("/api/harnesses/{harness_id}/files/{path:path}", response_class=PlainTextResponse)
def read_file(harness_id: str, path: str) -> str:
    try:
        return library.read_file(harness_id, path)
    except (RegistryError, OSError) as exc:
        raise HTTPException(404, str(exc)) from exc


class FileBody(BaseModel):
    content: str


@app.put("/api/harnesses/{harness_id}/files/{path:path}")
def write_file(harness_id: str, path: str, body: FileBody) -> dict[str, str]:
    try:
        library.write_file(harness_id, path, body.content)
    except RegistryError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": "saved"}


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


class LaunchRun(BaseModel):
    # Either a team (× optional process) — the studio's way — or a harness id
    # for pipelines and the CLI.
    team_id: str | None = None
    agent_id: str | None = None  # a standing agent leading its own run
    process_id: str | None = None
    harness_id: str | None = None
    workspace: str = ""
    inputs: dict[str, Any] = {}
    on_limit: str | None = None
    run_id: str | None = None
    title: str | None = None
    continues: str | None = None
    # "branch": work on its own git branch/worktree; "none": in place; None: the factory's default
    # (branch when the factory has the `branches` feature).
    isolation: str | None = None


def _is_chat(row: dict[str, Any]) -> bool:
    """A reply in a thread, or an editor assistant's turn: a run that belongs to a conversation."""
    return str(row.get("run_id", "")).startswith("CHAT-") or bool((row.get("inputs") or {}).get("_chat"))


def _is_assist(row: dict[str, Any]) -> bool:
    """An editor assistant's turn: it lives in its editor, not in Runs."""
    return bool((row.get("inputs") or {}).get("_assist"))


@app.get("/api/runs")
def list_runs(limit: int = 100, harness_id: str | None = None, children: bool = False, chat: bool = False) -> list[dict[str, Any]]:
    """Runs, thread replies among them (marked with their thread); the editors' assistant only with chat=true."""
    rows = db.runs(limit=limit, harness_id=harness_id, include_children=children)
    if not chat:
        rows = [r for r in rows if not _is_assist(r)]
    threads = db.threads_of([r["run_id"] for r in rows if _is_chat(r)])
    sched = scheduler.snapshot()
    stats = db.run_stats([r["run_id"] for r in rows])
    for r in rows:
        r["thread"] = threads.get(r["run_id"])
        r["live"] = r["run_id"] in sched["active"]
        r["queued"] = r["run_id"] in sched["queued"]
        s = stats.get(r["run_id"], {})
        board_path = Path(r["run_dir"] or "") / "board.json"
        tasks_total = tasks_done = 0
        if board_path.exists():
            try:
                snap = BoardSnapshot.model_validate_json(board_path.read_text(encoding="utf-8"))
                tasks_total = len(snap.tasks)
                tasks_done = sum(1 for t in snap.tasks if t.status == "done")
            except Exception:  # noqa: BLE001
                pass
        r["stats"] = {
            "agent_sessions": s.get("agent.started", 0),
            "tool_calls": s.get("agent.tool_use", 0),
            "subagents": s.get("subagents", 0),
            "consults": s.get("consults", 0),
            "rate_limit_waits": s.get("ratelimit.wait", 0),
            "retries": s.get("agent.retry", 0),
            "tasks_total": tasks_total,
            "tasks_done": tasks_done,
            "phases_failed": s.get("phase.failed", 0),
        }
    return rows


@app.get("/api/runs/summary")
def runs_summary() -> dict[str, Any]:
    rows = [r for r in db.runs(limit=2000, include_children=False) if not _is_assist(r)]
    by_status: dict[str, int] = {}
    cost = 0.0
    durations: list[float] = []
    for r in rows:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        cost += float(r.get("cost_usd") or 0)
        if r.get("started_at") and r.get("finished_at"):
            from datetime import datetime

            try:
                durations.append((datetime.fromisoformat(r["finished_at"]) - datetime.fromisoformat(r["started_at"])).total_seconds())
            except ValueError:
                pass
    sched = scheduler.snapshot()
    return {
        "total": len(rows), "by_status": by_status, "cost_usd": cost,
        "avg_duration_s": (sum(durations) / len(durations)) if durations else None,
        "active": len(sched["active"]), "queued": len(sched["queued"]), "max_concurrent": sched["max_concurrent"],
    }


@app.post("/api/runs")
def launch_run(body: LaunchRun) -> dict[str, Any]:
    return _launch(body)


def _launch(body: LaunchRun, on_done: Any = None) -> dict[str, Any]:
    from swarm.playbook import lead_home

    spec: HarnessSpec
    hdir: Path
    if body.team_id or body.agent_id:
        if body.agent_id:
            a = agents_lib.get(body.agent_id)
            if a is None:
                raise HTTPException(404, f"agent {body.agent_id} not found")
            team = agent_team(a)
            hdir_override: Path | None = agents_lib.dir_for(a.id)
        else:
            team = teams_lib.get(body.team_id)  # type: ignore[arg-type]
            hdir_override = None
        if team is None:
            raise HTTPException(404, f"team {body.team_id} not found")
        process = None
        if body.process_id:
            process = procs_lib.get(body.process_id)
            if process is None:
                raise HTTPException(404, f"process {body.process_id} not found")
        problems = problems_for(team, process)
        if problems:
            raise HTTPException(422, {"problems": problems})
        spec = compose(team, process)
        hdir = hdir_override or teams_lib.dir_for(team.id)
    elif body.harness_id:
        try:
            entry = library.get(body.harness_id)
        except RegistryError as exc:
            raise HTTPException(404, str(exc)) from exc
        if entry.problems:
            raise HTTPException(422, {"problems": entry.problems})
        spec, hdir = entry.spec, entry.dir
    else:
        raise HTTPException(422, "team_id or harness_id is required")

    workspace = (body.workspace or "").strip()
    if not workspace and not lead_home(spec):
        dflt = factory_mod.config().default_workspace()
        workspace = str(dflt) if dflt else ""
    if not workspace:
        home = lead_home(spec)
        if not home:
            raise HTTPException(422, "workspace is required")
        a = agents_lib.get(spec.playbook.role("lead").ref)  # type: ignore[union-attr]
        workspace = str(agents_lib.ensure_home(a)) if a else home
    ws = Path(workspace).expanduser()
    if not ws.exists():
        raise HTTPException(422, f"workspace does not exist: {ws}")
    prefix = (body.team_id or body.harness_id or "RUN").upper().replace("_", "")[:6]
    run_id = body.run_id or f"{prefix}-{__import__('uuid').uuid4().hex[:8].upper()}"
    from swarm import branches as branches_mod  # noqa: PLC0415

    plan = None
    use_branch = body.isolation == "branch" or (body.isolation is None and factory_mod.has("branches") and not lead_home(spec) and not body.continues)
    if use_branch:
        try:
            plan = branches_mod.prepare(ws, run_id, body.title or _title_from(body.inputs) or "")
        except branches_mod.BranchError as exc:
            raise HTTPException(422, f"could not create the work branch: {exc}") from exc
        if plan is not None:
            ws = plan.workspace
    state = create_run(spec, hdir, workspace=ws, inputs=body.inputs, runs_root=RUNS_DIR, run_id=run_id)
    if plan is not None:
        branches_mod.save(state.run_dir, plan)
    state.update(team_id=body.team_id or (f"agent:{body.agent_id}" if body.agent_id else None), process_id=body.process_id, title=body.title or _title_from(body.inputs), continues=body.continues)
    problems = prepare_inputs(spec, state)
    if problems:
        state.finish("failed", error="; ".join(problems))
        db.upsert_run(state.model_dump(mode="json"))
        raise HTTPException(422, {"problems": problems})
    scheduler.launch(state, spec, hdir, on_limit=body.on_limit, on_done=on_done)
    return _run_detail(state.run_id)


FINAL_STATUSES = ("completed", "failed", "cancelled")


def _after_run(st: RunState) -> None:
    """What happens when a worker lets go of a run — however it was launched or resumed.

    Everything is derived from the run itself (inputs, status), so a run resumed
    after an answer, or after a server restart, still delivers: the Inbox card,
    the recipe's Slack delivery, the thread's reply. A run that only paused (a
    question, a rate limit) is not over, and delivers nothing yet.
    """
    _sync_questions(st)
    if st.status == "paused":
        if st.inputs.get("_chat"):
            q = _q_mod().get(st.run_dir, st.paused_on or "") if st.paused_on else None
            text = f"Waiting for your answer in the Inbox: {q.one_line if q else st.paused_on}"
            db.finish_turn(st.run_id, text, "waiting", utc_now())
            _reply_in_slack_thread(st, text)
        return
    if st.status not in FINAL_STATUSES:
        return
    _inbox_for_finished(st)
    if st.inputs.get("_assist"):
        _keep_proposal(st)
    if st.inputs.get("_chat"):
        answer = _answer_of(st)
        db.finish_turn(st.run_id, answer, "done" if st.status == "completed" else "failed", utc_now())
        _reply_in_slack_thread(st, answer if st.status == "completed" else f"That run {st.status}: {st.error or 'no detail'}")
    rid = st.inputs.get("_recipe")
    if rid:
        r = recipes_lib.get(str(rid))
        if r is not None and r.deliver == "slack":
            _deliver_to_slack(r, st)


def _q_mod():
    from swarm import questions as q_mod  # noqa: PLC0415

    return q_mod


def _sync_questions(st: RunState) -> None:
    """Bring the database (and the Inbox) in line with the run's question files —
    and its consults' (a consult's question moved up to this run is closed in the
    consult's folder; that must not stay open in the Inbox if its event was lost)."""
    dirs = [st.run_dir] + [
        r["run_dir"] for r in db.runs(limit=500, include_children=True)
        if r.get("parent_run_id") == st.run_id and r.get("run_dir")
    ]
    for d in dirs:
        _sync_question_dir(d, st.run_id)


def _sync_question_dir(run_dir: str, fallback_run_id: str) -> None:
    for q in _q_mod().all_questions(run_dir):
        data = {**q.model_dump(mode="json"), "run_id": q.run_id or fallback_run_id}
        db.upsert_question(data)
        if not q.open:
            db.mark_inbox(f"q:{q.id}", resolved=utc_now())


def _inbox_for_finished(st: RunState) -> None:
    """A run that ended wants your attention — unless you are watching its thread."""
    if st.inputs.get("_chat"):
        return
    who = st.team_id or st.harness_id
    name = st.title or st.harness_id
    if st.status == "failed":
        db.upsert_inbox({
            "key": f"run:{st.run_id}", "kind": "failed", "title": f"{name} — failed",
            "body": st.error or "", "who": who, "run_id": st.run_id,
            "created_at": st.finished_at or utc_now(),
        })
    elif st.status == "completed":
        db.upsert_inbox({
            "key": f"run:{st.run_id}", "kind": "delivered", "title": name,
            "body": _answer_of(st)[:60000], "who": who, "run_id": st.run_id,
            "created_at": st.finished_at or utc_now(),
        })


def _title_from(inputs: dict[str, Any]) -> str | None:
    task = str(inputs.get("task") or "").strip()
    if not task:
        return None
    first = task.splitlines()[0].strip()
    return first[:90] + ("…" if len(first) > 90 else "")


class ComposeBody(BaseModel):
    team_id: str | None = None
    agent_id: str | None = None
    process_id: str | None = None


@app.post("/api/compose")
def compose_preview(body: ComposeBody) -> dict[str, Any]:
    """What a Team × Process would run — for the launch page's preview."""
    if body.agent_id:
        a = agents_lib.get(body.agent_id)
        if a is None:
            raise HTTPException(404, f"agent {body.agent_id} not found")
        team = agent_team(a)
    else:
        team = teams_lib.get(body.team_id or "")
    if team is None:
        raise HTTPException(404, f"team {body.team_id} not found")
    process = procs_lib.get(body.process_id) if body.process_id else None
    if body.process_id and process is None:
        raise HTTPException(404, f"process {body.process_id} not found")
    problems = problems_for(team, process)
    spec = None
    try:
        spec = compose(team, process).model_dump(mode="json", by_alias=True)
    except Exception as exc:  # noqa: BLE001
        problems.append(str(exc))
    from swarm.org import resolve_assignments
    from swarm.playbook import lead_home

    return {
        "spec": spec,
        "problems": problems,
        "lead_home": lead_home(HarnessSpec.model_validate(spec)) if spec else None,
        "assignments": resolve_assignments(team, process) if process else [],
    }


def _run_detail(run_id: str) -> dict[str, Any]:
    run_dir = RUNS_DIR / run_id
    if not RunState.state_path(run_dir).exists():
        # Child runs live under their parent's directory.
        row = db.run(run_id)
        if not row:
            raise HTTPException(404, f"run {run_id} not found")
        run_dir = Path(row["run_dir"])
    state = RunState.load(run_dir)
    snapshot = run_dir / "harness.snapshot.yaml"
    spec: dict[str, Any] | None = None
    if snapshot.exists():
        spec = yaml.safe_load(snapshot.read_text(encoding="utf-8"))
    else:
        try:
            spec = load_spec(state.harness_dir).model_dump(mode="json")
        except Exception:  # noqa: BLE001
            spec = None
    sched = scheduler.snapshot()
    from swarm.playbook import lead_home

    lh = None
    if spec:
        # The snapshot is the authored form (a playbook has no phases yet); the
        # monitor draws the compiled one, so validate — which compiles — and dump.
        try:
            compiled = HarnessSpec.model_validate(spec)
            lh = lead_home(compiled)
            spec = compiled.model_dump(mode="json", by_alias=True)
        except Exception:  # noqa: BLE001
            spec.setdefault("phases", [])
            spec.setdefault("agents", {})
            spec.setdefault("artifacts", {})
    children = db.children(run_id)
    # A consult child's question and answer, for the Communication view.
    for c in children:
        try:
            cs = RunState.load(c["run_dir"])
            c["question"] = str(cs.inputs.get("task") or "")
            ans = cs.artifact("handoff_final")
            c["answer"] = Path(ans).read_text(encoding="utf-8", errors="replace")[:4000] if ans and Path(ans).exists() else None
            c["kind"] = "delegate" if c["run_id"].startswith("TELL-") else "consult"
        except Exception:  # noqa: BLE001
            c["question"], c["answer"], c["kind"] = "", None, "consult"
    row = db.run(run_id) or {}
    return {
        "state": state.model_dump(mode="json"),
        "spec": spec,
        "lead_home": lh,
        "pinned": bool(row.get("pinned")),
        "continues": state.continues or row.get("continues"),
        "continued_by": [{"run_id": c["run_id"], "title": c.get("title"), "status": c["status"], "created_at": c["created_at"]} for c in db.continuations(run_id)],
        "live": run_id in sched["active"],
        "queued": run_id in sched["queued"],
        "children": children,
        "last_seq": db.last_seq(run_id),
        "event_counts": db.event_counts(run_id),
    }


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    return _run_detail(run_id)


@app.post("/api/runs/{run_id}/cancel")
def cancel_run(run_id: str) -> dict[str, Any]:
    if scheduler.cancel(run_id):
        return {"ok": "cancelling"}
    # Not running, but a run parked on a question (or a rate limit) is not over
    # either — cancelling it closes its questions so nothing keeps asking.
    run_dir = RUNS_DIR / run_id
    if not RunState.state_path(run_dir).exists():
        raise HTTPException(404, "run not found")
    st = RunState.load(run_dir)
    if st.status not in ("paused", "waiting_rate_limit"):
        raise HTTPException(409, "run is not active")
    _q_mod().close_open(st.run_dir)
    st.finish("cancelled", error=None)
    st.update(paused_on=None)
    db.upsert_run(st.model_dump(mode="json"))
    bus.emit(Event(kind="run.cancelled", run_id=run_id, harness_id=st.harness_id, level="warn", message="cancelled by user while paused"))
    _after_run(st)
    return {"ok": "cancelled"}


@app.post("/api/runs/{run_id}/resume")
def resume_run(run_id: str, latest_spec: bool = False) -> dict[str, Any]:
    if run_id in scheduler.active:
        raise HTTPException(409, "run is already active")
    run_dir = RUNS_DIR / run_id
    if not RunState.state_path(run_dir).exists():
        raise HTTPException(404, "run not found")
    state = RunState.load(run_dir)
    snapshot = run_dir / "harness.snapshot.yaml"
    if snapshot.exists() and not latest_spec:
        spec = HarnessSpec.model_validate(yaml.safe_load(snapshot.read_text(encoding="utf-8")))
    else:
        spec = load_spec(state.harness_dir)
    bus.seed_sequence(run_id, db.last_seq(run_id))
    state.update(status="pending", error=None, paused_on=None)
    if state.inputs.get("_chat"):
        db.finish_turn(run_id, "", "pending", utc_now())  # the thread shows it working again
    scheduler.launch(state, spec, Path(state.harness_dir))
    return _run_detail(run_id)


@app.delete("/api/runs/{run_id}")
def delete_run(run_id: str, files: bool = False) -> dict[str, str]:
    if run_id in scheduler.active:
        raise HTTPException(409, "cancel the run first")
    db.delete_run(run_id)
    if files:
        import shutil

        shutil.rmtree(RUNS_DIR / run_id, ignore_errors=True)
    return {"ok": "deleted"}


@app.get("/api/runs/{run_id}/events")
def run_events(
    run_id: str,
    after: int = 0,
    limit: int = Query(2000, le=10000),
    kinds: str | None = None,
    exclude: str | None = None,
    agent: str | None = None,
    phase: str | None = None,
) -> list[dict[str, Any]]:
    return db.events(
        run_id,
        after_seq=after,
        limit=limit,
        kinds=kinds.split(",") if kinds else None,
        exclude_kinds=exclude.split(",") if exclude else None,
        agent_id=agent,
        phase_id=phase,
    )


@app.get("/api/runs/{run_id}/artifact", response_class=PlainTextResponse)
def run_artifact(run_id: str, path: str) -> str:
    detail = _run_detail(run_id)
    run_dir = Path(detail["state"]["run_dir"]).resolve()
    ws = Path(detail["state"]["workspace"]).resolve()
    target = Path(path).resolve()
    if not (run_dir in target.parents or ws in target.parents or target == run_dir):
        raise HTTPException(403, "path is outside the run directory and workspace")
    if not target.exists():
        raise HTTPException(404, "not found")
    if target.is_dir():
        return "\n".join(sorted(str(p.relative_to(target)) for p in target.rglob("*") if p.is_file())[:2000])
    try:
        return target.read_text(encoding="utf-8", errors="replace")[:2_000_000]
    except OSError as exc:
        raise HTTPException(500, str(exc)) from exc


@app.get("/api/runs/{run_id}/transcripts")
def run_transcripts(run_id: str) -> list[dict[str, Any]]:
    detail = _run_detail(run_id)
    agents_dir = Path(detail["state"]["run_dir"]) / "agents"
    out = []
    if agents_dir.exists():
        for jsonl in sorted(agents_dir.rglob("*.jsonl")):
            out.append(
                {
                    "label": jsonl.parent.name,
                    "agent": jsonl.stem,
                    "path": str(jsonl),
                    "size": jsonl.stat().st_size,
                    "prompt": str(jsonl.with_suffix(".prompt.md")) if jsonl.with_suffix(".prompt.md").exists() else None,
                }
            )
    return out


# ---------------------------------------------------------------------------
# Ingest — child runs started by `swarm ask` in another process report here
# ---------------------------------------------------------------------------


@app.post("/api/ingest/events")
def ingest_events(events: list[dict[str, Any]]) -> dict[str, int]:
    n = 0
    for raw in events:
        try:
            e = Event.model_validate(raw)
        except Exception:  # noqa: BLE001
            continue
        db.insert_event(e)
        hub.on_event(e)
        # Ingest bypasses the bus (it keeps the child run's own sequence numbers),
        # so hooks that live on the bus must be called here too.
        _on_question_event(e)
        MODULES.emit(e)
        n += 1
    return {"ingested": n}


@app.post("/api/ingest/run")
def ingest_run(state: dict[str, Any]) -> dict[str, str]:
    db.upsert_run(state)
    return {"ok": "upserted"}


# ---------------------------------------------------------------------------
# Teams & Processes — the studio's primary objects
# ---------------------------------------------------------------------------

from swarm.org import ProcessLibrary, ProcessSpec, TeamLibrary, TeamSpec, agent_team, compose, default_roots, problems_for, resolve_assignments  # noqa: E402

_troot, _proot = default_roots()
teams_lib = TeamLibrary(_troot)
procs_lib = ProcessLibrary(_proot)


def _team_json(t: TeamSpec) -> dict[str, Any]:
    d = t.model_dump(mode="json", by_alias=True)
    d["problems"] = problems_for(t, None)
    d["mode"] = t.mode
    d["external_roles"] = [r.id for r in t.roles if r.external]
    d["lead_ref"] = t.lead().ref if t.lead() else None
    d["processes"] = [p.id for p in procs_lib.list() if p.default_team == t.id]
    d["runs"] = sum(1 for r in db.runs(limit=2000) if r.get("team_id") == t.id)
    return d


def _process_json(p: ProcessSpec) -> dict[str, Any]:
    d = p.model_dump(mode="json")
    for s in d["steps"]:
        s.pop("owner", None)  # resolved per team at compose time; never authored
    team = teams_lib.get(p.default_team) if p.default_team else None
    d["problems"] = problems_for(team, p) if team else ([] if not p.default_team else [f"default team {p.default_team!r} not found"])
    # Which roles would do the work on each team — the portability view.
    d["fit"] = {t.id: [a["matched"] for a in resolve_assignments(t, p)] for t in teams_lib.list()}
    d["default_team_name"] = team.name if team else None
    d["runs"] = sum(1 for r in db.runs(limit=2000) if r.get("process_id") == p.id)
    return d


@app.get("/api/teams")
def list_teams() -> list[dict[str, Any]]:
    return [_team_json(t) for t in teams_lib.list()]


@app.get("/api/teams/{team_id}")
def get_team(team_id: str) -> dict[str, Any]:
    t = teams_lib.get(team_id)
    if t is None:
        raise HTTPException(404, f"team {team_id} not found")
    return _team_json(t)


@app.get("/api/teams/{team_id}/memory")
def team_memory(team_id: str, last: int = 30) -> dict[str, Any]:
    """A team's memory across runs: its home, journal and memory files."""
    from swarm.agents_lib import journal_entries, prime_team_digest

    t = teams_lib.get(team_id)
    if t is None:
        raise HTTPException(404, f"team {team_id} not found")
    home = t.home_path()
    entries = journal_entries(home, last=last) if home.exists() else []
    mem = sorted(str(p.relative_to(home)).replace("\\", "/") for p in (home / "memory").rglob("*") if p.is_file()) if (home / "memory").is_dir() else []
    return {
        "enabled": t.memory, "active": t.remembers, "home": str(home), "home_exists": home.exists(),
        "entries": list(reversed(entries)), "memory_files": mem,
        "prime_preview": prime_team_digest(t.id, home) if home.exists() and t.remembers else None,
    }


@app.put("/api/teams/{team_id}")
def save_team(team_id: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        t = TeamSpec.model_validate(body)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, str(exc)) from exc
    if t.id != team_id:
        raise HTTPException(400, "id does not match URL")
    if teams_lib.get(team_id) is None and agents_lib.get(team_id) is not None:
        raise HTTPException(409, f"{team_id!r} is already a standing agent's id; agents and teams need different ids")
    teams_lib.save(t)
    return _team_json(t)


class NewItem(BaseModel):
    id: str
    name: str
    description: str = ""
    template: str | None = None
    lead_ref: str | None = None  # teams: a standing agent that leads


@app.post("/api/teams")
def create_team(body: NewItem) -> dict[str, Any]:
    if teams_lib.dir_for(body.id).exists():
        raise HTTPException(409, f"team {body.id!r} already exists")
    if agents_lib.get(body.id) is not None:
        raise HTTPException(409, f"{body.id!r} is already a standing agent's id; agents and teams need different ids")
    if body.template:
        try:
            t = teams_lib.duplicate(body.template, body.id, body.name)
        except KeyError as exc:
            raise HTTPException(404, f"template {body.template} not found") from exc
        t = t.model_copy(update={"description": body.description or t.description})
    else:
        lead = Role(id="lead", ref=body.lead_ref, reports_to=None) if body.lead_ref else Role(id="lead", label="Lead", reports_to=None)
        t = TeamSpec(id=body.id, name=body.name, description=body.description, roles=[lead])
    teams_lib.save(t)
    return _team_json(t)


@app.delete("/api/teams/{team_id}")
def delete_team(team_id: str) -> dict[str, str]:
    teams_lib.delete(team_id)
    return {"ok": "deleted"}


@app.get("/api/processes")
def list_processes() -> list[dict[str, Any]]:
    return [_process_json(p) for p in procs_lib.list()]


@app.get("/api/processes/{process_id}")
def get_process(process_id: str) -> dict[str, Any]:
    p = procs_lib.get(process_id)
    if p is None:
        raise HTTPException(404, f"process {process_id} not found")
    return _process_json(p)


@app.put("/api/processes/{process_id}")
def save_process(process_id: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        p = ProcessSpec.model_validate(body)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, str(exc)) from exc
    if p.id != process_id:
        raise HTTPException(400, "id does not match URL")
    procs_lib.save(p)
    return _process_json(p)


@app.post("/api/processes")
def create_process(body: NewItem) -> dict[str, Any]:
    if procs_lib.dir_for(body.id).exists():
        raise HTTPException(409, f"process {body.id!r} already exists")
    if body.template:
        try:
            p = procs_lib.duplicate(body.template, body.id, body.name)
        except KeyError as exc:
            raise HTTPException(404, f"template {body.template} not found") from exc
        p = p.model_copy(update={"description": body.description or p.description})
    else:
        p = ProcessSpec(id=body.id, name=body.name, description=body.description)
    procs_lib.save(p)
    return _process_json(p)


@app.delete("/api/processes/{process_id}")
def delete_process(process_id: str) -> dict[str, str]:
    procs_lib.delete(process_id)
    return {"ok": "deleted"}


# ---------------------------------------------------------------------------
# Shared agents
# ---------------------------------------------------------------------------

from swarm.agents_lib import AgentLibrary, SharedAgent, to_dict  # noqa: E402
from swarm.spec import Role  # noqa: E402

agents_lib = AgentLibrary(os.getenv("SWARM_AGENTS") or (ROOT / "agents"))


@app.get("/api/agents")
def list_agents() -> list[dict[str, Any]]:
    out = []
    for a in agents_lib.list():
        d = to_dict(a)
        d["home_exists"] = a.home_path().exists()
        d["used_by"] = [t.id for t in teams_lib.list() if any(r.ref == a.id for r in t.roles)]
        out.append(d)
    return out


@app.get("/api/agents/{agent_id}")
def get_agent(agent_id: str) -> dict[str, Any]:
    a = agents_lib.get(agent_id)
    if a is None:
        raise HTTPException(404, f"agent {agent_id} not found")
    d = to_dict(a)
    d["home_exists"] = a.home_path().exists()
    d["files"] = sorted(str(p.relative_to(agents_lib.dir_for(agent_id))).replace("\\", "/") for p in agents_lib.dir_for(agent_id).rglob("*") if p.is_file())
    return d


@app.get("/api/agents/{agent_id}/journal")
def agent_journal(agent_id: str, last: int = 30) -> dict[str, Any]:
    """What this agent has done across sessions, from its home — and what it would be primed with now."""
    from swarm.agents_lib import journal_entries, prime_digest

    a = agents_lib.get(agent_id)
    if a is None:
        raise HTTPException(404, f"agent {agent_id} not found")
    home = a.home_path()
    entries = journal_entries(home, last=last) if home.exists() else []
    mem = sorted(str(p.relative_to(home)).replace("\\", "/") for p in (home / "memory").rglob("*") if p.is_file()) if (home / "memory").is_dir() else []
    return {
        "home": str(home), "home_exists": home.exists(), "entries": list(reversed(entries)), "memory_files": mem,
        "prime_preview": prime_digest(a, home) if home.exists() else None,
    }


@app.put("/api/agents/{agent_id}")
def save_agent(agent_id: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        a = SharedAgent.model_validate(body)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, str(exc)) from exc
    if a.id != agent_id:
        raise HTTPException(400, "id does not match URL")
    if agents_lib.get(agent_id) is None and teams_lib.get(agent_id) is not None:
        raise HTTPException(409, f"{agent_id!r} is already a team's id; agents and teams need different ids")
    agents_lib.save(a)
    return get_agent(agent_id)


@app.delete("/api/agents/{agent_id}")
def delete_agent(agent_id: str) -> dict[str, str]:
    agents_lib.delete(agent_id)
    return {"ok": "deleted"}


class AskBody(BaseModel):
    text: str
    kind: str = "consult"  # consult | delegate


@app.post("/api/agents/{agent_id}/ask")
def ask_agent(agent_id: str, body: AskBody) -> dict[str, Any]:
    """Launch a consult/delegate session from the studio (runs in the scheduler)."""
    from swarm.playbook import consult_spec

    a = agents_lib.get(agent_id)
    if a is None:
        raise HTTPException(404, f"agent {agent_id} not found")
    kind = "delegate" if body.kind == "delegate" else "consult"
    spec = consult_spec(agent_id, kind)
    home = agents_lib.ensure_home(a)
    prefix = "ASK" if kind == "consult" else "TELL"
    import uuid

    state = create_run(spec, agents_lib.dir_for(agent_id), workspace=home, inputs={"task": body.text}, runs_root=RUNS_DIR, run_id=f"{prefix}-{agent_id[:8].upper()}-{uuid.uuid4().hex[:6].upper()}")
    prepare_inputs(spec, state)
    scheduler.launch(state, spec, agents_lib.dir_for(agent_id))
    return _run_detail(state.run_id)


# ---------------------------------------------------------------------------
# Conversations — chat-style history with a standing agent or a team
# ---------------------------------------------------------------------------

import uuid  # noqa: E402



def _answer_of(state: RunState) -> str:
    """The reply for a chat turn or a delivery: the final handoff note, else the last step's
    handoff (a process's final step writes its own), else the last thing the lead said —
    which the event log clips, so it is only the last resort."""
    handoffs = [k for k in state.artifacts if k.startswith("handoff_") and k != "handoff_final"]
    for art_id in ("handoff_final", *reversed(handoffs)):
        p = state.artifact(art_id)
        if p and Path(p).exists():
            text = Path(p).read_text(encoding="utf-8", errors="replace").strip()
            if text:
                return text
    for e in reversed(db.events(state.run_id, kinds=["agent.finished"], limit=5)):
        out = str(e["data"].get("output") or e["message"] or "")
        if out:
            return out
    return f"(no answer — run {state.status}{': ' + state.error if state.error else ''})"


def _conversation_context(conv: dict[str, Any], limit_chars: int = 12000) -> str:
    lines = []
    for t in conv["turns"]:
        if not t.get("text"):
            continue
        who = "You (the person I work for)" if t["role"] == "user" else "Me (earlier session)"
        lines.append(f"### {who} — {t['created_at'][:16]}\n{t['text']}")
    text = "\n\n".join(lines)
    return text[-limit_chars:]


class ConvCreate(BaseModel):
    who: str  # agent:<id> | team:<id>
    process_id: str | None = None
    workspace: str | None = None
    title: str | None = None


class ConvSend(BaseModel):
    text: str
    workspace: str | None = None


@app.get("/api/conversations")
def list_conversations(who: str | None = None) -> list[dict[str, Any]]:
    rows = db.conversations(who)
    return rows if who else [c for c in rows if not str(c.get("who", "")).startswith("assist:")]  # the editors' own


@app.post("/api/conversations")
def create_conversation(body: ConvCreate) -> dict[str, Any]:
    cid = f"C-{uuid.uuid4().hex[:10].upper()}"
    db.create_conversation(cid, body.who, body.process_id, body.title, body.workspace, utc_now())
    return db.conversation(cid)  # type: ignore[return-value]


@app.get("/api/conversations/{conv_id}")
def get_conversation(conv_id: str) -> dict[str, Any]:
    c = db.conversation(conv_id)
    if c is None:
        raise HTTPException(404, "conversation not found")
    sched = scheduler.snapshot()
    for t in c["turns"]:
        t["live"] = bool(t.get("run_id")) and t["run_id"] in sched["active"]
    return c


@app.delete("/api/conversations/{conv_id}")
def delete_conversation(conv_id: str) -> dict[str, str]:
    db.delete_conversation(conv_id)
    return {"ok": "deleted"}


class Rename(BaseModel):
    title: str


@app.put("/api/conversations/{conv_id}/title")
def rename_conversation(conv_id: str, body: Rename) -> dict[str, str]:
    db.rename_conversation(conv_id, body.title)
    return {"ok": "renamed"}


@app.post("/api/conversations/{conv_id}/send")
def send_message(conv_id: str, body: ConvSend) -> dict[str, Any]:
    """One user turn → one run → one agent turn (filled in when the run ends)."""
    from swarm.playbook import lead_home

    conv = db.conversation(conv_id)
    if conv is None:
        raise HTTPException(404, "conversation not found")
    if any(t["role"] == "agent" and t.get("status") == "pending" for t in conv["turns"]):
        raise HTTPException(409, "still answering the previous message")
    who = conv["who"]
    if who.startswith("agent:"):
        a = agents_lib.get(who[6:])
        if a is None:
            raise HTTPException(404, f"agent {who[6:]} not found")
        team, hdir = agent_team(a), agents_lib.dir_for(a.id)
    else:
        team = teams_lib.get(who[5:] if who.startswith("team:") else who)
        if team is None:
            raise HTTPException(404, f"team {who} not found")
        hdir = teams_lib.dir_for(team.id)
    # A conversation never runs the process: it is one session with the team (the lead answers and
    # brings in whom it needs), and the process is background — how the work being discussed was done.
    process = procs_lib.get(conv["process_id"]) if conv.get("process_id") else None
    problems = problems_for(team, None)
    if problems:
        raise HTTPException(422, {"problems": problems})
    spec = compose(team, None)

    workspace = (body.workspace or conv.get("workspace") or "").strip()
    if not workspace:
        home = lead_home(spec)
        if not home:
            raise HTTPException(422, "workspace is required for a team conversation (set it once on the conversation)")
        a = agents_lib.get(spec.playbook.role("lead").ref)  # type: ignore[union-attr]
        workspace = str(agents_lib.ensure_home(a)) if a else home
    ws = Path(workspace).expanduser()
    if not ws.exists():
        raise HTTPException(422, f"workspace does not exist: {ws}")
    if not conv.get("workspace"):
        with db._lock:  # noqa: SLF001
            db._conn.execute("UPDATE conversations SET workspace = ? WHERE conv_id = ?", (str(ws), conv_id))  # noqa: SLF001
            db._conn.commit()  # noqa: SLF001

    now = utc_now()
    db.add_turn(f"T-{uuid.uuid4().hex[:10].upper()}", conv_id, "user", body.text, None, None, now)
    if not conv.get("title"):
        first = body.text.strip().splitlines()[0][:80] if body.text.strip() else "conversation"
        db.rename_conversation(conv_id, first)

    history = _conversation_context(db.conversation(conv_id) or conv)
    inputs: dict[str, Any] = {"task": body.text, "_chat": True}
    if not who.startswith("agent:"):
        inputs["_chat_team"] = True
    if process is not None:
        from swarm.org import process_outline  # noqa: PLC0415

        inputs["process_context"] = process_outline(process)
    if history.strip():
        inputs["conversation_so_far"] = (
            "This is a continuing conversation. Everything below happened in earlier sessions; the newest message is the task above. "
            "Answer in the same thread — do not repeat what was already said, build on it.\n\n" + history
        )
    prefix = ("CHAT-" + (who[6:] if who.startswith("agent:") else team.id)[:8].upper())
    state = create_run(spec, hdir, workspace=ws, inputs=inputs, runs_root=RUNS_DIR, run_id=f"{prefix}-{uuid.uuid4().hex[:6].upper()}")
    state.update(team_id=who if who.startswith("agent:") else team.id, process_id=conv.get("process_id"), title=body.text.strip().splitlines()[0][:90] if body.text.strip() else None)
    prep = prepare_inputs(spec, state)
    if prep:
        state.finish("failed", error="; ".join(prep))
        raise HTTPException(422, {"problems": prep})
    db.add_turn(f"T-{uuid.uuid4().hex[:10].upper()}", conv_id, "agent", None, state.run_id, "pending", utc_now())

    scheduler.launch(state, spec, hdir)  # the reply is filled in by _after_run
    return get_conversation(conv_id)


# ---------------------------------------------------------------------------
# The editors' assistant — describe a change, a coding agent proposes it, you apply it
# ---------------------------------------------------------------------------


def _assist_roots() -> dict[str, Path]:
    return {"team": teams_lib.root, "process": procs_lib.root, "agent": agents_lib.root, "recipe": recipes_lib.root}


def _assist_dir(conv_id: str) -> Path:
    return RUNS_DIR / "assist" / conv_id


def _keep_proposal(st: RunState) -> None:
    from swarm import assist  # noqa: PLC0415

    a = st.inputs["_assist"]
    try:
        out = assist.proposal(_assist_dir(a["conv"]), a["kind"], a["id"])
    except Exception as exc:  # noqa: BLE001
        out = {"definition": None, "problems": [f"could not read the proposal: {exc}"], "changed": False}
    d = _assist_dir(a["conv"]) / "proposals"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{st.run_id}.json").write_text(json.dumps(out), encoding="utf-8")


class AssistSend(BaseModel):
    text: str
    base: dict[str, Any]  # what the assistant works from: the editor's definition, or the proposal it builds on
    conversation_id: str | None = None


def _assist_view(conv: dict[str, Any]) -> dict[str, Any]:
    sched = scheduler.snapshot()
    for t in conv["turns"]:
        t["live"] = bool(t.get("run_id")) and t["run_id"] in sched["active"]
        if t["role"] == "agent" and t.get("run_id"):
            f = _assist_dir(conv["conv_id"]) / "proposals" / f"{t['run_id']}.json"
            t["proposal"] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    return conv


@app.get("/api/assist/{kind}/{item_id}")
def assist_conversation(kind: str, item_id: str, conversation_id: str | None = None) -> dict[str, Any] | None:
    """The editor's latest assistant conversation for this definition (or the one asked for)."""
    if conversation_id:
        conv = db.conversation(conversation_id)
    else:
        rows = db.conversations(f"assist:{kind}:{item_id}", limit=1)
        conv = db.conversation(rows[0]["conv_id"]) if rows else None
    return _assist_view(conv) if conv else None


@app.post("/api/assist/{kind}/{item_id}/send")
def assist_send(kind: str, item_id: str, body: AssistSend) -> dict[str, Any]:
    """One message to the assistant → one session in the sandbox → a reply and a proposal."""
    from swarm import assist  # noqa: PLC0415

    if kind not in assist.KINDS:
        raise HTTPException(404, f"no assistant for {kind!r}")
    if not body.text.strip():
        raise HTTPException(422, "say what you want changed")
    who = f"assist:{kind}:{item_id}"
    conv = db.conversation(body.conversation_id) if body.conversation_id else None
    if conv is None or conv["who"] != who:
        cid = f"C-{uuid.uuid4().hex[:10].upper()}"
        db.create_conversation(cid, who, None, body.text.strip().splitlines()[0][:80], None, utc_now())
        conv = db.conversation(cid)
    assert conv is not None
    if any(t["role"] == "agent" and t.get("status") == "pending" for t in conv["turns"]):
        raise HTTPException(409, "still working on the previous message")
    cid = conv["conv_id"]
    cdir = _assist_dir(cid)
    target = assist.prepare(cdir, _assist_roots(), kind, item_id, body.base)
    rel = target.relative_to(cdir / "library").as_posix()

    history = _conversation_context(conv)
    db.add_turn(f"T-{uuid.uuid4().hex[:10].upper()}", cid, "user", body.text, None, None, utc_now())
    inputs: dict[str, Any] = {
        "task": f"{body.text}\n\n(The file you are editing: `{rel}`. It holds what is in the editor right now.)",
        "_chat": True, "_assist": {"kind": kind, "id": item_id, "conv": cid},
    }
    if history.strip():
        inputs["conversation_so_far"] = (
            "This is a continuing conversation about this definition. Everything below happened in earlier sessions; "
            "the newest message is the task above. The file already holds whatever the person kept of your earlier changes.\n\n" + history
        )
    spec = assist.spec_for(kind, item_id, rel)
    state = create_run(spec, cdir, workspace=cdir / "library", inputs=inputs, runs_root=RUNS_DIR,
                       run_id=f"{assist.RUN_PREFIX}{kind[:4].upper()}-{uuid.uuid4().hex[:6].upper()}")
    state.update(title=f"Assistant: {body.text.strip().splitlines()[0][:80]}")
    prep = prepare_inputs(spec, state)
    if prep:
        state.finish("failed", error="; ".join(prep))
        raise HTTPException(422, {"problems": prep})
    db.add_turn(f"T-{uuid.uuid4().hex[:10].upper()}", cid, "agent", None, state.run_id, "pending", utc_now())
    scheduler.launch(state, spec, cdir)
    return _assist_view(db.conversation(cid))  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Recipes — one-click runs
# ---------------------------------------------------------------------------

from swarm.recipes import RecipeLibrary, RecipeSpec, default_root as recipes_root  # noqa: E402

recipes_lib = RecipeLibrary(recipes_root())


def _recipe_json(r: RecipeSpec) -> dict[str, Any]:
    d = r.model_dump(mode="json")
    d["who"] = r.who
    if r.harness_id:
        try:
            entry = library.get(r.harness_id)
            d["who_name"], d["who_icon"] = entry.spec.name, entry.spec.icon
        except RegistryError:
            d["who_name"], d["who_icon"] = f"{r.harness_id} (missing)", None
    else:
        team = agents_lib.get(r.agent_id) if r.agent_id else teams_lib.get(r.team_id or "solo")
        d["who_name"] = (getattr(team, "label", None) or getattr(team, "name", None) or r.who) if team else f"{r.who} (missing)"
        d["who_icon"] = getattr(team, "icon", None) if team else None
    proc = procs_lib.get(r.process_id) if r.process_id else None
    d["process_name"] = proc.name if proc else None
    d["runs"] = sum(1 for x in db.runs(limit=2000) if (x.get("inputs") or {}).get("_recipe") == r.id)
    if r.schedule.strip():
        from swarm import schedule as schedule_mod  # noqa: PLC0415

        nxt = schedule_mod.next_fire(r.schedule, datetime.now(timezone.utc), settings.timezone)
        d["schedule_text"] = schedule_mod.describe(r.schedule)
        d["next_fire"] = nxt.isoformat() if nxt else None
    d["ready"] = bool(team) and (not r.process_id or bool(proc))
    return d


@app.get("/api/recipes")
def list_recipes() -> list[dict[str, Any]]:
    return [_recipe_json(r) for r in recipes_lib.list()]


@app.put("/api/recipes/{rid}")
def save_recipe(rid: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        r = RecipeSpec.model_validate(body)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, str(exc)) from exc
    if r.id != rid:
        raise HTTPException(400, "id does not match URL")
    recipes_lib.save(r)
    if r.schedule.strip():
        st = _schedules_state()
        if r.id not in st:
            st[r.id] = {"last_fired": datetime.now(timezone.utc).isoformat()}
            _save_schedules_state(st)
    return _recipe_json(r)


@app.delete("/api/recipes/{rid}")
def delete_recipe(rid: str) -> dict[str, str]:
    recipes_lib.delete(rid)
    return {"ok": "deleted"}


class RecipeRun(BaseModel):
    task: str | None = None
    workspace: str | None = None


@app.post("/api/recipes/{rid}/run")
def run_recipe(rid: str, body: RecipeRun) -> dict[str, Any]:
    r = recipes_lib.get(rid)
    if r is None:
        raise HTTPException(404, "recipe not found")
    return _run_recipe(r, body.task, body.workspace, trigger="manual")


def _run_recipe(r: RecipeSpec, task: str | None, workspace: str | None, *, trigger: str) -> dict[str, Any]:
    task = (task or r.task or "").strip()
    if r.harness_id:
        # A pipeline: its own inputs (a task only when it takes one).
        inputs = {**r.inputs, "_recipe": r.id, "_trigger": trigger}
        if task:
            inputs["task"] = task
        if r.docs_path:
            inputs["docs_path"] = r.docs_path
        name = r.name if not task else f"{r.name}: {task.splitlines()[0][:70]}"
        return _launch(LaunchRun(harness_id=r.harness_id, workspace=workspace or r.workspace or "", inputs=inputs, on_limit=r.on_limit,
                                 title=f"{r.icon + ' ' if r.icon else ''}{name}"))
    if not task:
        raise HTTPException(422, "this recipe needs a task")
    inputs = {**r.inputs, "task": task, "_recipe": r.id, "_trigger": trigger}
    if r.docs_path:
        inputs["docs_path"] = r.docs_path

    return _launch(LaunchRun(
        team_id=None if r.agent_id else (r.team_id or "solo"),
        agent_id=r.agent_id,
        process_id=r.process_id,
        workspace=workspace or r.workspace or "",
        inputs=inputs,
        on_limit=r.on_limit,
        title=f"{r.icon + ' ' if r.icon else ''}{r.name}: {task.splitlines()[0][:70]}",
    ))


def _deliver_to_slack(r: RecipeSpec, final: RunState) -> None:
    """A recipe's final note to Slack — once, when the run is really over."""
    note = _answer_of(final)
    head = f"{r.icon + ' ' if r.icon else ''}{r.name}" + ("" if final.status == "completed" else f" — run {final.status}")
    ok, detail, stamps, channel = _slack_out(note, title=head)
    if ok and stamps and channel:
        _map_slack_parts(channel, stamps, "run", final.run_id)
    _note(final.run_id, final.harness_id, "delivered to Slack" if ok else f"Slack delivery failed: {detail}", level="info" if ok else "warn", deliver=r.deliver, ok=ok)


# ---------------------------------------------------------------------------
# Schedules — recipes that fire on a cron expression
# ---------------------------------------------------------------------------

from swarm import schedule as schedule_mod  # noqa: E402


def _schedules_state() -> dict[str, Any]:
    if SCHEDULES_PATH.exists():
        try:
            return json.loads(SCHEDULES_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def _save_schedules_state(st: dict[str, Any]) -> None:
    from swarm.state import replace_retrying  # noqa: PLC0415

    SCHEDULES_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SCHEDULES_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(st, indent=2), encoding="utf-8")
    replace_retrying(tmp, SCHEDULES_PATH)  # Windows: a reader holding the file makes a bare replace fail


ACTIVE_STATUSES = ("pending", "running", "paused", "waiting_rate_limit")


def _recipe_active(rid: str) -> bool:
    """Is a run of this recipe still going (including parked on a question)?"""
    return any(
        (x.get("inputs") or {}).get("_recipe") == rid and x.get("status") in ACTIVE_STATUSES
        for x in db.runs(limit=500)
    )


def _schedule_line(r: RecipeSpec, at: datetime, title: str) -> None:
    """A quiet Inbox line: the schedule did something other than launch."""
    db.upsert_inbox({
        "key": f"sched:{r.id}:{at.isoformat()}", "kind": "schedule",
        "title": f"{r.icon + ' ' if r.icon else ''}{r.name}: {title}", "body": "",
        "who": r.who, "run_id": "", "created_at": utc_now(), "resolved_at": utc_now(),
    })


def _fire(r: RecipeSpec, entry: dict[str, Any]) -> bool:
    try:
        detail = _run_recipe(r, None, None, trigger="schedule")
        entry["last_run_id"] = detail["state"]["run_id"]
        entry.pop("error", None)
        return True
    except Exception as exc:  # noqa: BLE001
        entry["error"] = str(exc)[:300]
        return False


def fire_due_recipes(now: datetime | None = None) -> list[str]:
    """Launch every scheduled recipe whose time has come. Once per scheduled instant.

    A firing that meets a still-active run of the same recipe follows its
    ``on_overlap``; one that comes too late follows ``on_missed``. A queued firing
    (at most one per recipe) launches on the first tick after the active run ends.
    """
    if not settings.schedules_enabled:
        return []
    now = now or datetime.now(timezone.utc)
    st = _schedules_state()
    fired: list[str] = []
    # Queued firings whose blocking run has ended.
    for rid, entry in list(st.items()):
        if not entry.get("pending"):
            continue
        r = recipes_lib.get(rid)
        if r is None or not r.schedule_enabled:
            entry.pop("pending", None)
            _save_schedules_state(st)
            continue
        if _recipe_active(rid):
            continue
        entry.pop("pending", None)
        _save_schedules_state(st)  # clear first: a launch that raises must not retry every minute
        if _fire(r, entry):
            fired.append(rid)
        _save_schedules_state(st)
    scheds = {r.id: r.schedule for r in recipes_lib.list() if r.schedule.strip() and r.schedule_enabled and (r.task.strip() or r.harness_id)}
    for d in schedule_mod.due(scheds, {k: v.get("last_fired", "") for k, v in st.items()}, now, settings.timezone):
        r = recipes_lib.get(d.id)
        if r is None:
            continue
        entry = st.setdefault(d.id, {})
        entry.update({"last_fired": d.at.isoformat(), "attempted_at": now.isoformat()})
        _save_schedules_state(st)  # mark first: a launch that raises must not retry every minute
        what = schedule_mod.decide(on_overlap=r.on_overlap, on_missed=r.on_missed, at=d.at, now=now, active=_recipe_active(r.id))
        entry["last_decision"] = what
        if what == "launch":
            if _fire(r, entry):
                fired.append(d.id)
        elif what == "queue":
            entry["pending"] = d.at.isoformat()
            _schedule_line(r, d.at, "queued — it starts when the previous run ends")
        elif what == "skip":
            _schedule_line(r, d.at, "skipped — the previous run is still going")
        else:
            _schedule_line(r, d.at, f"skipped — missed its {d.at.astimezone(schedule_mod._tz(settings.timezone)):%H:%M} slot")
        _save_schedules_state(st)
    return fired


# ---------------------------------------------------------------------------
# Slack — the bot out, Socket Mode in
# ---------------------------------------------------------------------------


def _slack_out(text: str, *, title: str | None = None, thread_ts: str | None = None) -> tuple[bool, str, list[str], str | None]:
    """Post to Slack: as the bot when it is set up (each message gets a ts, so replies
    can be routed back), else through the webhook. Returns (ok, detail, the ts of every
    part a long message was posted in, channel)."""
    from swarm import slack as slack_mod  # noqa: PLC0415
    from swarm.notify import post_slack  # noqa: PLC0415

    if slack_mod.bot_ready():
        return slack_mod.post_parts(text, title=title, thread_ts=thread_ts)
    if thread_ts:
        return False, "replying in a thread needs the Slack bot token and channel", [], None
    ok, detail = post_slack(text, title=title)
    return ok, detail, [], None


def _map_slack_parts(channel: str, stamps: list[str], kind: str, ref: str) -> None:
    """A reply under any part of a long message reaches the same run or question."""
    now = utc_now()
    for ts in stamps:
        db.map_slack(channel, ts, kind, ref, now)


def _reply_in_slack_thread(st: RunState, text: str) -> None:
    from swarm import slack as slack_mod  # noqa: PLC0415

    conv = db.conversation_for_run(st.run_id)
    m = db.slack_for("conv", conv) if conv else None
    if not m or not slack_mod.bot_ready():
        return
    ok, detail = slack_mod.post(text or "(no reply)", thread_ts=m["ts"], channel=m["channel"])[:2]
    if not ok:
        _note(st.run_id, st.harness_id, f"reply not posted to Slack: {detail}", level="warn")


def _slack_say(channel: str, thread_ts: str, text: str) -> None:
    from swarm import slack as slack_mod  # noqa: PLC0415

    slack_mod.post(text, thread_ts=thread_ts, channel=channel)


def _conversation_turn_from_slack(conv_id: str, msg: Any) -> None:
    from swarm import slack as slack_mod  # noqa: PLC0415

    try:
        send_message(conv_id, ConvSend(text=msg.text))
        slack_mod.react(msg.channel, msg.ts)
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, str) else json.dumps(exc.detail)
        _slack_say(msg.channel, msg.thread_ts or msg.ts, f"Could not start that: {detail}")


def on_slack_event(event: dict[str, Any]) -> str:
    """Route one Slack message. Returns what was done (for the log and the tests)."""
    from swarm import slack as slack_mod  # noqa: PLC0415

    msg = slack_mod.parse(event, bot_user=slack_mod.bot_user_id(), allowed=slack_mod.allowed_users())
    if msg is None:
        return "ignored"
    thread = db.slack_thread(msg.channel, msg.thread_ts) if msg.thread_ts else None
    if thread and thread["kind"] == "question":
        row = db.question(thread["ref"])
        if row is None or row.get("status") != "open":
            # Not a dead end: once the run is over, a reply here continues with its agent
            # or team, as a reply under its delivered note does.
            run = db.run(row["run_id"]) if row else None
            if run and run.get("status") in ("completed", "failed", "cancelled") and run.get("team_id"):
                return _continue_run_in_slack(run, msg)
            still = " The run is still working; reply here again once it has finished to continue with it." if run else ""
            _slack_say(msg.channel, msg.thread_ts, f"That question is already {row.get('status') if row else 'gone'}.{still}")
            return "question-closed"
        decision, note = slack_mod.decision_of(msg.text) if row.get("kind") == "approval" else ("", msg.text)
        if row.get("kind") == "approval" and not decision:
            _slack_say(msg.channel, msg.thread_ts, "Reply with *approve*, *reject* or *revise: <what to change>*.")
            return "approval-unclear"
        if decision == "revise" and not note:
            _slack_say(msg.channel, msg.thread_ts, "Say what to change: *revise: <what to change>*.")
            return "approval-unclear"
        try:
            answer_question(row["qid"], AnswerBody(answer=note or decision, decision=decision, via="slack"))
        except HTTPException as exc:
            _slack_say(msg.channel, msg.thread_ts, f"Could not answer: {exc.detail}")
            return "answer-failed"
        slack_mod.react(msg.channel, msg.ts)
        return "answered"
    if thread and thread["kind"] == "run":
        run = db.run(thread["ref"]) or {}
        if not run.get("team_id"):
            return "ignored"
        if run.get("status") not in ("completed", "failed", "cancelled"):
            _slack_say(msg.channel, msg.thread_ts, "That run is still working; reply here again once it has finished to continue with it.")
            return "run-still-working"
        return _continue_run_in_slack(run, msg)
    if thread and thread["kind"] == "conv":
        _conversation_turn_from_slack(thread["ref"], msg)
        return "conversation"
    if not msg.direct:
        return "ignored"  # a channel message that is not for us
    agent_list = agents_lib.list()
    agents = {a.id for a in agent_list}
    teams = {t.id: t for t in teams_lib.list()}
    where = msg.thread_ts or msg.ts
    names = ({a.id: (a.label or "").strip() for a in agent_list}, {t.id: (t.name or "").strip() for t in teams.values()})
    if slack_mod.asks_for_help(msg.text):
        _slack_say(msg.channel, where, slack_mod.directory(*names))
        return "help"
    target, text = slack_mod.addressed_agent(msg.text, agents | set(teams))
    if target and target in agents and target in teams:
        _slack_say(msg.channel, where, f"`{target}` is both a standing agent and a team. Rename one of them in the studio so I know which you mean.")
        return "ambiguous"
    target = target or (settings.default_chat_agent if settings.default_chat_agent in agents else None)
    if target is None:
        _slack_say(msg.channel, where, "Who is this for?\n\n" + slack_mod.directory(*names))
        return "no-agent"
    workspace = None
    if target not in agents and teams[target].remembers:
        home = teams[target].home_path()  # a team that remembers works in its own home
        home.mkdir(parents=True, exist_ok=True)
        workspace = str(home)
    cid = f"C-{uuid.uuid4().hex[:10].upper()}"
    db.create_conversation(cid, f"agent:{target}" if target in agents else f"team:{target}", None, None, workspace, utc_now())
    db.map_slack(msg.channel, where, "conv", cid, utc_now())
    msg.text = text
    _conversation_turn_from_slack(cid, msg)
    return "new-conversation"


def _continue_run_in_slack(run: dict[str, Any], msg: Any) -> str:
    """A thread with a finished run's agent or team, which starts with the run's note so the
    agent knows what is being answered. The Slack thread becomes the conversation's."""
    who = run["team_id"]
    who = who if who.startswith("agent:") else f"team:{who}"
    cid = f"C-{uuid.uuid4().hex[:10].upper()}"
    db.create_conversation(cid, who, run.get("process_id"), run.get("title"), run.get("workspace"), utc_now())
    try:
        note = _answer_of(RunState.load(run["run_dir"]))
    except Exception:  # noqa: BLE001
        note = ""
    if note:
        db.add_turn(f"T-{uuid.uuid4().hex[:10].upper()}", cid, "agent", note, run["run_id"], "done", utc_now())
    db.map_slack(msg.channel, msg.thread_ts, "conv", cid, utc_now())
    _conversation_turn_from_slack(cid, msg)
    return "continued-run"


def _note_answer_in_slack(qid: str, q: Any) -> None:
    """A question answered in the studio (or anywhere but its Slack thread) says so in that
    thread, so Slack does not show it as still waiting."""
    from swarm import slack as slack_mod  # noqa: PLC0415

    m = db.slack_for("question", qid)
    if not m or not slack_mod.bot_ready():
        return
    if q.kind == "approval":
        text = f"Decided in the studio: *{q.decision or q.answer}*" + (f": {q.answer}" if q.decision and q.answer and q.answer != q.decision else "")
    else:
        text = f"Answered in the studio: {q.answer}"
    try:
        _slack_say(m["channel"], m["ts"], text)
    except Exception as exc:  # noqa: BLE001 — Slack being down never fails the answer
        print(f"could not note the answer to {qid} in Slack: {exc}", file=sys.stderr)


slack_client: Any = None


def _slack_status() -> dict[str, Any]:
    from swarm import slack as slack_mod  # noqa: PLC0415

    return {
        "bot": slack_mod.bot_ready(), "inbound": slack_mod.inbound_ready(), "missing": slack_mod.missing_for_inbound(),
        "connected": bool(slack_client and slack_client.connected), "last_error": (slack_client.last_error if slack_client else ""),
    }


def _start_slack() -> None:
    global slack_client
    from swarm import slack as slack_mod  # noqa: PLC0415

    if not slack_mod.inbound_ready():
        return
    slack_client = slack_mod.SocketClient(handler=on_slack_event)
    asyncio.create_task(slack_client.run())


# ---------------------------------------------------------------------------
# Backlog — work that outlives a run, kept in a standing agent's or a team's home
# ---------------------------------------------------------------------------

from swarm import backlog as backlog_mod  # noqa: E402


def _backlog_owners() -> list[dict[str, Any]]:
    """Everyone who has a backlog: every standing agent, and the teams that keep a memory."""
    out = [{"owner": f"agent:{a.id}", "name": a.label or a.id, "icon": a.icon, "home": a.home_path()} for a in agents_lib.list()]
    out += [{"owner": f"team:{t.id}", "name": t.name, "icon": t.icon, "home": t.home_path()} for t in teams_lib.list() if t.remembers]
    return out


def _backlog_for(owner: str) -> tuple[dict[str, Any], backlog_mod.Backlog]:
    o = next((x for x in _backlog_owners() if x["owner"] == owner), None)
    if o is None:
        raise HTTPException(404, f"{owner} has no backlog (standing agents and teams that keep a memory have one)")
    return o, backlog_mod.Backlog(o["home"])


def _backlog_json(o: dict[str, Any], bl: backlog_mod.Backlog) -> dict[str, Any]:
    items = bl.items()
    return {
        **{k: v for k, v in o.items() if k != "home"}, "home": str(o["home"]),
        "items": [{**i.model_dump(mode="json"), "overdue": i.overdue()} for i in items],
        "open": sum(1 for i in items if i.open), "overdue": sum(1 for i in items if i.overdue()),
    }


@app.get("/api/backlog")
def list_backlogs() -> list[dict[str, Any]]:
    return [_backlog_json(o, backlog_mod.Backlog(o["home"])) for o in _backlog_owners()]


@app.get("/api/backlog/{owner}")
def get_backlog(owner: str) -> dict[str, Any]:
    o, bl = _backlog_for(owner)
    return _backlog_json(o, bl)


class BacklogAdd(BaseModel):
    title: str
    detail: str = ""
    owner: str = ""
    due: str | None = None


class BacklogPatch(BaseModel):
    title: str | None = None
    detail: str | None = None
    owner: str | None = None
    status: str | None = None
    due: str | None = None  # "" clears it
    note: str = ""


@app.post("/api/backlog/{owner}")
def add_backlog_item(owner: str, body: BacklogAdd) -> dict[str, Any]:
    o, bl = _backlog_for(owner)
    try:
        bl.add(body.title, detail=body.detail, owner=body.owner, by="user", due=body.due)
    except backlog_mod.BacklogError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _backlog_json(o, bl)


@app.patch("/api/backlog/{owner}/{item_id}")
def patch_backlog_item(owner: str, item_id: str, body: BacklogPatch) -> dict[str, Any]:
    o, bl = _backlog_for(owner)
    fields = body.model_dump(exclude={"note"}, exclude_none=True)
    if body.due == "":
        fields["due"] = ""  # clear
    try:
        it = bl.update(item_id, by="user", note=body.note, **fields)
    except backlog_mod.BacklogError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not it.open:
        _resolve_due_lines(owner, it.id)
    return _backlog_json(o, bl)


def _resolve_due_lines(owner: str, item_id: str) -> None:
    for r in db.inbox(state="open", limit=5000):
        if r["key"].startswith(f"due:{owner}:{item_id}:"):
            db.mark_inbox(r["key"], resolved=utc_now())


def backlog_due_lines() -> int:
    """An Inbox line for each open item that has come due — once per item and due date.
    Closing the item (or moving its date) resolves the line."""
    lines = {r["key"]: r for r in db.inbox(state="all", limit=5000) if r["key"].startswith("due:")}
    n = 0
    for o in _backlog_owners():
        for it in backlog_mod.Backlog(o["home"]).items():
            prefix = f"due:{o['owner']}:{it.id}:"
            key = prefix + (it.due or "")
            for k, r in lines.items():  # a closed item, or an older due date
                if k.startswith(prefix) and (not it.open or k != key) and not r.get("resolved_at"):
                    db.mark_inbox(k, resolved=utc_now())
            if not it.overdue() or key in lines:
                continue
            db.upsert_inbox({
                "key": key, "kind": "due", "title": f"{o['name']}: “{it.title}” is due {it.due}",
                "body": it.detail, "who": o["owner"], "run_id": it.last_run or "", "created_at": utc_now(),
            })
            n += 1
    return n


@app.get("/api/schedules")
def list_schedules() -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    st = _schedules_state()
    out = []
    for r in recipes_lib.list():
        if not r.schedule.strip():
            continue
        nxt = schedule_mod.next_fire(r.schedule, now, settings.timezone)
        out.append({
            "id": r.id, "name": r.name, "schedule": r.schedule, "enabled": r.schedule_enabled and settings.schedules_enabled,
            "valid": schedule_mod.valid(r.schedule), "describe": schedule_mod.describe(r.schedule),
            "next": nxt.isoformat() if nxt else None, "deliver": r.deliver, **st.get(r.id, {}),
        })
    return out


@app.post("/api/settings/test-slack")
def test_slack() -> dict[str, Any]:
    # The same route everything else takes: the bot when two-way Slack is set up, else the webhook.
    ok, detail, _, _ = _slack_out("Swarm Studio is connected. Scheduled briefings and `swarm notify` will land here.", title="Swarm Studio")
    if not ok:
        raise HTTPException(422, detail)
    return {"ok": True, "detail": detail}


class NotifyBody(BaseModel):
    text: str
    title: str | None = None
    run_id: str = ""


@app.post("/api/notify")
def notify(body: NotifyBody) -> dict[str, Any]:
    """`swarm notify` from inside a run. As the bot (two-way Slack), the message is tied to its
    run, so a reply under it reaches that run's agent; else through the webhook."""
    if not body.text.strip():
        raise HTTPException(422, "nothing to send")
    ok, detail, stamps, channel = _slack_out(body.text, title=body.title)
    if not ok:
        raise HTTPException(422, detail)
    if stamps and channel and body.run_id and db.run(body.run_id):
        _map_slack_parts(channel, stamps, "run", body.run_id)
    return {"ok": True, "detail": detail, "via": "bot" if stamps else "webhook"}


# ---------------------------------------------------------------------------
# Settings, retention, pinning, continuation
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Questions and the Inbox
# ---------------------------------------------------------------------------


class AnswerBody(BaseModel):
    answer: str = ""
    decision: str = ""  # approvals: approve | reject | revise
    via: str = "studio"  # "slack" when the answer came from the question's own thread


def _run_dir_for(run_id: str) -> Path:
    row = db.run(run_id) or {}
    return Path(row.get("run_dir") or (RUNS_DIR / run_id))


@app.get("/api/inbox")
def list_inbox(state: str = "open", limit: int = 200) -> dict[str, Any]:
    items = db.inbox(state=state, limit=limit)
    live = {f"q:{q['id']}": q for q in db.questions(limit=500)}
    for it in items:
        q = live.get(it["key"])
        if q is not None:
            it["question"] = q
    return {"items": items, **db.inbox_counts()}


@app.post("/api/inbox/{key:path}/read")
def mark_inbox_read(key: str) -> dict[str, Any]:
    db.mark_inbox(key, read=utc_now())
    return db.inbox_counts()


@app.post("/api/inbox/read-all")
def mark_inbox_all_read() -> dict[str, Any]:
    db.mark_inbox_all_read(utc_now())
    return db.inbox_counts()


@app.get("/api/questions")
def list_questions(status: str | None = None, run_id: str | None = None) -> list[dict[str, Any]]:
    return db.questions(status=status, run_id=run_id)


@app.post("/api/questions/{qid}/answer")
def answer_question(qid: str, body: AnswerBody) -> dict[str, Any]:
    from swarm import questions as q_mod  # noqa: PLC0415

    row = db.question(qid)
    if row is None:
        raise HTTPException(404, f"question {qid} not found")
    if not (body.answer.strip() or body.decision.strip()):
        raise HTTPException(422, "an answer needs some text (or a decision)")
    run_dir = _run_dir_for(row["run_id"])
    # The file is authoritative: an already-answered (or expired) question is not
    # answered twice, whatever the database says.
    existing = q_mod.get(run_dir, qid)
    if existing is None:
        raise HTTPException(404, f"question {qid} is not in {run_dir}")
    if existing.status != "open":
        raise HTTPException(409, f"question {qid} is already {existing.status}")
    q = q_mod.answer(run_dir, qid, body.answer, decision=body.decision)
    if q is None or q.status != "answered":
        raise HTTPException(409, f"question {qid} could not be answered")
    data = q.model_dump(mode="json")
    db.upsert_question(data)
    db.mark_inbox(f"q:{qid}", resolved=utc_now())
    if body.via != "slack":
        _note_answer_in_slack(qid, q)
    bus.emit(Event(
        kind="question.answered", run_id=row["run_id"], harness_id=(db.run(row["run_id"]) or {}).get("harness_id") or "",
        message=f"answered {qid}: {q.answer[:200]}", data={"question": data},
    ))
    resumed = False
    try:
        st = RunState.load(run_dir)
        if st.status == "paused":
            resume_run(row["run_id"])
            resumed = True
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"could not resume after answering {qid}: {exc}", file=sys.stderr)
    return {"question": data, "resumed": resumed}


def expire_questions(now: datetime | None = None) -> int:
    """Fail runs parked on a question nobody answered in time."""
    from swarm import questions as q_mod  # noqa: PLC0415

    hours = settings.question_timeout_h
    if not hours:
        return 0
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(hours=hours)
    gone = 0
    for row in db.questions(status="open", limit=500):
        try:
            asked = datetime.fromisoformat(row["asked_at"])
        except (TypeError, ValueError):
            continue
        if asked.tzinfo is None:
            asked = asked.replace(tzinfo=timezone.utc)
        if asked >= cutoff:
            continue
        run_dir = _run_dir_for(row["run_id"])
        q_mod.set_status(run_dir, row["qid"], "expired")
        db.upsert_question({**row, "status": "expired"})
        db.mark_inbox(f"q:{row['qid']}", resolved=utc_now())
        try:
            st = RunState.load(run_dir)
            if st.status == "paused" and st.paused_on == row["qid"]:
                st.finish("failed", error=f"no answer to {row['qid']} within {hours}h")
                db.upsert_run(st.model_dump(mode="json"))
                _after_run(st)
        except Exception as exc:  # noqa: BLE001
            print(f"could not fail run for expired {row['qid']}: {exc}", file=sys.stderr)
        gone += 1
    return gone


@app.get("/api/settings")
def get_settings() -> dict[str, Any]:
    return {
        **settings.model_dump(), "path": str(SETTINGS_PATH), "effective_max_concurrent": scheduler.max_workers,
        "env_file": str(connectors_mod.ENV_FILE), "env_file_exists": connectors_mod.ENV_FILE.exists(),
        "connectors": connectors_mod.status(agents_lib.root),
        "slack_from_env": bool(os.environ.get("SWARM_SLACK_WEBHOOK", "").strip()) and not settings.slack_webhook_url.strip(),
        "slack": _slack_status(),
        # Ids used by both a standing agent and a team (only by editing files: the studio refuses it).
        "id_clashes": sorted({a.id for a in agents_lib.list()} & {t.id for t in teams_lib.list()}),
        "coding_agent": _coding_agent_status(),
    }


def _coding_agent_status() -> dict[str, Any]:
    """What runs use when nothing names a coding agent, and why."""
    from swarm import coding_agent  # noqa: PLC0415

    provider, model = coding_agent.studio_default()
    return {"provider": provider, "model": model, "chosen": bool(settings.default_provider.strip()),
            "installed": coding_agent.installed()}


@app.put("/api/settings")
def put_settings(body: dict[str, Any]) -> dict[str, Any]:
    global settings  # noqa: PLW0603
    try:
        settings = settings_mod.save(SETTINGS_PATH, settings_mod.Settings.model_validate(body))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, str(exc)) from exc
    _apply_settings_env()
    return get_settings()


@app.post("/api/settings/cleanup")
def cleanup_now() -> dict[str, Any]:
    return run_cleanup()


@app.post("/api/runs/{run_id}/pin")
def pin_run(run_id: str, pinned: bool = True) -> dict[str, Any]:
    if db.run(run_id) is None:
        raise HTTPException(404, "run not found")
    db.set_pinned(run_id, pinned)
    return {"run_id": run_id, "pinned": pinned}


class ContinueBody(BaseModel):
    task: str
    workspace: str | None = None


def continuation_inputs(prev: RunState, task: str) -> dict[str, Any]:
    """Launch inputs for a follow-up run: the previous run's inputs carried over,
    the new task. The previous run's CONTENT is not copied here — the engine
    digests it at run time and gives each session owner its own slice."""
    inputs: dict[str, Any] = dict(prev.inputs)
    inputs.pop("conversation_so_far", None)
    inputs.pop("continuation", None)
    inputs["task"] = task
    return inputs


@app.post("/api/runs/{run_id}/continue")
def continue_run(run_id: str, body: ContinueBody) -> dict[str, Any]:
    """A new run of the same who × process, in the same workspace, briefed with the previous outcome."""
    detail = _run_detail(run_id)
    prev = RunState.model_validate(detail["state"])
    if prev.status in ("running", "pending"):
        raise HTTPException(409, "the run is still going — continue it once it has finished")
    who = prev.team_id
    if not who:
        raise HTTPException(422, "only runs launched from a team or a standing agent can be continued")
    launch = LaunchRun(
        team_id=None if who.startswith("agent:") else who,
        agent_id=who[6:] if who.startswith("agent:") else None,
        process_id=prev.process_id,
        workspace=body.workspace or prev.workspace,
        inputs=continuation_inputs(prev, body.task),
        title=body.task.strip().splitlines()[0][:90] if body.task.strip() else None,
    )
    # `continues` must be on the state BEFORE the runner starts (it digests at
    # startup), so launch with the link already set.
    launch.continues = run_id
    result = launch_run(launch)
    return _run_detail(result["state"]["run_id"])


@app.get("/api/runs/{run_id}/board")
def run_board(run_id: str) -> dict[str, Any]:
    detail = _run_detail(run_id)
    path = Path(detail["state"]["run_dir"]) / "board.json"
    if not path.exists():
        return BoardSnapshot(run_id=run_id).model_dump(mode="json") | {"counts": {}}
    snap = BoardSnapshot.model_validate_json(path.read_text(encoding="utf-8"))
    return snap.model_dump(mode="json") | {"counts": snap.counts()}


# ---------------------------------------------------------------------------
# System
# ---------------------------------------------------------------------------


@app.get("/api/providers")
def providers() -> list[dict[str, Any]]:
    load_custom(LIBRARY_DIR)
    return list_providers()


@app.get("/api/system")
def system_info() -> dict[str, Any]:
    version = None
    try:
        version = subprocess.run(
            [os.getenv("CLAUDE_CODE_PATH", "claude"), "--version"],
            capture_output=True, text=True, timeout=15, check=False,
        ).stdout.strip()
    except Exception:  # noqa: BLE001
        pass
    return {
        "claude_version": version,
        "library_dir": str(LIBRARY_DIR),
        "runs_dir": str(RUNS_DIR),
        "inbox": db.inbox_counts(),
        "scheduler": scheduler.snapshot(),
        "api_key_present": bool(os.getenv("ANTHROPIC_API_KEY")),
        "factory": _factory_json(),
    }


def _factory_json() -> dict[str, Any]:
    cfg = factory_mod.config()
    default_ws = cfg.default_workspace()
    return {
        "id": cfg.id,
        "name": cfg.name,
        "kind": cfg.kind,
        "description": cfg.description,
        "root": str(factory_mod.root()),
        "kernel_version": cfg.kernel_version,
        "features": cfg.features,
        "workspaces": [{**w.model_dump(), "abs_path": str(p), "exists": p.exists()} for w, p in cfg.workspace_paths()],
        "default_workspace": str(default_ws) if default_ws else None,
        "modules": MODULES.describe(),
        "theme": cfg.theme,
    }


# ---------------------------------------------------------------------------
# Modules: their settings, and their routers under /api/m/<id>
# ---------------------------------------------------------------------------


@app.get("/api/factory")
def factory_info() -> dict[str, Any]:
    return _factory_json()


@app.get("/api/modules/settings")
def get_module_settings() -> dict[str, Any]:
    return {"values": modules_mod.module_settings(), "schemas": {m.id: m.settings_schema for m in MODULES.all() if m.settings_schema}}


@app.put("/api/modules/{module_id}/settings")
def put_module_settings(module_id: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        return modules_mod.save_module_settings(module_id, body)
    except KeyError as exc:
        raise HTTPException(404, f"module {module_id} not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


for _m in MODULES.all():
    for _router in _m.routers:
        app.include_router(_router, prefix=f"/api/m/{_m.id}")

from server.views import router as _views_router  # noqa: E402 — the app's own screens

app.include_router(_views_router)


# ---------------------------------------------------------------------------
# WebSockets
# ---------------------------------------------------------------------------


@app.websocket("/ws/runs/{run_id}")
async def ws_run(ws: WebSocket, run_id: str, after: int = 0) -> None:
    await ws.accept()
    q = hub.subscribe(run_id)
    try:
        # Backfill first so a reconnecting client never sees a gap, then live.
        backlog = db.events(run_id, after_seq=after, limit=10000)
        for e in backlog:
            await ws.send_text(json.dumps(e, default=str))
        await ws.send_text(json.dumps({"kind": "sync", "run_id": run_id, "last_seq": db.last_seq(run_id)}))
        while True:
            payload = await q.get()
            await ws.send_text(payload)
    except WebSocketDisconnect:
        pass
    finally:
        hub.unsubscribe(run_id, q)


@app.websocket("/ws/swarm")
async def ws_swarm(ws: WebSocket) -> None:
    await ws.accept()
    q = hub.subscribe("*")
    try:
        while True:
            payload = await q.get()
            await ws.send_text(payload)
    except WebSocketDisconnect:
        pass
    finally:
        hub.unsubscribe("*", q)


# ---------------------------------------------------------------------------
# Studio static build (production) — dev uses Vite's proxy instead
# ---------------------------------------------------------------------------

if STUDIO_DIST.exists():
    app.mount("/assets", StaticFiles(directory=STUDIO_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str) -> FileResponse:
        target = STUDIO_DIST / full_path
        if full_path and target.exists() and target.is_file():
            return FileResponse(target)
        return FileResponse(STUDIO_DIST / "index.html")
