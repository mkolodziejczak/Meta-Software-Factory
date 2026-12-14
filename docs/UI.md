# The factory and metafactory UI

Two apps, one design system ("Calm line"), one codebase: `kernel/studio`. The server's factory
kind picks the app: a project's **factory app**, or the **metafactory app** (generated from the
`metafactory` module). This is a real tool people use every day: no placeholders, no dead buttons,
no "coming soon".

## Design system (`kernel/studio/src/ds`)

Import everything from `../ds` (or `@kernel/ds` in module UI code).

- **Layout**: `Page` (use `wide` for dashboards), `PageHeader` (title, one-line description,
  primary action right, optional `back` and `meta`), `Section` (title + optional description +
  actions), `Card` (only to group one thing; prefer sections and space), `Divider`.
- **Actions**: `Button` (`primary` = the one main action of a screen; `secondary`; `ghost`;
  `danger`), `IconButton` (always a `label`), `CopyButton`.
- **State**: `Status` (icon + word, never colour alone), `StatusIcon`, `Badge`, `Tag`,
  `Callout`, `EmptyState` (says what to do next), `Loading`, `ErrorNote`, `Spinner`, `useToast()`.
- **Forms**: `Field` (label, hint, error), `Input`, `Textarea`, `Select`, `Toggle`, `Checkbox`,
  `Segmented`, `Tabs`, `Dialog`, `Drawer`.
- **Data**: `Stat` (headline number), `TimeBars` (bars over time, hover tooltip; use
  `axisFormat={moneyAxis}` for money), `RankBars` (ranked labelled bars), `Meter` (value vs limit),
  `PassBar`, `Sparkline`, `Legend`, `Fact`.
- **Work**: `WorkLine` (the signature: a run's steps as stations, gates as diamonds; `compact`
  in lists, `full` on a run page), `WorkLineLegend`.
- **Content**: `Markdown` (reports, knowledge, rules), `DiffView` + `ChangeCount` (code changes),
  `Code`, `CodeBlock`, `Command` (argv as people type it).
- **Format** (`ds/format.ts`): `money`, `moneyAxis`, `tokens`, `spendUnit` (each coding agent in
  its own unit: Claude/Pi dollars, Codex tokens, Copilot premium requests), `duration`, `since`,
  `dateTime`, `clock`, `dayLabel`, `weekday`, `statusMeta`, `plural`, `humanize`.

Tokens (Tailwind classes from `index.css`): `bg-page bg-surface bg-sunk bg-hover`, `border-rule
border-rule-strong`, `text-ink text-ink-2 text-ink-3`, `bg-brand text-on-brand bg-brand-soft
text-brand-ink`, status `pass warn fail run wait` (+ `-soft`), chart `series-1..8`. Radii
`rounded-[var(--radius-sm|md|lg)]`. Light by default; dark via `[data-theme="dark"]`: never
hard-code a colour.

## Rules

1. **Words**: sentence case; plain verbs; name things as a user thinks of them (Work, Workflow,
   Role, Check), not as the engine calls them (harness, playbook, phase). A button says exactly what
   happens ("Start", "Save rule", "Approve"); the toast repeats it ("Started"). Errors say what
   happened and what to do. Empty states invite the next action. No all-caps labels, no labels
   above every heading, no "→" in buttons, no middle-dot strings as decoration.
2. **Structure**: space and headings first; a card only to group one thing; one primary button
   per screen. Left-aligned content, max text width ~76ch.
3. **Status** colours only for state, always with an icon or word. Charts: categorical
   `series-1..` in fixed order, a legend for 2+ series, a hover tooltip on every chart, one axis.
4. **Real data**: every screen reads the API; loading uses `Loading`/`Skeleton`, errors
   `ErrorNote`; mutations invalidate the queries they affect and toast the outcome.
5. **Live**: running things refresh (polling 3–6 s, or the run's WebSocket via `lib/live.ts`).
6. **Accessible**: keyboard reachable, visible focus, labels on icon buttons, no colour-only
   meaning, reduced motion respected (already global).
7. **Agentic parity**: anything a screen does goes through an API an agent can call too.

## APIs

- `lib/v.ts` (`v.*`): the app's own endpoints (`engine/server/views.py`, `/api/v/...`): home,
  work, run (steps, report, questions, cost by role, notes), changes (diff), checks (gate runs with
  output), activity, quality, spend (+budgets), schedules, project (+knowledge docs), workflows,
  factory, rules, privacy, interactive rendering.
- `lib/api.ts` (`api.*`): the engine's general endpoints: launch/cancel/resume/continue/delete
  runs, run events and transcripts, teams/processes/harnesses CRUD, recipes, inbox, questions,
  conversations (threads), assist (editing with the assistant), settings, module settings,
  providers, agents, backlog. Read `engine/server/app.py` for exact shapes.
- `lib/live.ts`: `useRunEvents(runId)` (a run's live events), `useSwarmFeed()` (every event).
- Module APIs: `api.module(id, path, init)` → `/api/m/<id>/...`.

## Module UI seams (`src/modules/types.ts`)

`routes`, `nav` (groups: `app` (the metafactory's own pages), `work`, `insight`, `project`),
`homeCards`, `runTabs`, `runPanels`, `projectSections`, `factorySections`, `workSources`, `shell`.

## Verify like a user

Type-check: `cd kernel/studio && npx tsc -p tsconfig.json`. Never run `npm run build` in
`kernel/studio` (others build in parallel); build privately and look at real screens:

```sh
S=/c/Users/admin/AppData/Local/Temp/claude/s/562804012455/scratchpad/shots
DIST=$(sh $S/devbuild.sh <your-name> [module ids…])           # private build
sh $S/serve.sh <factory_root> <your port> "$DIST" [modules csv] &   # kernel engine, that factory's data
MSYS_NO_PATHCONV=1 node $S/shot.mjs http://127.0.0.1:<port> "$(cygpath -w $S/out-<name>)" light /path /other
sh $S/stop.sh <port>
```

Factories with real data: `…/scratchpad/e2e/notes-project/.factory` (Configure, TDD, Explore
runs), `…/scratchpad/e2e/factories/<profile>/.factory` (fresh), the metafactory app
`Meta-Software-Factory/.metafactory` (kind metafactory). Read every screenshot (light and dark),
fix what looks wrong, and click through flows with Playwright (forms, dialogs, actions) when a
screen changes things.
