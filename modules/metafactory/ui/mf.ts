// The metafactory's API (/api/m/metafactory/...) and its types.
import { api } from "@kernel/lib/api";

export interface Question { id: string; label: string; kind: string; default?: unknown; choices: string[]; help: string; required: boolean }
export interface Insert { into: string; optional?: boolean; after?: string | null; before?: string | null; add_check?: string | null; to_steps?: string[]; add_rule?: string | null; add_role?: Record<string, unknown> | null; step?: Record<string, unknown> | null; phase?: Record<string, unknown> | null }
export interface ModuleSpec {
  id: string; version: string; title: string; summary: string; description: string; category: string; icon: string;
  requires: string[]; conflicts: string[]; kernel_features: string[]; questions: Question[]; inserts: Insert[]; origin: string;
  suggest_when?: { shape: string[]; stack: string[]; situation: string[]; workspaces_min: number } | null;
  python_dependencies: string[]; dir: string; folders: string[]; used_by?: number;
}
export interface Effect { kind: string; text: string; check?: string; label?: string }
export interface ModuleUse { key: string; name: string; kind: string; version: string; hash: string; current: boolean }
export interface ModuleDetail extends ModuleSpec {
  files: string[]; hash: string; effects: Effect[]; required_by: string[]; conflicted_by: string[]; problem?: string | null;
}
export type ModuleDetailResponse = Omit<ModuleDetail, "used_by"> & { used_by: ModuleUse[] };
export interface Category { id: string; label: string; modules: ModuleSpec[] }

export interface Workspace { id: string; path: string; shape: string; stack: string[]; description: string }
export interface Profile {
  name: string; title: string; description: string; kind?: string; situation: "greenfield" | "brownfield";
  workspaces: Workspace[]; workflows: string[]; gates: string[]; integrations: string[]; ux: string[]; features: string[]; extras: string[];
  approvals: string[]; modules: string[]; exclude: string[]; interactive: boolean;
  coding_agents: { default: string; model: string; allowed: string[] }; budget: Record<string, unknown>;
  answers: Record<string, Record<string, unknown>>; port: number; theme: Record<string, unknown>;
}
export interface Resolution {
  ok: boolean; error?: string; requested?: string[]; resolved?: string[]; implied?: string[]; suggested?: string[];
  required_by?: Record<string, string[]>;
  questions?: { module: string; title: string; questions: Question[] }[]; profile_yaml?: string;
}
export interface CheckRef { script: string; label: string; module?: string | null; module_title?: string | null }
export interface PreviewStep { id: string; title: string; assign?: string | null; flow?: string | null; type?: string; checks: CheckRef[]; check?: CheckRef | null; added_by?: string | null; inner?: number }
export interface PreviewWorkflow { id: string; kind: "workflow" | "pipeline"; name: string; description: string; icon: string; team?: string | null; steps: PreviewStep[]; module?: string }
export interface Preview {
  ok: boolean; error?: string; warnings: string[]; cached?: boolean; key?: string;
  modules?: { id: string; title: string; category: string; version: string }[];
  workflows?: PreviewWorkflow[];
  teams?: { id: string; name: string; description: string; roles: { id: string; label: string; description: string; added_by?: string | null }[] }[];
  rules?: { file: string; title: string; module?: string | null }[];
  ground_rules?: { text: string; module: string; where: string }[];
  gates?: CheckRef[]; features?: { id: string; label: string }[]; recipes?: string[]; skills?: string[]; file_count?: number;
}
export interface Detected { name: string; title: string; situation: "greenfield" | "brownfield"; workspaces: Workspace[]; project_dir: string; out: string; existing_factory: boolean; is_repo: boolean; repos: number; port: number }

export interface Job<R = any> {
  id: string; kind: string; title?: string; status: "running" | "done" | "failed"; log: string[]; result: R | null; error: string | null;
  out?: string; target?: string; started_at: string; finished_at: string | null;
}
export interface CheckResult { name: string; passed: boolean; detail: string }

export interface Spend { usd: number; input_tokens: number; output_tokens: number; premium_requests: number; sessions: number }
export interface RunRow { run_id: string; title: string; workflow: string; status: string; created_at: string; started_at?: string; finished_at?: string; cost_usd: number; premium_requests: number; tokens: number; error?: string | null }
export interface Drift {
  behind: boolean; error?: string;
  kernel: { factory: { version: string; hash: string }; current: { version: string; hash: string }; behind: boolean } | null;
  modules: { id: string; version: string; hash: string; status: "changed" | "removed"; catalog_version?: string | null }[];
}
export interface FactoryRow {
  key: string; id: string; name: string; kind: string; path: string; exists: boolean; generated_at?: string; validated?: boolean | null;
  description?: string; project?: string; port?: number; workspaces?: number; configured?: boolean; kernel?: { version: string; hash: string }; modules?: number;
  runs?: { runs_7d: number; runs_total: number; working: number; waiting: number; last_activity: string | null; last_run: RunRow | null; spend_7d: Spend; checks_30d: { passed: number; failed: number }; error?: string };
  drift?: Drift; local?: { pending: number; harvested: number; mappable: number };
  app?: { running: boolean; url: string | null; other?: string | null; self?: boolean };
}
export interface Portfolio {
  factories: FactoryRow[];
  totals: { factories: number; missing: number; apps_running: number; runs_7d: number; working: number; waiting: number; spend_7d_usd: number; behind: number; to_harvest: number };
  kernel: { version: string; hash: string };
}
export interface SpendData { total: Spend; series: ({ key: string } & Spend)[]; by_provider: ({ key: string } & Spend)[]; by_workflow: ({ key: string } & Spend)[] }
export interface QualityData { runs: number; success_rate?: number | null; gates: { gate: string; label?: string; passed: number; failed: number; pass_rate: number | null; last_at?: string | null }[]; daily: { day: string; passed: number; failed: number }[] }
export interface FactoryDetail extends FactoryRow {
  config: { features: string[]; workspaces: (Workspace & { abs_path: string; exists: boolean })[]; settings: Record<string, unknown>; answers: Record<string, unknown>; port?: number; kernel_version?: string };
  profile: Profile;
  module_list: { id: string; version: string; status: "current" | "changed" | "removed"; catalog_version: string | null; title: string; category: string; icon: string; summary: string }[];
  recent_runs: RunRow[]; spend_30d: SpendData | null; quality_30d: QualityData | null;
  checks: CheckResult[] | null; history: { sha: string; subject: string; at: string }[];
  changelog: { at: string; event: string; branch?: string; applied?: string[]; conflicts?: string[]; kernel?: { version: string; hash: string } }[]; git: boolean;
}
export interface LocalChange { path: string; status: string; origin: string; category: string; target: string | null; mappable: boolean; note: string; harvested_in?: string | null; diff?: string; additions?: number; deletions?: number }
export interface UpgradeResult {
  status: "up-to-date" | "dry-run" | "upgraded" | "conflicts" | "error"; drift?: Drift; error?: string;
  incoming?: { path: string; change: "added" | "changed" | "removed"; origin?: string }[]; local?: string[]; overlap?: string[];
  conflicts?: string[]; hint?: string; detail?: string; studio_rebuilt?: boolean | string | null; engine_synced?: boolean | null;
}
export interface ChangeBody { add: string[]; remove: string[]; answers: Record<string, Record<string, unknown>>; prefer?: string | null }
export interface ChangePlan {
  ok: true; before: string[]; after: string[]; added: string[]; removed: string[]; implied_added: string[]; implied_removed: string[];
  features_on: string[]; features_off: string[]; missing_answers: string[]; behind_catalog: boolean;
  questions: { module: string; title: string; questions: Question[]; answers: Record<string, unknown> }[];
  preview?: Preview; preview_error?: string;
}
export interface ChangeResult {
  status: "changed" | "up-to-date" | "conflicts" | "error" | "needs-answers"; error?: string; added?: string[]; removed?: string[];
  missing_answers?: string[]; conflicts?: string[]; hint?: string; studio_rebuilt?: boolean | string | null; restart_needed?: boolean;
}
export interface NewModuleResult { id: string; folder: string; files: string[]; test: string; parts: string[]; next: string[] }
export interface HarvestApplyResult { branch?: string; worktree?: string; applied?: string[]; conflicts?: string[]; bumped?: string[]; note?: string; error?: string }
export interface PresetItem { id: string; source: "preset" | "saved"; title: string; description: string; profile: Partial<Profile>; path?: string; updated_at?: string;
  summary: { ok: boolean; error?: string; modules?: number; situation?: string; workspaces?: { id: string; shape: string; stack: string[] }[]; workflows?: string[]; checks?: string[]; integrations?: string[]; autonomy?: string[]; features?: string[]; extras?: string[] } }
export interface HarvestBranch {
  branch: string; path: string; head: string; exists: boolean; source: string | null; mergeable: boolean;
  commits: { sha: string; subject: string; at: string; body: string }[];
  files: { path: string; status: string; additions: number; deletions: number; binary: boolean }[];
  tests: { head: string; passed: boolean; summary: string; at: string; current: boolean } | null;
}
export interface KernelInfo {
  version: string; hash: string; path: string; upstream: string; uncommitted: string[];
  changes: { sha: string; subject: string; at: string; author: string }[];
  by_version: { version: string; hash: string; current: boolean; factories: { key: string; name: string; kind: string }[] }[];
}

const M = "metafactory";
const post = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });
const q = encodeURIComponent;

export const mf = {
  portfolio: () => api.module<Portfolio>(M, "/portfolio"),
  factory: (key: string) => api.module<FactoryDetail>(M, `/factories/${q(key)}`),
  changes: (key: string) => api.module<{ changes: LocalChange[]; summary: Record<string, number> }>(M, `/factories/${q(key)}/changes`),
  upgrade: (key: string, body: { dry_run?: boolean; prefer?: string | null }) => api.module<Job<UpgradeResult>>(M, `/factories/${q(key)}/upgrade`, post(body)),
  changePlan: (key: string, body: ChangeBody) => api.module<ChangePlan | { ok: false; error: string }>(M, `/factories/${q(key)}/change/plan`, post(body)),
  change: (key: string, body: ChangeBody) => api.module<Job<ChangeResult>>(M, `/factories/${q(key)}/change`, post(body)),
  harvestApply: (key: string, files: string[]) => api.module<Job<HarvestApplyResult>>(M, `/factories/${q(key)}/harvest`, post({ files })),
  validate: (key: string) => api.module<Job<{ passed: boolean; checks: CheckResult[] }>>(M, `/factories/${q(key)}/validate`, post({})),
  retire: (key: string) => api.module<{ retired: string }>(M, `/factories/${q(key)}/retire`, post({ confirm: key })),
  prune: () => api.module<{ forgotten: string[] }>(M, "/factories/prune", post({})),

  catalog: () => api.module<{ categories: Category[]; problems: Record<string, string> }>(M, "/catalog"),
  module: (id: string) => api.module<ModuleDetailResponse>(M, `/catalog/${q(id)}`),
  file: (id: string, path: string) => api.module<{ path: string; content: string }>(M, `/catalog/${q(id)}/file?path=${q(path)}`),
  saveFile: (id: string, path: string, content: string) => api.module<{ saved: string; problems?: string | null; version?: string }>(M, `/catalog/${q(id)}/file?path=${q(path)}`, { method: "PUT", body: JSON.stringify({ content }) }),
  newModule: (body: { id: string; category: string; title: string; summary: string; parts: string[] }) => api.module<NewModuleResult>(M, "/catalog/new", post(body)),
  bump: (id: string, part: "patch" | "minor" | "major") => api.module<{ from: string; to: string }>(M, `/catalog/${q(id)}/bump`, post({ part })),

  resolve: (profile: Profile) => api.module<Resolution>(M, "/profile/resolve", post({ profile })),
  preview: (profile: Profile) => api.module<Preview>(M, "/profile/preview", post({ profile })),
  detect: (path: string) => api.module<Detected>(M, "/profile/detect", post({ path })),
  presets: () => api.module<PresetItem[]>(M, "/presets"),
  saveProfile: (name: string, profile: Profile) => api.module<{ saved: string; id: string }>(M, `/profiles/${q(name)}`, { method: "PUT", body: JSON.stringify({ profile }) }),
  deleteProfile: (name: string) => api.module<{ deleted: string }>(M, `/profiles/${q(name)}`, { method: "DELETE" }),
  suggestPort: () => api.module<{ port: number }>(M, "/ports/suggest"),
  generate: (profile: Profile, out: string, opts: { build_studio: boolean; check: boolean; place: boolean }) => api.module<Job>(M, "/generate", post({ profile, out, ...opts })),

  job: (id: string) => api.module<Job>(M, `/jobs/${id}`),
  jobs: (target?: string) => api.module<Job[]>(M, `/jobs${target ? `?target=${q(target)}` : ""}`),

  harvests: () => api.module<{ base: string; harvests: HarvestBranch[] }>(M, "/harvests"),
  harvestDiff: (branch: string) => api.module<{ branch: string; diff: string }>(M, `/harvests/diff?branch=${q(branch)}`),
  harvestTest: (branch: string) => api.module<Job<{ passed: boolean; summary: string }>>(M, "/harvests/test", post({ branch })),
  harvestMerge: (branch: string) => api.module<{ merged: boolean; into: string }>(M, "/harvests/merge", post({ branch })),
  harvestDiscard: (branch: string) => api.module<{ discarded: boolean }>(M, "/harvests/discard", post({ branch })),

  kernel: () => api.module<KernelInfo>(M, "/kernel"),
  kernelTest: () => api.module<Job<{ passed: boolean; summary: string }>>(M, "/kernel/test", post({})),
};

export const SELECTORS: Record<string, keyof Profile> = {
  "workflow-": "workflows", "gate-": "gates", "integration-": "integrations", "ux-": "ux", "feature-": "features", "extra-": "extras",
};

export function emptyProfile(): Profile {
  return {
    name: "", title: "", description: "", situation: "brownfield", workspaces: [], workflows: [], gates: [], integrations: [], ux: [], features: [], extras: [],
    approvals: [], modules: [], exclude: [], interactive: true, coding_agents: { default: "claude", model: "", allowed: ["claude", "codex", "copilot", "pi"] },
    budget: {}, answers: {}, port: 8711, theme: {},
  };
}

/** A saved or preset profile, filled up to a complete one. */
export function fromPartial(p: Partial<Profile>): Profile {
  const e = emptyProfile();
  return {
    ...e, ...p,
    workspaces: (p.workspaces ?? []).map((w) => ({ id: w.id, path: w.path ?? ".", shape: w.shape ?? "", stack: w.stack ?? [], description: w.description ?? "" })),
    coding_agents: { ...e.coding_agents, ...(p.coding_agents ?? {}) },
    answers: p.answers ?? {}, budget: p.budget ?? {}, theme: p.theme ?? {},
  } as Profile;
}

/** The modules a person picked (beyond what the project implies), as a profile's selector fields. */
export function withPicks(p: Profile, picks: string[]): Profile {
  const out: Profile = { ...p, workflows: [], gates: [], integrations: [], ux: [], features: [], extras: [], modules: [] };
  for (const id of picks) {
    if (id === "autonomy-approvals") continue;
    const prefix = Object.keys(SELECTORS).find((s) => id.startsWith(s));
    if (prefix) (out[SELECTORS[prefix]] as string[]).push(id.slice(prefix.length));
    else out.modules.push(id);
  }
  const approvals = picks.includes("autonomy-approvals");
  const points = (p.answers["autonomy-approvals"]?.points as string[] | undefined) ?? (p.approvals.length ? p.approvals : ["plan", "before-merge"]);
  out.approvals = approvals ? points : [];
  return out;
}

/** The modules a profile picks explicitly (its selector fields and explicit ids). */
export function picksOf(p: Partial<Profile>): string[] {
  const out: string[] = [];
  for (const [prefix, field] of Object.entries(SELECTORS)) for (const v of ((p[field] as string[] | undefined) ?? [])) out.push(v.startsWith(prefix) ? v : prefix + v);
  if (p.approvals?.length) out.push("autonomy-approvals");
  for (const m of p.modules ?? []) if (!out.includes(m)) out.push(m);
  return out;
}

/** The profile as it would be saved: no empty fields. */
export function compact(p: Profile): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(p)) {
    if (v == null || v === "" || (Array.isArray(v) && !v.length) || (typeof v === "object" && !Array.isArray(v) && !Object.keys(v as object).length)) continue;
    out[k] = v;
  }
  return out;
}

export const CLIS = [
  { id: "claude", label: "Claude Code" },
  { id: "codex", label: "Codex CLI" },
  { id: "copilot", label: "Copilot CLI" },
  { id: "pi", label: "Pi" },
];

export const SHAPES = [
  { id: "backend", label: "Backend or API" },
  { id: "frontend", label: "Web front end" },
  { id: "mobile", label: "Mobile app" },
  { id: "library", label: "Library or SDK" },
  { id: "cli", label: "Command-line tool" },
];
