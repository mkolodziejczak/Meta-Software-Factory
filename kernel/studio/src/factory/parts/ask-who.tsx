// Who a conversation is with: a team (its lead answers and brings in the others when needed) or,
// when the factory has them, a standing agent.

import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { v } from "../../lib/v";
import { useFeatures } from "../../modules/registry";

export interface WhoOption {
  value: string; // team:<id> | agent:<id>
  name: string;
  icon: string;
  kind: "team" | "agent";
  /** Who actually answers, in a few words. */
  answers: string;
  description: string;
}

export function useWho() {
  const has = useFeatures();
  const standing = has("standing_agents");
  const teams = useQuery({ queryKey: ["teams"], queryFn: api.teams, staleTime: 60_000 });
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.agents, enabled: standing, staleTime: 60_000 });
  const workflows = useQuery({ queryKey: ["workflows"], queryFn: v.workflows, staleTime: 60_000 });
  const options: WhoOption[] = [
    ...(teams.data ?? []).map((t) => {
      const lead = t.roles.find((r) => r.id === "lead");
      const leadLabel = lead?.label || "the lead";
      return {
        value: `team:${t.id}`, name: t.name, icon: t.icon || "", kind: "team" as const,
        answers: t.roles.length > 1 ? `${cap(leadLabel)} answers and brings in the team when needed` : `${cap(leadLabel)} answers`,
        description: t.description,
      };
    }),
    ...(standing ? (agents.data ?? []).map((a) => ({
      value: `agent:${a.id}`, name: a.label || a.id, icon: a.icon || "", kind: "agent" as const,
      answers: "A standing agent, answering from its own memory", description: a.description,
    })) : []),
  ];
  // The factory's lead: the team of its main workflow, else the first team.
  const mainTeam = workflows.data?.find((w) => w.default_team)?.default_team;
  const fallback = options.find((o) => o.value === `team:${mainTeam}`)?.value ?? options[0]?.value ?? "";
  const find = (value: string | null | undefined): WhoOption | undefined => options.find((o) => o.value === value);
  const label = (value: string | null | undefined): string => {
    const o = find(value);
    if (o) return o.name;
    if (!value) return "Unknown";
    return value.replace(/^(team|agent):/, "");
  };
  return { options, find, label, fallback, loading: teams.isLoading };
}

const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);

/** Plain text of a Markdown message, for one-line previews. */
export function plainText(md: string | null | undefined): string {
  return (md ?? "")
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/^[#>\-*+\s]+/gm, "")
    .replace(/[*_~]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}
