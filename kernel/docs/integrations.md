# Setting up integrations

Step by step, from nothing to working, for every service Swarm Studio connects to. You only need the
ones you want; the studio runs without any of them.

| You want | Set up | Time |
|---|---|---|
| Briefings and results posted to Slack | [Slack, one way](#1-slack-one-way-posting-to-a-channel) | 5 min |
| To answer questions and reply to agents from Slack | [Slack, two way](#2-slack-two-way-answering-from-slack) (builds on 1) | 10 min |
| Agents that read your Slack | [Slack reading](#3-slack-reading-for-agents) | 5 min |
| Agents that read Gmail, Calendar, Drive, Docs or Sheets | [Google Workspace](#4-google-workspace) | 15 min |
| Agents that read your GitHub issues, pull requests and code | [GitHub](#5-github) | 5 min |
| Web search for agents on Copilot CLI or Pi | [Web search](#6-web-search-for-copilot-cli-and-pi) | 2 min |

Everything you collect goes into **one file, `engine/.env`**. Create it once by copying the example:

```bash
cp engine/.env.example engine/.env      # Windows PowerShell: Copy-Item engine\.env.example engine\.env
```

It is gitignored: tokens never end up in the repository. **Restart the server after every change to
it.** Then open **Settings → Connectors** in the studio: each variable shows as set or missing, with
the agents that use it.

---

## 1. Slack, one way: posting to a channel

The studio posts to Slack through an *incoming webhook*: a private URL that drops messages into one
channel. Recipes set to *deliver to Slack* post their final note there, and agents can post with
`swarm notify`. A webhook cannot read anything, so this is the safe minimum. (Once two-way Slack is
set up, below, all of this comes from the bot instead, and the webhook is only the fallback.)

1. Go to <https://api.slack.com/apps> and sign in to your workspace.
2. **Create New App → From scratch.** Name it (for example *Swarm Studio*), pick your workspace,
   **Create App**.
3. In the left menu, **Incoming Webhooks** → switch **Activate Incoming Webhooks** on.
4. At the bottom, **Add New Webhook to Workspace** → pick the channel the studio should post to →
   **Allow**.
5. Copy the webhook URL (`https://hooks.slack.com/services/…`) and put it in `engine/.env`:

   ```
   SWARM_SLACK_WEBHOOK=https://hooks.slack.com/services/…
   ```

   (Or paste it in **Settings → Notifications and schedules** in the studio; that one wins if both are set.)
6. Restart the server. To check it: **Settings → Notifications and schedules → send a test message**,
   or run a recipe set to *deliver to Slack*.

## 2. Slack, two way: answering from Slack

With this, the studio posts as a **bot** and listens to replies over **Socket Mode**, a connection
your machine opens to Slack. Nothing has to reach your machine from the internet: no public URL, no
port forwarding. You can then answer an agent's question in its thread, approve or reject, reply under
a briefing to continue with that agent, or DM the bot.

Use the **same app** as in step 1; you are adding to it, not starting over.

You will collect four values, from four places: two tokens from the app's settings pages and two
IDs from Slack itself.

| Value | Looks like | Comes from |
|---|---|---|
| App-level token | `xapp-…` | step 2, Socket Mode |
| Bot token | `xoxb-…` | step 6, after the bot has scopes and the app is (re)installed; it does not exist before |
| Channel ID | `C…` (or your `U…` for DMs) | step 8, in Slack |
| Your member ID | `U…` | step 9, in Slack |

1. Open your app at <https://api.slack.com/apps>.
2. **Socket Mode** (left menu) → switch **Enable Socket Mode** on. Slack asks you to create an
   *app-level token*: name it (for example *socket*), add the scope **`connections:write`**,
   **Generate**. Copy the token, which starts with `xapp-`. (You can find it again later under
   **Basic Information → App-Level Tokens**.)
3. **OAuth & Permissions** → **Scopes** → **Bot Token Scopes** → **Add an OAuth Scope**, and add each of:
   - `chat:write`: post messages as the bot
   - `reactions:write`: the 👀 that tells you your reply landed
   - `channels:history`: read replies in public channels
   - `groups:history`: read replies in private channels
   - `im:history`: read your DMs to the bot
   - `app_mentions:read`: notice when you @mention the bot
4. **Event Subscriptions** → switch **Enable Events** on. Under **Subscribe to bot events** →
   **Add Bot User Event**, add `message.channels`, `message.groups`, `message.im` and
   `app_mention`. **Save Changes**. (With Socket Mode on, no Request URL is needed.)
5. **App Home** → under **Show Tabs**, turn on **Messages Tab** and tick **Allow users to send Slash
   commands and messages from the messages tab**. Without this you cannot DM the bot.
6. **Install App** → **Install to Workspace** (or **Reinstall to Workspace**: Slack asks for this
   whenever scopes change) → **Allow**. Copy the **Bot User OAuth Token**, which starts with `xoxb-`.
   An existing webhook keeps working after a reinstall.
7. In Slack, open the channel the studio should post to and type `/invite @<your app's name>`.
   (For a private channel this step is required; the bot cannot see it otherwise.)
8. Get the **channel ID**: click the channel name at the top → the ID (`C…`) is at the bottom of the
   **About** tab. This is where the bot posts questions, approvals and delivered notes; you answer
   in their threads. To get them as private DMs from the bot instead, use your member ID (`U…`,
   step 9) here too, and skip the `/invite`.
9. Get **your member ID**: click your profile picture → **Profile** → **⋮** → **Copy member ID**
   (`U…`). Only the people listed here are listened to, so in a shared workspace nobody else can
   answer or approve for you. Several IDs are comma-separated.
10. Put all four in `engine/.env`:

    ```
    SLACK_APP_TOKEN=xapp-…
    SLACK_BOT_TOKEN=xoxb-…
    SLACK_CHANNEL=C…
    SLACK_ALLOWED_USERS=U…
    ```

11. Restart the server. From now on everything the studio sends to Slack comes from the bot, to
    `SLACK_CHANNEL`: questions, delivered reports, and agents' `swarm notify` alerts. You can reply
    under any of them: under a report or an alert to ask its agent a follow-up. To check it: start a run that asks you something. The question appears in
    the channel; reply in its thread, and the run carries on. A DM to the bot that starts with an
    agent's or a team's id (`example_assistant: what is on my calendar today?`) starts a conversation
    with that agent or team; pick a default agent in **Settings → Notifications and schedules** to
    skip the id. DM `help` to get the list of ids; the studio shows each one, with a copy button,
    under its name on the Teams and Standing agents pages.

Listening stays off until `SLACK_ALLOWED_USERS` is set.

## 3. Slack reading, for agents

Separate from the studio's own Slack: this lets a *standing agent* read channels and DMs (for a
morning briefing, say) through a Slack MCP server. It reads **as you**, so it sees what you see;
keep it out of agents that do not need it.

1. Open your app (or create one, as in step 1) → **OAuth & Permissions** → **Scopes** → **User Token
   Scopes** (not Bot Token Scopes) → add `channels:history`, `channels:read`, `groups:history`,
   `groups:read`, `im:history`, `mpim:history`, `users:read` and `search:read`.
2. **Install App** → **Reinstall to Workspace** → **Allow**. Copy the **User OAuth Token** (`xoxp-…`).
3. In `engine/.env`:

   ```
   SLACK_MCP_XOXP_TOKEN=xoxp-…
   ```

4. Give an agent the connector: see [Giving an agent a connector](#giving-an-agent-a-connector),
   using this server:

   ```json
   "slack": {
     "command": "npx",
     "args": ["-y", "slack-mcp-server@latest", "--transport", "stdio"],
     "env": { "SLACK_MCP_XOXP_TOKEN": "${SLACK_MCP_XOXP_TOKEN}" }
   }
   ```

   and add `mcp__slack` to the agent's `tools`. Needs Node.js (`npx`).

## 4. Google Workspace

Agents read Gmail, Calendar, Drive, Docs and Sheets through the
[workspace-mcp](https://github.com/taylorwilsdon/google_workspace_mcp) server. You create your own
Google OAuth client, so the access is between you and Google; nobody else's app is involved.

1. Go to <https://console.cloud.google.com/> and create a project (top bar → project picker → **New
   Project**), for example *swarm-studio*. Make sure it is selected.
2. **APIs & Services → Library**. Search for and **Enable** each API you want: *Gmail API*,
   *Google Calendar API*, *Google Drive API*, *Google Docs API*, *Google Sheets API*.
3. **APIs & Services → OAuth consent screen** (shown as *Google Auth Platform* in newer consoles) →
   **Get started**. App name: anything (for example *Swarm Studio*); support email: yours.
   Audience: **External**. Contact email: yours. Agree and **Create**.
4. Under **Audience** → **Test users** → **Add users** → add the Google account the agents will
   read. (While the app is in *Testing*, only test users can sign in, which is what you want.)
5. **APIs & Services → Credentials → Create credentials → OAuth client ID**. Application type:
   **Web application**. Under **Authorized redirect URIs** → **Add URI** →
   `http://localhost:8000/oauth2callback`. **Create**, and copy the **Client ID** and **Client
   secret**.
6. In `engine/.env`:

   ```
   GOOGLE_OAUTH_CLIENT_ID=….apps.googleusercontent.com
   GOOGLE_OAUTH_CLIENT_SECRET=…
   USER_GOOGLE_EMAIL=you@gmail.com
   ```

7. Give an agent the connector (see [below](#giving-an-agent-a-connector)), with the tools it
   should have and `--read-only`:

   ```json
   "google_workspace": {
     "command": "uvx",
     "args": ["workspace-mcp", "--single-user", "--tools", "gmail", "calendar", "drive", "--read-only"],
     "env": {
       "GOOGLE_OAUTH_CLIENT_ID": "${GOOGLE_OAUTH_CLIENT_ID}",
       "GOOGLE_OAUTH_CLIENT_SECRET": "${GOOGLE_OAUTH_CLIENT_SECRET}",
       "USER_GOOGLE_EMAIL": "${USER_GOOGLE_EMAIL}"
     }
   }
   ```

   and add `mcp__google_workspace` to the agent's `tools`. Needs `uv` (`uvx`).
8. Sign in once per agent:

   ```bash
   cd engine && uv run swarm login <agent-id>
   ```

   This opens Claude Code with the agent's connectors. Ask it to use one ("list my calendar for
   today"); the first time it prints a Google link. Open it, choose the test-user account, allow
   access (Google warns that the app is unverified: it is your own app, so **Continue**). When the
   tool answers, type `/exit`.

While the app's publishing status is *Testing*, Google expires the sign-in after **7 days**, and
the agent then says it could not reach Google. Run `swarm login <agent-id>` again, or, for a
sign-in that lasts, **Audience → Publish app** (for your own account no review is needed, though
Google still shows the unverified-app warning once).

## 5. GitHub

Agents read issues, pull requests and code through GitHub's hosted MCP server, with a **read-only,
fine-grained** token.

1. GitHub → your picture → **Settings → Developer settings → Personal access tokens →
   Fine-grained tokens → Generate new token**.
2. Name it, set an expiry, and pick the **Resource owner** (you, or an organization you belong to).
3. **Repository access**: *Only select repositories* (recommended) or *All repositories*.
4. **Permissions → Repository permissions**, each **Read-only**: *Contents*, *Issues*, *Pull
   requests* (*Metadata* is added automatically). Add others only if an agent needs them.
5. **Generate token** and copy it (`github_pat_…`). In `engine/.env`:

   ```
   GITHUB_PERSONAL_ACCESS_TOKEN=github_pat_…
   ```

6. Give an agent the connector (see [below](#giving-an-agent-a-connector)):

   ```json
   "github": {
     "type": "http",
     "url": "https://api.githubcopilot.com/mcp/",
     "headers": {
       "Authorization": "Bearer ${GITHUB_PERSONAL_ACCESS_TOKEN}",
       "X-MCP-Readonly": "true"
     }
   }
   ```

   and add `mcp__github` to the agent's `tools`. Check it with `uv run swarm login <agent-id>`
   ("list the repositories you can see").

## 6. Web search for Copilot CLI and Pi

Claude Code and Codex search the web on their own; Copilot CLI and Pi cannot. To give agents with
`WebSearch` a search tool there too:

1. Get a key: [Brave Search API](https://brave.com/search/api/) (has a free tier) or
   [Tavily](https://tavily.com).
2. In `engine/.env`:

   ```
   SWARM_WEB_SEARCH_KEY=…
   SWARM_WEB_SEARCH_PROVIDER=brave        # or tavily
   ```

3. Restart the server. Without a key, a run of such an agent on Copilot CLI or Pi starts with a
   warning that it has no web search.

---

## Giving an agent a connector

Connectors belong to **standing agents** (`agents/<id>/`). Two files:

1. **`agents/<id>/mcp.json`** lists the MCP servers. Credentials are never written here, only
   referenced as `${VARIABLE}`, which is filled in from `engine/.env` when the agent runs:

   ```json
   {
     "mcpServers": {
       "google_workspace": { "…": "the block from the section above" },
       "github": { "…": "the block from the section above" }
     }
   }
   ```

2. **`agents/<id>/agent.yaml`** points at it and allows the tools:

   ```yaml
   mcp_config: mcp.json
   tools: [Read, Glob, Grep, Write, Edit, "Bash(swarm:*)", mcp__google_workspace, mcp__github]
   ```

   `mcp__<name>` allows every tool of the server named `<name>` in `mcp.json`;
   `mcp__<name>__<tool>` allows a single one.

A connector that is missing or broken never breaks a run: the agent says in one line that the
source was unavailable and carries on.

**The same on every coding agent.** Claude Code, Codex CLI, Copilot CLI and Pi all get the agent's
connectors, under the same rules:

- only the servers its tools allow are started, and only the allowed tools can be called;
- the coding agent's own MCP servers (its user config, built-in ones such as Copilot's GitHub
  server or Codex's apps) are kept out of the agent's session;
- the session receives exactly the variables its `mcp.json` references, whatever their names,
  so a server of your own needs nothing more than its `${VARIABLE}` in `engine/.env`.

A coding agent that cannot give a session its connectors refuses to start it, rather than run
the agent without them.

## When something does not work

| Symptom | Likely cause |
|---|---|
| Settings → Connectors shows a variable as missing | Not in `engine/.env`, a typo in its name, or the server was not restarted |
| Nothing arrives in Slack | Webhook URL wrong or revoked: generate a new one (step 1.4) |
| Questions arrive but replies do nothing | `SLACK_ALLOWED_USERS` not set or a different ID; the bot not invited to the channel; an event subscription missing; app not reinstalled after adding scopes |
| No 👀 on your reply | `reactions:write` missing, or the app not reinstalled after adding it |
| You cannot DM the bot | App Home → Messages Tab not enabled (step 2.5) |
| `not_in_channel` in the server log | `/invite` the bot to the channel |
| Google worked, then stopped after a week | The 7-day sign-in limit of an app in Testing: `swarm login` again, or publish the app |
| Google says `redirect_uri_mismatch` | The redirect URI must be exactly `http://localhost:8000/oauth2callback` |
| GitHub tools answer 401 or 403 | Token expired, or the repository is not in the token's access list |
