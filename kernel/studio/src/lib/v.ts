// Typed client for the factory app's own endpoints (/api/v, engine server/views.py).

import { req } from "./api";
import type { LineStep } from "../ds";

export interface Units { usd: number; input_tokens: number; output_tokens: number; premium_requests: number; sessions: number }
export interface Keyed extends Units { key: string }

export interface WorkItem {
  run_id: string; title: string; status: string; workflow: string; team_id: string | null; process_id: string | null; harness_id: string;
  created_at: string | null; started_at: string | null; finished_at: string | null; duration_s: number | null;
  cost_usd: number; tokens: number; premium_requests: number; current_phase: string | null; error: string | null;
  trigger?: string | null; recipe?: string | null; workspace: string; parent_run_id?: string | null; task?: string | null;
  changes?: { files: number; additions: number; deletions: number; commits: number } | null;
  summary?: string;
}

export interface InboxEntry {
  key: string; kind: string; run_id: string; title: string; body?: string; who?: string | null; created_at: string; read_at?: string | null; resolved_at?: string | null;
  question?: { id: string; kind: string; text: string; options: string[]; status: string; asked_by: string; run_id: string; phase_id: string } | null;
}

export interface Surface { repo: string; cwd: string; ok: boolean | null; notes?: string; build?: string[] | null; test?: string[] | null; e2e?: string[] | null; smoke?: string[] | null; kind?: string | null }
export interface Health {
  configured: { run_id: string; at: string; surfaces: string[] } | null;
  surfaces: Surface[];
  latest_checks: Record<string, { passed: boolean; reason: string; at: string; run_id: string }>;
}

export interface Upcoming { recipe: string; name: string; icon?: string | null; at: string; describe: string }

export interface HomeData {
  factory: { name: string; description: string };
  needs_you: InboxEntry[]; running: WorkItem[]; recent: WorkItem[]; health: Health;
  spend: { total: Units; series: Keyed[]; by_provider: Keyed[] }; upcoming: Upcoming[]; counts: { runs_7d: number };
}

export interface Step extends LineStep {
  started_at?: string | null; finished_at?: string | null; attempts?: number; error?: string | null;
  gates: { passed: boolean; reason: string; ts: string; phase: string; on_fail?: string }[];
}

export interface RunView {
  item: WorkItem; state: any; spec: any; steps: Step[]; report: string | null;
  questions: { id: string; kind: string; text: string; options: string[]; status: string; answer: string; decision: string; asked_at: string; answered_at: string | null; asked_by: string; phase_id: string }[];
  cost_by_role: Record<string, { usd: number; tokens: number; sessions: number; provider: string }>;
  children: WorkItem[]; notes: { id: string; path: string; step: string; at: string }[]; artifacts: Record<string, string>;
}

export interface RepoChange {
  repo: string; name: string; base: string; head_now: string; commits: { sha: string; subject: string; author: string; at: string }[];
  truncated: boolean; error: string | null; files: { path: string; status: string; additions: number; deletions: number; binary: boolean }[]; diff: string;
}

export interface GateRun { id: string; at: string; passed: boolean; reason: string; detail: Record<string, any>; vars: Record<string, any>; stdout: string; stderr: string }

export interface SpendData {
  since: string; until: string; by: string; total: Units; series: Keyed[]; by_provider: Keyed[]; by_workflow: Keyed[]; by_role: Keyed[];
  top_runs: (Units & { run_id: string; title: string; workflow: string; status: string; created_at: string })[];
  budgets: { run_usd: number; day_usd: number; week_usd: number; action: string; today_usd: number; this_week_usd: number };
}

export interface QualityData {
  since: string; runs: number; outcomes: Record<string, number>;
  gates: { gate: string; runs: number; passed: number; failed: number; pass_rate: number | null; last_failures: { run_id: string; title: string; ts: string; reason: string; phase: string }[] }[];
  daily: { day: string; passed: number; failed: number }[];
  retries_by_step: { step: string; retries: number }[];
  people: { asked: number; approvals: number; rejected: number; revised: number; unanswered: number; median_wait_s: number | null };
}

export interface ActivityData {
  live: { run_id: string; title: string; status: string; workflow: string; current_phase: string | null; started_at: string | null; cost_usd: number; last_event: string | null;
    recent_tools: { ts: string; agent: string; phase: string; tool: string; message: string }[]; summaries?: { kind: string; agent: string; text: string; ts?: string; phase?: string }[] }[];
  scheduler: { max_concurrent: number; active: string[]; queued: string[] };
}

export interface SchedulesData {
  enabled: boolean; timezone: string; upcoming: Upcoming[]; history: (WorkItem & { recipe: string; trigger: string })[];
  recipes: { id: string; name: string; schedule: string; enabled: boolean; valid: boolean; describe: string; next: string | null; deliver: string; last_fired?: string; last_run?: string }[];
}

export interface ProjectData {
  workspaces: { id: string; path: string; shape: string; stack: string[]; description: string; abs_path: string; exists: boolean }[];
  health: Health; docs: { name: string; size: number; updated_at: string }[]; codebase: string[];
  freshness: any; baseline: { failures: string[]; skipped: string[] } | null; pipelines: string[];
}

export interface Workflow {
  id: string; kind: "process" | "pipeline"; name: string; description: string; icon?: string | null; default_team?: string | null; team_name?: string | null;
  steps: { id: string; title?: string; label?: string; type?: string; assign?: string; checks?: string[]; flow?: string; done_when?: string; depth?: number; agent?: string | null; on_fail?: string | null; when?: string | null }[];
  rules?: string[]; inputs: { name: string; kind: string; label?: string | null; help?: string | null; required?: boolean; default?: unknown; choices?: string[] }[];
  problems?: string[]; agents?: { id: string; label: string; description: string }[];
}

export interface FactoryData {
  config: any; lock: { generated_at: string; kernel: { version: string; hash: string }; modules: { id: string; version: string; hash: string }[]; msf_version: string } | null;
  modules: { id: string; title: string; version: string; category: string; summary: string; icon: string; has_settings: boolean; commands: string[]; error?: string | null }[];
  history: { sha: string; subject: string; at: string }[]; changelog: any[]; local_changes: string[]; commits_since_generation: number;
  metafactory_reachable: boolean; providers: { id: string; label: string; installed: boolean; suggested_models: string[] }[];
  rules: { name: string; title: string; origin: string; size: number }[];
}

export interface PrivacyData { ok: boolean; repos: { repo: string; excluded: boolean; tracked: string[]; visible: string[]; hook: string; ok: boolean }[] }

const json = (body: unknown, method = "POST"): RequestInit => ({ method, body: JSON.stringify(body) });

export const v = {
  home: () => req<HomeData>("/api/v/home"),
  work: (p: { status?: string; q?: string; workflow?: string } = {}) => req<{ items: WorkItem[]; workflows: string[] }>(`/api/v/work?${new URLSearchParams(Object.entries(p).filter(([, x]) => x) as [string, string][])}`),
  run: (id: string) => req<RunView>(`/api/v/runs/${id}`),
  changes: (id: string) => req<{ tracked: boolean; repos: RepoChange[] }>(`/api/v/runs/${id}/changes`),
  checks: (id: string) => req<GateRun[]>(`/api/v/runs/${id}/checks`),
  note: (id: string, artifact: string) => req<{ content: string }>(`/api/v/runs/${id}/note?artifact=${encodeURIComponent(artifact)}`),
  activity: () => req<ActivityData>("/api/v/activity"),
  quality: (period = "30d") => req<QualityData>(`/api/v/quality?period=${period}`),
  spend: (period = "30d", by = "day") => req<SpendData>(`/api/v/spend?period=${period}&by=${by}`),
  schedules: (days = 14) => req<SchedulesData>(`/api/v/schedules?days=${days}`),
  project: () => req<ProjectData>("/api/v/project"),
  projectDoc: (name: string) => req<{ name: string; content: string }>(`/api/v/project/doc?name=${encodeURIComponent(name)}`),
  saveProjectDoc: (name: string, content: string) => req<{ saved: string }>(`/api/v/project/doc?name=${encodeURIComponent(name)}`, json({ content }, "PUT")),
  workflows: () => req<Workflow[]>("/api/v/workflows"),
  factory: () => req<FactoryData>("/api/v/factory"),
  rule: (name: string) => req<{ name: string; content: string }>(`/api/v/rules/${encodeURIComponent(name)}`),
  saveRule: (name: string, content: string) => req<{ saved: string }>(`/api/v/rules/${encodeURIComponent(name)}`, json({ content }, "PUT")),
  deleteRule: (name: string) => req<{ deleted: string }>(`/api/v/rules/${encodeURIComponent(name)}`, { method: "DELETE" }),
  privacy: () => req<PrivacyData>("/api/v/privacy"),
  fixPrivacy: (installHook = false) => req<PrivacyData>(`/api/v/privacy/fix?install_hook=${installHook}`, { method: "POST" }),
  interactive: () => req<{ workspaces: { workspace: string; rendered: Record<string, number> }[]; clis: string[] }>("/api/v/interactive"),
  render: (cli: string, clean = false) => req<{ done: Record<string, number> }>("/api/v/interactive", json({ cli, clean })),
};
