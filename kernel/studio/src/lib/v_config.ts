// Typed client for the configuration screens' own endpoints (/api/v/config, engine
// server/views_config.py), and the shapes of the definitions they edit that api.ts leaves loose.

import { req, type ProcessSpec, type Step } from "./api";

export interface GateScript { name: string; id: string; title: string; summary: string; origin: string; workflows: string[]; pipelines: string[] }

export interface CodebaseData {
  docs: { path: string; title: string; size: number; updated_at: string }[];
  freshness: {
    generated_at: string | null; run_id: string | null; depth: string | null; mode: string | null; partitions: number; stale: boolean;
    repos: { id: string; path: string; exists: boolean; sha: string; head: string | null; branch: string | null; stale: boolean; commits_since: number; changed_files: string[]; changed_count: number }[];
  } | null;
  explore: boolean;
  configure: boolean;
}

export interface LocalFile { path: string; origin: string }
export interface UpgradeData {
  generated_at: string | null; has_lock: boolean;
  kernel: { installed: string; catalog: string | null; newer: boolean };
  modules: { id: string; installed: string; catalog: string | null; newer: boolean }[];
  updates: number;
  local: { modified: LocalFile[]; deleted: LocalFile[]; added: LocalFile[] };
  local_count: number;
  commits_ahead: { sha: string; subject: string; at: string }[];
  metafactory: { repo: string | null; reachable: boolean };
}

export interface InstalledModule {
  id: string; version: string; title: string; category: string; summary: string; description: string; kernel_features: string[];
  loaded: boolean; has_engine: boolean; has_settings: boolean; commands: string[]; error: string | null;
}

export interface InteractiveFiles {
  workspaces: { workspace: string; files: Record<string, string[]>; git: boolean; excluded: boolean | null }[];
  clis: string[];
}

/** A process step as the engine stores it (api.ts's Step lacks the checks). */
export interface ProcessStep extends Step {
  check?: string[];
  check_retries?: number;
}
export type Process = Omit<ProcessSpec, "steps"> & { steps: ProcessStep[] };

export const vc = {
  gates: () => req<GateScript[]>("/api/v/config/gates"),
  codebase: () => req<CodebaseData>("/api/v/config/codebase"),
  upgrade: () => req<UpgradeData>("/api/v/config/upgrade"),
  interactive: () => req<InteractiveFiles>("/api/v/config/interactive"),
  modules: () => req<InstalledModule[]>("/api/v/config/modules"),
  setBlockedBy: (owner: string, id: string, blocked_by: string[]) =>
    req<unknown>(`/api/v/config/backlog/${encodeURIComponent(owner)}/${encodeURIComponent(id)}/blocked-by`, { method: "PUT", body: JSON.stringify({ blocked_by }) }),
};

/** "Write the tests" -> "write_the_tests": ids the engine accepts. */
export function slug(s: string): string {
  const out = s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 48);
  return /^[a-z]/.test(out) ? out : `x_${out || "item"}`;
}

/** A free id from a wish, given the ids taken. */
export function freeId(wish: string, taken: string[]): string {
  const base = slug(wish);
  let id = base;
  for (let n = 2; taken.includes(id); n++) id = `${base}_${n}`;
  return id;
}

/** Where a file came from, in words: "module:stack-python" -> "Stack Python module". */
export function originLabel(origin: string | null | undefined, titles: Record<string, string> = {}): string {
  if (!origin || origin === "local") return "Added here";
  const [kind, rest] = origin.split(":", 2);
  if (kind === "module") return `${titles[rest] ?? rest} module`;
  if (kind === "kernel") return "Kernel";
  if (kind === "generated" || kind === "template") return "Generated";
  return origin;
}
