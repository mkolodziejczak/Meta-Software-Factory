// Typed client for the Swarm Studio server. One place for every fetch, so the
// pages never hand-build URLs and a route rename is a single edit.

export type PhaseType = "agent" | "gate" | "foreach" | "until" | "debate" | "subharness" | "group";

export interface ContextSpec {
  docs: boolean;
  prior_summaries: boolean;
  artifacts: string[];
  codebase_maps: boolean;
  item: boolean;
  board: boolean;
  extra: string;
}

export interface PhaseBase {
  id: string;
  type: PhaseType;
  label?: string | null;
  description?: string;
  when?: string;
  resumable?: boolean;
  once?: boolean;
  produces: string[];
  tags?: string[];
  // agent
  agent?: string;
  context?: ContextSpec;
  timeout_s?: number | null;
  model?: string | null;
  // gate
  run?: string;
  args?: string[];
  interpreter?: string[];
  on_fail?: "halt" | "continue" | "retry_previous" | "escalate";
  max_retries?: number;
  escalate_to?: string | null;
  cwd?: string;
  // foreach / until / group
  body?: Phase[];
  over?: string;
  item_id?: string;
  concurrency?: number;
  isolation?: "none" | "worktree" | "copy";
  shared_workspace_ok?: boolean;
  join?: Phase | null;
  continue_on_error?: boolean;
  max_items?: number | null;
  until?: string;
  max_rounds?: number;
  stop_on_no_progress?: boolean;
  // debate
  competitors?: number;
  variants?: string[];
  judge_agent?: string | null;
  judge_gate?: Phase | null;
  on_winner?: "promote" | "record";
  // subharness
  harness?: string;
  inputs?: Record<string, string>;
  collect?: Record<string, string>;
}
export type Phase = PhaseBase;

export interface AgentSpec {
  id: string;
  brief: string;
  label?: string | null;
  description?: string;
  provider?: string | null;
  provider_options?: Record<string, unknown>;
  model?: string | null;
  timeout_s?: number | null;
  allowed_tools?: string[] | null;
  disallowed_tools?: string[];
  permission_mode?: string | null;
  mcp_config?: string | null;
  settings?: string | null;
  color?: string | null;
  icon?: string | null;
}

export interface ArtifactSpec {
  id: string;
  kind: "markdown" | "json" | "jsonl" | "text" | "directory";
  path: string;
  description?: string;
  summary?: boolean;
  schema_path?: string | null;
  required?: boolean;
}

export interface InputSpec {
  name: string;
  kind: "string" | "text" | "path" | "path_list" | "int" | "bool" | "choice";
  label?: string | null;
  help?: string | null;
  required?: boolean;
  default?: unknown;
  choices?: string[];
  must_exist?: boolean;
}

export interface SharedAgent {
  id: string;
  label?: string | null;
  description: string;
  home: string;
  instructions: string;
  provider?: string | null;
  model?: string | null;
  tools?: string[] | null;
  permission_mode?: "bypass" | "accept_edits" | "default" | "plan" | null;
  mcp_config?: string | null;
  settings?: string | null;
  rules: string[];
  remit: string;
  prime?: string;
  prime_memory_chars?: number;
  prime_journal_entries?: number;
  color?: string | null;
  icon?: string | null;
  home_exists?: boolean;
  used_by?: string[];
  files?: string[];
}

export interface Role {
  id: string;
  label?: string | null;
  description?: string;
  instructions?: string;
  brief?: string | null;
  ref?: string | null;
  home?: string | null;
  provider?: string | null;
  model?: string | null;
  tools?: string[] | null;
  reports_to?: string | null;
  may_delegate_to?: string[];
  may_consult?: string[];
  color?: string | null;
  icon?: string | null;
}
export interface Team {
  id: string;
  label?: string | null;
  lead: string;
  members: string[];
  purpose?: string;
}
export interface Channel {
  from: string;
  to: string;
  kind: "delegate" | "report" | "consult" | "broadcast";
  note?: string;
}
export interface Step {
  id: string;
  title: string;
  instructions?: string;
  assign?: string; // who should do the core work, in prose — matched to the team at run time
  owner?: string; // resolved by the engine; never authored
  done_when?: string;
  timeout_s?: number | null;
  // flow control, in prose (at most one)
  only_if?: string;
  for_each?: string;
  for_each_concurrency?: number;
  repeat_until?: string;
  repeat_times?: number;
}
export interface Assignment {
  step: string;
  title: string;
  assign: string;
  matched: string | null;
  owner: string;
}
export interface Playbook {
  roles: Role[];
  teams: Team[];
  channels: Channel[];
  steps: Step[];
  rules: string[];
  fresh_context_per_step: boolean;
  verification?: string;
  lead_instructions?: string;
  shared_board?: boolean;
}

export interface TeamSpec {
  id: string;
  name: string;
  description: string;
  icon?: string | null;
  color?: string | null;
  tags: string[];
  roles: Role[];
  teams: Team[];
  channels: Channel[];
  rules: string[];
  lead_instructions: string;
  verification: string;
  shared_board?: boolean;
  memory?: boolean;
  home?: string;
  layout?: { roles?: Record<string, { x: number; y: number }>; teams?: Record<string, { x: number; y: number; w?: number; h?: number }> };
  defaults: HarnessSpec["defaults"];
  billing: HarnessSpec["billing"];
  providers?: Record<string, Record<string, unknown>>;
  // server-added
  problems?: string[];
  mode?: number;
  external_roles?: string[];
  lead_ref?: string | null;
  processes?: string[];
  runs?: number;
}

export interface ProcessSpec {
  id: string;
  name: string;
  description: string;
  icon?: string | null;
  color?: string | null;
  tags: string[];
  steps: Step[];
  rules: string[];
  verification: string;
  memory: "conversation" | "fresh";
  fresh_context_per_step: boolean; // derived from memory by the server
  default_team?: string | null;
  inputs: InputSpec[];
  // server-added
  problems?: string[];
  default_team_name?: string | null;
  runs?: number;
  fit?: Record<string, (string | null)[]>; // team id -> matched role per step
}

export interface HarnessSpec {
  id: string;
  name: string;
  version: number;
  playbook?: Playbook | null;
  description?: string;
  icon?: string | null;
  color?: string | null;
  tags?: string[];
  notes?: string;
  inputs: InputSpec[];
  defaults: {
    provider: string;
    model: string;
    timeout_s: number;
    allowed_tools: string[];
    permission_mode: string;
    on_limit: "wait" | "exit";
    max_retries: number;
    retry_delays_s: number[];
    heartbeat_s: number;
  };
  billing: { subscription_only: boolean; allow_api_key: boolean; max_usd?: number | null; halt_on_budget: boolean };
  providers?: Record<string, Record<string, unknown>>;
  agents: Record<string, AgentSpec>;
  artifacts: Record<string, ArtifactSpec>;
  phases: Phase[];
}

export interface HarnessSummary {
  id: string;
  name: string;
  description: string;
  icon?: string | null;
  color?: string | null;
  tags: string[];
  kind: "playbook" | "pipeline";
  lead_ref?: string | null;
  external_roles?: string[];
  steps: number;
  roles: number;
  phases: number;
  agents: number;
  problems: string[];
  runs: number;
}

export interface HarnessEntry {
  id: string;
  dir: string;
  spec: HarnessSpec;
  problems: string[];
  files: string[];
}

export type RunStatus = "pending" | "running" | "waiting_rate_limit" | "paused" | "completed" | "failed" | "cancelled";
export type PhaseStatus = "pending" | "running" | "passed" | "failed" | "skipped";

export interface PhaseRecord {
  phase_id: string;
  status: PhaseStatus;
  started_at?: string | null;
  finished_at?: string | null;
  item?: string | null;
  round?: number | null;
  attempts: number;
  error?: string | null;
  detail: Record<string, unknown>;
}

export interface RunState {
  paused_on?: string | null;
  run_id: string;
  harness_id: string;
  harness_dir: string;
  workspace: string;
  run_dir: string;
  inputs: Record<string, unknown>;
  parent_run_id?: string | null;
  team_id?: string | null;
  process_id?: string | null;
  title?: string | null;
  continues?: string | null;
  status: RunStatus;
  current_phase?: string | null;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  error?: string | null;
  phases: Record<string, PhaseRecord>;
  artifacts: Record<string, string>;
  vars: Record<string, unknown>;
  doc_paths: string[];
  repos: string[];
  total_cost_usd: number;
  total_premium_requests?: number;
  total_input_tokens: number;
  total_output_tokens: number;
  agent_invocations: number;
  rate_limit_wait_until?: string | null;
  rate_limit_events: number;
}

export interface RunRow {
  run_id: string;
  harness_id: string;
  team_id?: string | null;
  process_id?: string | null;
  title?: string | null;
  parent_run_id?: string | null;
  status: RunStatus;
  workspace: string;
  run_dir: string;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  cost_usd: number;
  error?: string | null;
  inputs: Record<string, unknown>;
  pinned?: number | boolean;
  continues?: string | null;
  live?: boolean;
  queued?: boolean;
  /** A reply in a thread: which one. */
  thread?: { conv_id: string; who: string; title: string | null } | null;
  stats?: RunStats;
  question?: string;
  answer?: string | null;
  kind?: "consult" | "delegate";
}

export interface RunStats {
  agent_sessions: number;
  tool_calls: number;
  subagents: number;
  consults: number;
  rate_limit_waits: number;
  retries: number;
  tasks_total: number;
  tasks_done: number;
  phases_failed: number;
}

export interface RunsSummary {
  total: number;
  by_status: Record<string, number>;
  cost_usd: number;
  avg_duration_s: number | null;
  active: number;
  queued: number;
  max_concurrent: number;
}

export interface StudioSettings {
  default_provider: string;
  default_model: string;
  coding_agent?: { provider: string; model: string; chosen: boolean; installed: string[] };
  retention_days: number;
  keep_failed_days: number | null;
  max_concurrent_runs: number;
  cleanup_enabled: boolean;
  slack_webhook_url: string;
  timezone: string;
  schedules_enabled: boolean;
  path?: string;
  env_file?: string;
  default_chat_agent?: string;
  slack?: { bot: boolean; inbound: boolean; missing: string[]; connected: boolean; last_error: string };
  id_clashes?: string[];
  env_file_exists?: boolean;
  slack_from_env?: boolean;
  connectors?: { name: string; about: string; optional?: boolean; agents: string[]; set: boolean }[];
  effective_max_concurrent?: number;
}

export interface RunDetail {
  state: RunState;
  spec: HarnessSpec | null;
  lead_home?: string | null;
  pinned?: boolean;
  continues?: string | null;
  continued_by?: { run_id: string; title?: string | null; status: RunStatus; created_at: string }[];
  live: boolean;
  queued: boolean;
  children: RunRow[];
  last_seq: number;
  event_counts: Record<string, number>;
}

export interface SwarmEvent {
  id: string;
  ts: string;
  seq: number;
  kind: string;
  run_id: string;
  harness_id: string;
  level: "debug" | "info" | "warn" | "error";
  phase_id?: string | null;
  phase_path: string[];
  round?: number | null;
  item?: string | null;
  agent_id?: string | null;
  agent_session?: string | null;
  parent_run_id?: string | null;
  message: string;
  data: Record<string, any>;
}

export type TaskStatus = "todo" | "in_progress" | "blocked" | "review" | "done" | "failed" | "cancelled";
export interface BoardTask {
  id: string;
  title: string;
  status: TaskStatus;
  source: "foreach" | "subagent" | "declared" | "todo";
  owner?: string | null;
  parent?: string | null;
  phase_id?: string | null;
  item?: string | null;
  round?: number | null;
  detail: string;
  tags: string[];
  created_at: string;
  updated_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  data: Record<string, unknown>;
}
export interface BoardSnapshot {
  run_id: string;
  updated_at: string;
  tasks: BoardTask[];
  counts: Record<string, number>;
}

export interface Turn {
  turn_id: string;
  conv_id: string;
  seq: number;
  role: "user" | "agent";
  text: string | null;
  run_id: string | null;
  status: "pending" | "waiting" | "done" | "failed" | null;
  created_at: string;
  live?: boolean;
}
export interface Conversation {
  conv_id: string;
  who: string; // agent:<id> | team:<id>
  process_id: string | null;
  title: string | null;
  workspace: string | null;
  created_at: string;
  updated_at: string;
  turn_count?: number;
  turns?: Turn[];
}

export type AssistKind = "team" | "process" | "agent" | "recipe";
export interface AssistProposal {
  definition: Record<string, any> | null;
  problems: string[];
  changed: boolean;
}
export interface AssistConversation extends Conversation {
  turns: (Turn & { proposal?: AssistProposal | null })[];
}

export interface RecipeSpec {
  id: string;
  name: string;
  description: string;
  icon?: string | null;
  color?: string | null;
  /** A pipeline instead of a team (runs with its own fixed agents; task optional). */
  harness_id?: string | null;
  team_id?: string | null;
  agent_id?: string | null;
  process_id?: string | null;
  workspace: string;
  task: string;
  task_prompt: string;
  docs_path: string;
  inputs: Record<string, unknown>;
  on_limit?: string | null;
  pinned: boolean;
  schedule?: string;
  schedule_enabled?: boolean;
  on_overlap?: "skip" | "queue" | "run";
  on_missed?: "run_late" | "skip";
  deliver?: "none" | "slack";
  // server-added
  schedule_text?: string;
  next_fire?: string | null;
  who?: string;
  who_name?: string;
  who_icon?: string | null;
  process_name?: string | null;
  runs?: number;
  ready?: boolean;
}

export interface ProviderInfo {
  id: string;
  label: string;
  binary: string;
  builtin: boolean;
  prompt_delivery: string;
  api_key_env: string[];
  suggested_models: string[];
  installed: boolean;
}

export interface SystemInfo {
  claude_version: string | null;
  library_dir: string;
  runs_dir: string;
  scheduler: { max_concurrent: number; active: string[]; queued: string[] };
  api_key_present: boolean;
  inbox?: { unread: number; needs_you: number };
  factory?: FactoryInfo;
}

export interface FactoryModuleInfo {
  id: string;
  title: string;
  version: string;
  category: string;
  summary: string;
  has_engine: boolean;
  settings: Record<string, ModuleSettingSpec>;
  commands: string[];
  error?: string | null;
}

export interface ModuleSettingSpec {
  type: "bool" | "string" | "text" | "int" | "choice";
  default?: unknown;
  label?: string;
  help?: string;
  choices?: string[];
}

export interface FactoryInfo {
  id: string;
  name: string;
  kind: "factory" | "metafactory" | string;
  description: string;
  root: string;
  kernel_version: string;
  features: string[];
  workspaces: { id: string; path: string; shape: string; stack: string[]; abs_path: string; exists: boolean; description?: string }[];
  default_workspace: string | null;
  modules: FactoryModuleInfo[];
  theme: Record<string, unknown>;
}

/** Something an agent needs from you mid-run; answering resumes the run. */
export interface Question {
  id: string;
  run_id: string;
  phase_id?: string | null;
  asked_by?: string | null;
  kind: "question" | "approval";
  text: string;
  options: string[];
  status: "open" | "answered" | "expired" | "cancelled";
  answer?: string | null;
  decision?: string | null;
  asked_at: string;
  answered_at?: string | null;
}

export interface BacklogItem {
  id: string;
  title: string;
  detail: string;
  owner: string;
  status: "todo" | "doing" | "blocked" | "done" | "dropped";
  blocked_by: string[];
  due?: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  last_run?: string | null;
  notes: string[];
  overdue: boolean;
}

export interface Backlog {
  owner: string; // agent:<id> | team:<id>
  name: string;
  icon?: string | null;
  home: string;
  items: BacklogItem[];
  open: number;
  overdue: number;
}

export interface InboxItem {
  key: string;
  kind: "question" | "approval" | "failed" | "delivered" | "schedule" | "due";
  title: string;
  body?: string | null;
  who?: string | null;
  run_id?: string | null;
  created_at: string;
  read_at?: string | null;
  resolved_at?: string | null;
  question?: Question;
}

export interface InboxPayload {
  items: InboxItem[];
  unread: number;
  needs_you: number;
}

export async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, { headers: { "Content-Type": "application/json" }, ...init });
  if (!res.ok) {
    let detail: unknown = await res.text();
    try {
      detail = JSON.parse(detail as string);
    } catch {
      /* plain text */
    }
    const d = detail as { detail?: unknown };
    throw new Error(typeof d?.detail === "string" ? d.detail : JSON.stringify(d?.detail ?? detail));
  }
  const ct = res.headers.get("content-type") || "";
  return (ct.includes("application/json") ? res.json() : res.text()) as Promise<T>;
}

export const api = {
  harnesses: () => req<HarnessSummary[]>("/api/harnesses"),
  harness: (id: string) => req<HarnessEntry>(`/api/harnesses/${id}`),
  createHarness: (body: { id: string; name: string; description?: string; template?: string | null }) =>
    req<HarnessEntry>("/api/harnesses", { method: "POST", body: JSON.stringify(body) }),
  saveHarness: (id: string, spec: HarnessSpec) => req<HarnessEntry>(`/api/harnesses/${id}`, { method: "PUT", body: JSON.stringify(spec) }),
  validateHarness: (id: string, spec: HarnessSpec) =>
    req<{ ok: boolean; problems: string[] }>(`/api/harnesses/${id}/validate`, { method: "POST", body: JSON.stringify(spec) }),
  duplicateHarness: (id: string, new_id: string, new_name?: string) =>
    req<HarnessEntry>(`/api/harnesses/${id}/duplicate`, { method: "POST", body: JSON.stringify({ new_id, new_name }) }),
  deleteHarness: (id: string) => req<unknown>(`/api/harnesses/${id}`, { method: "DELETE" }),
  readFile: (id: string, path: string) => req<string>(`/api/harnesses/${id}/files/${path}`),
  writeFile: (id: string, path: string, content: string) =>
    req<unknown>(`/api/harnesses/${id}/files/${path}`, { method: "PUT", body: JSON.stringify({ content }) }),

  runs: (opts: { limit?: number; harness_id?: string; children?: boolean } = {}) => {
    const q = new URLSearchParams();
    if (opts.limit) q.set("limit", String(opts.limit));
    if (opts.harness_id) q.set("harness_id", opts.harness_id);
    if (opts.children) q.set("children", "true");
    return req<RunRow[]>(`/api/runs?${q}`);
  },
  run: (id: string) => req<RunDetail>(`/api/runs/${id}`),
  launch: (body: { team_id?: string | null; agent_id?: string | null; process_id?: string | null; harness_id?: string; workspace: string; inputs: Record<string, unknown>; on_limit?: string | null; title?: string | null; isolation?: "branch" | "none" | null }) =>
    req<RunDetail>("/api/runs", { method: "POST", body: JSON.stringify(body) }),
  compose: (who: { team_id?: string | null; agent_id?: string | null }, process_id: string | null) =>
    req<{ spec: HarnessSpec | null; problems: string[]; lead_home: string | null; assignments: Assignment[] }>("/api/compose", { method: "POST", body: JSON.stringify({ ...who, process_id }) }),
  runsSummary: () => req<RunsSummary>("/api/runs/summary"),
  pinRun: (id: string, pinned: boolean) => req<unknown>(`/api/runs/${id}/pin?pinned=${pinned}`, { method: "POST" }),
  continueRun: (id: string, task: string, workspace?: string | null) => req<RunDetail>(`/api/runs/${id}/continue`, { method: "POST", body: JSON.stringify({ task, workspace }) }),
  settings: () => req<StudioSettings>("/api/settings"),
  saveSettings: (s: StudioSettings) => req<StudioSettings>("/api/settings", { method: "PUT", body: JSON.stringify(s) }),
  cleanupNow: () => req<{ removed: number; checked?: number }>("/api/settings/cleanup", { method: "POST" }),

  teams: () => req<TeamSpec[]>("/api/teams"),
  team: (id: string) => req<TeamSpec>(`/api/teams/${id}`),
  backlogs: () => req<Backlog[]>("/api/backlog"),
  addBacklogItem: (owner: string, item: { title: string; detail?: string; owner?: string; due?: string | null }) =>
    req<Backlog>(`/api/backlog/${owner}`, { method: "POST", body: JSON.stringify(item) }),
  patchBacklogItem: (owner: string, id: string, patch: Partial<Pick<BacklogItem, "title" | "detail" | "owner" | "status">> & { due?: string; note?: string }) =>
    req<Backlog>(`/api/backlog/${owner}/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  teamMemory: (id: string) =>
    req<{ enabled: boolean; active: boolean; home: string; home_exists: boolean; entries: { run_id: string; ts: string; kind: string; status: string; task: string; summary: string; note_path?: string | null }[]; memory_files: string[]; prime_preview: string | null }>(`/api/teams/${id}/memory`),
  saveTeam: (id: string, t: TeamSpec) => req<TeamSpec>(`/api/teams/${id}`, { method: "PUT", body: JSON.stringify(t) }),
  createTeam: (body: { id: string; name: string; description?: string; template?: string | null; lead_ref?: string | null }) => req<TeamSpec>("/api/teams", { method: "POST", body: JSON.stringify(body) }),
  deleteTeam: (id: string) => req<unknown>(`/api/teams/${id}`, { method: "DELETE" }),
  processes: () => req<ProcessSpec[]>("/api/processes"),
  process: (id: string) => req<ProcessSpec>(`/api/processes/${id}`),
  saveProcess: (id: string, p: ProcessSpec) => req<ProcessSpec>(`/api/processes/${id}`, { method: "PUT", body: JSON.stringify(p) }),
  createProcess: (body: { id: string; name: string; description?: string; template?: string | null }) => req<ProcessSpec>("/api/processes", { method: "POST", body: JSON.stringify(body) }),
  deleteProcess: (id: string) => req<unknown>(`/api/processes/${id}`, { method: "DELETE" }),
  cancel: (id: string) => req<unknown>(`/api/runs/${id}/cancel`, { method: "POST" }),
  resume: (id: string) => req<RunDetail>(`/api/runs/${id}/resume`, { method: "POST" }),
  deleteRun: (id: string, files = false) => req<unknown>(`/api/runs/${id}?files=${files}`, { method: "DELETE" }),
  events: (id: string, opts: { after?: number; limit?: number; kinds?: string[]; exclude?: string[]; agent?: string; phase?: string } = {}) => {
    const q = new URLSearchParams();
    if (opts.after) q.set("after", String(opts.after));
    if (opts.limit) q.set("limit", String(opts.limit));
    if (opts.kinds?.length) q.set("kinds", opts.kinds.join(","));
    if (opts.exclude?.length) q.set("exclude", opts.exclude.join(","));
    if (opts.agent) q.set("agent", opts.agent);
    if (opts.phase) q.set("phase", opts.phase);
    return req<SwarmEvent[]>(`/api/runs/${id}/events?${q}`);
  },
  artifact: (id: string, path: string) => req<string>(`/api/runs/${id}/artifact?path=${encodeURIComponent(path)}`),
  transcripts: (id: string) => req<{ label: string; agent: string; path: string; size: number; prompt: string | null }[]>(`/api/runs/${id}/transcripts`),
  board: (id: string) => req<BoardSnapshot>(`/api/runs/${id}/board`),

  providers: () => req<ProviderInfo[]>("/api/providers"),
  system: () => req<SystemInfo>("/api/system"),
  factory: () => req<FactoryInfo>("/api/factory"),
  moduleSettings: () => req<{ values: Record<string, Record<string, unknown>>; schemas: Record<string, Record<string, ModuleSettingSpec>> }>("/api/modules/settings"),
  saveModuleSettings: (id: string, values: Record<string, unknown>) =>
    req<Record<string, unknown>>(`/api/modules/${id}/settings`, { method: "PUT", body: JSON.stringify(values) }),
  /** A module's own API, mounted at /api/m/<id>. */
  module: <T,>(id: string, path: string, init?: RequestInit) => req<T>(`/api/m/${id}${path.startsWith("/") ? path : "/" + path}`, init),

  inbox: (state: "open" | "unread" | "all" = "open") => req<InboxPayload>(`/api/inbox?state=${state}`),
  markInboxRead: (key: string) => req<{ unread: number; needs_you: number }>(`/api/inbox/${key}/read`, { method: "POST" }),
  markInboxAllRead: () => req<{ unread: number; needs_you: number }>("/api/inbox/read-all", { method: "POST" }),
  answerQuestion: (qid: string, body: { answer?: string; decision?: string }) =>
    req<{ question: Question; resumed: boolean }>(`/api/questions/${qid}/answer`, { method: "POST", body: JSON.stringify(body) }),

  assist: (kind: AssistKind, id: string, conversationId?: string | null) =>
    req<AssistConversation | null>(`/api/assist/${kind}/${encodeURIComponent(id)}${conversationId ? `?conversation_id=${conversationId}` : ""}`),
  assistSend: (kind: AssistKind, id: string, body: { text: string; base: object; conversation_id: string | null }) =>
    req<AssistConversation>(`/api/assist/${kind}/${encodeURIComponent(id)}/send`, { method: "POST", body: JSON.stringify(body) }),
  conversations: (who?: string) => req<Conversation[]>(`/api/conversations${who ? `?who=${encodeURIComponent(who)}` : ""}`),
  conversation: (id: string) => req<Conversation>(`/api/conversations/${id}`),
  createConversation: (body: { who: string; process_id?: string | null; workspace?: string | null; title?: string | null }) =>
    req<Conversation>("/api/conversations", { method: "POST", body: JSON.stringify(body) }),
  sendMessage: (id: string, text: string, workspace?: string | null) =>
    req<Conversation>(`/api/conversations/${id}/send`, { method: "POST", body: JSON.stringify({ text, workspace }) }),
  renameConversation: (id: string, title: string) => req<unknown>(`/api/conversations/${id}/title`, { method: "PUT", body: JSON.stringify({ title }) }),
  deleteConversation: (id: string) => req<unknown>(`/api/conversations/${id}`, { method: "DELETE" }),

  recipes: () => req<RecipeSpec[]>("/api/recipes"),
  saveRecipe: (id: string, r: RecipeSpec) => req<RecipeSpec>(`/api/recipes/${id}`, { method: "PUT", body: JSON.stringify(r) }),
  deleteRecipe: (id: string) => req<unknown>(`/api/recipes/${id}`, { method: "DELETE" }),
  runRecipe: (id: string, body: { task?: string | null; workspace?: string | null } = {}) =>
    req<RunDetail>(`/api/recipes/${id}/run`, { method: "POST", body: JSON.stringify(body) }),
  testSlack: () => req<{ ok: boolean; detail: string }>("/api/settings/test-slack", { method: "POST" }),

  agentJournal: (id: string) =>
    req<{ home: string; home_exists: boolean; entries: { run_id: string; ts: string; kind: string; status: string; task: string; summary: string; note_path?: string | null; cost_usd?: number; error?: string | null }[]; memory_files: string[]; prime_preview: string | null }>(`/api/agents/${id}/journal`),
  agents: () => req<SharedAgent[]>("/api/agents"),
  agent: (id: string) => req<SharedAgent>(`/api/agents/${id}`),
  saveAgent: (id: string, a: SharedAgent) => req<SharedAgent>(`/api/agents/${id}`, { method: "PUT", body: JSON.stringify(a) }),
  deleteAgent: (id: string) => req<unknown>(`/api/agents/${id}`, { method: "DELETE" }),
  askAgent: (id: string, text: string, kind: "consult" | "delegate" = "consult") =>
    req<RunDetail>(`/api/agents/${id}/ask`, { method: "POST", body: JSON.stringify({ text, kind }) }),
};

export function wsUrl(path: string): string {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${location.host}${path}`;
}
