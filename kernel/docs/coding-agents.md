# Coding agents

Swarm Studio runs its agents on the coding-agent CLI you choose: **Claude Code**, **Codex CLI**,
**GitHub Copilot CLI** or **Pi** (or one of your own, declared in `harnesses/providers.yaml`). Pick
one for the whole studio in **Settings → Coding agent**; a team, a role or a standing agent can
name another.

An agent should behave the same whichever CLI runs it. Where a CLI lacks something, Swarm Studio
supplies it; where it has more than the agent was given, Swarm Studio takes it away.

## The same on every coding agent

| | How it is held |
|---|---|
| **Only the agent's tools** | Its tool list is passed to the CLI; tools the CLI adds of its own (image generation, goals, a browser, SQL, skills, workflows…) are switched off. |
| **A read-only agent's shell runs only `swarm …`** | Claude Code and Copilot hold the shell to the allowed commands themselves. On Codex the CLI's shell is turned off and a restricted shell takes its place. Codex reads files through its shell, so it also gets read, search and file-listing tools of their own. On Pi a guard extension blocks every other command. Nothing chained, piped or redirected gets through. |
| **Writes stay in the workspace, the agent's home and the run folder** | Claude Code and Copilot by their permissions, Codex by its sandbox, Pi by the guard. The system temp folder is not one of them. |
| **Connectors** | The agent's `mcp.json` servers are handed to each CLI its own way; only the tools the agent is allowed can be called; the CLI's own servers (your user config, built-in ones, your claude.ai connectors) stay out. See [integrations](integrations.md). |
| **Subagents** | Each role of a team becomes the CLI's own kind of subagent, under the same rules as the session. Subagent runs appear as cards on the run's board. |
| **Asking you** | The run pauses on a question and the same session resumes with your answer. A session that asks and keeps working is stopped by the engine and resumed later, so a question is never missed. |
| **Web** | Fetching a page works everywhere. Searching works everywhere once a search key is set (see below). |
| **Usage limits** | A limit is a wait, not a failure: the engine reads the reset time from the CLI's message and resumes then. |
| **Nothing left running** | Stopping a run, or the studio, stops each agent with everything it started. |

## Web search on Copilot CLI and Pi

Claude Code and Codex search the web themselves; Copilot CLI and Pi cannot. Set
`SWARM_WEB_SEARCH_KEY` (a [Brave Search API](https://brave.com/search/api/) key, or a
[Tavily](https://tavily.com) key with `SWARM_WEB_SEARCH_PROVIDER=tavily`) in `engine/.env`, and an
agent with `WebSearch` gets a search tool on them too. Without a key, such a run starts with a
warning that the agent has no web search.

## What still differs

A few things are the CLI's own and cannot be made the same:

- **Cost.** Claude Code and Pi report dollars, Codex reports tokens, Copilot CLI counts *premium
  requests*; the run shows whichever the CLI gives.
- **Copilot CLI lets a few harmless commands through** a read-only agent's shell rule (`echo`,
  `whoami` and the like). They cannot change anything.
- **Codex has an "ask the user" tool of its own** that cannot be switched off. In a run nobody can
  answer it; agents are told to ask with `swarm ask user`, which can.
- **Codex's Windows sandbox** runs in its `unelevated` mode unless your Codex config names another.
  The `elevated` mode is stronger and needs a one-time administrator setup: see Codex's
  [Windows sandbox](https://learn.chatgpt.com/docs/windows/windows-sandbox.md) page, then set
  `[windows] sandbox = "elevated"` in `~/.codex/config.toml`; Swarm Studio then uses it.
- **Usage-limit messages** are known for Claude Code, Codex and Pi. A failure on another CLI that
  reads like a limit but is not recognised is reported on the run with its exact text, so it can be
  added.
