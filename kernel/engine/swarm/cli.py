"""Terminal entry point — run, resume, validate and list harnesses without the UI.

    swarm list
    swarm validate builder
    swarm run builder --workspace ../myproj --input docs_path=./docs
    swarm resume BUILDE-1A2B3C4D
    swarm serve --port 8710

The studio server drives the same ``Runner``; this exists so an overnight run
can be launched from a shell (or a supervisor loop) on a box with no browser.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Force UTF-8 on our own streams before anything prints: a Windows console
# defaults to cp1252 and a doc title with non-ASCII would raise on the print.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, OSError, ValueError):
        pass

from swarm.events import EventBus, JsonlFileSink, stdout_sink
from swarm.rate_limit import RateLimitExit
from swarm.registry import Library, load_spec
from swarm.runner import Runner, create_run, prepare_inputs
from swarm.state import RunState

EXIT_RATE_LIMITED = 75  # EX_TEMPFAIL — a supervisor relaunches after the window reopens

from swarm import factory as _factory  # noqa: E402

ROOT = _factory.root()
DEFAULT_LIBRARY = Path(os.getenv("SWARM_LIBRARY", ROOT / "harnesses"))
DEFAULT_RUNS = Path(os.getenv("SWARM_RUNS", ROOT / "runs"))
DEFAULT_AGENTS = Path(os.getenv("SWARM_AGENTS", ROOT / "agents"))


def _parse_inputs(pairs: list[str], spec=None) -> dict[str, object]:
    """key=value pairs. Only inputs the spec declares as `path_list` are split on commas: a task
    or any other text keeps its commas."""
    lists = {i.name for i in getattr(spec, "inputs", []) if i.kind == "path_list"} if spec is not None else set()
    out: dict[str, object] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise SystemExit(f"--input expects key=value, got {pair!r}")
        out[key] = [v.strip() for v in value.split(",") if v.strip()] if key in lists else value
    return out


def _resolve_harness(lib: Library, ref: str):
    p = Path(ref)
    if p.is_dir() and (p / "harness.yaml").exists():
        spec = load_spec(p)
        return spec, p
    entry = lib.get(ref)
    return entry.spec, entry.dir


def cmd_list(args: argparse.Namespace) -> int:
    from swarm.org import ProcessLibrary, TeamLibrary, default_roots

    troot, proot = default_roots()
    print("teams:")
    for t in TeamLibrary(troot).list():
        print(f"  {t.id:<18} {t.name:<24} {len(t.roles)} roles" + (f", reaches {', '.join(r.id for r in t.roles if r.external)}" if any(r.external for r in t.roles) else ""))
    print("processes:")
    for p in ProcessLibrary(proot).list():
        print(f"  {p.id:<18} {p.name:<24} {len(p.steps)} steps" + (f", default team {p.default_team}" if p.default_team else ""))
    print("pipeline harnesses (advanced):")
    lib = Library(args.library)
    for e in lib.list():
        flag = "  " if not e.problems else "! "
        print(f"{flag}{e.id:<20} {e.spec.name:<32} {len(e.spec.phases)} phases, {len(e.spec.agents)} agents")
        for p in e.problems[:3]:
            print(f"     - {p}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    lib = Library(args.library)
    spec, _ = _resolve_harness(lib, args.harness)
    problems = spec.validate_graph()
    for p in problems:
        print(f"- {p}")
    print("OK" if not problems else f"{len(problems)} problem(s)")
    return 0 if not problems else 1


def cmd_check(args: argparse.Namespace) -> int:
    """Check a team, process, agent or recipe file: what the studio's editor would report."""
    from swarm import assist  # noqa: PLC0415

    _, problems = assist.check(Path(args.file).expanduser().resolve())
    for p in problems:
        print(f"- {p}")
    print("OK: no problems" if not problems else f"{len(problems)} problem(s)")
    return 0 if not problems else 1


def _execute(state: RunState, spec, harness_dir: Path, lib: Library, on_limit: str | None) -> int:
    bus = EventBus()
    bus.subscribe(stdout_sink)
    bus.subscribe(JsonlFileSink(str(Path(state.run_dir) / "events.jsonl")))
    if not os.environ.get("SWARM_SERVER_URL"):
        # No server to report to: the factory's modules see this run's events here.
        from swarm import modules as modules_mod  # noqa: PLC0415

        bus.subscribe(modules_mod.load().emit)
    runner = Runner(spec, harness_dir, state, bus, library=lib, on_limit=on_limit)
    try:
        final = runner.run()
    except RateLimitExit as exc:
        print(f"\nrate limited — exiting {EXIT_RATE_LIMITED} for supervisor relaunch: {exc}", file=sys.stderr)
        return EXIT_RATE_LIMITED
    print(f"\nrun {final.run_id}: {final.status}  cost ${final.total_cost_usd:.2f}  dir {final.run_dir}")
    return 0 if final.status == "completed" else 1


def cmd_run(args: argparse.Namespace) -> int:
    lib = Library(args.library)
    if args.team:
        from swarm.org import ProcessLibrary, TeamLibrary, compose, default_roots, problems_for

        troot, proot = default_roots()
        team = TeamLibrary(troot).get(args.team)
        if team is None:
            print(f"no team {args.team!r} in {troot}", file=sys.stderr)
            return 1
        process = ProcessLibrary(proot).get(args.process) if args.process else None
        if args.process and process is None:
            print(f"no process {args.process!r} in {proot}", file=sys.stderr)
            return 1
        for p in problems_for(team, process):
            print(f"- {p}", file=sys.stderr)
        if problems_for(team, process):
            return 1
        spec, hdir = compose(team, process), TeamLibrary(troot).dir_for(team.id)
    else:
        if not args.harness:
            print("give a harness id, or --team TEAM [--process PROCESS]", file=sys.stderr)
            return 1
        spec, hdir = _resolve_harness(lib, args.harness)
    problems = spec.validate_graph()
    if problems:
        for p in problems:
            print(f"- {p}", file=sys.stderr)
        return 1
    from swarm.playbook import lead_home

    workspace = args.workspace
    if workspace in (None, "") and not lead_home(spec):
        from swarm import factory as factory_mod  # noqa: PLC0415

        dflt = factory_mod.config().default_workspace()
        if dflt:
            workspace = str(dflt)
            print(f"workspace: {workspace} (the factory's)")
    if workspace in (None, "", "."):
        home = lead_home(spec)
        if home:
            from swarm.agents_lib import AgentLibrary

            agent = AgentLibrary(args.agents).get(spec.playbook.role("lead").ref)  # type: ignore[union-attr]
            workspace = str(AgentLibrary(args.agents).ensure_home(agent)) if agent else home
            print(f"workspace: {workspace} (the lead agent's home)")
    from swarm import branches as branches_mod  # noqa: PLC0415
    from swarm import factory as _fm  # noqa: PLC0415

    plan = None
    run_id = args.run_id or None
    use_branch = args.isolation == "branch" or (args.isolation is None and _fm.has("branches") and not lead_home(spec))
    if use_branch:
        from swarm.runner import new_run_id  # noqa: PLC0415

        run_id = run_id or new_run_id(spec.id.upper()[:6])
        plan = branches_mod.prepare(workspace or ".", run_id, str(_parse_inputs(args.input, spec).get("task") or ""))
        if plan is not None:
            workspace = str(plan.workspace)
            print(f"working on branch {plan.repos[0]['branch']} in {plan.workspace}")
    state = create_run(
        spec, hdir, workspace=workspace or ".", inputs=_parse_inputs(args.input, spec), runs_root=args.runs, run_id=run_id
    )
    if plan is not None:
        branches_mod.save(state.run_dir, plan)
    if args.team:
        state.update(team_id=args.team, process_id=args.process)
    input_problems = prepare_inputs(spec, state)
    if input_problems:
        for p in input_problems:
            print(f"- {p}", file=sys.stderr)
        state.finish("failed", error="; ".join(input_problems))
        return 1
    return _execute(state, spec, hdir, lib, args.on_limit)


def cmd_resume(args: argparse.Namespace) -> int:
    lib = Library(args.library)
    run_dir = Path(args.runs) / args.run_id
    state = RunState.load(run_dir)
    spec = load_spec(Path(state.harness_dir))
    snapshot = run_dir / "harness.snapshot.yaml"
    if snapshot.exists() and not args.latest_spec:
        import yaml

        from swarm.spec import HarnessSpec

        spec = HarnessSpec.model_validate(yaml.safe_load(snapshot.read_text(encoding="utf-8")))
    return _execute(state, spec, Path(state.harness_dir), lib, args.on_limit)


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from swarm import connectors

    loaded = connectors.load()
    print(f"connectors: {loaded if loaded else 'no engine/.env (copy .env.example)'} · " + ", ".join(f"{c['name']}={'set' if c['set'] else 'missing'}" for c in connectors.status(args.agents)), file=sys.stderr)
    os.environ.setdefault("SWARM_LIBRARY", str(args.library))
    os.environ.setdefault("SWARM_RUNS", str(args.runs))
    os.environ.setdefault("SWARM_AGENTS", str(args.agents))
    # Agent sessions launched by this server inherit the URL, so `swarm ask`
    # child runs report their events back and appear on the monitor.
    os.environ.setdefault("SWARM_SERVER_URL", f"http://{args.host}:{args.port}")
    uvicorn.run("server.app:app", host=args.host, port=args.port, reload=args.reload)
    return 0


# ---------------------------------------------------------------------------
# Shared agents: ask (consult, answers only) / tell (delegate, may act)
# ---------------------------------------------------------------------------


class _HttpSink:
    """Best-effort event forwarding to a running studio server."""

    def __init__(self, base_url: str) -> None:
        import queue
        import threading

        self._url = base_url.rstrip("/")
        self._q: queue.Queue = queue.Queue()
        self._dead = False
        threading.Thread(target=self._pump, daemon=True).start()

    def __call__(self, event) -> None:
        if not self._dead:
            self._q.put(event.to_json())

    def _pump(self) -> None:
        import json
        import urllib.request

        while True:
            batch = [self._q.get()]
            try:
                while len(batch) < 50:
                    batch.append(self._q.get_nowait())
            except Exception:  # noqa: BLE001
                pass
            body = ("[" + ",".join(batch) + "]").encode("utf-8")
            req = urllib.request.Request(self._url + "/api/ingest/events", data=body, headers={"Content-Type": "application/json"}, method="POST")
            try:
                urllib.request.urlopen(req, timeout=5).read()
            except Exception:  # noqa: BLE001
                self._dead = True
                return
            finally:
                for _ in batch:
                    self._q.task_done()

    def post_run(self, state: RunState) -> None:
        import urllib.request

        req = urllib.request.Request(self._url + "/api/ingest/run", data=state.model_dump_json().encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        try:
            urllib.request.urlopen(req, timeout=5).read()
        except Exception:  # noqa: BLE001
            pass

    def flush(self, timeout_s: float = 10.0) -> None:
        """Wait until every queued event has been POSTed — not merely taken off the
        queue: the last batch is often still in flight when the queue looks empty,
        and the process exiting then drops it (a closed question stayed open)."""
        import time

        deadline = time.monotonic() + timeout_s
        while self._q.unfinished_tasks and not self._dead and time.monotonic() < deadline:
            time.sleep(0.05)


def _consult(agent_id: str, text: str, kind: str, args: argparse.Namespace) -> int:
    """Run one session of a shared agent in its home and print its answer."""
    from swarm.agents_lib import AgentLibrary
    from swarm.playbook import consult_spec

    lib = Library(args.library)
    agents = AgentLibrary(args.agents)
    agent = agents.get(agent_id)
    if agent is None:
        print(f"no shared agent {agent_id!r} in {agents.root}", file=sys.stderr)
        return 2
    home = agents.ensure_home(agent)
    spec = consult_spec(agent_id, kind)
    parent = os.environ.get("SWARM_RUN_ID")
    prefix = ("ASK" if kind == "consult" else "TELL")
    state = create_run(spec, agents.dir_for(agent_id), workspace=home, inputs={"task": text}, runs_root=args.runs, run_id=f"{prefix}-{agent_id[:8].upper()}-{_short()}")
    if parent:
        state.update(parent_run_id=parent)
    prepare_inputs(spec, state)

    bus = EventBus()
    bus.subscribe(JsonlFileSink(str(Path(state.run_dir) / "events.jsonl")))
    if not args.quiet:
        bus.subscribe(lambda e: print(f"  · {e.kind.value} {e.message}", file=sys.stderr) if e.kind.value in ("agent.started", "agent.tool_use", "agent.finished", "agent.failed", "ratelimit.wait") else None)
    http = _HttpSink(os.environ["SWARM_SERVER_URL"]) if os.environ.get("SWARM_SERVER_URL") else None
    if http:
        bus.subscribe(http)
        http.post_run(state)
    runner = Runner(spec, agents.dir_for(agent_id), state, bus, library=lib)
    try:
        final = runner.run()
    except RateLimitExit as exc:
        print(f"rate limited: {exc}", file=sys.stderr)
        return EXIT_RATE_LIMITED
    finally:
        if http:
            http.flush()
            http.post_run(state)
    if final.status == "paused" and parent:
        # The consulted agent needs the person. Its caller is the one who will act on
        # the answer, so the question moves up to the caller's run: one question in
        # the Inbox, and answering it resumes the caller's conversation.
        moved = _hand_question_up(state, agent_id, bus)
        if http:
            http.flush()
            http.post_run(state)
        if moved is not None:
            print(
                f"{agent_id} needs a decision only the user can make, so it is now your question ({moved.id}):\n"
                f'  "{moved.one_line}"' + (f"  options: {' | '.join(moved.options)}" if moved.options else "") + "\n"
                "Do not ask it again yourself. Stop now: write your note with what you have done and what you are\n"
                "waiting on. The run pauses and you will be resumed in this same conversation with the answer —\n"
                f"then use it, or consult {agent_id} again with it."
            )
            return 0
    answer = ""
    handoff = final.artifact("handoff_final")
    if handoff and Path(handoff).exists():
        answer = Path(handoff).read_text(encoding="utf-8", errors="replace").strip()
    if not answer:
        # Fall back to the agent's last words in the transcript.
        for ev in reversed(list(__import__("swarm.events", fromlist=["load_jsonl_events"]).load_jsonl_events(str(Path(state.run_dir) / "events.jsonl")))):
            if ev.kind.value == "agent.finished":
                answer = str(ev.data.get("output") or ev.message)
                break
    if final.status != "completed":
        print(f"[{agent_id} {kind} session {final.status}: {final.error}]", file=sys.stderr)
    print(answer or f"[{agent_id} returned no answer]")
    return 0 if final.status == "completed" else 1


def _hand_question_up(child: RunState, agent_id: str, bus: EventBus):
    """Re-ask a consulted agent's open question in the calling run; close it in the consult."""
    from swarm import questions as q_mod
    from swarm.events import Event, EventKind
    from swarm.mail import run_dir_from_env

    open_qs = q_mod.open_questions(child.run_dir)
    if not open_qs:
        return None
    q = open_qs[0]
    caller = os.environ.get("SWARM_ROLE") or "lead"
    up = q_mod.ask(
        run_dir_from_env(), q.text,
        run_id=os.environ.get("SWARM_RUN_ID", ""), phase_id=os.environ.get("SWARM_PHASE_ID", ""),
        asked_by=f"{agent_id} (consulted by {caller})", kind=q.kind, options=q.options,
    )
    for c in q_mod.close_open(child.run_dir):
        bus.emit(Event(
            kind=EventKind.QUESTION_CLOSED, run_id=child.run_id, harness_id=child.harness_id,
            message=f"{c.id} handed to the caller as {up.id}", data={"question": c.model_dump(mode="json")},
        ))
    child.finish("completed", error=None)
    return up


def _short() -> str:
    import uuid

    return uuid.uuid4().hex[:6].upper()


HUMAN_IDS = ("user", "me")


def cmd_ask(args: argparse.Namespace) -> int:
    if args.agent in HUMAN_IDS:
        return cmd_ask_user(args)
    return _consult(args.agent, " ".join(args.question), "consult", args)


def cmd_ask_user(args: argparse.Namespace) -> int:
    """Ask the person a question: record it, optionally wait, otherwise tell the agent to stop."""
    from swarm import questions as q_mod
    from swarm.mail import run_dir_from_env

    run_dir = run_dir_from_env()
    options = [*(args.option or []), *(o for o in (args.options or "").split("|") if o.strip())]
    text = " ".join(args.question)
    earlier = q_mod.same_question(run_dir, text, phase_id=os.environ.get("SWARM_PHASE_ID", ""), kind=args.kind)
    if earlier is not None and earlier.status == "answered":
        q_mod.mark_delivered(run_dir, earlier.id)
        print(f"You already asked this ({earlier.id}) and I answered:")
        if earlier.decision:
            print(f"DECISION: {earlier.decision}")
        print(earlier.answer or "(no text)")
        return 0
    if earlier is not None:  # still open: no second card for the same question
        print(f"Question {earlier.id} is already waiting for my answer. Stop now: write your note with what you have done "
              "and what you are waiting on; the run pauses and you will be resumed with my answer.")
        return 0
    q = q_mod.ask(
        run_dir,
        text,
        run_id=os.environ.get("SWARM_RUN_ID", ""),
        phase_id=os.environ.get("SWARM_PHASE_ID", ""),
        asked_by=args.as_role or os.environ.get("SWARM_ROLE", "lead"),
        kind=args.kind,
        options=options,
    )
    wait = max(0.0, float(args.wait or 0))
    if wait:
        from datetime import datetime, timedelta, timezone

        q.wait_until = (datetime.now(timezone.utc) + timedelta(seconds=wait)).isoformat()
        q_mod.save(run_dir, q)
        print(f"asked ({q.id}); waiting up to {int(wait)}s for an answer…", file=sys.stderr)
        got = q_mod.wait_for_answer(run_dir, q.id, wait)
        if got is not None and got.status == "answered":
            q_mod.mark_delivered(run_dir, q.id)  # this session has it; never resend it
            if got.decision:
                print(f"DECISION: {got.decision}")
            print(got.answer or "(no text)")
            return 0
        print(f"no answer within {int(wait)}s — the run will pause on {q.id}.", file=sys.stderr)
    print(
        f"Question {q.id} recorded. Stop now: write your note with what you have done and what you are\n"
        "waiting on. The run pauses (it costs nothing while it waits) and you will be resumed with my\n"
        "answer (in this same conversation, where your coding agent can continue one)."
    )
    return 0


def cmd_tell(args: argparse.Namespace) -> int:
    return _consult(args.agent, " ".join(args.task), "delegate", args)


# ---------------------------------------------------------------------------
# Message bus: `swarm msg ...` / `swarm channel ...` — run by agents inside a run
# ---------------------------------------------------------------------------


def _mailbox():
    from swarm.mail import Mailbox, run_dir_from_env

    return Mailbox(run_dir_from_env())


def _print_msg(m, *, mine: str | None = None) -> None:
    arrow = "→" if m.sender == mine else "←"
    print(f"[{m.id}] {m.ts[11:19]} {m.sender} {arrow} {m.to} ({m.kind}){' re ' + m.reply_to if m.reply_to else ''}\n{m.text}\n")


def cmd_msg(args: argparse.Namespace) -> int:
    from swarm.mail import NotAllowed

    box = _mailbox()
    me = args.as_role
    if not me:
        print("swarm msg: --as <role> is required (either before or after the subcommand)", file=sys.stderr)
        return 2
    try:
        if args.op == "send":
            m = box.send(me, args.to, " ".join(args.text), kind=args.kind or "message", reply_to=args.reply_to)
            print(f"sent {m.id} to {m.to}")
        elif args.op == "ask":
            q, a = box.ask(me, args.to, " ".join(args.text), timeout_s=args.timeout)
            print(f"asked {q.id}")
            if a is None:
                print(f"no answer within {args.timeout:.0f}s — the other side may be busy or not running. Retry with: swarm msg wait --as {me} --from {args.to} --reply-to {q.id}")
                return 3
            _print_msg(a, mine=me)
        elif args.op == "reply":
            orig = box.get(args.message_id)
            if orig is None:
                print(f"no message {args.message_id}", file=sys.stderr)
                return 2
            m = box.send(me, orig.sender, " ".join(args.text), kind="answer", reply_to=orig.id)
            print(f"replied {m.id} to {orig.sender}")
        elif args.op == "inbox":
            msgs = box.inbox(me, mark=not args.peek, unread_only=not args.all)
            if not msgs:
                print("(inbox empty)")
            for m in msgs:
                _print_msg(m, mine=me)
            board_new = box.board(me, mark=False)
            if board_new:
                print(f"({len(board_new)} new notice(s) on the board — `swarm msg board --as {me}`)")
        elif args.op == "post":
            m = box.post(me, " ".join(args.text))
            print(f"posted {m.id} to the board")
        elif args.op == "board":
            posts = box.board(me, mark=not args.peek, unread_only=not args.all, last=args.last)
            if not posts:
                print("(nothing new on the board)")
            for m in posts:
                print(f"[{m.id}] {m.ts[11:19]} {m.sender}: {m.text}\n")
        elif args.op == "wait":
            m = box.wait(me, sender=args.from_role, reply_to=args.reply_to, timeout_s=args.timeout)
            if m is None:
                print(f"nothing within {args.timeout:.0f}s")
                return 3
            _print_msg(m, mine=me)
        elif args.op == "log":
            for m in box.all()[-args.last:]:
                _print_msg(m, mine=me)
    except NotAllowed as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 4
    return 0


def cmd_channel(args: argparse.Namespace) -> int:
    from swarm.mail import NotAllowed

    box = _mailbox()
    if args.op == "list":
        for c in box.channels():
            print(f"  {c.sender} → {c.to}  {c.kind}  ({c.opened_by}){'  ' + c.note if c.note else ''}")
        return 0
    try:
        c = box.open_channel(args.as_role, args.a, args.b, kind=args.kind, note=" ".join(args.note))
        print(f"opened {c.sender} → {c.to} ({c.kind})")
        if args.both:
            c2 = box.open_channel(args.as_role, args.b, args.a, kind=args.kind, note=" ".join(args.note))
            print(f"opened {c2.sender} → {c2.to} ({c2.kind})")
    except NotAllowed as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 4
    return 0


def cmd_login(args: argparse.Namespace) -> int:
    """Open an interactive Claude Code session with a standing agent's MCP servers, so the
    one-time OAuth (Google) or token check (GitHub) happens with engine/.env loaded."""
    import shutil
    import subprocess

    from swarm import connectors
    from swarm.agents_lib import AgentLibrary

    connectors.load()
    lib = AgentLibrary(args.agents)
    agent = lib.get(args.agent)
    if agent is None:
        print(f"no standing agent {args.agent!r}", file=sys.stderr)
        return 2
    mcp = lib.mcp_path(agent)
    if not mcp:
        print(f"{agent.id} has no MCP servers to log in to", file=sys.stderr)
        return 2
    missing = [c["name"] for c in connectors.status(args.agents) if agent.id in c["agents"] and not c["set"] and not c["optional"]]
    if missing:
        print(f"fill these in engine/.env first: {', '.join(missing)}", file=sys.stderr)
        return 3
    claude = shutil.which(os.environ.get("CLAUDE_CODE_PATH", "claude"))
    if not claude:
        print("claude CLI not found on PATH", file=sys.stderr)
        return 2
    print(f"Opening Claude Code with {mcp}.\nAsk it to use the tools — e.g. \"list my calendar for today\" or \"list the repositories you can see\".\n"
          "Google: it prints an authorisation URL the first time — open it, allow read-only access; the token is stored for the agents.\n"
          "Type /exit when the tool works.\n", file=sys.stderr)
    home = lib.ensure_home(agent)
    return subprocess.call([claude, "--mcp-config", mcp], cwd=str(home), env=os.environ.copy())


def _backlog_home(args: argparse.Namespace) -> Path | None:
    if getattr(args, "agent", None):
        from swarm.agents_lib import AgentLibrary

        a = AgentLibrary(args.agents).get(args.agent)
        return a.home_path() if a else None
    if getattr(args, "team", None):
        from swarm.org import TeamLibrary

        t = TeamLibrary(Path(args.library).parent / "teams").get(args.team)
        return t.home_path() if t and t.remembers else None
    env = os.environ.get("SWARM_BACKLOG", "").strip()
    return Path(env) if env else None


def cmd_backlog(args: argparse.Namespace) -> int:
    """The backlog of the agent or team this run belongs to (or --agent / --team)."""
    from swarm.backlog import Backlog, BacklogError

    home = _backlog_home(args)
    if home is None:
        print("no backlog here: only standing agents and teams that keep a memory have one"
              + ("" if os.environ.get("SWARM_RUN_ID") else " (outside a run, pass --agent <id> or --team <id>)"), file=sys.stderr)
        return 2
    in_run = bool(os.environ.get("SWARM_RUN_ID"))
    by = getattr(args, "as_role", None) or os.environ.get("SWARM_BACKLOG_BY") or os.environ.get("SWARM_ROLE") or ("user" if not in_run else "agent")
    run = os.environ.get("SWARM_RUN_ID") or None
    bl = Backlog(home)
    try:
        if args.op == "list":
            items = bl.items() if args.all else bl.open_items()
            if not items:
                print("(the backlog is empty)" if args.all else "(no open items)")
            for i in items:
                extra = "".join([f" · owner {i.owner}" if i.owner else "", f" · due {i.due}" + (" OVERDUE" if i.overdue() else "") if i.due else "",
                                 f" · blocked by {', '.join(i.blocked_by)}" if i.blocked_by else ""])
                print(f"{i.id}  [{i.status}] {i.title}{extra}")
                if args.all and i.detail:
                    print(f"    {i.detail}")
            return 0
        if getattr(args, "due", None) and in_run:
            print("refused: only the person sets due dates. Say in your note which date you would suggest.", file=sys.stderr)
            return 4
        if args.op == "add":
            it = bl.add(" ".join(args.title), detail=args.detail or "", owner=args.owner or "", by=by, run=run, due=args.due, blocked_by=args.blocked_by)
            print(f"added {it.id}: {it.title}")
        elif args.op == "update":
            it = bl.update(args.id, by=by, run=run, note=args.note or "", status=args.status, title=args.title, detail=args.detail,
                           owner=args.owner, blocked_by=args.blocked_by, due=args.due)
            print(f"updated {it.id}: [{it.status}] {it.title}")
        elif args.op == "done":
            it = bl.update(args.id, by=by, run=run, note=args.note or "", status="done")
            print(f"done {it.id}: {it.title}")
    except BacklogError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 4
    return 0


def cmd_notify(args: argparse.Namespace) -> int:
    """Post a message to Slack (the one sanctioned outbound channel).

    Inside a run with the studio up, it goes through the studio: as the bot when two-way
    Slack is set up, tied to the run so a reply under it reaches this agent. Otherwise,
    or when the studio cannot be reached, straight to the webhook."""
    from swarm.notify import post_slack

    if args.file:
        text = Path(args.file).read_text(encoding="utf-8", errors="replace")
    elif args.text:
        text = " ".join(args.text)
    else:
        text = sys.stdin.read()
    server = os.environ.get("SWARM_SERVER_URL", "").rstrip("/")
    if server:
        import json as _json
        import urllib.error
        import urllib.request

        req = urllib.request.Request(
            f"{server}/api/notify", method="POST", headers={"Content-Type": "application/json"},
            data=_json.dumps({"text": text, "title": args.title, "run_id": os.environ.get("SWARM_RUN_ID", "")}).encode("utf-8"),
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                if r.status == 200:
                    print("sent to Slack")
                    return 0
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            print(f"not sent: {detail}", file=sys.stderr)
            return 5
        except OSError:
            pass  # the studio is not reachable: the webhook still works without it
    ok, detail = post_slack(text, title=args.title)
    if ok:
        print("sent to Slack")
        return 0
    print(f"not sent: {detail}", file=sys.stderr)
    return 5


def cmd_agents(args: argparse.Namespace) -> int:
    from swarm.agents_lib import AgentLibrary

    for a in AgentLibrary(args.agents).list():
        print(f"  {a.id:<16} {a.display:<20} home={a.home}  {a.description}")
    return 0


def cmd_interactive(args: argparse.Namespace) -> int:
    from swarm import interactive  # noqa: PLC0415

    wss = interactive.workspaces()
    if args.workspace:
        wss = [Path(args.workspace).resolve()]
    if not wss:
        print("no workspace: this factory lists none in factory.yaml (pass --workspace)", file=sys.stderr)
        return 1
    clis = list(interactive.CLIS) if args.cli == "all" else [args.cli]
    for ws in wss:
        if args.clean:
            removed = interactive.clean(ws, None if args.cli == "all" else args.cli)
            print(f"{ws}: removed {len(removed)} item(s)")
            continue
        for cli in clis:
            plan = interactive.plan(ws, cli)
            names = sorted(plan.files) + [k + "/" for k in sorted(plan.copies)]
            if args.dry_run:
                print(f"{ws} [{cli}] would write {len(names)}: " + ", ".join(names))
            else:
                interactive.apply(plan, cli)
                print(f"{ws} [{cli}] wrote {len(names)}: " + ", ".join(names))
            for n in plan.notes:
                print(f"  note: {n}")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    import shutil as _sh  # noqa: PLC0415

    from swarm import factory as factory_mod  # noqa: PLC0415
    from swarm import modules as modules_mod  # noqa: PLC0415
    from swarm import privacy  # noqa: PLC0415
    from swarm.providers import list_providers  # noqa: PLC0415

    cfg = factory_mod.config()
    root = factory_mod.root()
    problems: list[str] = []
    lines: list[str] = [f"factory {cfg.name} at {root}"]
    repos: dict[str, Path] = {}
    for cand in [root.parent, *[p for _, p in cfg.workspace_paths()]]:
        r = privacy.repo_root(cand) if cand.exists() else None
        if r is not None:
            repos[str(r)] = r
    for w, p in cfg.workspace_paths():
        if not p.exists():
            problems.append(f"workspace {w.id}: {p} does not exist")
    if args.fix:
        for r in repos.values():
            privacy.exclude(r)
    if args.install_hook:
        for r in repos.values():
            lines.append(f"hook {r}: {privacy.install_hook(r)}")
    for r in repos.values():
        rep = privacy.check_repo(r)
        lines.append(f"repo {r}: excluded={'yes' if rep.excluded else 'NO'} hook={rep.hook}")
        if not rep.excluded:
            problems.append(f"{r}: factory paths are not excluded (run `factory doctor --fix`)")
        if rep.tracked:
            problems.append(f"{r}: TRACKED factory files (remove them from git history): {', '.join(rep.tracked[:10])}")
        if rep.visible:
            problems.append(f"{r}: git sees factory files: {', '.join(rep.visible[:10])}")
    reg = modules_mod.load()
    for mid, err in reg.errors.items():
        problems.append(f"module {mid} failed to load: {err.strip().splitlines()[-1] if err.strip() else err}")
    installed = [p["id"] for p in list_providers() if p.get("installed")]
    lines.append("coding agents installed: " + (", ".join(installed) or "none"))
    if not installed:
        problems.append("no coding agent CLI is installed (claude, codex, copilot or pi)")
    if not (root / "knowledge" / "configured.json").exists():
        lines.append("knowledge: not configured yet; run the Configure pipeline (`factory run configure`)")
    if not (root / "studio" / "dist" / "index.html").exists():
        problems.append("studio/dist is missing: build the studio (cd studio && npm ci && npm run build)")
    if not _sh.which("git"):
        problems.append("git is not on PATH")
    print("\n".join(lines))
    for p in problems:
        print(f"PROBLEM: {p}")
    print("ok" if not problems else f"{len(problems)} problem(s)")
    return 0 if not problems else 1


def cmd_gate(args: argparse.Namespace) -> int:
    """Run one of the factory's gates by hand, outside any run."""
    import json as _json  # noqa: PLC0415
    import subprocess as _sp  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    from swarm import factory as factory_mod  # noqa: PLC0415

    gates = factory_mod.gates_dir()
    name = args.name if args.name.endswith(".py") else args.name + ".py"
    script = gates / name
    if not script.is_file():
        avail = sorted(p.stem for p in gates.glob("*.py") if not p.name.startswith("_")) if gates.is_dir() else []
        print(f"no gate {name} in {gates}; available: {', '.join(avail) or 'none'}", file=sys.stderr)
        return 2
    ws = Path(args.workspace).resolve() if args.workspace else (factory_mod.config().default_workspace() or Path.cwd())
    run_dir = Path(tempfile.mkdtemp(prefix="factory-gate-"))
    ctx = {"run_id": "manual", "harness_id": "manual", "harness_dir": str(gates), "workspace": str(ws), "run_dir": str(run_dir),
           "phase_id": args.name, "item": None, "item_id": None, "round": None, "inputs": {}, "vars": {}, "artifacts": {}, "doc_paths": [], "repos": []}
    env = {**os.environ, "SWARM_GATE_CONTEXT": _json.dumps(ctx), "PYTHONIOENCODING": "utf-8"}
    proc = _sp.run([sys.executable, str(script)], cwd=str(ws), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if args.verbose and proc.stderr:
        print(proc.stderr, file=sys.stderr)
    verdict = None
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                verdict = _json.loads(line)
                break
            except ValueError:
                continue
    if verdict is None:
        print(f"FAIL {name}: no verdict ({proc.returncode})\n{(proc.stderr or proc.stdout)[-1500:]}")
        return 1
    print(("PASS " if verdict.get("passed") else "FAIL ") + f"{name}: {verdict.get('reason', '')}")
    if args.verbose and verdict.get("detail"):
        print(_json.dumps(verdict["detail"], indent=2)[:4000])
    return 0 if verdict.get("passed") else 1


def cmd_lifecycle(args: argparse.Namespace) -> int:
    """`factory upgrade` / `harvest` / `change`: done by the metafactory that generated this factory."""
    import shutil as _sh  # noqa: PLC0415
    import subprocess as _sp  # noqa: PLC0415

    from swarm import factory as factory_mod  # noqa: PLC0415

    repo = (factory_mod.config().metafactory or {}).get("repo")
    if not repo or not (Path(repo) / "metafactory" / "pyproject.toml").exists():
        print(f"this factory's metafactory is not reachable ({repo or 'not recorded'}); upgrade, harvest and change run from it", file=sys.stderr)
        return 2
    uv = _sh.which("uv")
    if not uv:
        print("uv is not on PATH", file=sys.stderr)
        return 2
    argv = [uv, "run", "--project", str(Path(repo) / "metafactory"), "msf", args.cmd, str(factory_mod.root()), *args.rest]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("VIRTUAL_ENV", "FACTORY_ROOT"))}
    return _sp.run(argv, env=env, check=False).returncode


def cmd_info(args: argparse.Namespace) -> int:
    import json  # noqa: PLC0415

    from swarm import factory as factory_mod  # noqa: PLC0415
    from swarm import modules as modules_mod  # noqa: PLC0415

    cfg = factory_mod.config()
    out = cfg.model_dump(mode="json")
    out["root"] = str(factory_mod.root())
    out["default_workspace"] = str(cfg.default_workspace() or "")
    out["loaded_modules"] = modules_mod.load().describe()
    print(json.dumps(out, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    from swarm import factory as factory_mod  # noqa: PLC0415
    from swarm import modules as modules_mod  # noqa: PLC0415

    cfg = factory_mod.config()
    ap = argparse.ArgumentParser(prog="factory", description=f"{cfg.name} — software factory engine")
    ap.add_argument("--library", default=str(DEFAULT_LIBRARY), help="harness library directory")
    ap.add_argument("--runs", default=str(DEFAULT_RUNS), help="runs root directory")
    ap.add_argument("--agents", default=str(DEFAULT_AGENTS), help="shared agent library directory")
    ap.add_argument("--quiet", "-q", action="store_true", help="ask/tell: no progress on stderr")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("ask", help="consult a shared agent — or `swarm ask user ...` to ask the person")
    a.add_argument("agent", help="a standing agent id, or `user` / `me` to ask the person I work for")
    a.add_argument("question", nargs="+")
    a.add_argument("--option", action="append", default=None, help="user only: one choice; repeat it for each (works in every shell)")
    a.add_argument("--options", default="", help="user only: pipe-separated choices, e.g. \"yes|no|later\" (bash; on cmd/PowerShell `|` is a pipe — use --option)")
    a.add_argument("--kind", default="question", choices=["question", "approval"], help="user only")
    a.add_argument("--wait", type=float, default=0, help="user only: block this many seconds for an answer before pausing the run")
    a.add_argument("--as", dest="as_role", default=None, help="user only: which role is asking")
    a.set_defaults(fn=cmd_ask)

    t = sub.add_parser("tell", help="delegate to a shared agent — it may act within its remit")
    t.add_argument("agent")
    t.add_argument("task", nargs="+")
    t.set_defaults(fn=cmd_tell)

    sub.add_parser("agents", help="list shared agents").set_defaults(fn=cmd_agents)

    lg = sub.add_parser("login", help="authorise a standing agent's connectors once, interactively (Google OAuth, GitHub token check)")
    lg.add_argument("agent")
    lg.set_defaults(fn=cmd_login)

    n = sub.add_parser("notify", help="post a message to the studio's Slack webhook (agents use this to reach the user)")
    n.add_argument("text", nargs="*", help="the message (markdown); or --file, or stdin")
    n.add_argument("--file", "-f", default=None, help="send this file's contents")
    n.add_argument("--title", "-t", default=None, help="bold first line")
    n.set_defaults(fn=cmd_notify)

    bk = sub.add_parser("backlog", help="work that outlives a run: the backlog of this run's standing agent or team")
    bk.add_argument("--agent", default=None, help="outside a run: this standing agent's backlog")
    bk.add_argument("--team", default=None, help="outside a run: this team's backlog (teams that keep a memory)")
    bk.add_argument("--as", dest="as_role", default=None, help=argparse.SUPPRESS)
    bko = bk.add_subparsers(dest="op", required=True)
    b1 = bko.add_parser("list", help="open items (--all for everything)"); b1.add_argument("--all", action="store_true")
    b2 = bko.add_parser("add", help="add an item"); b2.add_argument("title", nargs="+"); b2.add_argument("--detail", default=None); b2.add_argument("--owner", default=None)
    b2.add_argument("--blocked-by", dest="blocked_by", action="append", default=None); b2.add_argument("--due", default=None, help="YYYY-MM-DD (the person only)")
    b3 = bko.add_parser("update", help="change an item"); b3.add_argument("id"); b3.add_argument("--status", default=None, choices=["todo", "doing", "blocked", "done", "dropped"])
    b3.add_argument("--title", default=None); b3.add_argument("--detail", default=None); b3.add_argument("--owner", default=None)
    b3.add_argument("--blocked-by", dest="blocked_by", action="append", default=None); b3.add_argument("--due", default=None, help="YYYY-MM-DD (the person only)"); b3.add_argument("--note", default=None)
    b4 = bko.add_parser("done", help="close an item"); b4.add_argument("id"); b4.add_argument("--note", default=None)
    bk.set_defaults(fn=cmd_backlog)

    m = sub.add_parser("msg", help="message bus between roles of the current run (agents use this)")
    m.add_argument("--as", dest="as_role", default=None, help="your role id")
    mo = m.add_subparsers(dest="op", required=True)
    s1 = mo.add_parser("send"); s1.add_argument("--as", dest="as_role", default=argparse.SUPPRESS, help=argparse.SUPPRESS); s1.add_argument("to"); s1.add_argument("text", nargs="+"); s1.add_argument("--kind", default=None); s1.add_argument("--reply-to", dest="reply_to", default=None)
    s2 = mo.add_parser("ask"); s2.add_argument("--as", dest="as_role", default=argparse.SUPPRESS, help=argparse.SUPPRESS); s2.add_argument("to"); s2.add_argument("text", nargs="+"); s2.add_argument("--timeout", type=float, default=100)
    s3 = mo.add_parser("reply"); s3.add_argument("--as", dest="as_role", default=argparse.SUPPRESS, help=argparse.SUPPRESS); s3.add_argument("message_id"); s3.add_argument("text", nargs="+")
    s4 = mo.add_parser("inbox"); s4.add_argument("--as", dest="as_role", default=argparse.SUPPRESS, help=argparse.SUPPRESS); s4.add_argument("--peek", action="store_true", help="do not mark as read"); s4.add_argument("--all", action="store_true", help="include already-read")
    s5 = mo.add_parser("wait"); s5.add_argument("--as", dest="as_role", default=argparse.SUPPRESS, help=argparse.SUPPRESS); s5.add_argument("--from", dest="from_role", default=None); s5.add_argument("--reply-to", dest="reply_to", default=None); s5.add_argument("--timeout", type=float, default=100)
    s6 = mo.add_parser("log"); s6.add_argument("--as", dest="as_role", default=argparse.SUPPRESS, help=argparse.SUPPRESS); s6.add_argument("--last", type=int, default=50)
    s7 = mo.add_parser("post", help="post a notice to the run's board"); s7.add_argument("--as", dest="as_role", default=argparse.SUPPRESS, help=argparse.SUPPRESS); s7.add_argument("text", nargs="+")
    s8 = mo.add_parser("board", help="read the run's notice board"); s8.add_argument("--as", dest="as_role", default=argparse.SUPPRESS, help=argparse.SUPPRESS); s8.add_argument("--peek", action="store_true"); s8.add_argument("--all", action="store_true"); s8.add_argument("--last", type=int, default=None)
    m.set_defaults(fn=cmd_msg)

    ch = sub.add_parser("channel", help="channels between roles of the current run (the lead opens them)")
    ch.add_argument("--as", dest="as_role", default="lead")
    cho = ch.add_subparsers(dest="op", required=True)
    c1 = cho.add_parser("open"); c1.add_argument("--as", dest="as_role", default=argparse.SUPPRESS, help=argparse.SUPPRESS); c1.add_argument("a"); c1.add_argument("b"); c1.add_argument("--kind", default="consult", choices=["consult", "delegate", "report", "broadcast"]); c1.add_argument("--both", action="store_true", help="open in both directions"); c1.add_argument("note", nargs="*")
    cho.add_parser("list")
    ch.set_defaults(fn=cmd_channel)

    sub.add_parser("list", help="list teams, processes and pipeline harnesses").set_defaults(fn=cmd_list)

    ck = sub.add_parser("check", help="check a team.yaml, process.yaml, agent.yaml or recipe file")
    ck.add_argument("file")
    ck.set_defaults(fn=cmd_check)

    v = sub.add_parser("validate", help="validate a harness")
    v.add_argument("harness")
    v.set_defaults(fn=cmd_validate)

    r = sub.add_parser("run", help="launch a run: --team TEAM [--process PROCESS], or a pipeline harness id")
    r.add_argument("harness", nargs="?", default=None, help="pipeline harness id or directory (advanced)")
    r.add_argument("--team", default=None, help="team id from teams/")
    r.add_argument("--process", default=None, help="process id from processes/ (omit: the lead decides)")
    r.add_argument("--workspace", default=None, help="the project the swarm works on (default: the lead agent's home, else .)")
    r.add_argument("--input", action="append", default=[], help="key=value (repeatable)")
    r.add_argument("--run-id", dest="run_id", default=None)
    r.add_argument("--on-limit", dest="on_limit", choices=["wait", "exit"], default=None)
    r.add_argument("--branch", dest="isolation", action="store_const", const="branch", default=None, help="work on its own git branch and worktree")
    r.add_argument("--in-place", dest="isolation", action="store_const", const="none", help="work directly in the workspace")
    r.set_defaults(fn=cmd_run)

    rs = sub.add_parser("resume", help="resume an interrupted run")
    rs.add_argument("run_id")
    rs.add_argument("--on-limit", dest="on_limit", choices=["wait", "exit"], default=None)
    rs.add_argument("--latest-spec", dest="latest_spec", action="store_true", help="use the library spec instead of the run's snapshot")
    rs.set_defaults(fn=cmd_resume)

    s = sub.add_parser("serve", help="start the studio server")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=cfg.port)
    s.add_argument("--reload", action="store_true")
    s.set_defaults(fn=cmd_serve)

    ia = sub.add_parser("interactive", help="render the factory's roles, skills and standards for a plain coding-agent session in each workspace")
    ia.add_argument("cli", choices=["claude", "codex", "copilot", "pi", "all"])
    ia.add_argument("--workspace", default=None, help="only this folder (default: every workspace of the factory)")
    ia.add_argument("--dry-run", dest="dry_run", action="store_true")
    ia.add_argument("--clean", action="store_true", help="remove what was rendered")
    ia.set_defaults(fn=cmd_interactive)

    dr = sub.add_parser("doctor", help="check the factory: privacy in every repository, modules, coding agents, studio")
    dr.add_argument("--fix", action="store_true", help="(re)write the git exclusions")
    dr.add_argument("--install-hook", dest="install_hook", action="store_true", help="install a local pre-commit hook refusing factory files")
    dr.set_defaults(fn=cmd_doctor)

    gt = sub.add_parser("gate", help="run one of the factory's gates now (e.g. build_floor, regression_floor, smoke)")
    gt.add_argument("name")
    gt.add_argument("--workspace", default=None)
    gt.add_argument("--verbose", "-v", action="store_true")
    gt.set_defaults(fn=cmd_gate)

    for name, helptext in (("upgrade", "bring this factory to the metafactory's current kernel and modules (keeps local changes; --dry-run)"),
                           ("harvest", "what this factory changed locally, mapped to the metafactory's catalog (--apply to propose it)"),
                           ("change", "add or remove modules of this factory: --add MODULE / --remove MODULE (--dry-run first)")):
        lp = sub.add_parser(name, help=helptext)
        lp.add_argument("rest", nargs=argparse.REMAINDER)
        lp.set_defaults(fn=cmd_lifecycle)

    fi = sub.add_parser("info", help="this factory: identity, workspaces, modules, features (JSON)")
    fi.set_defaults(fn=cmd_info)

    # Module subcommands (agentic access parity: what a module's UI does, an agent can do).
    reg = modules_mod.load()
    taken = set(sub.choices)
    for m, c in reg.commands():
        if c.name in taken:
            print(f"module {m.id}: command {c.name!r} clashes with an existing one; skipped", file=sys.stderr)
            continue
        mp = sub.add_parser(c.name, help=c.help)
        c.setup(mp)
        mp.set_defaults(fn=c.run)
        taken.add(c.name)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
