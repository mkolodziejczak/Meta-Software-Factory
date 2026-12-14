"""The executor: walks a ``HarnessSpec`` and makes it happen.

This is a THIN sequencer, as the Builder-Harness it generalises was. The
intelligence lives in the agents' briefs; the runner only orders invocations,
forwards artifacts, applies gate verdicts, and emits an event for everything it
does. It never judges whether work is *correct* — a gate script or a review
agent does that.

Control flow between phases is expressed with exceptions rather than return
codes because a gate three levels deep in a foreach-inside-an-until must be
able to halt the run, and threading a status through every level is how a
"halt" gets accidentally downgraded to "continue".
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from swarm import expr, prompt as prompt_mod, worktree
from swarm.agent_runner import AgentContext, AgentResult, enforce_billing, execute_agent
from swarm.board import Board, BoardSnapshot
from swarm.providers import get_provider, load_custom
from swarm.providers.base import AgentRequest, StreamMessage
from swarm.events import Event, EventBus, EventKind
from swarm.rate_limit import RateLimitExit
from swarm.spec import (
    AgentPhase,
    AgentSpec,
    DebatePhase,
    ForeachPhase,
    GateOutcome,
    GatePhase,
    GroupPhase,
    HarnessSpec,
    Phase,
    SubharnessPhase,
    UntilPhase,
)
from swarm.state import RunState

if TYPE_CHECKING:
    from swarm.registry import Library


# ---------------------------------------------------------------------------
# Control-flow signals
# ---------------------------------------------------------------------------


class RunHalted(RuntimeError):
    """A gate with ``on_fail: halt`` failed, or a required phase failed."""


class RunCancelled(RuntimeError):
    pass


# How often a running session's questions folder is checked (see _invoke).
QUESTION_POLL_S = 2.0


class WaitingForHuman(RuntimeError):
    """An agent asked the person something. Not a failure: the run parks and resumes."""

    def __init__(self, qid: str, phase_id: str, text: str = "") -> None:
        self.qid = qid
        self.phase_id = phase_id
        self.text = text
        super().__init__(f"{phase_id}: waiting for an answer to {qid}")


class PhaseFailed(RuntimeError):
    def __init__(self, phase_id: str, reason: str) -> None:
        self.phase_id = phase_id
        self.reason = reason
        super().__init__(f"{phase_id}: {reason}")


@dataclass
class TeamMemory:
    """A team whose lead keeps the team's home, in place of a standing agent."""

    id: str


@dataclass
class Scope:
    """Where in the graph we are. Copied down into nested bodies."""

    path: list[str] = field(default_factory=list)
    workspace: str = ""
    item: dict[str, Any] | None = None
    item_id: str | None = None
    round: int | None = None
    # Extra prose handed to the next agent — a failed gate's reason on retry.
    extra_sections: dict[str, str] = field(default_factory=dict)

    def child(self, phase_id: str) -> Scope:
        return replace(self, path=[*self.path, phase_id], extra_sections={})


def new_run_id(prefix: str = "RUN") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


class Runner:
    def __init__(
        self,
        spec: HarnessSpec,
        harness_dir: str | Path,
        state: RunState,
        bus: EventBus,
        *,
        library: Library | None = None,
        cancel: threading.Event | None = None,
        on_limit: str | None = None,
    ) -> None:
        from swarm.coding_agent import resolve  # noqa: PLC0415

        self.spec = resolve(spec)  # the studio's coding agent where the spec names none
        self.harness_dir = Path(harness_dir)
        self.state = state
        self.bus = bus
        self.library = library
        self.cancel = cancel or threading.Event()
        self.on_limit = on_limit or spec.defaults.on_limit
        self._lock = threading.Lock()
        load_custom(library.root if library is not None else None, spec.providers)
        self.board = Board(state.run_id, state.run_dir, on_change=self._board_changed)
        # The message bus: seeded from the team's channels, extended by the lead
        # at runtime, tailed here so every message reaches the monitor.
        from swarm.mail import Mailbox  # noqa: PLC0415

        self.mail = Mailbox(state.run_dir)
        self._mail_offset = 0
        self._chan_offset = 0
        # Questions an agent asks the person mid-session, tailed like the mailbox.
        # Settled ones from before a resume are not announced again (an open one
        # is, harmlessly: the studio dedupes it, and a crash may have lost it).
        from swarm import questions as _q  # noqa: PLC0415

        self._seen_questions: set[str] = {q.id for q in _q.all_questions(state.run_dir) if not q.open}
        self._questions_lock = threading.Lock()
        if spec.playbook is not None:
            from swarm.playbook import seed_channels  # noqa: PLC0415

            seed_channels(spec, self.mail)
            _, self._chan_offset = self.mail.tail_channels(0)  # seeded channels are not "opened at runtime"

    def _poll_mail(self) -> None:
        msgs, self._mail_offset = self.mail.tail(self._mail_offset)
        for m in msgs:
            self.emit(
                EventKind.MESSAGE_SENT, f"{m.sender} → {m.to}: {m.text[:200]}", level="info",
                message_id=m.id, sender=m.sender, to=m.to, msg_kind=m.kind, text=m.text[:4000], reply_to=m.reply_to, thread=m.thread,
            )
        chans, self._chan_offset = self.mail.tail_channels(self._chan_offset)
        for c in chans:
            self.emit(EventKind.CHANNEL_OPENED, f"{c.sender} → {c.to} ({c.kind}) by {c.opened_by}", sender=c.sender, to=c.to, chan_kind=c.kind, opened_by=c.opened_by, note=c.note)

    def _poll_questions(self) -> None:
        """Surface a question the moment it is written, so it can be answered mid-session."""
        from swarm import questions as q_mod  # noqa: PLC0415

        for q in q_mod.all_questions(self.state.run_dir):
            with self._questions_lock:
                if q.id in self._seen_questions:
                    continue
                self._seen_questions.add(q.id)
            self.emit(
                EventKind.QUESTION_ASKED, f"{q.asked_by} asks: {q.one_line}", level="warn",
                phase_id=q.phase_id or None, question=q.model_dump(mode="json"),
            )

    def _heartbeat_hooks(self) -> None:
        self.board.poll_declared()
        self._poll_mail()
        self._poll_questions()

    def _board_changed(self, snap: BoardSnapshot, reason: str) -> None:
        self.emit(
            EventKind.BOARD_UPDATED,
            reason,
            level="debug",
            counts=snap.counts(),
            tasks=[t.model_dump(mode="json") for t in snap.tasks],
        )

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def emit(
        self,
        kind: EventKind,
        message: str = "",
        *,
        scope: Scope | None = None,
        phase_id: str | None = None,
        level: str = "info",
        agent_id: str | None = None,
        **data: Any,
    ) -> None:
        self.bus.emit(
            Event(
                kind=kind,
                message=message,
                level=level,
                run_id=self.state.run_id,
                harness_id=self.spec.id,
                parent_run_id=self.state.parent_run_id,
                phase_id=phase_id,
                phase_path=list(scope.path) if scope else [],
                item=scope.item_id if scope else None,
                round=scope.round if scope else None,
                agent_id=agent_id,
                data=data,
            )
        )

    # ------------------------------------------------------------------
    # Entry
    # ------------------------------------------------------------------

    def run(self) -> RunState:
        resumed = self.state.status not in ("pending",) and any(
            r.status == "passed" for r in self.state.phases.values()
        )
        enforce_billing(self.spec.billing, [get_provider(p) for p in self.spec.providers_used()])
        self.state.update(status="running", started_at=self.state.started_at or _now())
        self.emit(
            EventKind.RUN_RESUMED if resumed else EventKind.RUN_STARTED,
            self.spec.name,
            inputs=self.state.inputs,
            workspace=self.state.workspace,
            run_dir=self.state.run_dir,
            phases=[p.id for p, _ in self.spec.walk()],
        )
        root = Scope(workspace=self.state.workspace)
        # A standing agent leading this run is primed with its memory and its
        # journal of past sessions — continuity the engine guarantees, whatever
        # the previous session remembered to write down.
        # A team that keeps a memory is primed the same way, from the team's home.
        standing = self._standing_agent() or self._team_memory()
        if standing is not None:
            agent, home = standing
            team = isinstance(agent, TeamMemory)
            try:
                from swarm.agents_lib import prime_digest, prime_team_digest  # noqa: PLC0415

                digest = prime_team_digest(agent.id, home) if team else prime_digest(agent, home)
                if Path(self.state.workspace).resolve() != home.resolve():
                    digest = (
                        f"This session works in `{self.state.workspace}`, which is NOT {'the team' if team else 'your'} home. "
                        f"{'The team' if team else 'Your'} memory stays there: read and write it at the absolute paths under "
                        f"`{home}`, never at paths relative to where you are working.\n\n" + digest
                    )
                from swarm import backlog as backlog_mod  # noqa: PLC0415

                sections = {("Team memory" if team else "Your memory"): digest}
                sections["Backlog" if not team else "The team's backlog"] = backlog_mod.section(backlog_mod.Backlog(home).open_items())
                root = replace(root, extra_sections=sections)
                self.emit(EventKind.LOG, f"primed {'team ' if team else ''}{agent.id} from {home}", level="debug", agent=agent.id, home=str(home))
            except Exception as exc:  # noqa: BLE001
                self.emit(EventKind.LOG, f"could not prime {agent.id}: {exc}", level="warn")
        # A continuation: digest the previous run once; each session owner gets
        # the slice for its position (lead / sub-team lead) in _agent_phase.
        self.digest = None
        if self.state.continues:
            try:
                from swarm.continuity import build_digest  # noqa: PLC0415

                self.digest = build_digest(Path(self.state.run_dir).parent / self.state.continues, self.spec)
                if self.digest is not None:
                    self.emit(EventKind.LOG, f"continuing {self.state.continues}: {len(self.digest.steps)} note(s), {len(self.digest.by_role)} role(s) with recorded work", level="debug", continues=self.state.continues)
            except Exception as exc:  # noqa: BLE001
                self.emit(EventKind.LOG, f"could not digest {self.state.continues}: {exc}", level="warn")
            self._inherit_sessions(Path(self.state.run_dir).parent / self.state.continues)
        try:
            self._run_phases(self.spec.phases, root)
        except RunCancelled:
            from swarm import questions as q_mod  # noqa: PLC0415

            q_mod.close_open(self.state.run_dir)  # nobody is waiting for these any more
            self.state.finish("cancelled")
            self.emit(EventKind.RUN_CANCELLED, "cancelled by user", level="warn")
        except RateLimitExit as exc:
            # (not journaled: the session is paused, not over)
            # Durable pause: state already carries the reset time. The supervisor
            # relaunches with --resume when the window reopens.
            self.state.update(status="waiting_rate_limit", error=str(exc))
            raise
        except WaitingForHuman as exc:
            # Parked, not finished: no journal entry, and the worker slot is freed by
            # the scheduler so a question nobody answers costs nothing.
            self.state.update(status="paused", paused_on=exc.qid, error=None)
            self.emit(
                EventKind.RUN_PAUSED, f"waiting for your answer: {exc.text or exc.qid}", level="warn",
                phase_id=exc.phase_id, question=exc.qid,
            )
        except (RunHalted, PhaseFailed) as exc:
            self.state.finish("failed", error=str(exc))
            self._commit_branch("failed")
            self.emit(EventKind.RUN_FAILED, str(exc), level="error", cost_usd=self.state.total_cost_usd)
        except Exception as exc:  # noqa: BLE001 — surface, then re-raise
            self.state.finish("failed", error=f"{type(exc).__name__}: {exc}")
            self.emit(EventKind.RUN_FAILED, f"{type(exc).__name__}: {exc}", level="error")
            raise
        else:
            self.state.finish("completed")
            self._commit_branch("completed")
            self.emit(
                EventKind.RUN_FINISHED,
                f"${self.state.total_cost_usd:.2f}, {self.state.agent_invocations} agent runs",
                cost_usd=self.state.total_cost_usd,
                input_tokens=self.state.total_input_tokens,
                output_tokens=self.state.total_output_tokens,
                agent_invocations=self.state.agent_invocations,
            )
        finally:
            if standing is not None and self.state.status in ("completed", "failed", "cancelled"):
                self._journal(*standing)
        return self.state

    # ------------------------------------------------------------------
    # Standing-agent continuity
    # ------------------------------------------------------------------

    def _standing_agent(self):
        """(agent, home) when a standing agent leads this run, else None."""
        pb = self.spec.playbook
        if pb is None:
            return None
        lead = pb.role("lead")
        if lead is None or not lead.ref:
            return None
        from swarm.agents_lib import AgentLibrary, resolve_ref  # noqa: PLC0415

        agent = resolve_ref(lead.ref)
        if agent is None:
            return None
        # Always the agent's own home: a run given another workspace (a recipe's
        # folder, a project) must not prime from — or journal into — that folder.
        return agent, AgentLibrary().ensure_home(agent)

    def _team_memory(self) -> tuple[TeamMemory, Path] | None:
        """(team, home) when this run's team keeps a memory, else None. The home is
        created on first use and seeded from the team folder's memory/, if any."""
        pb = self.spec.playbook
        if pb is None or not pb.team_home:
            return None
        home = Path(pb.team_home)
        first = not home.exists()
        home.mkdir(parents=True, exist_ok=True)
        seed = Path(self.state.harness_dir) / "memory"
        if first and seed.is_dir():
            shutil.copytree(seed, home / "memory", dirs_exist_ok=True)
        (home / "memory").mkdir(exist_ok=True)
        return TeamMemory(pb.team_id or self.spec.id), home

    def _writable_dirs(self, workspace: str) -> list[str]:
        """Where a session may write besides its working dir: the run dir (handoff
        notes, the board) and, when a standing agent (or a team's memory) lives
        elsewhere, its home."""
        dirs = [str(Path(self.state.run_dir).resolve())]
        standing = self._standing_agent() or self._team_memory()
        if standing is not None and Path(workspace).resolve() != standing[1].resolve():
            dirs.append(str(standing[1].resolve()))
        return dirs

    def _journal(self, agent: Any, home: Path) -> None:
        """Record what this session did in the agent's home — always."""
        from swarm.agents_lib import journal_append, save_session_note  # noqa: PLC0415

        try:
            note = ""
            for art_id in ("handoff_final", *[k for k in self.state.artifacts if k.startswith("handoff_")]):
                p = self.state.artifact(art_id)
                if p and Path(p).exists():
                    note = Path(p).read_text(encoding="utf-8", errors="replace").strip()
                    if note:
                        break
            task = str(self.state.inputs.get("task") or "")
            rid = self.state.run_id
            kind = "consult" if rid.startswith("ASK-") else "delegate" if rid.startswith("TELL-") else "chat" if rid.startswith("CHAT-") else "task"
            # Who this session was for: the person (a direct task or thread), or
            # another agent's run — recorded so the agent's own history says
            # "answered this for the trip_planning team", not just "answered this".
            on_behalf: dict[str, Any] = {"who": "the person I work for"}
            if self.state.parent_run_id:
                on_behalf = {"who": f"run {self.state.parent_run_id}", "run_id": self.state.parent_run_id}
                try:
                    parent = RunState.load(Path(self.state.run_dir).parent / self.state.parent_run_id)
                    who = parent.team_id or parent.harness_id
                    on_behalf["team"] = who
                    on_behalf["who"] = f"the {who} team (run {parent.run_id}{': ' + parent.title if parent.title else ''})"
                except Exception:  # noqa: BLE001
                    pass
            saved = save_session_note(home, rid, f"# Session {rid} — {kind} for {on_behalf['who']}\n\n## Task\n{task}\n\n## Note\n{note or '(no handoff note was written)'}\n") if (note or task) else None
            journal_append(home, {
                "run_id": rid, "ts": _now(), "kind": kind, "status": self.state.status, "task": task[:2000],
                "summary": note[:1500], "note_path": str(saved) if saved else None, "cost_usd": round(self.state.total_cost_usd, 4),
                "error": self.state.error, "for": on_behalf,
            })
            self.emit(EventKind.LOG, f"journaled session into {home / 'journal.jsonl'}", level="debug", agent=agent.id)
        except Exception as exc:  # noqa: BLE001
            self.emit(EventKind.LOG, f"could not journal session: {exc}", level="warn")

    # ------------------------------------------------------------------
    # Sequencing
    # ------------------------------------------------------------------

    def _check_cancel(self) -> None:
        if self.cancel.is_set():
            raise RunCancelled()

    def _run_phases(self, phases: list[Phase], scope: Scope) -> None:
        """Run a body in order, applying gate retry/escalate policies."""
        i = 0
        retries_used: dict[str, int] = {}
        while i < len(phases):
            self._check_cancel()
            phase = phases[i]
            try:
                self._run_phase(phase, scope)
            except _GateRetry as retry:
                used = retries_used.get(phase.id, 0)
                if i == 0 or used >= retry.max_retries:
                    raise RunHalted(
                        f"gate {phase.id} still failing after {used} retr{'y' if used == 1 else 'ies'}: "
                        f"{retry.reason}"
                    ) from None
                retries_used[phase.id] = used + 1
                previous = phases[i - 1]
                self.emit(
                    EventKind.LOG,
                    f"retrying {previous.id} ({used + 1}/{retry.max_retries}) after gate {phase.id} failed",
                    scope=scope,
                    phase_id=phase.id,
                    level="warn",
                )
                # Wipe the previous phase's "passed" so it re-runs, and hand it the
                # gate's reason as context.
                self.state.mark_phase(previous.id, "pending", item=scope.item_id, round=scope.round)
                retry_scope = replace(
                    scope,
                    extra_sections={
                        **scope.extra_sections,
                        f"Gate {phase.id} FAILED — fix this before anything else": retry.reason
                        + ("\n\n```json\n" + json.dumps(retry.detail, indent=2) + "\n```" if retry.detail else ""),
                    },
                )
                self._run_phase(previous, retry_scope, force=True)
                continue  # re-run the gate (same i)
            except _GateEscalate as esc:
                target = self.spec.phase_by_id(esc.target)
                if target is None:
                    raise RunHalted(f"gate {phase.id} escalates to unknown phase {esc.target}") from None
                self.emit(
                    EventKind.LOG,
                    f"escalating to {esc.target}",
                    scope=scope,
                    phase_id=phase.id,
                    level="warn",
                )
                esc_scope = replace(
                    scope, extra_sections={f"Gate {phase.id} FAILED": esc.reason}
                )
                self._run_phase(target, esc_scope, force=True)
            i += 1

    def _should_skip_resume(self, phase: Phase, scope: Scope) -> str | None:
        status = self.state.phase_status(phase.id, item=scope.item_id, round=scope.round)
        if status == "passed" and phase.resumable:
            return "already completed in a previous attempt"
        if phase.once and status in ("passed", "failed"):
            return "marked once; never re-run"
        return None

    def _run_phase(self, phase: Phase, scope: Scope, *, force: bool = False) -> None:
        self._check_cancel()
        if not force:
            skip = self._should_skip_resume(phase, scope)
            if skip:
                self.emit(EventKind.PHASE_SKIPPED, skip, scope=scope, phase_id=phase.id, reason="resume")
                return
        if phase.when and not expr.truthy(phase.when, self._expr_context(scope)):
            self.state.mark_phase(phase.id, "skipped", item=scope.item_id, round=scope.round)
            self.emit(
                EventKind.PHASE_SKIPPED,
                f"when: {phase.when}",
                scope=scope,
                phase_id=phase.id,
                reason="condition",
            )
            return

        self.state.mark_phase(phase.id, "running", item=scope.item_id, round=scope.round)
        self.emit(EventKind.PHASE_STARTED, phase.display, scope=scope, phase_id=phase.id, type=phase.type)
        try:
            if isinstance(phase, AgentPhase):
                self._agent_phase(phase, scope)
            elif isinstance(phase, GatePhase):
                self._gate_phase(phase, scope)
            elif isinstance(phase, ForeachPhase):
                self._foreach_phase(phase, scope)
            elif isinstance(phase, UntilPhase):
                self._until_phase(phase, scope)
            elif isinstance(phase, DebatePhase):
                self._debate_phase(phase, scope)
            elif isinstance(phase, SubharnessPhase):
                self._subharness_phase(phase, scope)
            elif isinstance(phase, GroupPhase):
                self._run_phases(phase.body, scope.child(phase.id))
            else:  # pragma: no cover
                raise PhaseFailed(phase.id, f"unknown phase type {type(phase).__name__}")
        except (_GateRetry, _GateEscalate):
            # Gate policies are handled by the enclosing sequencer; the gate
            # phase itself is recorded failed.
            self.state.mark_phase(phase.id, "failed", item=scope.item_id, round=scope.round)
            raise
        except WaitingForHuman as exc:
            # Not a failure: the phase is held, and a resume re-runs it with the answer.
            self.state.mark_phase(phase.id, "waiting", item=scope.item_id, round=scope.round, question=exc.qid)
            raise
        except (RunHalted, RunCancelled, RateLimitExit):
            self.state.mark_phase(phase.id, "failed", item=scope.item_id, round=scope.round)
            raise
        except PhaseFailed as exc:
            self.state.mark_phase(
                phase.id, "failed", item=scope.item_id, round=scope.round, error=exc.reason
            )
            self.emit(EventKind.PHASE_FAILED, exc.reason, scope=scope, phase_id=phase.id, level="error")
            raise
        self.state.mark_phase(phase.id, "passed", item=scope.item_id, round=scope.round)
        self.emit(EventKind.PHASE_FINISHED, phase.display, scope=scope, phase_id=phase.id)

    # ------------------------------------------------------------------
    # Expression context
    # ------------------------------------------------------------------

    def _expr_context(self, scope: Scope) -> dict[str, Any]:
        st = self.state

        def artifact_ref(name: str) -> expr.ArtifactRef:
            return expr.ArtifactRef(st.artifact(name, item=scope.item_id))

        class _Artifacts:
            def __getattr__(self, name: str) -> expr.ArtifactRef:
                if name.startswith("_"):
                    raise AttributeError(name)
                return artifact_ref(name)

            def __getitem__(self, name: str) -> expr.ArtifactRef:
                return artifact_ref(name)

        phases_ns = expr.Namespace(
            {k: v.status for k, v in st.phases.items()}, default="pending"
        )
        return {
            "state": expr.Namespace({**st.model_dump(mode="json"), **st.vars}),
            "vars": expr.Namespace(st.vars),
            "flow": self._flow_namespace(),
            "inputs": expr.Namespace(st.inputs),
            "artifacts": _Artifacts(),
            "phases": phases_ns,
            "item": expr.Namespace(scope.item or {}),
            "item_id": scope.item_id,
            "round": scope.round,
            "workspace": scope.workspace,
            "true": True,
            "false": False,
            "none": None,
        }

    # ------------------------------------------------------------------
    # Flow control (prose loops/conditions): judge files + owner verdicts
    # ------------------------------------------------------------------

    def _flow_namespace(self) -> expr.Namespace:
        """`flow.<step>.result|items|done|decided` from run_dir/flow/<step>.json."""
        out: dict[str, Any] = {}
        d = Path(self.state.run_dir) / "flow"
        if d.is_dir():
            for p in d.glob("*.json"):
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if isinstance(data, dict):
                    data.setdefault("decided", "done" in data or "result" in data)
                    out[p.stem] = expr.Namespace(data, default=None)
        return expr.Namespace(out, default=lambda: expr.Namespace({}, default=None))

    def _apply_owner_verdict(self, phase: Phase, outputs: dict[str, str]) -> None:
        """An owner may settle a repeat with `VERDICT: done|again` in its note;
        that pre-empts the judge (whose phase carries `when: not flow.<step>.decided`)."""
        from swarm.playbook import verdict_in  # noqa: PLC0415

        for art_id, path in outputs.items():
            if not art_id.startswith("handoff_") or not Path(path).exists():
                continue
            v = verdict_in(Path(path).read_text(encoding="utf-8", errors="replace"))
            if v is None:
                continue
            done, reason = v
            step = art_id[len("handoff_"):]
            fdir = Path(self.state.run_dir) / "flow"
            fdir.mkdir(parents=True, exist_ok=True)
            (fdir / f"{step}.json").write_text(json.dumps({"done": done, "decided": True, "by": "owner", "reason": reason}, indent=2), encoding="utf-8")
            self.emit(EventKind.LOG, f"owner verdict for {step}: {'done' if done else 'again'}{' — ' + reason if reason else ''}", phase_id=phase.id, verdict="done" if done else "again", reason=reason)

    def _reset_flow_decision(self, phase: Phase) -> None:
        """A new round of a repeat starts undecided."""
        art_ids = getattr(phase, "produces", []) or []
        for art_id in art_ids:
            if art_id.startswith("handoff_"):
                p = Path(self.state.run_dir) / "flow" / f"{art_id[len('handoff_'):]}.json"
                if p.exists():
                    try:
                        data = json.loads(p.read_text(encoding="utf-8"))
                        if data.get("by") in ("owner", "judge") and "done" in data:
                            p.unlink()
                    except (OSError, json.JSONDecodeError):
                        pass

    # ------------------------------------------------------------------
    # Artifacts
    # ------------------------------------------------------------------

    def _artifact_path(self, artifact_id: str, scope: Scope) -> Path:
        art = self.spec.artifacts[artifact_id]
        rel = art.path.replace("{item}", scope.item_id or "").replace(
            "{round}", str(scope.round) if scope.round is not None else ""
        )
        return (Path(self.state.run_dir) / rel).resolve()

    def _outputs_for(self, phase: Phase, scope: Scope) -> dict[str, str]:
        out: dict[str, str] = {}
        for art_id in phase.produces:
            path = self._artifact_path(art_id, scope)
            path.parent.mkdir(parents=True, exist_ok=True)
            out[art_id] = str(path)
        return out

    def _collect_outputs(self, phase: Phase, scope: Scope, outputs: dict[str, str]) -> None:
        """After a producing phase: record what exists, fail on what is required."""
        missing: list[str] = []
        for art_id, path in outputs.items():
            art = self.spec.artifacts[art_id]
            exists = Path(path).exists() and (
                Path(path).is_dir() if art.kind == "directory" else Path(path).stat().st_size > 0
            )
            if exists:
                if art.schema_path:
                    problem = _validate_json_schema(Path(path), self.harness_dir / art.schema_path)
                    if problem:
                        raise PhaseFailed(phase.id, f"artifact {art_id} failed schema: {problem}")
                self.state.set_artifact(art_id, path, item=scope.item_id)
                self.emit(
                    EventKind.ARTIFACT_WRITTEN,
                    f"{art_id} → {Path(path).name}",
                    scope=scope,
                    phase_id=phase.id,
                    artifact=art_id,
                    path=path,
                    artifact_kind=art.kind,
                )
            else:
                self.emit(
                    EventKind.ARTIFACT_MISSING,
                    f"{art_id} not written",
                    scope=scope,
                    phase_id=phase.id,
                    level="error" if art.required else "warn",
                    artifact=art_id,
                    path=path,
                )
                if art.required:
                    missing.append(art_id)
                else:
                    # An optional artifact NOT written this time must not leave a
                    # stale path from an earlier round behind — `until: not
                    # artifacts.fix_plan.exists` would never converge otherwise.
                    key = art_id if scope.item_id is None else f"{art_id}[{scope.item_id}]"
                    if self.state.artifacts.pop(key, None) is not None or (
                        scope.item_id is None and self.state.artifacts.pop(art_id, None) is not None
                    ):
                        self.state.save()
        if missing:
            raise PhaseFailed(phase.id, f"required artifact(s) not produced: {', '.join(missing)}")

    # ------------------------------------------------------------------
    # Agent phase
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Conversations: one provider session per owner, resumed turn by turn
    # ------------------------------------------------------------------

    def _inherit_sessions(self, prev_run_dir: Path) -> None:
        """A continuation picks up the previous run's conversations — the lead's and
        the sub-team leads' — so its first turn is the next message in the same
        session rather than a digest read by a stranger. Same workspace only;
        anything that cannot be resumed falls back to the digest at that step."""
        if self.state.sessions:
            return
        try:
            prev = RunState.load(prev_run_dir)
        except Exception:  # noqa: BLE001
            return
        pb = self.spec.playbook
        keep: dict[str, dict[str, Any]] = {}
        for key, s in prev.sessions.items():
            leads = key == "lead" or (pb is not None and pb.team_led_by(key) is not None)
            if leads and s.get("session_id") and s.get("workspace") == self.state.workspace:
                keep[key] = {**s, "inherited_from": prev.run_id}
        if keep:
            with self._lock:
                self.state.sessions.update(keep)
                self.state.save()
            self.emit(EventKind.LOG, f"continuing the conversation(s) of {prev.run_id}: {', '.join(sorted(keep))}", level="debug", conversations=sorted(keep))

    def _session_for(self, phase: AgentPhase, agent: AgentSpec, workspace: str) -> tuple[str | None, dict[str, Any] | None]:
        """(conversation key, resumable session) for this phase — session None when
        there is nothing to resume or the provider/workspace changed."""
        key = phase.conversation
        if not key:
            return None, None
        s = self.state.sessions.get(key)
        if not s or not s.get("session_id"):
            return key, None
        pid = self.spec.provider_for(agent)
        if s.get("provider") != pid or s.get("workspace") != workspace or not getattr(get_provider(pid), "supports_resume", False):
            return key, None
        return key, s

    def _remember_session(self, key: str, agent: AgentSpec, session_id: str, workspace: str, phase_id: str) -> None:
        from swarm.state import utc_now  # noqa: PLC0415

        with self._lock:
            self.state.sessions[key] = {
                "provider": self.spec.provider_for(agent), "session_id": session_id, "workspace": workspace,
                "phase": phase_id, "at": utc_now(),
            }
            self.state.save()

    def _continuation_turn(self, sess: dict[str, Any]) -> str:
        """What a resumed conversation is told when the run (not just the step) is new."""
        d = getattr(self, "digest", None)
        notes = ""
        if d is not None:
            from swarm.continuity import pointer  # noqa: PLC0415

            notes = " " + pointer(d)
        return (
            f"This is run `{self.state.run_id}`, a new run continuing run `{sess.get('inherited_from')}` in this same "
            "conversation — same team, same workspace. The launch inputs below carry the NEW task. What you remember of the "
            "previous run still stands, but the workspace may have changed since your last message: re-check what you rely on "
            "before building on it." + notes
        )

    # ------------------------------------------------------------------
    # Questions for the person
    # ------------------------------------------------------------------

    def _open_questions(self, phase: Any) -> list[Any]:
        from swarm import questions as q_mod  # noqa: PLC0415

        mine = q_mod.open_questions(self.state.run_dir, phase.id)
        # A question asked without a phase id (an ad-hoc shell call) still parks the run.
        return mine or [q for q in q_mod.open_questions(self.state.run_dir) if not q.phase_id]

    def _undelivered(self, phase: Any) -> list[Any]:
        """Answers for this step the owner has not been shown yet."""
        from swarm import questions as q_mod  # noqa: PLC0415

        return [
            q for q in q_mod.answered_questions(self.state.run_dir)
            if q.phase_id in (phase.id, "") and not q.delivered
        ]

    def _answer_section(self, phase: Any) -> tuple[dict[str, str], list[str]]:
        """What the next turn is told — the questions it asked and my answers — once.

        Returns the section and the question ids it carries; they are marked
        delivered when the turn starts, so a later round or step never repeats them.
        """
        from swarm import questions as q_mod  # noqa: PLC0415

        fresh = self._undelivered(phase)
        text = q_mod.answer_section(fresh)
        return ({"My answer": text} if text else {}), [q.id for q in fresh]

    def _mark_delivered(self, qids: list[str]) -> None:
        from swarm import questions as q_mod  # noqa: PLC0415

        for qid in qids:
            q_mod.mark_delivered(self.state.run_dir, qid)

    def _continuation_section(self, owner_id: str) -> dict[str, str]:
        """The previous-run digest for this session's owner, by position."""
        d = getattr(self, "digest", None)
        pb = self.spec.playbook
        if d is None or pb is None:
            return {}
        from swarm.continuity import for_lead, for_loose_role, for_subteam_lead  # noqa: PLC0415

        if owner_id == "lead":
            return {"Previous run": for_lead(d)}
        team = pb.team_led_by(owner_id)
        if team is not None:
            return {"Previous run": for_subteam_lead(d, team.id, team.lead, list(team.members))}
        return {"Previous run": for_loose_role(d, owner_id)}

    def _subagent_notes(self, owner_id: str) -> dict[str, str]:
        """Per-role continuation notes for the subagents this owner materialises.

        Members of a sub-team get nothing — their lead has the digest. Roles
        outside any sub-team get their own slice. (Ad-hoc roles are not
        materialised at all; the lead passes them the pointer from its prompt.)
        """
        d = getattr(self, "digest", None)
        pb = self.spec.playbook
        if d is None or pb is None:
            return {}
        from swarm.continuity import for_loose_role  # noqa: PLC0415
        from swarm.playbook import delegates_for  # noqa: PLC0415

        in_subteam = {m for t in pb.teams for m in [t.lead, *t.members]}
        out: dict[str, str] = {}
        for r in delegates_for(pb, owner_id):
            if r.id in in_subteam:
                continue
            out[r.id] = for_loose_role(d, r.id)
        return out

    def _commit_branch(self, outcome: str) -> None:
        """Branch per work: commit what the run left uncommitted on its own branch."""
        try:
            from swarm import branches  # noqa: PLC0415

            title = self.state.title or str(self.state.inputs.get("task") or self.state.run_id)
            done = branches.commit_all(self.state.run_dir, f"factory: {title[:68]}\n\nRun {self.state.run_id} ({outcome}).")
            for d in done:
                self.emit(EventKind.LOG, f"committed {d['files']} file(s) on the work branch in {d['repo']}", level="info", branch_commit=d)
        except Exception as exc:  # noqa: BLE001 — never lose the run's outcome over a commit
            self.emit(EventKind.LOG, f"could not commit the work branch: {exc}", level="warn")

    def _budget_gate(self, phase: AgentPhase) -> None:
        """Before every agent session: enforce the studio's spending limits (swarm/budget.py)."""
        from swarm import budget  # noqa: PLC0415
        from swarm import questions as q_mod  # noqa: PLC0415

        runs_root = Path(self.state.run_dir).parent
        # An answered budget question from an earlier pause: apply it once.
        for q in q_mod.answered_questions(self.state.run_dir, budget.PHASE):
            if q.delivered:
                continue
            q_mod.mark_delivered(self.state.run_dir, q.id)
            scope_amount = (q.options[-1] if q.options else "")
            if q.decision == "reject" or q.answer.strip().lower() in ("no", "stop", "reject"):
                raise RunHalted(f"stopped at the spending limit by {q.answered_by or 'you'}")
            scope, _, amount = scope_amount.partition("=")
            allow = dict(self.state.vars.get("_budget_allow") or {})
            try:
                allow[scope] = float(allow.get(scope, 0)) + float(amount)
            except ValueError:
                pass
            self.state.vars["_budget_allow"] = allow
            self.state.save()
        hit = budget.check(self.state, runs_root)
        if hit is None:
            for w in budget.warnings(self.state, runs_root):
                self.emit(EventKind.LOG, f"spending {w['label']} is at ${w['spent']:.2f}, {w['pct']}% of the ${w['ceiling']:.2f} limit",
                          phase_id=phase.id, level="warn", budget_warning=w)
                warned = list(self.state.vars.get("_budget_warned") or [])
                warned.append(w["key"])
                self.state.vars["_budget_warned"] = warned
                self.state.save()
            return
        if hit["action"] == "alert":
            self.emit(EventKind.LOG, f"spending {hit['label']} ${hit['spent']:.2f} is over the ${hit['ceiling']:.2f} limit", phase_id=phase.id, level="warn")
            return
        if hit["action"] == "stop":
            raise RunHalted(f"spending limit reached: {hit['label']} ${hit['spent']:.2f} of ${hit['ceiling']:.2f}")
        pending = q_mod.open_questions(self.state.run_dir, budget.PHASE)
        q = pending[0] if pending else q_mod.ask(
            self.state.run_dir, budget.question_text(hit, self.state.title or self.state.run_id), run_id=self.state.run_id,
            phase_id=budget.PHASE, asked_by="factory", kind="approval", options=[f"{hit['scope']}={hit['limit']}"],
        )
        self.emit(EventKind.LOG, q.text, phase_id=phase.id, level="warn", question=q.id)
        raise WaitingForHuman(q.id, phase.id, q.text)

    def _agent_phase(self, phase: AgentPhase, scope: Scope, *, workspace: str | None = None) -> AgentResult:
        self._budget_gate(phase)
        agent = self.spec.agents[phase.agent]
        outputs = self._outputs_for(phase, scope)
        brief = prompt_mod.read_brief(self.harness_dir, agent)
        ws = workspace or scope.workspace
        if scope.round is not None:
            self._reset_flow_decision(phase)
        base_scope = scope
        result: AgentResult | None = None
        # Each pass delivers the answers the owner has not seen yet. A second pass
        # happens only when an answer landed while the session was still working
        # (it stopped without seeing it): the same conversation continues with it.
        while True:
            key, sess = self._session_for(phase, agent, ws)
            answers, delivered = self._answer_section(phase)
            scope = replace(base_scope, extra_sections={**answers, **base_scope.extra_sections}) if answers else base_scope
            # One conversation per owner: try the next turn of the owner's session; if
            # the provider cannot continue it (session gone, context full, CLI changed)
            # fall back to a fresh session briefed the long way, once.
            while True:
                resume = sess["session_id"] if sess else None
                if resume and sess.get("inherited_from"):
                    extra = {"Continuing from the previous run": self._continuation_turn(sess), **scope.extra_sections}
                elif resume:
                    extra = dict(scope.extra_sections)
                else:
                    extra = {**self._continuation_section(phase.agent), **scope.extra_sections}
                text = prompt_mod.assemble(
                    spec=self.spec,
                    state=self.state,
                    agent=agent,
                    brief=brief,
                    context=phase.context,
                    outputs=outputs,
                    item=scope.item,
                    item_id=scope.item_id,
                    round=scope.round,
                    extra_sections=extra,
                    board_events_path=str(self.board.events_path) if phase.context.board else None,
                    resumed=bool(resume),
                )
                self._mark_delivered(delivered)
                result = self._invoke(agent.id, phase, text, scope, workspace=ws, resume=resume)
                if result.success or not resume:
                    break
                self.emit(EventKind.LOG, f"could not continue the conversation of {key} ({result.output[:160]}); starting a fresh session", scope=scope, phase_id=phase.id, level="warn", conversation=key)
                with self._lock:
                    self.state.sessions.pop(key, None)
                    self.state.save()
                sess = None
            self._check_cancel()  # cancelled by the person: that, not a question, is the outcome
            # An open question outranks everything: park instead of failing or finishing.
            self._poll_questions()
            pending = self._open_questions(phase)
            # Remember the conversation when it is worth continuing — it finished, or
            # it is parked on a question — never a session that failed.
            if key and result.session_id and (result.success or pending):
                self._remember_session(key, agent, result.session_id, ws, phase.id)
            if pending:
                raise WaitingForHuman(pending[0].id, phase.id, pending[0].one_line)
            if not result.success:
                raise PhaseFailed(phase.id, f"agent {agent.id} failed: {result.output}")
            if self._undelivered(phase):
                self.emit(EventKind.LOG, "an answer arrived while the session was working; continuing it with the answer", scope=scope, phase_id=phase.id)
                continue
            break
        self._collect_outputs(phase, scope, outputs)
        self._apply_owner_verdict(phase, outputs)
        # A judge's JSON is tagged so a later round knows it was the judge, not the owner.
        for art_id, path in outputs.items():
            if art_id.startswith("flow_") and Path(path).exists():
                try:
                    data = json.loads(Path(path).read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        data.setdefault("by", "judge")
                        data["decided"] = "done" in data or "result" in data or "items" in data
                        Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
                        self.emit(EventKind.LOG, f"judge: {json.dumps({k: v for k, v in data.items() if k != 'items'})[:300]}" + (f" · {len(data['items'])} item(s)" if isinstance(data.get("items"), list) else ""), phase_id=phase.id, judge=data)
                except (OSError, json.JSONDecodeError):
                    pass
        return result

    def _invoke(
        self, agent_id: str, phase: Any, text: str, scope: Scope, *, workspace: str, resume: str | None = None
    ) -> AgentResult:
        agent = self.spec.agents[agent_id]
        label = phase.id + (f"[{scope.item_id}]" if scope.item_id else "") + (
            f"#{scope.round}" if scope.round is not None else ""
        )
        transcript = Path(self.state.run_dir) / "agents" / _safe(label) / f"{agent_id}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        # Keep the assembled prompt next to the transcript — the single most
        # useful artifact when debugging "why did the agent do that".
        (transcript.parent / f"{agent_id}.prompt.md").write_text(text, encoding="utf-8")

        provider_id = self.spec.provider_for(agent)
        provider = get_provider(provider_id)
        # The `swarm` shim on the agent's PATH is how prose like "run `swarm ask
        # assistant ...`" becomes real: it calls this engine's own interpreter and
        # tags the child run with this run's id so consults nest on the monitor.
        env = _shim_env(self.state, phase_id=getattr(phase, "id", ""), role=agent_id)
        owner = self._standing_agent() or self._team_memory()
        if owner is not None:
            env["SWARM_BACKLOG"] = str(owner[1])  # `swarm backlog` reads and writes the owner's home
            if agent_id == "lead" and not isinstance(owner[0], TeamMemory):
                env["SWARM_BACKLOG_BY"] = owner[0].id  # "added by example_assistant", not "added by lead"
        # The team's default model names a model of the team's default CLI; a role
        # that runs on another CLI without a model of its own gets that CLI's default.
        model = getattr(phase, "model", None) or agent.model or (self.spec.defaults.model if provider_id == self.spec.defaults.provider else "")
        request = AgentRequest(
            prompt=text,
            model=model,
            working_dir=workspace,
            output_file=str(transcript),
            timeout_s=self.spec.timeout_for(phase, agent),
            allowed_tools=self.spec.tools_for(agent),
            disallowed_tools=agent.disallowed_tools,
            permission_mode=agent.permission_mode or self.spec.defaults.permission_mode,
            mcp_config=(agent.mcp_config if Path(agent.mcp_config).is_absolute() else str(self.harness_dir / agent.mcp_config)) if agent.mcp_config else None,
            settings=(agent.settings if agent.settings and Path(agent.settings).is_absolute() else str(self.harness_dir / agent.settings)) if agent.settings else None,
            options=dict(agent.provider_options),
            env=env,
            resume_session=resume,
            writable_dirs=self._writable_dirs(workspace),
        )
        ctx = AgentContext(
            run_id=self.state.run_id,
            harness_id=self.spec.id,
            agent_id=agent_id,
            phase_id=phase.id,
            phase_path=list(scope.path),
            round=scope.round,
            item=scope.item_id,
            parent_run_id=self.state.parent_run_id,
            provider_id=provider_id,
        )

        # The board watches the stream: subagent spawns become cards, provider
        # todo lists mirror as cards, and declared lines are polled on heartbeat.
        def on_stream(m: StreamMessage) -> None:
            if m.kind == "tool_use":
                if m.tool == "TodoWrite" and isinstance(m.input, dict) and isinstance(m.input.get("todos"), list):
                    self.board.observe_todos(m.input["todos"], agent_id=agent_id, phase_id=phase.id, item=scope.item_id)
                else:
                    self.board.observe_tool_use(
                        tool=m.tool or "", tool_id=m.tool_id, input=m.input, agent_id=agent_id,
                        phase_id=phase.id, item=scope.item_id, round=scope.round,
                    )
            elif m.kind == "tool_result":
                self.board.observe_tool_result(tool_id=m.tool_id, output=m.output, is_error=m.is_error)
            elif m.kind == "system" and isinstance(m.input, dict) and isinstance(m.input.get("todos"), list):
                self.board.observe_todos(m.input["todos"], agent_id=agent_id, phase_id=phase.id, item=scope.item_id)

        # Playbook sessions get their team materialised as native subagents for
        # the duration of the session, then cleaned up.
        cleanup = lambda: None  # noqa: E731
        if self.spec.is_playbook:
            from swarm.playbook import run_context_note, team_manifest  # noqa: PLC0415

            team = team_manifest(
                self.spec, agent_id, str(self.board.events_path),
                note=run_context_note(self.state.inputs, self.state.run_id),
                role_notes=self._subagent_notes(agent_id),
            )
            if team and not getattr(provider, "native_subagents", False):
                # This CLI cannot spawn subagents: the owner gets the roles' briefs instead.
                request.prompt = _without_subagents(request.prompt, team, provider.label)
                (transcript.parent / f"{agent_id}.prompt.md").write_text(request.prompt, encoding="utf-8")
            elif team and getattr(provider, "spawn_hint", None):
                # Native subagents, spawned this CLI's way.
                request.prompt = request.prompt.replace(ROSTER_SUBAGENTS, provider.spawn_hint)
                (transcript.parent / f"{agent_id}.prompt.md").write_text(request.prompt, encoding="utf-8")
            prepare = getattr(provider, "prepare_team", None)
            if team and prepare is not None:
                try:
                    cleanup = prepare(workspace, team)
                    self.emit(EventKind.LOG, f"team materialised: {', '.join(t['id'] for t in team)}", scope=scope, phase_id=phase.id, level="debug", team=[t["id"] for t in team])
                except Exception as exc:  # noqa: BLE001
                    self.emit(EventKind.LOG, f"could not materialise team: {exc}", scope=scope, phase_id=phase.id, level="warn")
        # A question must reach the person in seconds (they may be answering a
        # `--wait`), not on the next 20 s heartbeat: watch for it on its own ticker.
        stop_watch = threading.Event()
        # The session's own stop: the run was cancelled, or a question of this step is
        # overdue (the agent asked and did not stop; see questions.overdue).
        session_stop = threading.Event()

        def watch_questions() -> None:
            from swarm import questions as q_mod  # noqa: PLC0415

            while not stop_watch.wait(QUESTION_POLL_S):
                try:
                    self._poll_questions()
                    if self.cancel.is_set():
                        session_stop.set()
                    elif not session_stop.is_set():
                        late = q_mod.overdue(self.state.run_dir, phase.id)
                        if late:
                            self.emit(EventKind.LOG, f"stopping {agent_id}'s session: it asked {late[0].id} and kept working; "
                                      "it is resumed with the answer", scope=scope, phase_id=phase.id, question=late[0].id)
                            session_stop.set()
                except Exception:  # noqa: BLE001 — a watcher must never break a session
                    pass

        watcher = threading.Thread(target=watch_questions, name=f"questions-{self.state.run_id}", daemon=True)
        watcher.start()
        try:
            result = execute_agent(
                request,
                ctx,
                self.bus,
                provider=provider,
                on_limit=self.on_limit,
                max_retries=self.spec.defaults.max_retries,
                retry_delays=tuple(self.spec.defaults.retry_delays_s),
                heartbeat_s=self.spec.defaults.heartbeat_s,
                cancel=session_stop,
                on_wait_state=self.state.set_wait,
                on_stream=on_stream,
                on_heartbeat=self._heartbeat_hooks,
            )
        finally:
            stop_watch.set()
            watcher.join(timeout=5)
            cleanup()
        self._heartbeat_hooks()
        with self._lock:
            self.state.add_cost(
                cost_usd=result.usage.cost_usd,
                input_tokens=result.usage.input_tokens
                + result.usage.cache_read_tokens
                + result.usage.cache_creation_tokens,
                output_tokens=result.usage.output_tokens,
                premium_requests=result.usage.premium_requests,
            )
        if self.spec.billing.max_usd and self.state.total_cost_usd > self.spec.billing.max_usd:
            msg = f"run cost ${self.state.total_cost_usd:.2f} exceeds budget ${self.spec.billing.max_usd:.2f}"
            self.emit(EventKind.LOG, msg, scope=scope, phase_id=phase.id, level="error")
            if self.spec.billing.halt_on_budget:
                raise RunHalted(msg)
        if result.retry_code.value == "cancelled" and self.cancel.is_set():
            raise RunCancelled()
        # Otherwise the session was stopped to wait for the person: the caller parks the run.
        return result

    # ------------------------------------------------------------------
    # Gate phase
    # ------------------------------------------------------------------

    def _gate_phase(self, phase: GatePhase, scope: Scope) -> GateOutcome:
        outcome = self._run_gate(phase, scope)
        if outcome.passed:
            return outcome
        if phase.on_fail == "continue":
            self.emit(
                EventKind.LOG,
                f"advisory gate failed, continuing: {outcome.reason}",
                scope=scope,
                phase_id=phase.id,
                level="warn",
            )
            return outcome
        if phase.on_fail == "retry_previous":
            raise _GateRetry(outcome.reason, outcome.detail, phase.max_retries)
        if phase.on_fail == "escalate":
            raise _GateEscalate(outcome.reason, phase.escalate_to or "")
        raise RunHalted(f"gate {phase.id} failed: {outcome.reason}")

    def _run_gate(self, phase: GatePhase, scope: Scope) -> GateOutcome:
        script = (self.harness_dir / phase.run).resolve()
        if not script.exists():
            raise PhaseFailed(phase.id, f"gate script not found: {script}")
        variables = self._expr_context(scope)
        args = [_interp_arg(a, self.state, scope) for a in phase.args]
        # "python" means the engine's own interpreter: gates are stdlib scripts that must run the
        # same on every machine the factory is copied to, whatever `python` is on PATH.
        interp = [sys.executable] if phase.interpreter == ["python"] else list(phase.interpreter)
        argv = [*interp, str(script), *args]
        cwd = (Path(scope.workspace) / phase.cwd).resolve()
        gate_ctx = {
            "run_id": self.state.run_id,
            "harness_id": self.spec.id,
            "harness_dir": str(self.harness_dir),
            "workspace": scope.workspace,
            "run_dir": self.state.run_dir,
            "phase_id": phase.id,
            "item": scope.item,
            "item_id": scope.item_id,
            "round": scope.round,
            "inputs": self.state.inputs,
            "vars": self.state.vars,
            "artifacts": self.state.artifacts,
            "doc_paths": self.state.doc_paths,
            "repos": self.state.repos,
        }
        env = {**os.environ, "SWARM_GATE_CONTEXT": json.dumps(gate_ctx), "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        self.emit(EventKind.GATE_STARTED, " ".join(argv[-2:]), scope=scope, phase_id=phase.id, argv=argv)
        try:
            proc = subprocess.run(
                argv,
                cwd=str(cwd),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=phase.timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired:
            outcome = GateOutcome(passed=False, reason=f"gate timed out after {phase.timeout_s}s")
        except OSError as exc:
            outcome = GateOutcome(passed=False, reason=f"could not run gate: {exc}")
        else:
            outcome = _parse_gate_output(proc.stdout, proc.stderr, proc.returncode)
        # Persist the gate's log for the ledger.
        log_dir = Path(self.state.run_dir) / "gates" / _safe(
            phase.id + (f"[{scope.item_id}]" if scope.item_id else "") + (f"#{scope.round}" if scope.round is not None else "")
        )
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "outcome.json").write_text(outcome.model_dump_json(indent=2), encoding="utf-8")
        if "proc" in locals():
            (log_dir / "stdout.txt").write_text(proc.stdout or "", encoding="utf-8")
            (log_dir / "stderr.txt").write_text(proc.stderr or "", encoding="utf-8")

        for art_id, path in outcome.artifacts.items():
            if art_id in self.spec.artifacts:
                self.state.set_artifact(art_id, path, item=scope.item_id)
                self.emit(EventKind.ARTIFACT_WRITTEN, f"{art_id} (gate)", scope=scope, phase_id=phase.id, artifact=art_id, path=path)
        if outcome.vars:
            self.state.vars.update(outcome.vars)
            self.state.save()
        # Declared `produces` on a gate are checked like an agent's.
        if phase.produces:
            self._collect_outputs(phase, scope, self._outputs_for(phase, scope))
        self.emit(
            EventKind.GATE_VERDICT,
            ("PASS " if outcome.passed else "FAIL ") + outcome.reason,
            scope=scope,
            phase_id=phase.id,
            level="info" if outcome.passed else "warn",
            passed=outcome.passed,
            reason=outcome.reason,
            detail=outcome.detail,
            on_fail=phase.on_fail,
        )
        _ = variables
        return outcome

    # ------------------------------------------------------------------
    # Foreach — the fan-out primitive
    # ------------------------------------------------------------------

    def _resolve_items(self, over: str, scope: Scope, item_id_field: str) -> list[tuple[str, dict[str, Any]]]:
        value = expr.evaluate(over, self._expr_context(scope))
        if isinstance(value, expr.ArtifactRef):
            value = value.json
        elif isinstance(value, expr.Namespace):
            value = value._data  # noqa: SLF001 — a flow namespace holding the items list
        elif isinstance(value, str):
            p = Path(value)
            if not p.is_absolute():
                p = Path(self.state.run_dir) / p
            value = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
        if isinstance(value, dict):
            # Accept {"tasks": [...]} / {"items": [...]} wrappers.
            for key in ("items", "tasks", "entries", "list"):
                if isinstance(value.get(key), list):
                    value = value[key]
                    break
        if not isinstance(value, list):
            raise PhaseFailed("foreach", f"`over` did not yield a list: {over!r} → {type(value).__name__}")
        out: list[tuple[str, dict[str, Any]]] = []
        for index, raw in enumerate(value):
            item = raw if isinstance(raw, dict) else {"value": raw}
            iid = str(item.get(item_id_field) or item.get("id") or index)
            out.append((_safe(iid), item))
        return out

    def _foreach_phase(self, phase: ForeachPhase, scope: Scope) -> None:
        items = self._resolve_items(phase.over, scope, phase.item_id)
        if phase.max_items:
            items = items[: phase.max_items]
        self.emit(EventKind.LOG, f"{len(items)} item(s), concurrency {phase.concurrency}", scope=scope, phase_id=phase.id, count=len(items))
        owner = next((p.agent for p in phase.body if isinstance(p, AgentPhase)), None)
        for iid, item in items:
            done = self.state.phase_status(phase.id, item=iid) == "passed"
            self.board.foreach_item(phase.id, iid, item, "done" if done else "todo", owner=owner)
        failures: list[str] = []
        isolated: dict[str, worktree.Isolated] = {}
        run_dir = Path(self.state.run_dir)

        def run_item(iid: str, item: dict[str, Any]) -> None:
            self._check_cancel()
            child = replace(scope.child(phase.id), item=item, item_id=iid)
            if self.state.phase_status(phase.id, item=iid) == "passed":
                self.emit(EventKind.ITEM_FINISHED, "already done (resume)", scope=child, phase_id=phase.id)
                return
            if phase.isolation != "none":
                iso = worktree.create(Path(scope.workspace), run_dir, label=f"{phase.id}-{iid}", strategy=phase.isolation)
                with self._lock:
                    isolated[iid] = iso
                child = replace(child, workspace=str(iso.path))
                self.emit(EventKind.WORKTREE_CREATED, str(iso.path), scope=child, phase_id=phase.id, branch=iso.branch)
            self.emit(EventKind.ITEM_STARTED, item.get("title") or iid, scope=child, phase_id=phase.id, item_data=item)
            self.state.mark_phase(phase.id, "running", item=iid)
            self.board.foreach_item(phase.id, iid, item, "in_progress", owner=owner)
            try:
                self._run_phases(phase.body, child)
            except (RunCancelled, RateLimitExit):
                raise
            except (RunHalted, PhaseFailed) as exc:
                self.state.mark_phase(phase.id, "failed", item=iid, error=str(exc))
                self.emit(EventKind.ITEM_FAILED, str(exc), scope=child, phase_id=phase.id, level="error")
                self.board.foreach_item(phase.id, iid, item, "failed", owner=owner, error=str(exc))
                with self._lock:
                    failures.append(iid)
                if not phase.continue_on_error:
                    raise
                return
            self.state.mark_phase(phase.id, "passed", item=iid)
            self.emit(EventKind.ITEM_FINISHED, item.get("title") or iid, scope=child, phase_id=phase.id)
            self.board.foreach_item(phase.id, iid, item, "done", owner=owner)

        if phase.concurrency <= 1:
            for iid, item in items:
                run_item(iid, item)
        else:
            with ThreadPoolExecutor(max_workers=phase.concurrency, thread_name_prefix=f"swarm-{phase.id}") as pool:
                futures = {pool.submit(run_item, iid, item): iid for iid, item in items}
                first_error: BaseException | None = None
                for fut in as_completed(futures):
                    try:
                        fut.result()
                    except BaseException as exc:  # noqa: BLE001
                        first_error = first_error or exc
                        self.cancel.set() if isinstance(exc, (RunCancelled,)) else None
                if first_error is not None:
                    raise first_error

        # Join: merge isolated branches back, then run the declared join phase.
        if isolated:
            for iid, iso in isolated.items():
                if iid in failures:
                    self.emit(EventKind.LOG, f"not merging failed item {iid}", scope=scope, phase_id=phase.id, level="warn")
                    worktree.remove(iso)
                    continue
                result = worktree.merge_back(iso)
                self.emit(
                    EventKind.WORKTREE_MERGED,
                    result.message,
                    scope=replace(scope, item_id=iid),
                    phase_id=phase.id,
                    level="info" if result.ok else "warn",
                    ok=result.ok,
                    conflicts=result.conflicts,
                    branch=iso.branch,
                )
                if result.ok:
                    worktree.remove(iso)
                else:
                    self.state.vars.setdefault("merge_conflicts", []).append(
                        {"item": iid, "branch": iso.branch, "files": result.conflicts, "path": str(iso.path)}
                    )
                    self.state.save()
        if phase.join is not None:
            self._run_phase(phase.join, scope.child(phase.id), force=True)
        if failures and not phase.continue_on_error:
            raise PhaseFailed(phase.id, f"{len(failures)} item(s) failed: {', '.join(failures)}")
        if failures:
            self.state.vars[f"{phase.id}_failed_items"] = failures
            self.state.save()

    # ------------------------------------------------------------------
    # Until — bounded convergence loop
    # ------------------------------------------------------------------

    def _until_phase(self, phase: UntilPhase, scope: Scope) -> None:
        start = 1
        # Resume: continue after the last finished round.
        done_rounds = [
            r.round for k, r in self.state.phases.items()
            if r.phase_id == phase.id and r.round is not None and r.status in ("passed", "failed")
        ]
        if done_rounds:
            start = max(done_rounds) + 1
        last_signature: str | None = None
        for rnd in range(start, phase.max_rounds + 1):
            self._check_cancel()
            child = replace(scope.child(phase.id), round=rnd)
            self.emit(EventKind.ROUND_STARTED, f"round {rnd}/{phase.max_rounds}", scope=child, phase_id=phase.id, max_rounds=phase.max_rounds)
            self.state.mark_phase(phase.id, "running", round=rnd)
            self._run_phases(phase.body, child)
            self.state.mark_phase(phase.id, "passed", round=rnd)
            stop = expr.truthy(phase.until, self._expr_context(child))
            signature = _workspace_signature(scope.workspace)
            no_progress = phase.stop_on_no_progress and signature is not None and signature == last_signature
            last_signature = signature
            self.emit(
                EventKind.ROUND_FINISHED,
                "converged" if stop else ("no progress — stopping" if no_progress else "continuing"),
                scope=child,
                phase_id=phase.id,
                converged=stop,
                no_progress=no_progress,
            )
            self.state.vars[f"{phase.id}_rounds"] = rnd
            self.state.vars[f"{phase.id}_converged"] = stop
            self.state.save()
            if stop or no_progress:
                return
        self.emit(EventKind.LOG, f"hit max_rounds={phase.max_rounds} without converging", scope=scope, phase_id=phase.id, level="warn")

    # ------------------------------------------------------------------
    # Debate — opt-in competing agents
    # ------------------------------------------------------------------

    def _debate_phase(self, phase: DebatePhase, scope: Scope) -> None:
        agent = self.spec.agents[phase.agent]
        run_dir = Path(self.state.run_dir)
        debate_dir = run_dir / "debate" / _safe(phase.id + (f"[{scope.item_id}]" if scope.item_id else ""))
        debate_dir.mkdir(parents=True, exist_ok=True)
        brief = prompt_mod.read_brief(self.harness_dir, agent)
        entries: dict[str, dict[str, Any]] = {}
        isolated: dict[str, worktree.Isolated] = {}

        def compete(n: int) -> None:
            eid = f"entry_{n}"
            child = replace(scope.child(phase.id), item_id=eid, item={"entry": eid, "n": n})
            workspace = scope.workspace
            if phase.isolation != "none":
                iso = worktree.create(Path(scope.workspace), run_dir, label=f"{phase.id}-{eid}", strategy=phase.isolation)
                with self._lock:
                    isolated[eid] = iso
                workspace = str(iso.path)
                child = replace(child, workspace=workspace)
                self.emit(EventKind.WORKTREE_CREATED, workspace, scope=child, phase_id=phase.id, branch=iso.branch)
            variant = phase.variants[n - 1] if n - 1 < len(phase.variants) else ""
            summary_path = debate_dir / f"{eid}.md"
            extra = dict(scope.extra_sections)
            extra["You are one of several independent attempts at this task"] = (
                f"You are {eid} of {phase.competitors}. Work in your own isolated copy at `{workspace}`.\n"
                "Do not look for or coordinate with the other attempts. A judge compares the results afterwards."
                + (f"\n\n### Your assigned direction\n{variant}" if variant else "")
            )
            text = prompt_mod.assemble(
                spec=self.spec, state=self.state, agent=agent, brief=brief, context=phase.context,
                outputs={"debate_entry_summary": str(summary_path)}, item=child.item, item_id=eid,
                round=scope.round, extra_sections=extra,
            )
            self.emit(EventKind.ITEM_STARTED, f"{eid}" + (f" — {variant[:60]}" if variant else ""), scope=child, phase_id=phase.id)
            result = self._invoke(agent.id, phase, text, child, workspace=workspace)
            diff = worktree.diff_of(isolated[eid]) if eid in isolated else ""
            (debate_dir / f"{eid}.diff").write_text(diff, encoding="utf-8")
            entry = {
                "id": eid,
                "variant": variant,
                "success": result.success,
                "output": result.output,
                "summary_file": str(summary_path) if summary_path.exists() else None,
                "diff_file": str(debate_dir / f"{eid}.diff"),
                "workspace": workspace,
                "cost_usd": result.usage.cost_usd,
            }
            with self._lock:
                entries[eid] = entry
            self.emit(EventKind.DEBATE_ENTRY_FINISHED, f"{eid} {'ok' if result.success else 'FAILED'}", scope=child, phase_id=phase.id, entry=entry)

        with ThreadPoolExecutor(max_workers=phase.competitors, thread_name_prefix=f"debate-{phase.id}") as pool:
            futs = [pool.submit(compete, n) for n in range(1, phase.competitors + 1)]
            err: BaseException | None = None
            for f in as_completed(futs):
                try:
                    f.result()
                except BaseException as exc:  # noqa: BLE001
                    err = err or exc
            if err is not None and isinstance(err, (RunCancelled, RateLimitExit)):
                raise err

        entries_file = debate_dir / "entries.json"
        entries_file.write_text(json.dumps(list(entries.values()), indent=2), encoding="utf-8")
        self.state.set_artifact(f"{phase.id}_entries", str(entries_file))

        # --- judge ---
        verdict: dict[str, Any]
        judge_scope = scope.child(phase.id)
        if phase.judge_agent:
            judge = self.spec.agents[phase.judge_agent]
            verdict_path = debate_dir / "verdict.json"
            jtext = prompt_mod.assemble(
                spec=self.spec, state=self.state, agent=judge, brief=prompt_mod.read_brief(self.harness_dir, judge),
                context=phase.context, outputs={"verdict": str(verdict_path)},
                item={"entries": list(entries.values())}, item_id=None, round=scope.round,
                extra_sections={
                    "Judging instructions (engine contract)": (
                        f"Compare every entry listed in `{entries_file}` — read each `summary_file` and `diff_file`, "
                        "and inspect each `workspace` if useful. Then write the verdict file as JSON exactly like:\n"
                        '`{"winner": "entry_2", "ranking": ["entry_2", "entry_1", "entry_3"], "reasoning": "..."}`\n'
                        "`winner` MUST be one of the entry ids."
                    )
                },
            )
            jres = self._invoke(judge.id, phase, jtext, judge_scope, workspace=scope.workspace)
            if not jres.success or not verdict_path.exists():
                raise PhaseFailed(phase.id, f"judge failed or wrote no verdict: {jres.output}")
            verdict = json.loads(verdict_path.read_text(encoding="utf-8"))
        else:
            assert phase.judge_gate is not None
            outcome = self._run_gate(phase.judge_gate, judge_scope)
            if not outcome.passed:
                raise PhaseFailed(phase.id, f"judge gate failed: {outcome.reason}")
            verdict = {"winner": outcome.detail.get("winner"), "reasoning": outcome.reason, **outcome.detail}

        winner = verdict.get("winner")
        if winner not in entries:
            raise PhaseFailed(phase.id, f"judge named unknown winner {winner!r}")
        self.emit(EventKind.DEBATE_VERDICT, f"winner: {winner}", scope=scope, phase_id=phase.id, verdict=verdict)
        self.state.vars[f"{phase.id}_winner"] = winner
        self.state.save()

        if phase.on_winner == "promote" and winner in isolated:
            result = worktree.merge_back(isolated[winner])
            self.emit(EventKind.WORKTREE_MERGED, result.message, scope=scope, phase_id=phase.id, ok=result.ok, conflicts=result.conflicts, branch=isolated[winner].branch, level="info" if result.ok else "error")
            if not result.ok:
                raise PhaseFailed(phase.id, f"could not promote winner: {result.message}")
            for eid, iso in isolated.items():
                worktree.remove(iso)
        # on_winner == "record": every entry's tree stays for a human to look at.
        self._collect_outputs(phase, scope, self._outputs_for(phase, scope)) if phase.produces else None

    # ------------------------------------------------------------------
    # Subharness — hierarchical swarms
    # ------------------------------------------------------------------

    def _subharness_phase(self, phase: SubharnessPhase, scope: Scope) -> None:
        if self.library is None:
            raise PhaseFailed(phase.id, "subharness requires a harness library")
        entry = self.library.get(phase.harness)
        if entry.problems:
            raise PhaseFailed(phase.id, f"child harness {phase.harness} is invalid: {entry.problems[0]}")
        items: list[tuple[str, dict[str, Any] | None]]
        if phase.over:
            items = [(iid, it) for iid, it in self._resolve_items(phase.over, scope, phase.item_id)]
        else:
            items = [("child", None)]

        def launch(iid: str, item: dict[str, Any] | None) -> None:
            child_scope = replace(scope.child(phase.id), item=item, item_id=iid if item is not None else None)
            ctx = self._expr_context(child_scope)
            inputs = {k: expr.evaluate(v, ctx) if isinstance(v, str) else v for k, v in phase.inputs.items()}
            child_run_dir = Path(self.state.run_dir) / "children" / _safe(f"{phase.id}-{iid}")
            child_id = f"{self.state.run_id}.{_safe(phase.id)}.{iid}"
            child_state = RunState(
                run_id=child_id,
                harness_id=entry.spec.id,
                harness_dir=str(entry.dir),
                workspace=str(inputs.get("workspace") or scope.workspace),
                run_dir=str(child_run_dir),
                inputs={k: (str(v) if isinstance(v, Path) else v) for k, v in inputs.items()},
                parent_run_id=self.state.run_id,
            )
            if RunState.state_path(child_run_dir).exists():
                child_state = RunState.load(child_run_dir)
            child_state.save()
            prepare_inputs(entry.spec, child_state)
            self.emit(EventKind.ITEM_STARTED, f"child run {child_id}", scope=child_scope, phase_id=phase.id, child_run_id=child_id, harness=entry.spec.id)
            child = Runner(entry.spec, entry.dir, child_state, self.bus, library=self.library, cancel=self.cancel, on_limit=self.on_limit)
            final = child.run()
            with self._lock:
                self.state.total_cost_usd += final.total_cost_usd
                self.state.total_premium_requests += final.total_premium_requests
                for parent_key, child_key in phase.collect.items():
                    p = final.artifact(child_key)
                    if p:
                        self.state.set_artifact(parent_key, p, item=child_scope.item_id)
                self.state.save()
            if final.status != "completed":
                self.emit(EventKind.ITEM_FAILED, f"child run {child_id}: {final.status}", scope=child_scope, phase_id=phase.id, level="error", child_run_id=child_id)
                if not phase.continue_on_error:
                    raise PhaseFailed(phase.id, f"child run {child_id} {final.status}: {final.error}")
            else:
                self.emit(EventKind.ITEM_FINISHED, f"child run {child_id}", scope=child_scope, phase_id=phase.id, child_run_id=child_id)

        if phase.concurrency <= 1 or len(items) == 1:
            for iid, item in items:
                launch(iid, item)
        else:
            with ThreadPoolExecutor(max_workers=phase.concurrency) as pool:
                futs = [pool.submit(launch, iid, item) for iid, item in items]
                err: BaseException | None = None
                for f in as_completed(futs):
                    try:
                        f.result()
                    except BaseException as exc:  # noqa: BLE001
                        err = err or exc
                if err:
                    raise err


# ---------------------------------------------------------------------------
# Gate control-flow signals (private)
# ---------------------------------------------------------------------------


class _GateRetry(Exception):
    def __init__(self, reason: str, detail: dict[str, Any], max_retries: int) -> None:
        self.reason = reason
        self.detail = detail
        self.max_retries = max_retries
        super().__init__(reason)


class _GateEscalate(Exception):
    def __init__(self, reason: str, target: str) -> None:
        self.reason = reason
        self.target = target
        super().__init__(reason)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now() -> str:
    from swarm.state import utc_now

    return utc_now()


def _shim_env(state: RunState, *, phase_id: str = "", role: str = "") -> dict[str, str]:
    """Write a `swarm` launcher into the run dir and put it first on PATH.

    Two shims — a bash script and a .cmd — so the agent's shell finds one
    whichever it is. Both call THIS interpreter's `swarm.cli`, and carry the
    run id, library, runs root and server URL so `swarm ask` nests its child
    run under the caller and reports to the studio if one is up.
    """
    import sys

    bin_dir = Path(state.run_dir) / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    (bin_dir / "swarm").write_text(f'#!/usr/bin/env bash\nexec "{py}" -m swarm.cli "$@"\n', encoding="utf-8", newline="\n")
    (bin_dir / "swarm.cmd").write_text(f'@echo off\r\n"{py}" -m swarm.cli %*\r\n', encoding="utf-8", newline="")
    try:
        (bin_dir / "swarm").chmod(0o755)
    except OSError:
        pass
    env = {
        "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
        "SWARM_RUN_ID": state.run_id,
        # Who is calling and from which step — a question records both.
        "SWARM_PHASE_ID": phase_id,
        "SWARM_ROLE": role,
        "SWARM_RUNS": str(Path(state.run_dir).parent),
        # Outbound Slack (set by the studio from Settings; empty = `swarm notify` refuses politely).
        "SWARM_SLACK_WEBHOOK": os.environ.get("SWARM_SLACK_WEBHOOK", ""),
        "SWARM_LIBRARY": os.environ.get("SWARM_LIBRARY", str(Path(state.harness_dir).parent)),
        "SWARM_AGENTS": os.environ.get("SWARM_AGENTS", str(Path(state.harness_dir).parent.parent / "agents")),
        "PYTHONPATH": str(Path(__file__).resolve().parents[1]) + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""),
    }
    if os.environ.get("SWARM_SERVER_URL"):
        env["SWARM_SERVER_URL"] = os.environ["SWARM_SERVER_URL"]
    return env


ROSTER_SUBAGENTS = "## Your team (spawn a role as a subagent with subagent_type set to its id)"


def _without_subagents(prompt: str, team: list[dict[str, Any]], cli: str) -> str:
    """Rewrite the roster for a CLI with no subagents: do each role's part yourself."""
    prompt = prompt.replace(
        ROSTER_SUBAGENTS,
        f"## Your team\n{cli} cannot spawn subagents, so you do each role's part yourself, one at a time, following its "
        "brief under *The roles' briefs* below. Keep the roles' work apart in your notes so it is clear which role did what.",
    )
    briefs = "\n\n".join(f"### {t['id']}" + (f" — {t['description']}" if t.get("description") else "") + f"\n{t['instructions']}" for t in team)
    return prompt + f"\n\n## The roles' briefs\n{briefs}\n"


def _safe(label: str) -> str:
    return "".join(c if c.isalnum() or c in "-_.[]#" else "-" for c in label)[:80]


def _interp_arg(arg: str, state: RunState, scope: Scope) -> str:
    """``{run_dir}``, ``{workspace}``, ``{artifacts.build_status}``, ``{item.id}``."""
    import re

    def lookup(m: re.Match[str]) -> str:
        key = m.group(1)
        if key == "run_dir":
            return state.run_dir
        if key == "workspace":
            return scope.workspace
        if key == "harness_dir":
            return state.harness_dir
        if key == "item_id":
            return scope.item_id or ""
        if key == "round":
            return str(scope.round or "")
        head, _, rest = key.partition(".")
        if head == "artifacts":
            return state.artifact(rest, item=scope.item_id) or ""
        if head == "inputs":
            return str(state.inputs.get(rest, ""))
        if head == "vars":
            return str(state.vars.get(rest, ""))
        if head == "item" and scope.item:
            return str(scope.item.get(rest, ""))
        return m.group(0)

    return re.sub(r"\{([a-zA-Z_][a-zA-Z0-9_.]*)\}", lookup, arg)


def _parse_gate_output(stdout: str, stderr: str, returncode: int) -> GateOutcome:
    """The last JSON object line on stdout is the verdict; anything else is log."""
    for line in reversed((stdout or "").splitlines()):
        line = line.strip()
        if not (line.startswith("{") and line.endswith("}")):
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and "passed" in data:
            try:
                return GateOutcome.model_validate(data)
            except Exception as exc:  # noqa: BLE001
                return GateOutcome(passed=False, reason=f"malformed gate verdict: {exc}")
    # No verdict line: a crashed gate is never a pass.
    tail = (stderr or stdout or "").strip().splitlines()[-5:]
    return GateOutcome(
        passed=False,
        reason=(
            f"gate exited {returncode} without a verdict line"
            + (": " + " | ".join(tail) if tail else "")
        ),
    )


def _validate_json_schema(path: Path, schema: Path) -> str | None:
    """Minimal structural check without a jsonschema dependency: parses as JSON
    and, when the schema declares ``required`` top-level keys, has them."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return f"not valid JSON: {exc}"
    if not schema.exists():
        return None
    try:
        sch = json.loads(schema.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if isinstance(sch, dict) and isinstance(data, dict):
        missing = [k for k in sch.get("required", []) if k not in data]
        if missing:
            return f"missing required keys {missing}"
    return None


def _workspace_signature(workspace: str) -> str | None:
    """Hash of the git working tree, for the until-loop's no-progress detector."""
    try:
        proc = subprocess.run(
            ["git", "-C", workspace, "status", "--porcelain=v1"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=False,
        )
        if proc.returncode != 0:
            return None
        head = subprocess.run(
            ["git", "-C", workspace, "rev-parse", "HEAD"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=False,
        ).stdout.strip()
        import hashlib

        diff = subprocess.run(
            ["git", "-C", workspace, "diff", "HEAD"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False,
        ).stdout
        return hashlib.sha256((head + proc.stdout + diff).encode("utf-8", "replace")).hexdigest()[:16]
    except (OSError, subprocess.TimeoutExpired):
        return None


def prepare_inputs(spec: HarnessSpec, state: RunState) -> list[str]:
    """Resolve declared inputs: apply defaults, existence-check paths, discover
    docs and repos. Returns problems; empty means launchable."""
    problems: list[str] = []
    for inp in spec.inputs:
        value = state.inputs.get(inp.name)
        if value in (None, "") and inp.default is not None:
            value = inp.default
            state.inputs[inp.name] = value
        if inp.required and value in (None, ""):
            problems.append(f"input {inp.name!r} is required")
            continue
        if inp.kind in ("path", "path_list") and value:
            paths = value if isinstance(value, list) else [value]
            resolved = []
            for p in paths:
                ap = Path(str(p)).expanduser()
                if not ap.is_absolute():
                    ap = Path(state.workspace) / ap
                if inp.must_exist and not ap.exists():
                    problems.append(f"input {inp.name!r}: path does not exist: {ap}")
                resolved.append(str(ap.resolve()))
            state.inputs[inp.name] = resolved if isinstance(value, list) else resolved[0]
            # Convention: a path input named docs/docs_path/spec feeds doc_paths.
            if inp.name in ("docs", "docs_path", "spec", "spec_path") and resolved:
                docs: list[str] = []
                for r in resolved:
                    rp = Path(r)
                    if rp.is_dir():
                        docs += sorted(str(f) for f in rp.rglob("*") if f.suffix.lower() in (".md", ".txt", ".rst", ".pdf", ".json", ".yaml", ".yml") and f.is_file())
                    elif rp.exists():
                        docs.append(str(rp))
                state.doc_paths = docs
    if not state.repos:
        ws = Path(state.workspace)
        if (ws / ".git").exists():
            state.repos = [str(ws)]
        else:
            state.repos = sorted(str(p.parent) for p in ws.glob("*/.git"))[:10]
    state.save()
    return problems


def create_run(
    spec: HarnessSpec,
    harness_dir: str | Path,
    *,
    workspace: str | Path,
    inputs: dict[str, Any],
    runs_root: str | Path,
    run_id: str | None = None,
) -> RunState:
    rid = run_id or new_run_id(spec.id.upper()[:6])
    run_dir = Path(runs_root) / rid
    run_dir.mkdir(parents=True, exist_ok=True)
    state = RunState(
        run_id=rid,
        harness_id=spec.id,
        harness_dir=str(Path(harness_dir).resolve()),
        workspace=str(Path(workspace).resolve()),
        run_dir=str(run_dir.resolve()),
        inputs=dict(inputs),
    )
    state.save()
    # Record where every repository in the workspace starts, so the run's code changes can be
    # shown later. Read-only for the repositories (see swarm/changes.py).
    try:
        from swarm import changes as changes_mod  # noqa: PLC0415

        changes_mod.snapshot(state.workspace, run_dir)
    except Exception:  # noqa: BLE001 — never block a run on a diff snapshot
        pass
    # Snapshot the spec so a later edit in the studio cannot change what a
    # running (or resumed) run is executing against. Composed specs (team ×
    # process) have no harness.yaml on disk — dump the spec itself.
    src = Path(harness_dir) / "harness.yaml"
    if src.exists():
        shutil.copy2(src, run_dir / "harness.snapshot.yaml")
    else:
        import yaml

        data = spec.model_dump(mode="json", exclude_none=True, by_alias=True)
        if spec.playbook is not None:
            for key in ("agents", "artifacts", "phases"):
                data.pop(key, None)
        (run_dir / "harness.snapshot.yaml").write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return state
