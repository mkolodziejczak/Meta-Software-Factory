# Swarm Studio

A simple management studio for teams of AI agents, for any kind of work: research, planning,
writing, operations or code. You describe the work the way you would describe it to a person; a
lead agent organises it; you watch every message, task and dollar. The agents run on the
coding-agent CLIs you already use: Claude Code (the default), Codex CLI, Pi and GitHub Copilot
CLI, or any other CLI you declare in a small YAML file. Despite the name, they are
general-purpose agents that can read, write, search the web and use tools on your machine.

The whole thing is built on three ideas: a **Task**, a **Team** and a **Process**.

- The **task** is what you want done.
- The **team** is who does it: a lead and the roles it can bring in.
- The **process** is how it is done, when you care about the order of the work.

A run is simply *team × process × task*. Leave the process out and the lead decides how to work.
Leave the team out and a solo lead invents the roles it needs.

---

## Contents

1. [Three ways to run a swarm](#three-ways-to-run-a-swarm)
2. [Two kinds of agents](#two-kinds-of-agents)
3. [Watching a run](#watching-a-run)
4. [Threads and recipes](#threads-and-recipes)
5. [When an agent needs you](#when-an-agent-needs-you)
6. [Work that outlives a run](#work-that-outlives-a-run)
7. [Agents that work on a schedule](#agents-that-work-on-a-schedule)
8. [How Swarm Studio is different](#how-swarm-studio-is-different)
9. [Quick start](#quick-start)
10. [Reference](#reference)

---

## Three ways to run a swarm

Each mode adds one layer of structure to the one before it. Most work starts in mode 1.

### 1. A lead alone

You give a task to a single **lead agent**. It splits the work into parts, spawns subagents when
it needs them, checks what they bring back and reports to you.

Strictly speaking this is not a swarm of independent agents. It is one lead session that hands
work to subagents through the coding agent's own subagent mechanism, which is what you can run
on your own machine today. In practice it behaves like a small team.

The whole group shares a **message board** for coordination nobody has to answer ("I'm changing
the auth module, hands off", "the config is in /etc/app"). When the lead decides two agents need
to talk to each other directly, it can open a **communication channel** between them.

### 2. A team you design

You decide the structure:

- the roles, each described in plain language (what it is for, how it should work);
- sub-teams, each with its own lead;
- who reports to whom;
- which communication channels exist;
- whether the shared message board is on or off.

The team editor is an **org chart**. Roles are cards and sub-teams are boxes. Drag a role into a
box to make it a member, draw a line between two roles to open a channel, and click anything to
edit it. A team also carries its ground rules ("how we work") and settings such as which coding
agent and model to use.

### 3. A team (or a solo lead) following a process

Add a **process** when you want the work done in a very particular way. A process is an ordered
list of steps written in prose: a title, instructions, and what "done" means.

The example that ships with the studio: **Test-first (TDD)** and **Implement-first** are the same
six steps in a different order. The same team running a different process works in a different
way; the same process run by a different team is done by different people.

A process belongs to no team, so any team can run it. A step can say *what kind of person* should
do the core work ("a test designer", "a reviewer"). At launch the studio matches that against
the team that is actually running it, and tells you who would do what before you press start.

Steps can also be conditional or repeat, still in prose:

- *only if* "more than 10 issues were found in the review";
- *for each* "document in the reference material";
- *repeat until* "the reviewer passes the build" (with a cap).

A short judge session settles those conditions by reading the notes and the workspace.

By default the lead keeps **one conversation** for the whole process, so it remembers what it saw
and decided in earlier steps. For very long or mechanical processes you can switch to a fresh
session per step that reads the previous steps' notes instead.

### Describe it instead of writing it

You don't have to write any of this yourself. Every editor (team, process, standing agent and
recipe) has a **Set up with Assistant** button that opens the assistant beside it. Say what you want in a sentence ("add a reviewer who checks every
source; the researcher reports to it"), and the studio's coding agent makes the change, reading your
other definitions for reference. It checks the result the way the editor does. You see what would
change before anything does: **Apply** puts the proposal in the editor, and you save as usual. Until
then, the assistant works in a copy of your library, so it cannot touch the real files. A follow-up
message builds on the proposal you haven't applied yet.

---

## Two kinds of agents

### One-use agents

Roles in a team are filled by agents that exist for one task. They are briefed, do their part and
are gone when the run ends.

### Standing agents

Some agents you keep. A **standing agent** has a home folder that is its memory and workspace,
its own brief and tools, and a *remit* (what it may be asked to do).

Example: you have an **assistant** agent you use every day for your calendar. You build a
**trip-planning team** with one-use agents that search for hotels and flights, and you add your
assistant to that team. The planners can now ask the assistant when you are free, what you
prefer and what you have already committed to, and the assistant answers from what it knows.

The repository ships this pair as a working example: the **Trip Planning** team and
`agents/example_assistant`, an assistant for a fictional traveller. Copy it to make your own; your
own agents in `agents/` are gitignored, because their memory is personal.

A standing agent never starts blind. Every session begins with:

- its memory files;
- a journal of its past sessions (what it was asked, what it did, how it went);
- its latest summary;
- any priming instructions you set (for example "check today's calendar first").

Every session ends with the engine writing to that journal, whether or not the agent remembered
to write anything itself.

There are three ways to use a standing agent:

- **give it a task**: it leads its own run in its home;
- **talk to it in a thread**;
- **add it to a team**: the team reaches it through a channel. By default this is a *consult*
  (it answers, never acts). Only if you say so is it a *delegation* (it may act within its remit).

A consult is a real session of the agent in its own home. Its journal records that it answered
for the trip-planning team, so it remembers that work the next time it is asked. Its memory stays
its own: a team that consults it sees the answer, not its files.

---

## Watching a run

When you give a task to a solo lead or a team, it appears under **Runs**. Open a run to see:

- **Overview**: the sessions graph with live states, stats, the task and the latest events.
- **Communication**: every exchange between the agents — delegations and their results, board
  notices, direct messages, channels being opened, consults, handoff notes. You can filter it by
  participant.
- **Board**: a Jira-like board of the run's tasks, grouped by status or by agent. The agents
  manage it themselves. Cards come from process steps, from subagents the lead spawns, and from
  tasks any agent declares.
- **Agents**: each session's tool calls, the exact prompt it received, its cost and duration.
- **Events**, **Cost** and **Artifacts** (every file the run produced, readable in place).

**History** is kept for 30 days (configurable in Settings; pin a run to keep it forever). When a
run has finished you can **continue it with a new task**. The same team picks up where it left off,
with the previous run's context, which is useful when the new task follows on from the last one.
Where the conversation can be resumed it is; otherwise each agent gets a summary of the previous
run fitted to its position (the lead gets the whole picture, a sub-team lead its own part).

Runs survive the server: state is on disk per run, and a stopped run resumes at the step where it
stopped.

---

## Threads and recipes

**Threads** are ordinary chat conversations with your standing agents or your teams. Start a
thread, type, read the reply. Each reply is a real run (you can open it), earlier turns travel
with the thread so the agent continues the conversation, and you can split conversations into
separate threads.

A thread with a team is a conversation with the whole team, not a new run of its work. The lead
answers. It asks a standing agent on the team when your question touches what that agent knows, and
it brings in a role only when the answer needs that role's work. A process attached to the thread
(for example, when you reply to a report in Slack) is background: how the work was done. It is not
run again. To have the team redo or extend the work with its process, use **Continue** on the run.

**Recipes** are shortcuts: a saved configuration you can launch with one click. A recipe says
who (a team, a standing agent, or a solo lead), which process, which folder, and either a fixed
task or a prompt for one. Any launch form has *Save as recipe*. A recipe can also run on a
schedule and send its result to Slack (see [Agents that work on a schedule](#agents-that-work-on-a-schedule)).

---

## When an agent needs you

Some decisions are not the agent's to make: what to offer a customer, how to spend a day, a
credential it cannot see, a step that cannot be undone. Instead of guessing, the agent asks you
and the run waits.

```bash
swarm ask user "Offer the pilot customer a monthly or an annual plan?" \
               --option "monthly" --option "annual" --option "ask them first"
swarm ask user "Re-authorise the Google connector? It expired and I cannot read mail." --kind approval
```

What happens next:

1. **The question reaches you within seconds**: in the **Inbox**, on the run's page, and in Slack
   if you have connected it.
2. **The run pauses.** The agent writes a note on what it has done and what it is waiting for,
   then stops. A paused run costs nothing and gives up its slot, so your other runs carry on.
3. **You answer** from the Inbox, with one click if the agent offered options, or by replying
   in the question's Slack thread. An **approval** offers *approve · reject · revise…* (revise
   sends the work back with your note).
4. **The same agent continues the same conversation** with your answer as its next message. It
   picks up where it stopped instead of starting over.
5. **Unanswered questions expire** after 24 hours (configurable; 0 = wait forever) and the run
   fails with a clear reason. Every decision is kept in the run, so later steps and later runs
   can read it.

A few details:

- **Who may ask:** only the lead and sub-team leads. A team member raises the question with its
  lead, so there is one voice asking and one place to answer.
- **Short waits:** if the agent expects you to be watching, it waits up to two minutes. Answered
  in time, the run never pauses at all.
- **No lost or repeated answers:** an answer that lands just as the agent stops is not lost; the
  engine continues the conversation with it. Each answer is delivered exactly once.
- **Threads:** in a thread the agent simply asks in its reply, and your next message is the answer.
- **Consulted agents:** when an agent consulted by a team needs you, its question moves up to the
  run that consulted it. You get one question, and the answer resumes the agent that will act on it.
- **Cancelling** a paused run closes its questions. **Deleting** a run removes them from the Inbox.

### The Inbox

One place for everything that wants your attention, with a badge in the sidebar:

| | |
|---|---|
| ❓ **Questions** and ✅ **approvals** | answer inline — options as buttons, or free text (Ctrl+Enter sends) |
| ✖ **Failed runs** | the error, with a **resume** button |
| ☀️ **Finished work** | the run's final note, readable in place — the morning briefing without opening anything |
| 📅 **Backlog items that are due** | one line per item when its date comes; closing the item clears it |
| ↻ **Schedules** | a quiet line when a scheduled recipe was skipped or queued instead of run |

Filters are *needs you · unread · all*. Thread turns do not appear there, because you are already
reading the thread. Slack is the push channel; the Inbox is the record.

### Answering from Slack

With two-way Slack set up (below), the studio posts as a Slack bot and listens over Socket Mode,
an outbound connection, so nothing has to reach your machine from the internet. Then:

- **reply in a question's thread** to answer it; for an approval, reply *approve*, *reject* or
  *revise: what to change*;
- **reply under a delivered note** (a briefing, a report) to continue with that agent or team in a
  thread, which starts from the note you are replying to;
- **DM the bot**, or @mention it, to start a thread: begin with the id of an agent or a team
  (`example_assistant: when am I free on Friday?`) or set a default agent in Settings. Agents and
  teams never share an id, so the name always says which one you mean. DM `help` for the list of
  ids; the studio shows each one, with a copy button, on the Teams and Standing agents pages.

The agent's reply comes back in the same Slack thread, and 👀 tells you your message landed.
Only the Slack users you list are listened to, so in a shared workspace nobody else can answer or
approve for you.

---

## Work that outlives a run

### Teams that remember

A standing agent always has a memory. A team can have one too: switch on **Team memory** in the
team editor (*How we work*). The team gets a home, by default `~/SwarmTeams/<team>`, outside the
repository. Its lead (and a sub-team lead running a step) starts with the team's memory files and a
journal of its past runs, and updates the memory before it finishes; the engine journals every run whatever the lead
writes. It is off by default, because a team that works on unrelated things should not carry one
job's notes into the next. A team led by a standing agent uses that agent's memory instead.

### The backlog

Every standing agent, and every team with a memory, has a **backlog**: items with a status, an
owner, blockers and a due date, kept in its home. Each run is shown the open items. It picks up
what the run is for, updates what it touches and adds what it discovers:

```bash
swarm backlog list
swarm backlog add "Export the report as CSV" --detail "asked for on the 3rd"
swarm backlog update b-1a2b3c --status blocked --blocked-by b-4d5e6f --note "needs the API key"
swarm backlog done b-1a2b3c --note "shipped with the parser"
```

The **Backlog** page shows them all, grouped by agent and team. You add items, reassign, drop and
set **due dates** there; agents cannot set a date, they can only suggest one. An item that comes
due raises one line in the Inbox. A scheduled run is told to start from its open items, so a weekly
review works through what is waiting instead of starting from nothing.

---

## Agents that work on a schedule

A recipe with a schedule turns a standing agent (or a team of them) into something that works
while you are away: a morning briefing from your mail and calendar, a weekly review of your
repositories, a scan of the news in your field. The result lands in the Inbox and, if you want,
in Slack.

Agents like these usually should **watch, not act**. A standing agent can be made read-only, and
the restriction is enforced, not just requested. Set `permission_mode: default` and list the tools
it may use, for example:

- reading tools and its own connectors, which can themselves be started read-only;
- a shell that runs nothing but the `swarm` command (`Bash(swarm:*)`);
- file writes, which are then confined to its own home and the run's folder.

The engine starts these sessions with explicit permissions, so a refused command stays refused.

**Schedules** are picked in the recipe editor (*every weekday at 07:30*, *every week on Monday*,
*every month on the 1st*, or raw cron) and read in the studio's timezone, which defaults to your
machine's. The server fires each slot once. Two choices per recipe:

- **if the previous run is still going** (or is waiting for your answer): *skip this one*
  (the default), *run it when that one ends* (at most one waits), or *run both*;
- **if the server was down at the time**: *run it late*, within six hours (the default), or *skip it*.

A skipped or queued firing leaves a line in the Inbox. Any recipe can also be started from a
script or another tool; the editor shows the exact `curl` for `POST /api/recipes/<id>/run`.

**Slack**, one way: paste an incoming-webhook URL in Settings. A recipe set to *deliver to Slack*
posts the final note when the run finishes, so the briefing arrives whether or not the agent
remembers to send it. **Both ways**: add Socket Mode and a bot to the same Slack app, put its app
token, bot token, channel id and your Slack user id in `engine/.env`, and restart. Posts then come
from the bot, and replies work as described in [Answering from Slack](#answering-from-slack).

**Setting up Slack, Google Workspace, GitHub and web search on Copilot CLI and Pi**, step by step
from creating the app or token to checking that it works: [docs/integrations.md](docs/integrations.md).

**Credentials** live in one gitignored file, `engine/.env` (copy `engine/.env.example`). Settings →
Connectors shows what is set; `uv run swarm login <agent>` does the one-time Google sign-in. A
missing connector never breaks a run: the agent says in one line that the source was unavailable.

---

## How Swarm Studio is different

Swarm Studio is one of several open-source control planes for teams of AI agents, alongside
[Paperclip](https://github.com/paperclipai/paperclip) and [Yao](https://github.com/yaoapp/yao).
Systems like these let you set up agents that work together on your behalf, on your own machine,
while you stay in charge of what they do. Where Swarm Studio's concept differs is in how a team and
its work are put together:

- **The process is its own thing, written in prose, and any team can run it.** A process is an
  ordered list of steps; conditions and loops are sentences too. Swap the team and the same
  process is done by different people. Before you start, the studio shows who would do which step.
- **A team runs inside your coding agent.** The lead drives your coding agent's own subagents, so
  the team shares the lead's context and runs as one session, not one process per agent. A
  sub-team gets a session of its own only when a step is assigned to it.
- **Agents talk to each other directly.** You draw channels between roles, there is a shared
  notice board, and the lead can open new channels mid-run. Every exchange shows up in one
  Communication view, rather than as comments on tickets.
- **Standing agents can be lent to a team.** A team can consult an agent that keeps its own
  memory. Answer-only is the default, and it is enforced through the coding agent's permissions,
  not just asked for in a prompt.
- **The engine guarantees continuity.** Every session of a standing agent (or a team with memory)
  is journaled and the next one is primed with it. An answer arrives as the next message in the
  same conversation, exactly once. A stopped run resumes at the step where it stopped.

**Deliberately left out:** tickets as the only way agents communicate, a single fixed pipeline,
and "wake up every few hours and look for work" as the core model.

**Still to come:**

- signed webhook triggers for recipes;
- one-tap approval buttons in Slack;
- multi-tenant machinery: several people, each with their own agents, on one studio.

---

## Quick start

```bash
# engine + server (Python, uv)
cd engine
uv sync --extra dev
uv run pytest -q                  # the engine test suite
uv run swarm serve                # http://127.0.0.1:8710 — serves the built studio

# studio (React + Vite): build once, or `npm run dev` for hot reload on :5173
cd ../studio
npm install && npm run build
```

Open the studio, press **Start a swarm**, describe a task, point it at a folder and press Start.
That is mode 1; everything else is optional structure.

Requirements: Python 3.12+ with [uv](https://docs.astral.sh/uv/), Node 18+, and at least one
coding-agent CLI on your PATH (Claude Code by default; Codex, Pi and Copilot are supported).

---

## Reference

### How agents communicate

| | What it is for | How |
|---|---|---|
| **Delegation** | the lead hands work to a role and gets the result back | the coding agent's subagent mechanism |
| **Message board** | coordination nobody has to answer | `swarm msg post` / `swarm msg board`; on by default for every role |
| **Channels** | a question for a specific role that needs an answer | `swarm msg ask` / `reply` / `inbox` / `wait`; only where a channel exists |

Channels come from the team (drawn on the org chart) or are opened by the lead during a run
(`swarm channel open a b --both`). A sub-team is reached through its lead. A message without a
channel is refused with the reason, so the role goes through the lead instead. The lead can
always reach anyone.

### What the agents are told

There is no hidden plumbing in the prompts. Each session receives, in order:

- its brief;
- the task;
- the reference material;
- the notes from earlier steps;
- its team (who it may bring in, and whom it may reach);
- the process and the current step;
- the ground rules;
- how to use the board and channels;
- how to ask you;
- where to write its handoff note.

The **Agents** tab shows the exact text. Roles are materialised as native subagent definitions
(`.claude/agents/` for Claude Code, `.codex/agents/` for Codex CLI, `.github/agents/` for Copilot
CLI, `.pi/agents/` for Pi) for the session and removed afterwards;
your own agent files are never overwritten.

### Command line

Everything the studio does, headless:

```bash
uv run swarm list                                             # teams, processes, pipelines
uv run swarm run --team software --process tdd --workspace C:\proj --input task="Implement docs/spec.md" --input docs_path=docs
uv run swarm run --team solo --workspace C:\proj --input task="Add a /health endpoint with a test"
uv run swarm resume SOFTWA-1A2B3C4D                           # after a rate-limit exit or a crash
uv run swarm ask  example_assistant "When is Alex free for a week in June?"   # consult: answers only
uv run swarm tell example_assistant "Draft a packing list into drafts/"     # delegate: may act
uv run swarm agents
uv run swarm check teams/research/team.yaml                    # what the editor would report about a file
uv run swarm serve --port 8710
```

Inside a run, agents use the `swarm` command the engine puts on their PATH:

```bash
swarm msg board --as tester                   # read the board
swarm msg post  --as builder "changing src/auth/*, hands off"
swarm msg ask   --as builder tester "is finding #2 blocking?"   # needs a channel; waits for the answer
swarm msg inbox --as tester
swarm msg reply --as tester m-1a2b3c "no, cosmetic"
swarm channel open builder tester --both      # lead only
swarm ask user "Ship it or wait for the review?" --option ship --option wait
swarm backlog list                            # the owner's backlog (standing agents, teams with memory)
swarm backlog add "Follow up on the invoice" --detail "they asked on the 3rd"
```

`--option` can be repeated in any shell; `--options "a|b"` also works in bash (in cmd and
PowerShell `|` is a pipe).

### Providers, billing, resilience

- **Coding agents:** `claude` (Claude Code), `codex` (Codex CLI), `pi`, `copilot`, plus your own
  CLIs declared in `harnesses/providers.yaml` without writing Python. Pick one for the whole studio
  in **Settings → Coding agent** (with its model); unset, the studio uses the one you have
  installed, or Claude Code when there are several. A team, a role or a standing agent can still
  name its own, so one team can mix them. An agent behaves the same on every one of them (its tools,
  its limits, its connectors, its subagents); the few differences that remain are listed in
  [docs/coding-agents.md](docs/coding-agents.md).
- **Billing:** `subscription_only` (on by default) refuses to start when a provider's API-key
  variable is set, so an unattended overnight run can never silently bill per token.
- **Rate limits are a wait, not a failure.** The engine reads the reset time and sleeps, or with
  `on_limit: exit` stops in a resumable state (exit code 75). Transport errors retry with backoff.
- **Concurrency:** up to `SWARM_MAX_RUNS` runs at once (default 4); the rest queue. Paused runs do
  not count.

### Files on disk

```
teams/<id>/team.yaml           roles, sub-teams, channels, rules, layout, defaults
processes/<id>/process.yaml    steps, rules, verification, default team
agents/<id>/agent.yaml         a standing agent: brief, home, remit, tools, connectors; memory/ seed
recipes/<id>.yaml              saved launch configurations
runs/<RUN-ID>/                 state, events, handoff notes, transcripts and exact prompts, board,
                               messages, questions (and log.md of decisions)
runs/swarm.db                  SQLite: runs, events, conversations, questions, inbox
harnesses/                     advanced: hand-wired pipelines
engine/                        Python engine + FastAPI server
studio/                        React studio
```

Everything you author is a small YAML file you can diff, copy and share.

Environment: `SWARM_TEAMS`, `SWARM_PROCESSES`, `SWARM_AGENTS`, `SWARM_RECIPES`, `SWARM_RUNS`,
`SWARM_DB`, `SWARM_MAX_RUNS`, `CLAUDE_CODE_PATH`, `CODEX_PATH`, `PI_PATH`, `COPILOT_PATH`.

### Advanced: hand-wired pipelines

Underneath, team × process becomes an engine spec: sessions, named artifacts, a chain of notes.
The same engine also runs explicit pipelines with deterministic **gates** (scripts whose verdict
can halt or retry a phase), **fan-out** over work lists with git-worktree isolation, bounded
loops, **debate** (several competitors and a judge) and **sub-swarms**. `harnesses/builder` is the
original spec-to-tested-software pipeline wired that way. It runs from the CLI
(`swarm run builder …`); the studio does not expose the graph, because teams and processes cover
what you need without the plumbing.

### Development

```bash
cd engine && uv run pytest -q          # engine, composition, bus, board, questions, schedules, backlog, Slack
cd studio && npx tsc -p tsconfig.json  # type-check
cd studio && npm run dev               # hot reload against a running server
```

Key modules:

- `swarm/org.py`: teams, processes, composition, assignment matching.
- `swarm/playbook.py`: what each session is told.
- `swarm/questions.py`: asking you.
- `swarm/mail.py`: the board and channels.
- `swarm/board.py`: the task board.
- `swarm/backlog.py`: the backlog that outlives a run.
- `swarm/schedule.py`: cron, overlap and missed-run decisions.
- `swarm/slack.py`: Slack both ways (Socket Mode in, the bot out).
- `swarm/runner.py`: execution.
- `swarm/providers/`: the agent CLIs.
- `server/app.py`: the API.
- `studio/src/components/TeamCanvas.tsx`: the org chart.

---

## License

Apache License 2.0. See [LICENSE](LICENSE).
