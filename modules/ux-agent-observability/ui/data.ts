// Types and fetchers of /api/m/ux-agent-observability (engine/stats.py), and the words shared by
// the Agents page, the Timeline tab and the Live sessions panel.

import { api } from "@kernel/lib/api";
import { money, plural, tokens } from "@kernel/ds";

export const MID = "ux-agent-observability";

export interface Row {
  key: string; provider?: string; model?: string;
  sessions: number; passed: number; failed: number; running: number; cancelled: number; success_rate: number | null;
  median_s: number | null; p90_s: number | null;
  usd: number; usd_sessions: number; usd_per_session: number | null; tokens: number; tokens_per_session: number | null;
  premium_requests: number; premium_per_session: number | null;
  tool_calls: number; tool_calls_per_session: number | null; tool_errors: number; tool_error_rate: number | null;
  retries: number; rate_limit_waits: number; questions: number;
  top_tools: { tool: string; calls: number }[]; providers: string[]; models: string[]; last_at: string | null;
}

export interface SessionRow {
  run_id: string; run_title: string; workflow: string; index: number; role: string; step: string; step_label: string; item: string | null;
  provider: string; provider_label: string; model: string; started_at: string; finished_at: string | null; duration_s: number | null; status: string;
  usd: number; input_tokens: number; output_tokens: number; premium_requests: number; tool_calls: number; tool_errors: number; retries: number;
  rate_limit_waits: number; error: string | null;
}

export interface ToolError { ts: string; run_id: string; run_title: string; role: string; step: string; session: number; provider: string; tool: string; text: string }

export interface Stats {
  since: string; now: string; runs: number; total: Row;
  by_role: Row[]; by_provider: Row[]; by_model: Row[];
  tools: { tool: string; calls: number; errors: number }[];
  tool_errors: ToolError[]; slowest: SessionRow[]; most_expensive: SessionRow[];
  daily: { day: string; sessions: number; failed: number; usd: number; tool_calls: number; tool_errors: number }[];
}

export interface RoleDetail {
  role: string; since: string; stats: Row;
  daily: { day: string; sessions: number; passed: number; failed: number; usd: number; median_s: number | null }[];
  tools: { tool: string; calls: number }[]; sessions: SessionRow[]; tool_errors: ToolError[];
}

export interface Bar {
  id: string; lane: string; row: number; kind: "session" | "gate"; start: string; end: string; open: boolean; status: string;
  index?: number; step: string; step_label: string; item: string | null; round: number | null;
  provider?: string; model?: string; duration_s: number | null; usd?: number; tokens?: number; premium_requests?: number;
  tool_calls?: number; tool_errors?: number; retries?: number; rate_limit_waits?: number; error?: string | null; reason?: string;
}
export interface Mark { kind: "question" | "budget"; ts: string; answered_at: string | null; status: string; decision: string; by: string; text: string }
export interface Timeline {
  run_id: string; title: string; status: string; active: boolean; now: string; start: string | null; end: string | null;
  lanes: { id: string; kind: "role" | "checks"; label: string; rows: number }[]; bars: Bar[]; marks: Mark[];
}

export interface LiveSession {
  index: number; role: string; step: string; step_label: string; item: string | null; provider: string; provider_label: string; model: string;
  started_at: string; elapsed_s: number | null; status: string; tool_calls: number; tool_errors: number; usd: number;
  input_tokens: number; output_tokens: number; premium_requests: number; last_at: string;
  recent: { ts: string; tool: string; text: string; error?: boolean }[];
}
export interface Live { run_id: string; status: string; active: boolean; now: string; sessions: LiveSession[] }

export const fetchStats = (period: string) => api.module<Stats>(MID, `/stats?period=${period}`);
export const fetchRole = (role: string, period: string) => api.module<RoleDetail>(MID, `/roles/${encodeURIComponent(role)}?period=${period}`);
export const fetchTimeline = (runId: string) => api.module<Timeline>(MID, `/runs/${encodeURIComponent(runId)}/timeline`);
export const fetchLive = (runId: string) => api.module<Live>(MID, `/runs/${encodeURIComponent(runId)}/live`);

/** Cost of one session, in the unit its coding agent reports (never converted). */
export function sessionCost(s: { usd?: number; premium_requests?: number; input_tokens?: number; output_tokens?: number; tokens?: number }): string {
  if (s.usd && s.usd > 0) return money(s.usd);
  if (s.premium_requests) return plural(s.premium_requests, "premium request");
  const t = s.tokens ?? (s.input_tokens ?? 0) + (s.output_tokens ?? 0);
  return t ? `${tokens(t)} tokens` : "–";
}

/** What a session costs on average, in the row's own unit: dollars when its sessions report them. */
export function perSession(r: Row): string {
  if (r.usd_per_session != null) return money(r.usd_per_session);
  if (r.premium_per_session != null) return `${r.premium_per_session.toFixed(1)} premium req.`;
  if (r.tokens_per_session) return `${tokens(Math.round(r.tokens_per_session))} tokens`;
  return "–";
}

export function perSessionTitle(r: Row): string {
  const parts = [];
  if (r.usd_sessions) parts.push(`${money(r.usd)} over ${plural(r.usd_sessions, "session")} that report dollars`);
  if (r.premium_requests) parts.push(`${plural(r.premium_requests, "premium request")} in all`);
  if (r.tokens) parts.push(`${tokens(r.tokens)} tokens in all`);
  return parts.join("; ");
}

const MODELS: Record<string, string> = { "": "Default model" };
export const modelName = (m: string | null | undefined) => (m ? m : MODELS[""]);

/** Tool names as a person reads them. */
const TOOLS: Record<string, string> = {
  Bash: "Shell commands", Read: "Read a file", Write: "Write a file", Edit: "Edit a file", MultiEdit: "Edit a file", Glob: "Find files", Grep: "Search code",
  Agent: "Hand work to a teammate", Task: "Hand work to a teammate", WebFetch: "Read a web page", WebSearch: "Search the web", TodoWrite: "Update its to-do list",
  command_execution: "Shell commands", file_change: "Edit a file",
};
export const toolName = (t: string) => TOOLS[t] ?? t;
