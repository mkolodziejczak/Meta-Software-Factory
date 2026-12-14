import { api } from "@kernel/lib/api";

export interface Question { id: string; label: string; kind: string; default?: unknown; choices: string[]; help: string; required: boolean }
export interface ModuleSpec {
  id: string; version: string; title: string; summary: string; description: string; category: string; icon: string;
  requires: string[]; conflicts: string[]; kernel_features: string[]; questions: Question[]; inserts: any[]; origin: string;
  dir: string; folders: string[]; files?: string[]; hash?: string;
}
export interface Category { id: string; label: string; modules: ModuleSpec[] }
export interface Workspace { id: string; path: string; shape: string; stack: string[]; description: string }
export interface Profile {
  name: string; title: string; description: string; kind?: string; situation: "greenfield" | "brownfield";
  workspaces: Workspace[]; modules: string[]; exclude: string[]; interactive: boolean;
  coding_agents: { default: string; model: string; allowed: string[] }; answers: Record<string, Record<string, unknown>>;
  port: number; theme: Record<string, unknown>; approvals: string[];
}
export interface Resolution {
  ok: boolean; error?: string; requested?: string[]; resolved?: string[]; implied?: string[]; suggested?: string[];
  questions?: { module: string; title: string; questions: Question[] }[]; profile_yaml?: string;
}
export interface Job { id: string; kind: string; status: "running" | "done" | "failed"; log: string[]; result: any; error: string | null; out?: string }
export interface FactoryEntry {
  id: string; name: string; kind: string; path: string; generated_at: string; exists: boolean; validated: boolean | null;
  checks: { name: string; passed: boolean; detail: string }[] | null; kernel: { version: string; hash: string };
  modules: { id: string; version: string; hash: string }[];
  drift?: { behind: boolean; kernel: { behind: boolean }; modules: { id: string; status: string; catalog_version?: string }[]; error?: string };
}
export interface HarvestChange { path: string; status: string; origin: string; category: string; target: string | null; mappable: boolean; note: string; diff: string }

const M = "metafactory";
const json = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });
export const mf = {
  catalog: () => api.module<{ categories: Category[]; problems: Record<string, string> }>(M, "/catalog"),
  module: (id: string) => api.module<ModuleSpec>(M, `/catalog/${id}`),
  file: (id: string, path: string) => api.module<{ path: string; content: string }>(M, `/catalog/${id}/file?path=${encodeURIComponent(path)}`),
  saveFile: (id: string, path: string, content: string) => api.module<{ saved: string; problems?: string }>(M, `/catalog/${id}/file?path=${encodeURIComponent(path)}`, { method: "PUT", body: JSON.stringify({ content }) }),
  resolve: (profile: Profile) => api.module<Resolution>(M, "/profile/resolve", json({ profile })),
  detect: (path: string) => api.module<Partial<Profile> & { project_dir: string; out: string }>(M, "/profile/detect", json({ path })),
  saveProfile: (name: string, profile: Profile) => api.module<{ saved: string }>(M, `/profiles/${name}`, { method: "PUT", body: JSON.stringify({ profile }) }),
  profiles: () => api.module<{ name: string; profile: Profile }[]>(M, "/profiles"),
  generate: (profile: Profile, out: string, opts: { build_studio: boolean; check: boolean; place: boolean }) => api.module<Job>(M, "/generate", json({ profile, out, ...opts })),
  job: (id: string) => api.module<Job>(M, `/jobs/${id}`),
  factories: () => api.module<FactoryEntry[]>(M, "/factories"),
  upgrade: (path: string, prefer?: string) => api.module<Job>(M, "/factories/upgrade", json({ path, prefer: prefer ?? null })),
  harvest: (path: string) => api.module<{ changes: HarvestChange[]; summary: Record<string, number>; error?: string }>(M, "/factories/harvest", json({ path })),
  harvestApply: (path: string, files: string[]) => api.module<Job>(M, "/factories/harvest/apply", json({ path, files })),
  prune: () => api.module<{ forgotten: string[] }>(M, "/factories/prune", json({})),
  retire: (path: string) => api.module<{ retired: string }>(M, "/factories/retire", json({ path })),
  validate: (path: string) => api.module<Job>(M, "/factories/validate", json({ path })),
  kernel: () => api.module<{ version: string; hash: string; path: string; upstream: string }>(M, "/kernel"),
};

export function emptyProfile(): Profile {
  return {
    name: "", title: "", description: "", situation: "brownfield", workspaces: [], modules: [], exclude: [], interactive: true,
    coding_agents: { default: "", model: "", allowed: ["claude", "codex", "copilot", "pi"] }, answers: {}, port: 8710, theme: {}, approvals: [],
  };
}
