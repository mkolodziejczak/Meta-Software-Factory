// Typed client for the insight screens' own endpoints (engine server/views_insight.py) and the
// richer shape of /api/v/quality (engine swarm/insights.py).

import { req, type RecipeSpec } from "./api";
import type { Upcoming, WorkItem } from "./v";
import type { LineStep } from "../ds";

export interface LiveStep extends LineStep { started_at?: string | null; attempts?: number }

export interface Action { ts: string | null; agent: string | null; step: string | null; text: string }

export interface LiveRun extends WorkItem {
  steps: LiveStep[]; current_step: string | null; current_step_started_at: string | null; last_event_at: string | null;
  actions: Action[]; paused_on?: string | null;
}

export interface ActivityView {
  live: LiveRun[];
  queue: { max_concurrent: number; active: number; queued: WorkItem[] };
  recent: WorkItem[];
  now: string;
}

export interface FeedEvent {
  id: string; ts: string; seq?: number; kind: string; run_id: string; level?: string; phase_id?: string | null; agent_id?: string | null;
  message: string; item?: string | null; round?: number | null; data: Record<string, any>;
}

export interface CheckStat {
  gate: string; label: string; about: string; kind: "check" | "step"; runs: number; passed: number; failed: number; pass_rate: number | null;
  workflows: string[]; last_at: string | null;
  last_failures: { run_id: string; title: string; ts: string; reason: string; phase: string; workflow?: string }[];
}

export interface QualityView {
  since: string; runs: number; outcomes: Record<string, number>; success_rate: number | null;
  checks: { passed: number; failed: number };
  gates: CheckStat[];
  daily: { day: string; passed: number; failed: number }[];
  retries_by_step: { step: string; label: string; retries: number; runs: number; workflows: string[] }[];
  people: { asked: number; approvals: number; rejected: number; revised: number; unanswered: number; median_wait_s: number | null };
}

export type ScheduledRun = WorkItem & { recipe: string; trigger: string | null };

export interface SavedTask extends RecipeSpec {
  last_run: ScheduledRun | null;
  run_count: number;
  schedule_state: { last_fired?: string; last_decision?: string; error?: string; pending?: string; last_run_id?: string };
}

export interface SchedulesView {
  feature: boolean; enabled: boolean; setting: boolean; timezone: string;
  recipes: SavedTask[]; upcoming: Upcoming[]; history: ScheduledRun[]; now: string;
  /** The next days in the factory's timezone, each task once per day with how often it starts. */
  week: { day: string; items: { recipe: string; name: string; icon?: string | null; count: number; first: string; last: string; times: string[] }[] }[];
}

export const vi = {
  activity: () => req<ActivityView>("/api/v/insight/activity"),
  feed: (hours = 72, limit = 150) => req<{ events: FeedEvent[]; titles: Record<string, string> }>(`/api/v/insight/feed?hours=${hours}&limit=${limit}`),
  quality: (period = "30d") => req<QualityView>(`/api/v/quality?period=${period}`),
  schedules: (days = 7) => req<SchedulesView>(`/api/v/insight/schedules?days=${days}`),
};
