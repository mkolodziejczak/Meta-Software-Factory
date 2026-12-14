// The live feed of notable events across every run: history from the server first, then what the
// factory's event stream delivers. Events are told in words, with icon and label (never colour alone).

import { useEffect, useMemo, useReducer, useRef } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { CheckCircle2, CircleDot, Clock, Flag, HelpCircle, MessageCircleReply, PauseCircle, Play, PlayCircle, XCircle } from "lucide-react";
import { useSwarmFeed } from "../../lib/live";
import { vi, type FeedEvent } from "../../lib/v_insight";
import { clock, humanize } from "../../ds";

export type FeedFilter = "all" | "steps" | "checks" | "questions" | "runs";

export const FEED_FILTERS: { id: FeedFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "steps", label: "Steps" },
  { id: "checks", label: "Checks" },
  { id: "questions", label: "Questions" },
  { id: "runs", label: "Runs" },
];

const NOTABLE = new Set(["run.started", "run.resumed", "run.finished", "run.failed", "run.cancelled", "run.paused", "phase.started", "phase.finished",
  "phase.failed", "gate.verdict", "question.asked", "question.answered", "ratelimit.wait"]);

const group = (k: string): FeedFilter => (k.startsWith("run.") || k === "ratelimit.wait" ? "runs" : k.startsWith("phase.") ? "steps" : k === "gate.verdict" ? "checks" : "questions");

export interface FeedLine {
  e: FeedEvent;
  tone: "pass" | "fail" | "run" | "wait" | "neutral" | "warn";
  icon: ReactNode;
  text: string;
  detail?: string;
  problem: boolean;
  link?: string;
}

/** Merges the server's history with live events, keeps the notable ones and tells each in words. */
export function useFeed(): { lines: FeedLine[]; titles: Record<string, string>; connected: boolean; loading: boolean; latestTs: string | null } {
  const history = useQuery({ queryKey: ["insight-feed"], queryFn: () => vi.feed(72, 200), refetchInterval: 60_000 });
  const { events: live, connected } = useSwarmFeed();
  const titles = useRef<Record<string, string>>({});
  if (history.data) Object.assign(titles.current, history.data.titles);
  const merged = useMemo(() => {
    const seen = new Set<string>();
    const all: FeedEvent[] = [];
    for (const e of [...live].reverse()) if (NOTABLE.has(e.kind) && e.id && !seen.has(e.id) && e.level !== "debug") { seen.add(e.id); all.push(e as unknown as FeedEvent); }
    for (const e of history.data?.events ?? []) if (!seen.has(e.id)) { seen.add(e.id); all.push(e); }
    all.sort((a, b) => (b.ts || "").localeCompare(a.ts || ""));
    return all;
  }, [live, history.data]);
  const lines = useMemo(() => describe(merged), [merged]);
  return { lines, titles: titles.current, connected, loading: history.isLoading, latestTs: merged[0]?.ts ?? null };
}

function short(s: string | null | undefined, n = 140): string {
  const t = (s ?? "").replace(/\s+/g, " ").trim();
  return t.length > n ? `${t.slice(0, n - 1)}…` : t;
}

function describe(events: FeedEvent[]): FeedLine[] {
  // A step's kind and label are known from its "started" event (gate steps are told by their verdict).
  const kinds = new Map<string, string>();
  const labels = new Map<string, string>();
  for (const e of events) {
    if (e.kind === "phase.started" && e.phase_id) {
      kinds.set(`${e.run_id}:${e.phase_id}`, e.data?.type ?? "agent");
      labels.set(`${e.run_id}:${e.phase_id}`, e.message);
    }
  }
  const out: FeedLine[] = [];
  for (const e of events) {
    const key = `${e.run_id}:${e.phase_id}`;
    const stepKind = kinds.get(key) ?? (e.phase_id?.endsWith("_gates") ? "gate" : "agent");
    const raw = labels.get(key) ?? e.message;
    const label = /^[a-z0-9_]+$/.test(raw) ? humanize(raw) : raw; // steps without a title are named by their id
    const item = e.item ? ` (${e.item})` : "";
    switch (e.kind) {
      case "run.started": out.push({ e, tone: "run", icon: <PlayCircle size={15} />, text: "Run started", detail: short(e.message), problem: false }); break;
      case "run.resumed": out.push({ e, tone: "run", icon: <Play size={15} />, text: "Run continued", problem: false }); break;
      case "run.finished": out.push({ e, tone: "pass", icon: <Flag size={15} />, text: "Run finished", detail: short(e.message), problem: false }); break;
      case "run.failed": out.push({ e, tone: "fail", icon: <XCircle size={15} />, text: "Run failed", detail: short(e.message), problem: true }); break;
      case "run.cancelled": out.push({ e, tone: "neutral", icon: <XCircle size={15} />, text: "Run cancelled", problem: false }); break;
      case "run.paused": out.push({ e, tone: "wait", icon: <PauseCircle size={15} />, text: "Waiting for you", detail: short(e.message), problem: true, link: "/inbox" }); break;
      case "ratelimit.wait": out.push({ e, tone: "warn", icon: <Clock size={15} />, text: "Waiting for the coding agent's usage limit", detail: short(e.message), problem: true }); break;
      case "phase.started":
        if (stepKind === "gate") break;
        out.push({ e, tone: "run", icon: <CircleDot size={15} />, text: `Step started: ${short(label, 80)}${item}`, problem: false });
        break;
      case "phase.finished":
        if (stepKind === "gate") break;
        out.push({ e, tone: "pass", icon: <CheckCircle2 size={15} />, text: `Step done: ${short(label, 80)}${item}`, problem: false });
        break;
      case "phase.failed": out.push({ e, tone: "fail", icon: <XCircle size={15} />, text: `Step failed: ${short(label, 80)}${item}`, detail: short(e.message), problem: true }); break;
      case "gate.verdict": {
        const passed = Boolean(e.data?.passed);
        const name = label.startsWith("Check: ") ? `Checks (${label.slice(7)})` : label;
        out.push({ e, tone: passed ? "pass" : "fail", icon: passed ? <CheckCircle2 size={15} /> : <XCircle size={15} />, text: `${passed ? "Passed" : "Failed"}: ${short(name, 80)}`, detail: short(e.data?.reason ?? e.message.replace(/^(PASS|FAIL) /, "")), problem: !passed });
        break;
      }
      case "question.asked": out.push({ e, tone: "wait", icon: <HelpCircle size={15} />, text: "Asked you a question", detail: short(e.message), problem: true, link: "/inbox" }); break;
      case "question.answered": out.push({ e, tone: "neutral", icon: <MessageCircleReply size={15} />, text: "Question answered", detail: short(e.message), problem: false }); break;
    }
  }
  return out;
}

export function filterLines(lines: FeedLine[], f: FeedFilter, problemsOnly: boolean): FeedLine[] {
  return lines.filter((l) => (f === "all" || group(l.e.kind) === f) && (!problemsOnly || l.problem));
}

const toneCls = { pass: "text-pass", fail: "text-fail", run: "text-run", wait: "text-wait", warn: "text-warn", neutral: "text-ink-3" } as const;

/** The feed as a list grouped by day; each line links to its run. */
export function FeedList({ lines, titles, limit = 80 }: { lines: FeedLine[]; titles: Record<string, string>; limit?: number }) {
  const shown = lines.slice(0, limit);
  const today = new Date().toDateString();
  let lastDay = "";
  return (
    <ol className="relative">
      {shown.map((l) => {
        const d = new Date(l.e.ts);
        const dayKey = d.toDateString();
        const head = dayKey !== lastDay ? (dayKey === today ? "Today" : d.toLocaleDateString([], { weekday: "long", day: "numeric", month: "short" })) : null;
        lastDay = dayKey;
        return (
          <li key={l.e.id}>
            {head && <div className="pb-1.5 pt-3 text-[12px] font-medium text-ink-3 first:pt-0">{head}</div>}
            <div className="flex gap-2.5 py-1.5">
              <span className={clsx("mt-[2px] shrink-0", toneCls[l.tone])} aria-hidden>{l.icon}</span>
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline gap-2">
                  <span className="min-w-0 flex-1 text-[13px] text-ink">{l.link ? <Link to={l.link} className="hover:underline">{l.text}</Link> : l.text}</span>
                  <time className="shrink-0 text-[11.5px] tabular-nums text-ink-3" dateTime={l.e.ts} title={d.toLocaleString()}>{clock(l.e.ts)}</time>
                </div>
                {l.detail && l.detail !== titles[l.e.run_id] && <div className="mt-0.5 line-clamp-2 text-[12px] text-ink-2">{l.detail}</div>}
                <Link to={`/work/${l.e.run_id}`} className="mt-0.5 block truncate text-[12px] text-ink-3 hover:text-brand-ink hover:underline">{titles[l.e.run_id] ?? l.e.run_id}</Link>
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** Re-render every `ms` so elapsed times tick while nothing else changes. */
export function useTick(ms = 1000): number {
  const [n, bump] = useReducer((x: number) => x + 1, 0);
  useEffect(() => {
    const t = setInterval(bump, ms);
    return () => clearInterval(t);
  }, [ms]);
  return n;
}
