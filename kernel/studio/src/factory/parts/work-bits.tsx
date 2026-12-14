// Small pieces the Work screens share: names for workflows, teams and roles, and a run's spend.

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { v, type WorkItem } from "../../lib/v";
import { humanize, spendUnit } from "../../ds";

export const ACTIVE = ["running", "pending", "paused", "waiting_rate_limit"];
export const isActive = (status: string | null | undefined) => ACTIVE.includes(status ?? "");

/** Workflow id -> its name ("tdd" -> "Test-first (TDD)"), from the factory's workflows. */
export function useWorkflowNames(): (id: string | null | undefined) => string {
  const q = useQuery({ queryKey: ["workflows"], queryFn: v.workflows, staleTime: 60_000 });
  const names = Object.fromEntries((q.data ?? []).map((w) => [w.id, w.name]));
  return (id) => (id ? names[id] ?? (id === "solo" || id === "chat" ? "No fixed workflow" : humanize(id)) : "No fixed workflow");
}

export function useTeamNames(): (id: string | null | undefined) => string | null {
  const q = useQuery({ queryKey: ["teams"], queryFn: api.teams, staleTime: 60_000 });
  const names = Object.fromEntries((q.data ?? []).map((t) => [t.id, t.name]));
  return (id) => {
    if (!id) return null;
    if (id.startsWith("agent:")) return humanize(id.slice(6));
    return names[id] ?? humanize(id);
  };
}

/** A role id as people read it: "test_designer" -> "Test designer", "lead" -> "Lead". */
export function roleName(id: string | null | undefined): string {
  if (!id) return "Someone";
  return humanize(id.replace(/^(explore|configure)_/, ""));
}

export function spendOf(item: Pick<WorkItem, "cost_usd" | "premium_requests" | "tokens">): string {
  return spendUnit({ usd: item.cost_usd, premium_requests: item.premium_requests, input_tokens: item.tokens });
}

/** A step label that is still an id ("analyze_partition") reads as words. */
export function stepName(label: string | null | undefined): string {
  if (!label) return "";
  return /^[a-z0-9_]+$/.test(label) ? humanize(label) : label;
}

/** A check's reason is "name: what; name: what": one line per check, with its name as words. */
export function splitReasons(reason: string): { check: string | null; text: string }[] {
  return reason.split(/;\s+(?=[a-z0-9_]+:)/).map((part) => {
    const m = part.match(/^([a-z0-9_]+):\s*(.*)$/s);
    return m ? { check: humanize(m[1]), text: m[2] } : { check: null, text: part };
  });
}

/** A title cut from the task mid-word reads as cut: it ends in an ellipsis. */
export function displayTitle(item: Pick<WorkItem, "title" | "task">): string {
  const t = item.title ?? "";
  if (t.length >= 85 && item.task && item.task.length > t.length && item.task.startsWith(t) && !t.endsWith("…")) return `${t.replace(/[\s,;:.(]+\S{0,12}$/, "").trimEnd()}…`;
  return t;
}
