"""Playbook → engine compiler.

A playbook is what the user writes: a team in prose, an ordered process in
prose, ground rules. This module turns it into the phases / agents / artifacts
the runner executes, so every piece of engine machinery — fresh context per
step, handoff chaining, the board, cost, resume, providers — works unchanged
and the user never sees any of it.

Communication is compiled to PROSE: each party is told whom it reports to,
whom it may delegate to, whom it may consult, and the lead is told to route
anything else. The same declarations are kept as data (``Playbook.channels``,
``Role.reports_to``…) so an engine message bus can honour them later without
the playbook changing.

External roles — members that are shared agents from the agent library — are
not spawned as subagents. They are reached with ``swarm ask`` (consult:
answers only) or ``swarm tell`` (delegate: may act), which run the agent in its
own home. The verbs a role may use follow from the channel kind declared to it.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from swarm.spec import (
    AgentPhase,
    AgentSpec,
    ArtifactSpec,
    Channel,
    ContextSpec,
    DEFAULT_LEAD_INSTRUCTIONS,
    InputSpec,
    Role,
    Step,
)

if TYPE_CHECKING:
    from swarm.spec import HarnessSpec, Playbook

LEAD = "lead"
DELEGATE_TOOL = "Agent"  # Claude Code's subagent tool; harmless on other providers


def ensure_lead(pb: Playbook) -> Role:
    lead = pb.role(LEAD)
    if lead is None:
        lead = Role(id=LEAD, label="Lead", description="Runs the process, delegates, verifies, reports.", reports_to=None)
        pb.roles.insert(0, lead)
    if lead.reports_to == LEAD:
        lead.reports_to = None
    return lead


def resolve_refs(pb: Playbook) -> None:
    """Fill referenced roles from the agent library (label, description, home…)."""
    from swarm.agents_lib import resolve_ref  # noqa: PLC0415

    for r in pb.roles:
        if not r.ref:
            continue
        agent = resolve_ref(r.ref)
        if agent is None:
            r.description = r.description or f"(shared agent {r.ref!r} not found in the agent library)"
            continue
        r.label = r.label or agent.label
        r.description = r.description or agent.description
        r.home = agent.home
        if r.id == LEAD:
            # The harness IS this agent's process: it runs with the agent's brief.
            r.instructions = r.instructions or agent.instructions
            r.provider = r.provider or agent.provider
            r.model = r.model or agent.model
            r.tools = r.tools if r.tools is not None else agent.tools
    # Every external role gets at least a consult channel from the lead.
    for r in pb.roles:
        if r.external and not any(c.to == r.id for c in pb.channels):
            pb.channels.append(Channel(**{"from": LEAD, "to": r.id, "kind": "consult"}))


def channel_kind(pb: Playbook, from_id: str, to_id: str) -> str | None:
    kinds = {c.kind for c in pb.channels if c.from_ == from_id and c.to == to_id}
    if "delegate" in kinds:
        return "delegate"
    if kinds:
        return "consult"
    return None


def external_reach(pb: Playbook, from_id: str) -> list[tuple[Role, str]]:
    """External roles this role may reach, with the strongest channel kind."""
    out: list[tuple[Role, str]] = []
    for r in pb.roles:
        if not r.external:
            continue
        kind = channel_kind(pb, from_id, r.id)
        if kind:
            out.append((r, kind))
    return out


def delegates_for(pb: Playbook, owner_id: str) -> list[Role]:
    """Internal roles the owner of a step may spawn as subagents."""
    owner = pb.role(owner_id)
    if owner is None:
        return []
    if owner.may_delegate_to:
        cands = [pb.role(x) for x in owner.may_delegate_to]
    else:
        team = pb.team_led_by(owner_id)
        if team is not None:
            cands = [pb.role(x) for x in team.members]
        elif owner_id == LEAD:
            cands = [r for r in pb.roles if r.id != LEAD]
        else:
            cands = []
    return [r for r in cands if r and r.id != owner_id and not r.external]


def bus_channels(pb: Playbook) -> list[tuple[str, str, str, str]]:
    """(from, to, kind, note) for every direct channel between INTERNAL roles.

    Sources, all user-declared: explicit ``channels``; ``may_consult`` (a consult
    channel); ``reports_to`` (a report channel upward). External roles are
    reached by ``swarm ask``, not the bus, so they are excluded here.
    """
    internal = {r.id for r in pb.roles if not r.external}
    team_lead = {t.id: t.lead for t in pb.teams}
    out: list[tuple[str, str, str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(a: str, b: str, kind: str, note: str = "") -> None:
        if a in internal and b in internal and a != b and (a, b) not in seen:
            seen.add((a, b))
            out.append((a, b, kind, note))

    for c in pb.channels:
        # A channel to or from a sub-team goes through that sub-team's lead:
        # teams talk through their leads, members reach the other team via theirs.
        a = team_lead.get(c.from_, c.from_)
        b = team_lead.get(c.to, c.to)
        note = c.note
        if c.from_ in team_lead or c.to in team_lead:
            note = (note + " · " if note else "") + f"between {c.from_} and {c.to}, via their leads"
        add(a, b, c.kind, note)
    for r in pb.roles:
        for x in r.may_consult:
            add(r.id, x, "consult", "may consult")
        if r.reports_to and r.reports_to != r.id:
            add(r.id, r.reports_to, "report", "reports to")
    return out


def seed_channels(spec: HarnessSpec, mailbox: Any) -> None:
    from swarm.mail import BOARD, Channel as MailChannel  # noqa: PLC0415

    pb = spec.playbook
    if pb is None:
        return
    chans = [MailChannel(sender=a, to=b, kind=k, opened_by="team", note=n) for a, b, k, n in bus_channels(pb)]
    if pb.shared_board:
        chans.insert(0, MailChannel(sender=BOARD, to=BOARD, kind="broadcast", opened_by="team", note="notice board"))
    mailbox.seed_channels(chans, [r.id for r in pb.roles if not r.external])


def board_text(pb: Playbook, role_id: str) -> str:
    from swarm.mail import BOARD_PROTOCOL  # noqa: PLC0415

    if not pb.shared_board:
        return ""
    return BOARD_PROTOCOL.format(role=role_id)


def bus_text(pb: Playbook, role_id: str) -> str:
    """The message-bus (channels) section for one role's brief — only if it has a channel."""
    from swarm.mail import BUS_PROTOCOL  # noqa: PLC0415

    mine = [(a, b, k, n) for a, b, k, n in bus_channels(pb) if a == role_id or b == role_id]
    if role_id == LEAD:
        lines = ["Your channels: you may message any role, and any role may message you."]
        others = [(a, b, k) for a, b, k, _ in bus_channels(pb) if a != LEAD and b != LEAD]
        if others:
            lines.append("Channels between roles: " + ", ".join(f"{a} → {b} ({k})" for a, b, k in others) + ".")
        adhoc = not delegates_for(pb, LEAD)
        if adhoc:
            lines.append(
                "You have no predefined roles, so the roles on this bus are the ones YOU invent. A role's id is simply the "
                "name you give a subagent (e.g. `builder`, `tester`). Open a channel BEFORE spawning the two roles — "
                "`swarm channel open builder tester --both` — and put this in each one's spawn prompt, or it will not know "
                "the bus exists:\n"
                "  > You are `builder`. Other roles can message you. Run `swarm msg inbox --as builder` when you start and before "
                "you finish; ask `tester` a question with `swarm msg ask --as builder tester \"…\"`; answer questions with "
                "`swarm msg reply --as builder <id> \"…\"`; post notices with `swarm msg post --as builder \"…\"` and read them "
                "with `swarm msg board --as builder`."
            )
            lines.append(
                "When to bother: two subagents that must iterate with each other (a builder and a tester, a writer and a fact-checker) "
                "get a channel; subagents that just need to know what the others are doing use the board; everything else reports to you."
            )
        else:
            lines.append(
                "You may open a channel at runtime when two roles need to talk directly while both are working: "
                "`swarm channel open <a> <b> --both` (kinds: consult, delegate, report, broadcast). Only you can. "
                "Roles without a channel route through you."
            )
        text = BUS_PROTOCOL.format(role=LEAD, channels="\n".join(f"- {x}" for x in lines))
        return text.replace(
            "If a send is refused for lack of a channel, do not work around it: put the question in what you return to whoever you report to.",
            "If a role reports that a send was refused for lack of a channel, either open the channel or relay the question yourself.",
        )
    if not mine:
        return ""
    lines = []
    for a, b, k, n in mine:
        if a == role_id:
            what = {"consult": "you may ask questions (it answers; it does not act for you)", "delegate": "you may hand it tasks", "report": "you report to it", "broadcast": "you may broadcast to it"}.get(k, k)
            lines.append(f"→ **{b}**: {what}{' — ' + n if n and n not in ('may consult', 'reports to') else ''}")
        else:
            what = {"consult": "may ask you questions — answer them", "delegate": "may hand you tasks", "report": "reports to you", "broadcast": "broadcasts to you"}.get(k, k)
            lines.append(f"← **{a}**: {what}")
    return BUS_PROTOCOL.format(role=role_id, channels="Your channels:\n" + "\n".join(f"- {x}" for x in lines))


def _comms_for(pb: Playbook, role: Role) -> list[str]:
    from swarm.agents_lib import describe_for_channel, resolve_ref  # noqa: PLC0415

    lines: list[str] = []
    if role.reports_to:
        lines.append(f"You report to **{role.reports_to}**: return your results to them; do not act on your own beyond your brief.")
    dl = delegates_for(pb, role.id)
    if dl:
        lines.append("You may delegate to: " + ", ".join(f"**{r.id}**" for r in dl) + ".")
    internal_consult = [x for x in role.may_consult if not (pb.role(x) and pb.role(x).external)]  # type: ignore[union-attr]
    if internal_consult:
        lines.append(
            "You may consult: " + ", ".join(f"**{x}**" for x in internal_consult)
            + " — directly, over the message bus (see *Messaging other roles*). If they are not running, the question waits in their inbox; "
            "if you cannot wait, put it in what you return to whoever you report to."
        )
    for ext, kind in external_reach(pb, role.id):
        agent = resolve_ref(ext.ref or "")
        if agent is not None:
            lines.append(describe_for_channel(agent, kind))
        else:
            lines.append(f"External agent **{ext.id}** is declared but missing from the agent library — tell whoever you report to.")
    team = next((t for t in pb.teams if role.id in t.members), None)
    if team:
        lines.append(f"You are a member of team **{team.label or team.id}** (lead: {team.lead}).")
    return lines


def roster_text(pb: Playbook, owner_id: str, board_hint: bool = True) -> str:
    """The 'your team' section for the session that owns a step."""
    dl = delegates_for(pb, owner_id)
    ext = external_reach(pb, owner_id)
    out: list[str] = []
    if not dl and not ext:
        board_note = (
            " Tell every subagent you spawn its role name and that the run has a notice board: it should run "
            "`swarm msg board --as <its-role>` when it starts and `swarm msg post --as <its-role> \"…\"` for anything "
            "the others should know. That is how parallel subagents avoid colliding without you relaying everything."
            if pb.shared_board else ""
        )
        return (
            "## Your team\nYou have no predefined roles to delegate to. Staff the work yourself: if your "
            "environment lets you spawn subagents, invent the roles you need and brief them well; "
            f"otherwise do the work directly.{board_note}\n"
        )
    if dl:
        out.append("## Your team (spawn a role as a subagent with subagent_type set to its id)")
        for r in dl:
            out.append(f"- **{r.id}**" + (f" — {r.label}" if r.label and r.label != r.id else "") + (f": {r.description}" if r.description else ""))
    else:
        out.append("## Your team\nNo internal roles to spawn — do the work yourself, using the external agents below where they know more than you.")
    if ext:
        out.append("\n## External agents you may reach (they live elsewhere, with their own memory)")
        for r, kind in ext:
            out.append(f"- **{r.id}**" + (f" — {r.label}" if r.label and r.label != r.id else "") + (f": {r.description}" if r.description else "") + f" · {kind}: `swarm ask {r.id} \"…\"`" + (f" / `swarm tell {r.id} \"…\"`" if kind == "delegate" else " (answers only)"))
    if pb.teams:
        out.append("\nTeams:")
        for t in pb.teams:
            out.append(f"- **{t.id}**" + (f" ({t.label})" if t.label else "") + f": lead {t.lead}; members {', '.join(t.members) or '—'}" + (f" — {t.purpose}" if t.purpose else ""))
    out.append(
        "\nCommunication: roles report back to you. Roles with a channel between them talk directly over the message bus; "
        "for the rest, you route (spawn the other role, or ask the external agent, and pass the answer back) — or open a "
        "channel. Check your own inbox (`swarm msg inbox --as lead`) whenever a role finishes. You are responsible for keeping "
        "every role on its brief and for verifying what it returns before you build on it."
    )
    if board_hint:
        out.append("Every delegation you make appears on the run's task board automatically.")
    return "\n".join(out) + "\n"


def rules_text(pb: Playbook) -> str:
    if not pb.rules:
        return ""
    return "## Ground rules (apply to you and to everyone you delegate to)\n" + "\n".join(f"- {r}" for r in pb.rules) + "\n"


def steps_overview(pb: Playbook, current: int | None) -> str:
    out = ["## The process"]
    for i, s in enumerate(pb.steps, 1):
        marker = "▶" if current == i else ("✓" if current is not None and i < current else "·")
        who = f" — {s.assign}" if s.assign.strip() else ""
        session = f" (session run by {s.owner})" if s.owner != LEAD else ""
        out.append(f"{marker} {i}. **{s.title}**{who}{session}")
    return "\n".join(out) + "\n"


def _assign_text(pb: Playbook, s: Step) -> str:
    """How the session owner should staff the step's core work."""
    if not s.assign.strip():
        return ""
    hint = s.assign.strip()
    if s.owner != LEAD:
        return f"\n**Assigned to you** — this step's core work is meant for *{hint}*; that is you. Run it with your team."
    # Find the team member the hint resolved to, if any, among the lead's delegates.
    from swarm.org import _slug  # noqa: PLC0415

    target = None
    for r in delegates_for(pb, LEAD):
        if r.id == _slug(hint) or _slug(r.label or "") == _slug(hint):
            target = r
            break
    if target is None:
        words = [w for w in _slug(hint).split("_") if len(w) > 2]
        for r in delegates_for(pb, LEAD):
            hay = _slug(" ".join([r.id, r.label or "", r.description or ""]))
            if words and all(w in hay for w in words):
                target = r
                break
    if target is not None:
        return (
            f"\n**Who does the core work:** *{hint}* — on this team that is **{target.id}**"
            + (f" ({target.label})" if target.label and target.label != target.id else "")
            + ". Delegate the substance of this step to them; you direct, verify and integrate."
        )
    return (
        f"\n**Who does the core work:** *{hint}*. Nobody on this team matches that description. Either do it yourself, "
        f"or spawn an ad-hoc subagent briefed as: {hint} — say which you chose in the handoff note."
    )


def step_text(pb: Playbook, index: int) -> str:
    s = pb.steps[index - 1]
    out = [f"## This step — {index}/{len(pb.steps)}: {s.title}", s.instructions.strip() or "(no further instructions — use your judgement)"]
    out.append(_assign_text(pb, s))
    if s.done_when.strip():
        out.append(f"\n**Done when:** {s.done_when.strip()}")
    out.append(
        "\nWhen the step is done, write the handoff note at the path given under *Where to write your outputs*: "
        "what you did, decisions made and why, exactly what the next step needs to know, anything unresolved. "
        + ("The next step runs with fresh context and reads only your note and the earlier ones."
           if pb.fresh_context_per_step else
           "The engine then continues this conversation with the next step — but the note is still the record that other "
           "session owners, the judge, the monitor and any later run read, so keep it complete on its own.")
    )
    return "\n".join(out) + "\n"


def shell_is_swarm_only(pb: Playbook) -> bool:
    """True when this run's shell only runs `swarm …`.

    A subagent runs inside the session that spawned it, so the lead's permission
    allowlist is the whole run's: when a read-only standing agent leads, nobody in
    the run gets a general shell, whatever their own tool list says.
    """
    lead = pb.role(LEAD)
    tools = list(lead.tools) if lead is not None and lead.tools is not None else []
    return any(t.startswith("Bash(swarm") for t in tools) and "Bash" not in tools


SHELL_NOTE = """\
## Your shell
Your shell runs `swarm …` commands and nothing else. Every other command — python, curl, printf,
echo, ls, shell loops, redirection — is refused before it starts. That is deliberate, not a fault,
and retrying it in another form will be refused too.

Use your own tools instead: Read / Glob / Grep to look, Write / Edit to create a file or append to
one, WebSearch / WebFetch to read the web. If something genuinely needs a shell, say so in your note
rather than working around it."""


def role_agent(spec: HarnessSpec, pb: Playbook, role: Role, *, delegates: bool) -> AgentSpec:
    instructions = role.instructions.strip()
    if not instructions and role.id == LEAD:
        instructions = DEFAULT_LEAD_INSTRUCTIONS + ("\n" + pb.lead_instructions.strip() if pb.lead_instructions.strip() else "")
    elif role.id == LEAD and pb.lead_instructions.strip():
        instructions += "\n\n" + pb.lead_instructions.strip()
    tools = list(role.tools) if role.tools is not None else list(spec.defaults.allowed_tools)
    # A role that already allows `swarm` in the shell (read-only agents list
    # "Bash(swarm:*)") must not be widened to unrestricted Bash.
    shell_ok = any(t == "Bash" or t.startswith("Bash(swarm") for t in tools)
    # Scoped to `swarm` only — its own list says so, or the lead's session does.
    lead_swarm_only = shell_is_swarm_only(pb)
    swarm_only = lead_swarm_only or (shell_ok and "Bash" not in tools)

    comms = _comms_for(pb, role)
    board = board_text(pb, role.id)
    bus = bus_text(pb, role.id)
    if (bus or board) and not shell_ok:
        tools.append("Bash(swarm:*)" if lead_swarm_only else "Bash")  # `swarm msg` runs in the shell
        shell_ok = True
    if external_reach(pb, role.id) and not shell_ok:
        tools.append("Bash(swarm:*)" if lead_swarm_only else "Bash")  # `swarm ask` runs in the shell
        shell_ok = True
    # Only a session owner asks the person; members raise it to their lead.
    owns_a_session = role.id == LEAD or pb.team_led_by(role.id) is not None

    body = instructions
    if comms:
        body += "\n\n## Communication\n" + "\n".join(f"- {c}" for c in comms)
    if board:
        body += "\n\n" + board
    if bus:
        body += "\n\n" + bus
    if owns_a_session and shell_ok:
        from swarm.questions import ASK_PROTOCOL  # noqa: PLC0415

        body += "\n\n" + ASK_PROTOCOL
    if swarm_only:
        body += "\n\n" + SHELL_NOTE
    if role.id != LEAD and pb.rules:
        body += "\n\n" + rules_text(pb)
    if delegates and DELEGATE_TOOL not in tools:
        tools.append(DELEGATE_TOOL)
    if not delegates and DELEGATE_TOOL in tools and role.id != LEAD:
        tools.remove(DELEGATE_TOOL)  # subagents cannot spawn subagents anyway
    mcp = None
    settings = None
    permission = None
    if role.ref and role.id == LEAD:
        from swarm.agents_lib import AgentLibrary, resolve_ref  # noqa: PLC0415

        agent = resolve_ref(role.ref)
        if agent is not None:
            mcp = AgentLibrary().mcp_path(agent)
            settings = str(AgentLibrary().dir_for(agent.id) / agent.settings) if agent.settings else None
            permission = agent.permission_mode
    return AgentSpec(
        id=role.id,
        brief=role.brief or "",
        instructions=None if role.brief else body,
        label=role.label,
        description=role.description,
        provider=role.provider,
        model=role.model,
        allowed_tools=tools,
        color=role.color,
        icon=role.icon,
        mcp_config=mcp,
        settings=settings,
        permission_mode=permission,  # type: ignore[arg-type]
    )


def compile_playbook(spec: HarnessSpec) -> None:
    """Fill ``spec.inputs/agents/artifacts/phases`` from ``spec.playbook``. Idempotent."""
    pb = spec.playbook
    assert pb is not None
    ensure_lead(pb)
    resolve_refs(pb)

    if not spec.inputs:
        spec.inputs = [
            InputSpec(name="task", kind="text", label="Task", help="What you want done, in your own words. Paste specs, links, constraints.", required=True),
            InputSpec(name="docs_path", kind="path", label="Reference material (optional)", help="A file or folder the team must read first.", required=False),
        ]

    owners = {s.owner for s in pb.steps} | {LEAD}
    spec.agents = {
        r.id: role_agent(spec, pb, r, delegates=bool(delegates_for(pb, r.id)) and r.id in owners)
        for r in pb.roles
        if not r.external
    }

    artifacts: dict[str, ArtifactSpec] = {}
    phases: list[Any] = []
    verification = f"## Verification (yours to do before you finish)\n{pb.verification.strip()}\n" if pb.verification.strip() else ""

    if pb.steps:
        from swarm.spec import ForeachPhase, UntilPhase  # noqa: PLC0415

        n = len(pb.steps)
        needs_judge = any(s.flow != "once" and (s.only_if.strip() or s.for_each.strip() or s.repeat_until.strip()) for s in pb.steps)
        if needs_judge:
            spec.agents[JUDGE] = judge_agent(spec)
        for i, s in enumerate(pb.steps, 1):
            art_id = f"handoff_{s.id}"
            per_item = s.flow == "for_each"
            per_round = s.flow == "repeat"
            path = f"handoffs/{i:02d}_{s.id}" + ("_{item}" if per_item else "_r{round}" if per_round else "") + ".md"
            artifacts[art_id] = ArtifactSpec(id=art_id, kind="markdown", path=path, summary=True, description=f"Handoff note from step {i}: {s.title}")
            flow_hint = _flow_text(s)
            extra = "\n".join(x for x in (steps_overview(pb, i), step_text(pb, i) + flow_hint, roster_text(pb, s.owner), rules_text(pb) if s.owner == LEAD else "", verification if i == n else "") if x)
            # One conversation per owner unless the process asked for fresh
            # sessions; parallel items cannot share a session, so they run fresh.
            conv = None if pb.fresh_context_per_step or (per_item and s.for_each_concurrency > 1) else s.owner
            step_phase = AgentPhase(
                id=s.id, label=s.title, agent=s.owner, produces=[art_id], timeout_s=s.timeout_s, conversation=conv,
                context=ContextSpec(docs=True, prior_summaries=True, item=per_item, board=True, extra=extra),
            )
            checks = check_phases(s)
            if s.flow == "only_if":
                jid = f"{s.id}_if"
                artifacts[f"flow_{s.id}"] = ArtifactSpec(id=f"flow_{s.id}", kind="json", path=f"flow/{s.id}.json", description=f"Judge's decision for step {i}")
                phases.append(judge_phase(spec, jid, "condition", s, f"flow_{s.id}"))
                step_phase = step_phase.model_copy(update={"when": f"flow.{s.id}.result"})
                phases.append(step_phase)
                phases += [c.model_copy(update={"when": f"flow.{s.id}.result"}) for c in checks]
            elif s.flow == "for_each":
                jid = f"{s.id}_items"
                artifacts[f"flow_{s.id}"] = ArtifactSpec(id=f"flow_{s.id}", kind="json", path=f"flow/{s.id}.json", description=f"Items enumerated for step {i}")
                phases.append(judge_phase(spec, jid, "enumerate", s, f"flow_{s.id}"))
                phases.append(ForeachPhase(
                    id=f"{s.id}_each", label=f"{s.title} — for each", over=f"flow.{s.id}.items", item_id="id",
                    concurrency=s.for_each_concurrency, isolation="none", shared_workspace_ok=True, continue_on_error=True,
                    body=[step_phase, *checks],
                ))
            elif s.flow == "repeat":
                body: list[Any] = [step_phase, *checks]
                if s.repeat_until.strip():
                    artifacts[f"flow_{s.id}"] = ArtifactSpec(id=f"flow_{s.id}", kind="json", path=f"flow/{s.id}.json", description=f"Judge's verdict after each round of step {i}", required=False)
                    body.append(judge_phase(spec, f"{s.id}_check", "verdict", s, f"flow_{s.id}").model_copy(update={"when": f"not flow.{s.id}.decided"}))
                    until = f"flow.{s.id}.done"
                else:
                    until = "false"
                phases.append(UntilPhase(id=f"{s.id}_loop", label=f"{s.title} — repeat", body=body, until=until, max_rounds=max(s.repeat_times, 1) if s.repeat_times else 3, stop_on_no_progress=False))
            else:
                phases.append(step_phase)
                phases += checks
    else:
        # A standing agent talking to the user replies; a team reports.
        talks = pb.role(LEAD) is not None and bool(pb.role(LEAD).ref)
        artifacts["handoff_final"] = ArtifactSpec(
            id="handoff_final", kind="markdown", path="handoffs/final.md", summary=True,
            description=("Your reply to me — what you would say, in your own voice" if talks else "The lead's final account: what was done, how it was verified, what remains"),
        )
        parts = []
        if pb.steps:
            parts.append("## The process (run it in order)")
            for i, s in enumerate(pb.steps, 1):
                parts.append(f"### {i}. {s.title}")
                if s.instructions.strip():
                    parts.append(s.instructions.strip())
                a = _assign_text(pb, s).strip()
                if a:
                    parts.append(a)
                if s.done_when.strip():
                    parts.append(f"*Done when:* {s.done_when.strip()}")
        parts.append(roster_text(pb, LEAD))
        parts.append(rules_text(pb))
        parts.append(verification)
        parts.append(REPLY_NOTE if talks else "When everything is done, write the final handoff at the path given under *Where to write your outputs*: what was asked, what was done (with paths), how you verified it, what is NOT done, open questions for a human.")
        phases.append(AgentPhase(id="run", label="Run", agent=LEAD, produces=["handoff_final"], conversation=LEAD, context=ContextSpec(docs=True, prior_summaries=False, item=False, board=True, extra="\n".join(p for p in parts if p))))

    spec.artifacts = artifacts
    spec.phases = list(phases)


def check_phases(s: Step) -> list[Any]:
    """A step's ``check`` scripts as ONE gate phase (swarm/gate_chain.py runs them in order):
    whichever check fails, the step's owner gets the work back with that check's reason."""
    import sys  # noqa: PLC0415

    from swarm import factory  # noqa: PLC0415
    from swarm.spec import GatePhase  # noqa: PLC0415

    if not s.check:
        return []
    paths = []
    for script in s.check:
        path = Path(script)
        paths.append(str(path if path.is_absolute() else factory.gates_dir() / script))
    chain = Path(__file__).with_name("gate_chain.py")
    label = "Check: " + ", ".join(Path(p).stem.replace("_", " ") for p in paths)
    return [GatePhase(
        id=f"{s.id}_gates", label=label, run=str(chain), args=paths,
        interpreter=[sys.executable], on_fail="retry_previous", max_retries=s.check_retries,
    )]


REPLY_NOTE = (
    "When you are done, write your REPLY at the path given under *Where to write your outputs*. It is shown to me as "
    "your message in our thread, so write it exactly as you would say it to me — your answer, your questions, what you "
    "recorded and why — in your own voice. No report sections (\"what was asked\", \"what was done\", \"how verified\"), "
    "no run ids, no file paths unless I need them. If there is nothing to say, say that in one line."
)


# ---------------------------------------------------------------------------
# Flow control: judges and verdicts
# ---------------------------------------------------------------------------

JUDGE = "flow_judge"

JUDGE_BRIEF = """\
# Flow judge

You decide one thing for the process engine and nothing else. You do not do any of the work.
Read the notes and files you are pointed at; look in the workspace if the question needs it
(read-only). Then write the JSON file named under *Where to write your outputs* — exactly the
shape asked for, nothing else in it — and stop. Be literal about the question; if the evidence
is genuinely missing, say so in `reason` and choose the answer that is safest for the process
(a condition is false, a loop continues, an enumeration is empty).
"""


def judge_agent(spec: HarnessSpec) -> AgentSpec:
    return AgentSpec(
        id=JUDGE, label="Flow judge", description="Evaluates a step's prose condition or enumerates its items; does no work.",
        instructions=JUDGE_BRIEF, model=(spec.defaults.judge_model or None), allowed_tools=["Read", "Glob", "Grep"], icon="⚖️", color="#6b7480",
    )


def judge_phase(spec: HarnessSpec, phase_id: str, kind: str, s: Step, art_id: str) -> AgentPhase:
    if kind == "condition":
        q = (
            f"## The question\nStep **{s.title}** runs only if this is true:\n\n> {s.only_if.strip()}\n\n"
            'Write `{"result": true|false, "reason": "<one or two sentences citing what you read>"}`.'
        )
    elif kind == "enumerate":
        q = (
            f"## The question\nStep **{s.title}** runs once per item. Enumerate:\n\n> {s.for_each.strip()}\n\n"
            'Write `{"items": [{"id": "<short id, unique, [a-z0-9_-]>", "title": "<name>", ...any fields the step will need, e.g. "path"}, ...], "reason": "<how you found them>"}`. '
            "Order them sensibly. An empty list is a valid answer when there is nothing."
        )
    else:
        q = (
            f"## The question\nStep **{s.title}** repeats until this is true:\n\n> {s.repeat_until.strip()}\n\n"
            "Judge it against the most recent round's note (the latest handoff for that step) and the state of the workspace. "
            'Write `{"done": true|false, "reason": "<one or two sentences>"}` — `done: true` stops the loop.'
        )
    return AgentPhase(
        id=phase_id, label=f"⚖ {s.title}", agent=JUDGE, produces=[art_id], timeout_s=900,
        context=ContextSpec(docs=True, prior_summaries=True, item=False, board=False, extra=q),
    )


def _flow_text(s: Step) -> str:
    if s.flow == "repeat":
        cap = f"at most {s.repeat_times} rounds" if s.repeat_times else "at most 3 rounds"
        if s.repeat_until.strip():
            return (
                f"\n**This step repeats** (round {{round}}, {cap}) until: *{s.repeat_until.strip()}*. Earlier rounds' notes are in the prior summaries — continue from them, do not start over. "
                "If you can tell yourself whether the loop should stop, end your note with a line `VERDICT: done` or `VERDICT: again — <why>`; "
                "otherwise a judge decides from your note.\n"
            )
        return f"\n**This step repeats** exactly {max(s.repeat_times, 1)} times (this is round {{round}}). Earlier rounds' notes are in the prior summaries — continue from them.\n"
    if s.flow == "for_each":
        return f"\n**This step runs once per item** — *{s.for_each.strip()}*. Your item is under *THIS work item*. Do that item only; other items run in their own sessions{' in parallel' if s.for_each_concurrency > 1 else ''}.\n"
    if s.flow == "only_if":
        return f"\n**This step was run because** the judge found: *{s.only_if.strip()}*.\n"
    return ""


VERDICT_RE = __import__("re").compile(r"^\s*VERDICT:\s*(done|again)\b(.*)$", __import__("re").IGNORECASE | __import__("re").MULTILINE)


def verdict_in(note: str) -> tuple[bool, str] | None:
    """(done, reason) if the note carries an owner's verdict line, else None."""
    m = VERDICT_RE.search(note or "")
    if not m:
        return None
    return m.group(1).lower() == "done", m.group(2).strip(" —-:")


def lead_home(spec: HarnessSpec) -> str | None:
    """If the lead is a shared agent, the harness launches in its home by default."""
    pb = spec.playbook
    if pb is None:
        return None
    lead = pb.role(LEAD)
    return lead.home if lead and lead.ref else None


def run_context_note(inputs: dict[str, Any], run_id: str) -> str:
    """A short note for subagents about the run they are part of — never a payload."""
    lines: list[str] = []
    if inputs.get("conversation_so_far"):
        lines.append("This run is one turn of an ongoing conversation with the person we work for; your lead holds the history and will give you what is relevant.")
    return "\n".join(lines)


def team_manifest(spec: HarnessSpec, owner_id: str, board_events_path: str | None, *, note: str = "", role_notes: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """What a provider materialises as subagent definitions for one session.

    ``role_notes`` carries per-role continuation slices (roles outside any
    sub-team only); members of a sub-team are briefed by their lead instead.
    """
    pb = spec.playbook
    if pb is None:
        return []
    out = []
    for r in delegates_for(pb, owner_id):
        agent = spec.agents.get(r.id)
        body = (agent.instructions if agent and agent.instructions else r.instructions) or f"You are the {r.display}."
        # Materialised subagent briefs are built from AgentSpec.instructions, which
        # already carries the board and bus sections.
        if note:
            body += f"\n\n## About this run\n{note}"
        if role_notes and role_notes.get(r.id):
            body += f"\n\n## Previous run\n{role_notes[r.id]}"
        if board_events_path:
            body += (
                f"\n\n## Task board\nIf you split your work into sub-tasks, append one JSON line per task to `{board_events_path}` "
                '(append only): {"id": "...", "title": "...", "status": "todo|in_progress|done|failed", "owner": "' + r.id + '"}.'
            )
        out.append({
            "id": r.id,
            "description": r.description or r.display,
            "instructions": body,
            "tools": (agent.allowed_tools if agent and agent.allowed_tools is not None else spec.defaults.allowed_tools),
            "model": r.model,
        })
    return out


def consult_spec(agent_id: str, kind: str, *, defaults_provider: str | None = None) -> HarnessSpec:
    """A transient one-session harness: the shared agent, answering or acting.

    Used by ``swarm ask`` / ``swarm tell``. The rules make the mode explicit —
    consult may not change anything; delegate may, within the agent's remit.
    """
    from swarm.agents_lib import consult_rules, resolve_ref  # noqa: PLC0415
    from swarm.spec import Defaults, HarnessSpec, Playbook, Role  # noqa: PLC0415

    agent = resolve_ref(agent_id)
    if agent is None:
        raise KeyError(f"shared agent {agent_id!r} not found in the agent library")
    rules = consult_rules(kind) + list(agent.rules)
    pb = Playbook(
        roles=[Role(id=LEAD, ref=agent.id, reports_to=None)],
        rules=rules,
        fresh_context_per_step=False,
        verification="",
    )
    spec = HarnessSpec(
        id=f"{'ask' if kind == 'consult' else 'tell'}_{agent.id}"[:64],
        name=f"{'Ask' if kind == 'consult' else 'Tell'} {agent.display}",
        description=f"{kind} session of shared agent {agent.id}",
        defaults=Defaults(provider=agent.provider or defaults_provider or "", model=agent.model or ""),
        playbook=pb,
    )
    return spec
