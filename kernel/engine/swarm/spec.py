"""The harness specification — the single artifact the whole studio is built around.

A ``HarnessSpec`` is what the visual editor edits, what the engine executes, and
what the monitor renders as a live graph. There is exactly one definition of a
harness and these types are it; nothing downstream is allowed to invent its own
shape for "a phase" or "an agent".

Design rules that are load-bearing, learned from the Builder-Harness this
replaces:

1. **Agents are declared once, referenced many times.** A brief is expensive
   prose; the same ``implement_agent`` runs once per task in a foreach. Inlining
   the brief per phase would mean editing it in six places.

2. **Artifacts are named and typed, not path strings.** Phases declare what they
   ``produce`` and what they ``consume``. That turns "does the review agent get
   the setup report?" from a prompt-assembly accident into a checked edge the
   editor can draw and ``validate()`` can refuse.

3. **Gates are not agents.** A deterministic verdict — the build compiles, no NEW
   test failed against the baseline — is the only thing standing between a
   confident agent and a hollow build. Making it a first-class phase type with
   its own ``on_fail`` policy keeps it un-negotiable by prose.

4. **Every budget is explicit and inheritable.** Timeouts, models, round caps and
   concurrency live in the spec, not in module constants, because the entire
   point of the studio is changing them without editing Python.

5. **Nothing here imports the engine.** The spec is data. The editor loads it
   without a runtime, tests construct it without a CLI, and the server serialises
   it straight to JSON for the browser.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, Field, field_validator, model_validator

SPEC_VERSION = 1

# Identifiers appear in file paths, event payloads and DOM ids, so they are kept
# to a conservative shape rather than sanitised at every use site.
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def _check_id(value: str, what: str) -> str:
    if not _ID_RE.fullmatch(value):
        raise ValueError(
            f"{what} must be lowercase alphanumeric/underscore starting with a "
            f"letter (max 64 chars), got {value!r}"
        )
    return value


# ---------------------------------------------------------------------------
# Inputs — what a run is launched with
# ---------------------------------------------------------------------------

InputKind = Literal["string", "text", "path", "path_list", "int", "bool", "choice"]


class InputSpec(BaseModel):
    """One launch parameter, rendered as a form field in the studio.

    ``path`` vs ``path_list`` is not cosmetic: the engine resolves and existence-
    checks paths before any agent is spawned, so a typo'd docs directory fails in
    the launch dialog instead of thirty minutes into a run.
    """

    name: str
    kind: InputKind = "string"
    label: str | None = None
    help: str | None = None
    required: bool = False
    default: Any = None
    choices: list[str] = Field(default_factory=list)
    # Path inputs only: refuse to launch when the path is absent.
    must_exist: bool = True

    @field_validator("name")
    @classmethod
    def _name_shape(cls, v: str) -> str:
        return _check_id(v, "input name")

    @model_validator(mode="after")
    def _choice_needs_choices(self) -> InputSpec:
        if self.kind == "choice" and not self.choices:
            raise ValueError(f"input {self.name!r} is a choice but lists no choices")
        return self


# ---------------------------------------------------------------------------
# Artifacts — the typed contract between phases
# ---------------------------------------------------------------------------

ArtifactKind = Literal["markdown", "json", "jsonl", "text", "directory"]


class ArtifactSpec(BaseModel):
    """A named file (or directory) that phases hand to each other.

    The ``summary`` flag is what implements Builder-Harness's "every prior
    agent's work summary is forwarded to every later agent" chain. Marking an
    artifact as a summary opts it into that running context automatically, so a
    new phase inserted in the middle inherits the chain without anyone editing a
    prompt-assembly function.
    """

    id: str
    kind: ArtifactKind = "markdown"
    # Path relative to the run's artifact root. `{item}` interpolates the foreach
    # item id so each parallel branch writes its own file rather than racing.
    path: str
    description: str = ""
    summary: bool = Field(
        default=False,
        description="Include in the running prior-summaries chain fed to later agents",
    )
    # A JSON Schema path (relative to the harness dir) validated after the
    # producing phase. An agent that writes malformed JSON fails its own phase
    # rather than breaking a gate three phases later.
    schema_path: str | None = None
    required: bool = Field(
        default=True,
        description="Fail the producing phase when this artifact is missing afterwards",
    )

    @field_validator("id")
    @classmethod
    def _id_shape(cls, v: str) -> str:
        return _check_id(v, "artifact id")


# ---------------------------------------------------------------------------
# Agents — the roster
# ---------------------------------------------------------------------------

OnLimit = Literal["wait", "exit"]
PermissionMode = Literal["bypass", "accept_edits", "plan", "default"]


class AgentSpec(BaseModel):
    """One role in the swarm: a brief, a model, a tool grant and a budget.

    ``brief`` is a path to a markdown file rather than inline text on purpose.
    Briefs are long prose that people edit in a real editor with version control;
    stuffing 300 lines of markdown into a YAML scalar makes both the diff and the
    GUI worse. The studio edits the file and shows it in a proper editor pane.
    """

    id: str
    brief: str = Field(default="", description="Path to the agent's markdown brief, relative to the harness dir")
    # Inline alternative to a brief file — what playbook roles use so a team is
    # editable as prose in one place. Wins over `brief` when set.
    instructions: str | None = None
    label: str | None = None
    description: str = ""
    # Which coding-agent CLI runs this role: claude | codex | copilot | pi | a
    # custom id. One harness may mix them — Codex implements, Claude reviews.
    provider: str | None = Field(default=None, description="Inherits defaults.provider when unset")
    provider_options: dict[str, Any] = Field(default_factory=dict)
    model: str | None = Field(default=None, description="Inherits defaults.model when unset")
    timeout_s: int | None = None
    allowed_tools: list[str] | None = None
    disallowed_tools: list[str] = Field(default_factory=list)
    permission_mode: PermissionMode | None = None
    # Extra MCP servers / settings files handed to this agent's CLI invocation.
    mcp_config: str | None = None
    settings: str | None = None
    # Colour + glyph are pure presentation, but they live here so the graph
    # editor and the live monitor agree on how a role looks without a second
    # config file to keep in sync.
    color: str | None = None
    icon: str | None = None

    @field_validator("id")
    @classmethod
    def _id_shape(cls, v: str) -> str:
        return _check_id(v, "agent id")

    @property
    def display(self) -> str:
        return self.label or self.id


# ---------------------------------------------------------------------------
# Context assembly — what an agent is told
# ---------------------------------------------------------------------------


class ContextSpec(BaseModel):
    """Which inputs get assembled into an agent's ``<inputs>`` data block.

    Everything assembled here is framed to the agent as DATA, never instructions
    — the prompt injection boundary Builder-Harness established. This type only
    decides *what* is included; ``prompt.py`` owns the framing and never lets a
    caller opt out of it.
    """

    docs: bool = Field(default=True, description="The run's documentation set, listed and read")
    prior_summaries: bool = Field(
        default=True, description="Every summary-flagged artifact produced so far, in order"
    )
    # Named artifacts to hand over explicitly, beyond the summary chain.
    artifacts: list[str] = Field(default_factory=list)
    # Codebase maps produced by the repo scanner.
    codebase_maps: bool = False
    # Foreach only: the current work item, rendered as JSON.
    item: bool = True
    # Tell the agent how to declare sub-tasks on the run's task board.
    board: bool = True
    # Free prose appended verbatim inside the data block. The escape hatch for
    # "this one phase needs one more sentence" that does not justify a new field.
    extra: str = ""


# ---------------------------------------------------------------------------
# Gate policy
# ---------------------------------------------------------------------------

OnFail = Literal[
    "halt",  # stop the run — the floor is un-negotiable
    "continue",  # record the verdict, keep going (advisory gate)
    "retry_previous",  # re-run the preceding phase with the failure as context
    "escalate",  # hand to a named repair phase
]


class GateOutcome(BaseModel):
    """The contract a gate script must print to stdout as its final JSON line.

    A gate that exits non-zero without this is treated as ``passed=false`` with
    its stderr as the reason: a crashed gate is never a pass. Making the contract
    a printed JSON line rather than an exit code alone is what lets a gate carry
    a *reason* the retry agent can actually act on.
    """

    passed: bool
    reason: str = ""
    # Structured detail surfaced in the monitor's gate ledger and forwarded to a
    # retry agent as context. Free-form on purpose: a build floor reports failing
    # commands, a test floor reports node ids.
    detail: dict[str, Any] = Field(default_factory=dict)
    # Gates may also declare artifacts they wrote, so a derive-tasks step can be
    # a gate rather than needing its own phase type.
    artifacts: dict[str, str] = Field(default_factory=dict)
    # Variables to set on the run state, readable by later `when`/`until`
    # predicates as `vars.<name>`. How a gate tells the graph what it learned.
    vars: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Phases
# ---------------------------------------------------------------------------

Isolation = Literal["none", "worktree", "copy"]


class PhaseBase(BaseModel):
    """Fields every phase type shares."""

    id: str
    label: str | None = None
    description: str = ""
    # A Python-ish predicate evaluated against a restricted context (see
    # engine/expr.py). Empty means always run. This is how Builder-Harness's
    # `if state.is_greenfield: scaffold else: setup` becomes two declared phases.
    when: str = ""
    # Phases a resumed run may skip when their artifacts already exist. Authoring
    # this per phase rather than hardcoding a ResumePlan is the whole reason
    # resume logic stopped being a 291-line special case.
    resumable: bool = True
    # Never re-run on resume even if incomplete — re-authoring a plan or a test
    # suite mid-run replaces the contract later phases were built against.
    once: bool = False
    produces: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _id_shape(cls, v: str) -> str:
        return _check_id(v, "phase id")

    @property
    def display(self) -> str:
        return self.label or self.id


class AgentPhase(PhaseBase):
    """Invoke one agent and wait for it."""

    type: Literal["agent"] = "agent"
    agent: str
    context: ContextSpec = Field(default_factory=ContextSpec)
    timeout_s: int | None = None
    model: str | None = None
    # Where the agent writes its work summary. Resolved to a concrete path and
    # told to the agent in its inputs block.
    summary_artifact: str | None = None
    # Which conversation this session belongs to. Phases sharing a key are run
    # as successive turns of ONE provider session (resumed by id) when the
    # provider supports it; the engine still sits between the turns. None =
    # always a fresh session.
    conversation: str | None = None


class GatePhase(PhaseBase):
    """Run a deterministic script and act on its verdict.

    This is the escape hatch that keeps the engine honest: anything genuinely
    project-specific — a build command matrix, a JUnit diff against a baseline, a
    frozen-manifest hash check — stays real Python in the harness directory,
    versioned with the briefs, rather than being squeezed into config.
    """

    type: Literal["gate"] = "gate"
    run: str = Field(description="Script path relative to the harness dir")
    args: list[str] = Field(default_factory=list)
    interpreter: list[str] = Field(
        default_factory=lambda: ["uv", "run"],
        description="Prefix argv; ['python'] or ['node'] are equally valid",
    )
    timeout_s: int = 1800
    on_fail: OnFail = "halt"
    max_retries: int = 0
    # on_fail=escalate only: the phase id to jump to.
    escalate_to: str | None = None
    # Working directory for the script, relative to the workspace.
    cwd: str = "."

    @model_validator(mode="after")
    def _escalate_needs_target(self) -> GatePhase:
        if self.on_fail == "escalate" and not self.escalate_to:
            raise ValueError(f"gate {self.id!r} escalates but names no escalate_to phase")
        if self.on_fail == "retry_previous" and self.max_retries < 1:
            raise ValueError(
                f"gate {self.id!r} retries the previous phase but allows 0 retries — "
                "set max_retries, or the policy is a no-op that silently halts"
            )
        return self


class ForeachPhase(PhaseBase):
    """Map a body over a work list — the parallel fan-out primitive.

    ``concurrency: 1`` is Builder-Harness's sequential implement loop.
    ``concurrency: 4`` with ``isolation: worktree`` is a real swarm: four agents
    building four independent features in four git worktrees, joined afterwards.

    Isolation is not optional above concurrency 1 in practice, and ``validate()``
    says so loudly: two agents editing one working tree corrupt each other's work
    in a way that looks like a model failure and is not.
    """

    type: Literal["foreach"] = "foreach"
    # A JSON artifact holding a list, or an expression yielding one.
    over: str
    # Field of each item used as its id in paths and events.
    item_id: str = "id"
    concurrency: int = 1
    isolation: Isolation = "none"
    # Explicit acknowledgement that parallel bodies may share one working tree
    # because each writes only its own artifacts (research notes, not code).
    shared_workspace_ok: bool = False
    body: list[Phase] = Field(default_factory=list)
    # Run after all items finish — merges worktrees, reconciles conflicts.
    join: GatePhase | AgentPhase | None = None
    # Keep going when one item's body fails, rather than failing the phase.
    continue_on_error: bool = True
    max_items: int | None = None

    @model_validator(mode="after")
    def _concurrency_sane(self) -> ForeachPhase:
        if self.concurrency < 1:
            raise ValueError(f"foreach {self.id!r} needs concurrency >= 1")
        if not self.body:
            raise ValueError(f"foreach {self.id!r} has an empty body")
        return self


class UntilPhase(PhaseBase):
    """Repeat a body until a predicate holds or a round cap is hit.

    Builder-Harness's review<->fix loop. The cap is mandatory and has no "0 means
    unlimited" reading: an unbounded agent loop is how a run burns a night and a
    quota achieving nothing.
    """

    type: Literal["until"] = "until"
    body: list[Phase] = Field(default_factory=list)
    until: str = Field(description="Predicate; the loop STOPS when it evaluates true")
    max_rounds: int = 4
    # Terminate early when a round changed nothing — the cycling detector.
    stop_on_no_progress: bool = True

    @model_validator(mode="after")
    def _rounds_bounded(self) -> UntilPhase:
        if self.max_rounds < 1:
            raise ValueError(f"until {self.id!r} must allow at least one round")
        if not self.body:
            raise ValueError(f"until {self.id!r} has an empty body")
        return self


class DebatePhase(PhaseBase):
    """N agents attempt the SAME task independently; a judge picks the winner.

    Deliberately opt-in and never a default. It multiplies cost by ``competitors``
    and is worth it only where the best path genuinely cannot be estimated up
    front — visual/frontend design, an architecture fork, a gnarly algorithm. For
    ordinary work it is pure waste, so the studio renders it as an explicit
    checkbox on a phase rather than something you can enable by accident.
    """

    type: Literal["debate"] = "debate"
    agent: str = Field(description="The competing agent — the same brief runs N times")
    competitors: int = 3
    # Per-competitor prompt variation, e.g. differing aesthetic directions. When
    # shorter than `competitors` the remainder run the unvaried brief.
    variants: list[str] = Field(default_factory=list)
    context: ContextSpec = Field(default_factory=ContextSpec)
    isolation: Isolation = "worktree"
    # Either an agent that reads all entries and picks, or a gate script that
    # scores them deterministically.
    judge_agent: str | None = None
    judge_gate: GatePhase | None = None
    # Where the winner's work lands. `promote` copies the winning worktree's diff
    # onto the main workspace; `record` leaves every entry in place and only
    # writes the verdict (right for design exploration a human chooses from).
    on_winner: Literal["promote", "record"] = "promote"
    timeout_s: int | None = None

    @model_validator(mode="after")
    def _judge_present(self) -> DebatePhase:
        if self.competitors < 2:
            raise ValueError(f"debate {self.id!r} needs at least 2 competitors")
        if not self.judge_agent and not self.judge_gate:
            raise ValueError(
                f"debate {self.id!r} names no judge — an unjudged debate produces "
                "N results and no decision"
            )
        if self.judge_agent and self.judge_gate:
            raise ValueError(f"debate {self.id!r} names both a judge agent and a judge gate")
        return self


class SubharnessPhase(PhaseBase):
    """Run another harness spec as a child swarm — the hierarchical primitive.

    With ``over`` set it fans out: an orchestrator decomposes work into a JSON
    list and each entry becomes a full child run with its own phases, agents and
    monitoring. Child runs are first-class in the UI, nested under the parent.
    """

    type: Literal["subharness"] = "subharness"
    harness: str = Field(description="Harness id from the library")
    # Map parent context into the child's declared inputs.
    inputs: dict[str, str] = Field(default_factory=dict)
    # Fan out one child run per item when set; a single child run when not.
    over: str | None = None
    item_id: str = "id"
    concurrency: int = 1
    continue_on_error: bool = True
    # Artifacts to lift from each child run back into the parent's namespace.
    collect: dict[str, str] = Field(default_factory=dict)


class GroupPhase(PhaseBase):
    """A plain sequence. Exists for nesting and for hanging one ``when`` on a set
    of phases rather than repeating the predicate on each."""

    type: Literal["group"] = "group"
    body: list[Phase] = Field(default_factory=list)


Phase = Annotated[
    Union[
        AgentPhase,
        GatePhase,
        ForeachPhase,
        UntilPhase,
        DebatePhase,
        SubharnessPhase,
        GroupPhase,
    ],
    Field(discriminator="type"),
]

# Forward refs: ForeachPhase/UntilPhase/GroupPhase hold lists of Phase.
ForeachPhase.model_rebuild()
UntilPhase.model_rebuild()
GroupPhase.model_rebuild()


# ---------------------------------------------------------------------------
# Defaults and the spec itself
# ---------------------------------------------------------------------------


class Defaults(BaseModel):
    """Inherited by every agent step that does not override them."""

    # Empty = the studio's coding agent (Settings → Coding agent), resolved when a run starts.
    provider: str = ""
    # Empty = the studio's model when the provider is the studio's, else that CLI's own default.
    model: str = ""
    # The model for flow judges (conditions, enumerations) — short sessions
    # where a fast model is plenty. Empty = same as `model`.
    judge_model: str = ""
    timeout_s: int = 3600
    allowed_tools: list[str] = Field(
        default_factory=lambda: ["Read", "Write", "Edit", "Bash", "Glob", "Grep"]
    )
    permission_mode: PermissionMode = "bypass"
    on_limit: OnLimit = "wait"
    # Transport-level retries. A subscription rate limit is NOT one of these —
    # it is a wait, and it must never consume a retry attempt.
    max_retries: int = 3
    retry_delays_s: list[int] = Field(default_factory=lambda: [5, 15, 45])
    # Seconds between transcript tails printed to the run log / event stream.
    heartbeat_s: float = 20.0


class BillingPolicy(BaseModel):
    """How a run is allowed to be paid for.

    Defaults to subscription-only, refusing to start when ``ANTHROPIC_API_KEY`` is
    in the environment. An unattended overnight swarm billed per token is not an
    opt-in anyone means to make by leaving a key in a ``.env``.
    """

    subscription_only: bool = True
    allow_api_key: bool = False
    # Advisory ceiling surfaced in the monitor; the engine warns and can halt.
    max_usd: float | None = None
    halt_on_budget: bool = False


# ---------------------------------------------------------------------------
# Playbooks — team + steps + rules, run by a lead. The simple surface.
# ---------------------------------------------------------------------------


class Role(BaseModel):
    """One member of the team, described in prose.

    The lead delegates to roles by spawning them as subagents (Claude Code's
    ``Agent`` tool, Pi's agents). ``reports_to`` / ``may_delegate_to`` /
    ``may_consult`` describe the organisation the way a person would; the engine
    turns them into instructions for each party rather than into wiring.
    """

    id: str
    label: str | None = None
    description: str = Field(default="", description="One line — what this role is for; shown to the lead when choosing whom to delegate to")
    instructions: str = Field(default="", description="The role's brief, in prose")
    brief: str | None = Field(default=None, description="Optional path to a brief file instead of inline instructions")
    # A role that IS a shared agent from the agent library. External: it runs in
    # its own home with its own memory, reached through channels (consult /
    # delegate), never spawned as a subagent. When the `lead` role carries a
    # ref, the harness IS that agent's process and launches in its home.
    ref: str | None = Field(default=None, description="Shared agent id from the agent library")
    home: str | None = Field(default=None, description="Filled from the referenced agent")
    provider: str | None = None
    model: str | None = None
    tools: list[str] | None = None
    reports_to: str | None = Field(default="lead", description="Whom this role hands results to")
    may_delegate_to: list[str] = Field(default_factory=list, description="Roles this one may spawn when it owns a step")
    may_consult: list[str] = Field(default_factory=list, description="Roles it may ask questions of (routed via whoever it reports to)")
    color: str | None = None
    icon: str | None = None

    @field_validator("id")
    @classmethod
    def _id_shape(cls, v: str) -> str:
        return _check_id(v, "role id")

    @property
    def display(self) -> str:
        return self.label or self.id

    @property
    def external(self) -> bool:
        return bool(self.ref) and self.id != "lead"


class Step(BaseModel):
    """One step of the process, in plain language.

    Processes are team-agnostic: a step never names a role id. ``assign`` is a
    prose hint for who should do the core work ("test designer", "someone who
    knows the domain"); the engine matches it against whatever team runs the
    process, and the lead improvises when nothing matches. ``owner`` is the
    resolved session owner — set at compose time, never authored.
    """

    id: str
    title: str
    instructions: str = ""
    assign: str = Field(default="", description="Who should do the core work, in prose — matched against the team at run time")
    owner: str = Field(default="lead", description="Resolved at compose time: the role whose session runs this step")
    done_when: str = Field(default="", description="How the owner knows the step is finished — prose, verified by the owner")
    timeout_s: int | None = None
    # --- flow control, in prose. At most one of only_if / for_each / repeat. ---
    # A judge session evaluates the prose against the notes so far (and the
    # workspace); fixed counts need no judge; an owner may settle a repeat
    # itself by ending its note with `VERDICT: done` or `VERDICT: again — why`.
    only_if: str = Field(default="", description="Run this step only if this is true, e.g. 'more than 10 issues were found in the review'")
    for_each: str = Field(default="", description="Run this step once per item, e.g. 'document in the reference material'")
    for_each_concurrency: int = Field(default=1, ge=1, le=16)
    repeat_until: str = Field(default="", description="Repeat this step until this is true, e.g. 'the reviewer passes the build'")
    repeat_times: int = Field(default=0, ge=0, le=50, description="Cap for repeat_until, or an exact count when repeat_until is empty")
    # --- a deterministic check after the step (a gate script). Failing sends the work back to
    # the step's owner with the gate's reason, up to check_retries times, then halts the run.
    check: list[str] = Field(default_factory=list, description="Gate scripts run after the step, in order (file names in the factory's gates/ folder, or paths)")
    check_retries: int = Field(default=2, ge=1, le=10)

    @field_validator("check", mode="before")
    @classmethod
    def _check_list(cls, v: Any) -> Any:
        if isinstance(v, str):
            return [v] if v.strip() else []
        return v

    @property
    def flow(self) -> str:
        if self.for_each.strip():
            return "for_each"
        if self.repeat_until.strip() or self.repeat_times > 1:
            return "repeat"
        if self.only_if.strip():
            return "only_if"
        return "once"

    @field_validator("id")
    @classmethod
    def _id_shape(cls, v: str) -> str:
        return _check_id(v, "step id")


class Team(BaseModel):
    """A named group with its own lead. The team lead runs the team when it owns
    a step (its own session, members as subagents); otherwise the top lead
    reaches members directly and the team is grouping/context only."""

    id: str
    label: str | None = None
    lead: str = Field(description="Role id of the team's lead")
    members: list[str] = Field(default_factory=list)
    purpose: str = ""

    @field_validator("id")
    @classmethod
    def _id_shape(cls, v: str) -> str:
        return _check_id(v, "team id")


ChannelKind = Literal["delegate", "report", "consult", "broadcast"]


class Channel(BaseModel):
    """An explicit line of communication between roles or teams.

    Compiled to prose today (the lead routes). Modelled as data so an engine
    message bus can later honour the same declarations without the user
    changing anything.
    """

    from_: str = Field(alias="from")
    to: str
    kind: ChannelKind = "consult"
    note: str = ""

    model_config = {"populate_by_name": True}


class Playbook(BaseModel):
    """Team + steps + rules. Compiled into phases/agents/artifacts at load time
    so the runner, monitor and resume logic need no special case.

    Every section is optional. Only rules → a self-organising lead (mode 1).
    Roles/teams without steps → an org chart the lead works with (mode 2).
    Steps, with or without roles → a specified process (mode 3).
    """

    roles: list[Role] = Field(default_factory=list)
    teams: list[Team] = Field(default_factory=list)
    channels: list[Channel] = Field(default_factory=list)
    steps: list[Step] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list, description="Ground rules every role is held to")
    # Each step as its own lead session with an automatic handoff note, so a
    # long run never runs on one degrading context and can resume per step.
    fresh_context_per_step: bool = True
    # How the lead proves the work is done before its final handoff. Prose; the
    # lead owns verification — the engine deliberately does not.
    verification: str = ""
    # Extra instructions for the lead beyond the default lead brief.
    lead_instructions: str = ""
    # The run's notice board: every role may post and read ambient coordination
    # notices. On by default — it is what lets a solo lead's ad-hoc subagents
    # coordinate with zero setup. Teams with strictly declared communication
    # turn it off.
    shared_board: bool = True
    # Team memory (set by compose for a team that keeps one): the home the lead
    # is primed from and journals into, like a standing agent's.
    team_id: str | None = None
    team_home: str | None = None

    def role(self, role_id: str) -> Role | None:
        return next((r for r in self.roles if r.id == role_id), None)

    def team_led_by(self, role_id: str) -> Team | None:
        return next((t for t in self.teams if t.lead == role_id), None)


DEFAULT_LEAD_INSTRUCTIONS = """\
# Lead

You run this process end to end. You decide how to split the work, which role to bring in
for what, when to loop back, and what counts as proof. Delegate what a specialist does better
or what can run in parallel; do yourself what is quick or tightly coupled. Everything a role
returns is a claim — verify it before you build on it. Never hand back partial work without
saying exactly what is missing and why.
"""


class HarnessSpec(BaseModel):
    """A complete, runnable harness configuration.

    One of these per task-shape: a software-build harness, a research harness, a
    design-exploration harness. They live side by side in the library and are
    launched independently, which is the "multiple harness configurations in one
    place" the studio exists to provide.
    """

    id: str
    name: str
    version: int = SPEC_VERSION
    description: str = ""
    icon: str | None = None
    color: str | None = None
    tags: list[str] = Field(default_factory=list)

    inputs: list[InputSpec] = Field(default_factory=list)
    defaults: Defaults = Field(default_factory=Defaults)
    billing: BillingPolicy = Field(default_factory=BillingPolicy)
    # Harness-local custom provider definitions (see providers/custom.py).
    providers: dict[str, dict[str, Any]] = Field(default_factory=dict)
    # The simple surface. When present, agents/artifacts/phases are COMPILED
    # from it on load and never hand-edited.
    playbook: Playbook | None = None
    agents: dict[str, AgentSpec] = Field(default_factory=dict)
    artifacts: dict[str, ArtifactSpec] = Field(default_factory=dict)
    phases: list[Phase] = Field(default_factory=list)

    # Free-form notes shown in the studio's harness header. Documentation for the
    # human, never fed to an agent.
    notes: str = ""

    @field_validator("id")
    @classmethod
    def _id_shape(cls, v: str) -> str:
        return _check_id(v, "harness id")

    @property
    def is_playbook(self) -> bool:
        return self.playbook is not None

    @model_validator(mode="after")
    def _compile_playbook(self) -> HarnessSpec:
        if self.playbook is not None:
            from swarm.playbook import compile_playbook  # noqa: PLC0415 — spec must not import at module load

            compile_playbook(self)
        return self

    @model_validator(mode="after")
    def _keys_match_ids(self) -> HarnessSpec:
        # The dict key and the object's own id are two places to say the same
        # thing; disagreement makes lookups silently miss.
        for key, agent in self.agents.items():
            if key != agent.id:
                raise ValueError(f"agent key {key!r} does not match its id {agent.id!r}")
        for key, artifact in self.artifacts.items():
            if key != artifact.id:
                raise ValueError(f"artifact key {key!r} does not match its id {artifact.id!r}")
        return self

    # ------------------------------------------------------------------
    # Traversal
    # ------------------------------------------------------------------

    def walk(self) -> list[tuple[Phase, tuple[str, ...]]]:
        """Every phase in the tree, depth-first, with its ancestor path.

        One traversal, used by validation, the editor's outline, the monitor's
        graph layout and resume planning — so all four agree on what "the phases"
        are, including nested ones.
        """
        out: list[tuple[Phase, tuple[str, ...]]] = []

        def visit(phases: list[Phase], path: tuple[str, ...]) -> None:
            for phase in phases:
                out.append((phase, path))
                here = path + (phase.id,)
                body = getattr(phase, "body", None)
                if body:
                    visit(body, here)
                join = getattr(phase, "join", None)
                if join is not None:
                    out.append((join, here))
                judge = getattr(phase, "judge_gate", None)
                if judge is not None:
                    out.append((judge, here))

        visit(self.phases, ())
        return out

    def phase_by_id(self, phase_id: str) -> Phase | None:
        return next((p for p, _ in self.walk() if p.id == phase_id), None)

    def summary_artifacts(self) -> list[ArtifactSpec]:
        """Artifacts in the forwarded prior-summaries chain, in production order."""
        order = {p.id: i for i, (p, _) in enumerate(self.walk())}
        produced: dict[str, int] = {}
        for phase, _ in self.walk():
            for art_id in phase.produces:
                produced.setdefault(art_id, order.get(phase.id, 10_000))
        summaries = [a for a in self.artifacts.values() if a.summary]
        return sorted(summaries, key=lambda a: produced.get(a.id, 10_000))

    # ------------------------------------------------------------------
    # Validation beyond what pydantic can express
    # ------------------------------------------------------------------

    def validate_graph(self) -> list[str]:
        """Cross-reference problems, as human-readable strings.

        Returns rather than raises: the studio shows these as live warnings while
        someone edits a half-finished harness, and only refuses at launch time.
        Every message names the offending phase so it is clickable in the editor.
        """
        problems: list[str] = []
        walked = self.walk()
        seen_ids: dict[str, int] = {}

        for phase, path in walked:
            where = "/".join(path + (phase.id,))
            seen_ids[phase.id] = seen_ids.get(phase.id, 0) + 1

            # --- agent references resolve ---
            for attr in ("agent", "judge_agent"):
                ref = getattr(phase, attr, None)
                if ref and ref not in self.agents:
                    problems.append(f"{where}: {attr} {ref!r} is not in the agent roster")

            # --- artifact references resolve ---
            for art_id in phase.produces:
                if art_id not in self.artifacts:
                    problems.append(f"{where}: produces undeclared artifact {art_id!r}")
            ctx = getattr(phase, "context", None)
            if ctx is not None:
                for art_id in ctx.artifacts:
                    if art_id not in self.artifacts:
                        problems.append(f"{where}: consumes undeclared artifact {art_id!r}")
            summary_art = getattr(phase, "summary_artifact", None)
            if summary_art and summary_art not in self.artifacts:
                problems.append(f"{where}: summary_artifact {summary_art!r} is undeclared")

            # --- escalation targets resolve ---
            target = getattr(phase, "escalate_to", None)
            if target and not self.phase_by_id(target):
                problems.append(f"{where}: escalate_to {target!r} is not a phase in this harness")

            # --- the concurrency/isolation trap ---
            if isinstance(phase, ForeachPhase):
                if phase.concurrency > 1 and phase.isolation == "none" and not phase.shared_workspace_ok:
                    problems.append(
                        f"{where}: concurrency {phase.concurrency} with isolation 'none' — "
                        "parallel agents sharing one working tree overwrite each other; set "
                        "isolation to 'worktree'/'copy', or set shared_workspace_ok if each body "
                        "writes only its own artifacts"
                    )
            if isinstance(phase, DebatePhase) and phase.isolation == "none":
                problems.append(
                    f"{where}: debate competitors share one working tree — "
                    "each needs its own, or they overwrite each other's attempt"
                )

        for phase_id, count in seen_ids.items():
            if count > 1:
                problems.append(
                    f"phase id {phase_id!r} is used {count} times — ids address "
                    "events, artifacts and resume state and must be unique"
                )

        # --- consumed-before-produced ---
        producers: dict[str, int] = {}
        for index, (phase, _) in enumerate(walked):
            for art_id in phase.produces:
                producers.setdefault(art_id, index)
        for index, (phase, path) in enumerate(walked):
            ctx = getattr(phase, "context", None)
            if ctx is None:
                continue
            for art_id in ctx.artifacts:
                first = producers.get(art_id)
                if first is None:
                    problems.append(
                        f"{'/'.join(path + (phase.id,))}: consumes {art_id!r}, "
                        "which no phase produces"
                    )
                elif first > index:
                    problems.append(
                        f"{'/'.join(path + (phase.id,))}: consumes {art_id!r} before "
                        "it is produced — check the phase order"
                    )

        if not self.phases:
            problems.append("harness has no phases")

        return problems

    # ------------------------------------------------------------------
    # Resolution helpers used by the engine
    # ------------------------------------------------------------------

    def model_for(self, phase: AgentPhase | DebatePhase, agent: AgentSpec) -> str:
        """Explicit phase override, then the agent's own model, then the default."""
        return getattr(phase, "model", None) or agent.model or self.defaults.model

    def timeout_for(self, phase: Any, agent: AgentSpec) -> int:
        return getattr(phase, "timeout_s", None) or agent.timeout_s or self.defaults.timeout_s

    def tools_for(self, agent: AgentSpec) -> list[str]:
        return agent.allowed_tools if agent.allowed_tools is not None else self.defaults.allowed_tools

    def provider_for(self, agent: AgentSpec) -> str:
        return agent.provider or self.defaults.provider

    def providers_used(self) -> list[str]:
        return sorted({self.provider_for(a) for a in self.agents.values()} | {self.defaults.provider})
