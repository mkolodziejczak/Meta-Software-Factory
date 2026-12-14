// Typed client for the Work screens' own endpoints (engine server/views_work.py, under /api/v).

import { req } from "./api";
import type { InboxItem } from "./api";
import type { WorkItem } from "./v";

export type WorkBucket = "all" | "active" | "done" | "failed";

export interface WorkListItem extends WorkItem {
  workflow_name: string | null;
  pinned: boolean;
}

export interface WorkList {
  items: WorkListItem[];
  counts: Record<WorkBucket, number>;
  workflows: { id: string; name: string | null }[];
}

export interface AgentSession {
  index: number; key: string; role: string; step: string; step_label: string; item: string | null; round: number | null;
  provider: string; provider_label: string; model: string; started_at: string | null; finished_at: string | null; duration_s: number | null;
  status: string; usd: number; input_tokens: number; output_tokens: number; premium_requests: number; turns: number; tool_calls: number;
  rate_limit_waits: number; transcript: string | null; has_prompt: boolean; output: string; error: string | null;
}

export type TranscriptEntry =
  | { ts: string; kind: "text" | "thinking" | "notice" | "error"; text: string }
  | { ts: string; kind: "tool"; tool: string; text: string; input: unknown; output: string | null; is_error: boolean }
  | { ts: string; kind: "result"; text: string; is_error: boolean };

export interface SessionDetail { session: AgentSession; prompt: string | null; entries: TranscriptEntry[] }

export interface ConversationMessage {
  id: string; ts: string; kind: "delegate" | "reply" | "notice" | "message" | "answer" | "channel" | "handoff" | "question" | "your_answer" | "consult" | "tell";
  from: string; to: string; title: string; body: string; step: string | null; step_label: string | null; item: string | null;
  pending?: boolean; is_error?: boolean; artifact?: string; child_run?: string; msg_kind?: string;
}

export interface Conversation { messages: ConversationMessage[]; participants: { id: string; count: number }[] }

export interface InboxEntryFull extends InboxItem {
  run: { run_id: string; title: string; task: string | null; status: string; workflow: string; workflow_name: string | null } | null;
  step_label: string | null;
  context: { artifact: string; step: string; step_label: string; excerpt: string; truncated: boolean } | null;
  needs_you: boolean;
}

export const vw = {
  work: (p: { status?: WorkBucket; q?: string; workflow?: string } = {}) =>
    req<WorkList>(`/api/v/work/items?${new URLSearchParams(Object.entries(p).filter(([k, x]) => x && !(k === "status" && x === "all")) as [string, string][])}`),
  sessions: (id: string) => req<AgentSession[]>(`/api/v/runs/${id}/sessions`),
  session: (id: string, index: number) => req<SessionDetail>(`/api/v/runs/${id}/sessions/${index}`),
  conversation: (id: string) => req<Conversation>(`/api/v/runs/${id}/conversation`),
  inbox: (state: "open" | "unread" | "all") => req<{ items: InboxEntryFull[]; unread: number; needs_you: number }>(`/api/v/inbox/items?state=${state}`),
};
