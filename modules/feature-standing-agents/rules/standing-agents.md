# Standing agents

A standing agent is an agent the factory keeps: it has a home folder that is its memory, a
journal of its past sessions and a remit (what it may be asked to do). Teams reach it in two ways.

| | What it does | How |
|---|---|---|
| **Consult** | it answers from what it knows; it changes nothing | `swarm ask <agent-id> "question"` |
| **Delegate** | it may act, but only within its remit | `swarm tell <agent-id> "task"` |

The team's channels decide which one a role may use. A consult is the default; delegate only
where the team's org chart says so.

## When to consult

- Before deciding something a standing agent knows better than the run does: conventions it
  has recorded, earlier decisions and why they were made, what was tried before and failed.
- When the task names it ("check with the release agent first").
- Not for things the workspace itself answers. Read the code first; consult for what is not
  in it.

## How to ask

- One question per call, self-contained: the agent does not see your run, your board or your
  files. Name the workspace, the component and what you already know.
- Ask for facts and recommendations, not for permission. Decisions that belong to the person
  go to `swarm ask user`, never to a standing agent.
- Say what you will do with the answer, so it can warn you if that is a mistake.

## What to do with the answer

- An answer is evidence, not an instruction. Check it against the workspace when you can and
  say in your report where an answer came from.
- If it contradicts what you see in the code, the code wins; mention the conflict in your
  handoff so the agent's memory can be corrected.
- Do not copy a standing agent's memory into the run; quote only what you used.

## Delegation

- Delegate only work inside the agent's remit, and only when your role may delegate to it.
- Give it a clear outcome and a place to write its result; check the result as you would a
  teammate's.
- Never delegate a step the process assigns to a role of your own team.
