// Types and fetchers of /api/m/ux-budgets (engine/budgets.py) and the words shared by its views.

import { api } from "@kernel/lib/api";
import { money } from "@kernel/ds";

export const MID = "ux-budgets";

export interface Period {
  scope: "day" | "week"; label: string; limit: number; spent: number; remaining: number | null; projected: number; period_end: string;
  reached: boolean; hit_at: string | null;
}
export interface ActiveRun { run_id: string; title: string; status: string; spent: number; ceiling: number; remaining: number }
export interface RunLimit {
  scope: string; label?: string; workflow?: string; limit: number; active: ActiveRun[]; recent_runs: number; median_run_usd: number | null; max_run_usd: number | null;
  over: number; last: { run_id: string; title: string; spent: number; at: string | null } | null;
}
export interface Limits { run_usd: number; day_usd: number; week_usd: number; action: string; warn_pct: number; workflows: Record<string, number>; timezone: string; any: boolean }
export interface Status {
  now: string; limits: Limits; any_limit: boolean; periods: Period[]; run: RunLimit | null; workflows: RunLimit[];
  forecast: {
    rate_usd_per_hour: number; rate_window_h: number; rate_window_usd: number; week_start: string; week_end: string; day_start: string;
    projected_week_usd: number; projected_day_usd: number; series: { t: string; usd: number }[]; projection: { t: string; usd: number }[];
  };
  other_units: { provider: string; tokens: number; premium_requests: number; sessions: number }[];
}
export interface HistoryItem {
  kind: "warning" | "pause" | "stop" | "over"; ts: string; run_id: string; title: string; workflow: string; run_status: string;
  scope?: string | null; label?: string; spent?: number; ceiling?: number; pct?: number; text: string;
  question_id?: string; status?: string; decision?: string; answered_by?: string; answered_at?: string | null; extra_usd?: number | null;
}
export interface Burn {
  run_id: string; title: string; status: string; workflow: string; unit: "usd" | "tokens" | "premium_requests"; start: string | null; end: string | null; now: string;
  total_usd: number; total_tokens: number; total_premium_requests: number;
  points: { t: string; usd: number; tokens: number; premium_requests: number; provider: string }[];
  limits: { scope: string; label: string; limit: number; ceiling: number; steps?: { t: string | null; usd: number }[] }[]; extensions: Record<string, number>;
  marks: { kind: "warning" | "pause" | "stop" | "over"; ts: string; text: string; status?: string; decision?: string; answered_by?: string; answered_at?: string | null; spent?: number }[];
  action: string; warn_pct: number;
}
export interface LimitsForm { run_usd: number; day_usd: number; week_usd: number; action: string; warn_pct: number; workflows: Record<string, number>; timezone?: string }

export const fetchStatus = () => api.module<Status>(MID, "/status");
export const fetchHistory = (days = 90) => api.module<{ since: string; items: HistoryItem[] }>(MID, `/history?days=${days}`);
export const fetchBurn = (runId: string) => api.module<Burn>(MID, `/runs/${encodeURIComponent(runId)}/burn`);
export const fetchLimits = () => api.module<LimitsForm>(MID, "/limits");
export const saveLimits = (body: Partial<LimitsForm>) => api.module<LimitsForm>(MID, "/limits", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

/** "on Thursday at 14:00" (this week), "today at 18:00", "tomorrow at 09:00". */
export function when(iso: string, now = new Date()): string {
  const d = new Date(iso);
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(d) - day(now)) / 86400_000);
  const time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (diff === 0) return `today at ${time}`;
  if (diff === 1) return `tomorrow at ${time}`;
  return `on ${d.toLocaleDateString([], { weekday: "long" })} at ${time}`;
}

/** The forecast sentence for a period limit. */
export function pace(p: Period, rate: number): string {
  if (!p.limit) return rate > 0 ? `Projected ${money(p.projected)} by the end of ${p.scope === "day" ? "the day" : "the week"}.` : "";
  if (p.reached) return "The limit is reached.";
  if (rate <= 0) return "Nothing spent lately, so no forecast.";
  if (p.hit_at) return `At this pace the ${p.scope === "day" ? "daily" : "weekly"} limit is reached ${when(p.hit_at)}.`;
  return `At this pace it is not reached: ${money(p.projected)} by the end of ${p.scope === "day" ? "the day" : "the week"}.`;
}

export const ACTION_WORDS: Record<string, string> = { pause: "pauses and asks you", stop: "stops the run", alert: "only alerts" };

/** Dollar ticks that keep their fraction when the step has one: $0, $2.5, $5, $12.5, $1.2k. */
export function moneyTick(usd: number): string {
  if (usd >= 1000) return `$${(usd / 1000).toFixed(usd >= 10000 ? 0 : 1)}k`;
  if (Number.isInteger(usd)) return `$${usd}`;
  return `$${usd < 1 ? usd.toFixed(2) : String(Math.round(usd * 100) / 100)}`;
}
