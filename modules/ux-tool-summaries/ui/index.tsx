// Tool summaries: a run told as a readable story. The Summary tab groups what happened by step and
// by agent (what agents said, the actions they took as sentences, team messages, checks); the Now
// panel and the Home card show what is going on at this moment.

import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import {
  AlertTriangle, ArrowRight, BookOpen, CheckCircle2, Clock, FilePen, FileText, HelpCircle, Mail, MessageSquareReply,
  Search, Sparkles, Terminal, Users, XCircle,
} from "lucide-react";
import { api } from "@kernel/lib/api";
import type { RunView } from "@kernel/lib/v";
import type { StudioModule } from "@kernel/modules/types";
import { Badge, Card, EmptyState, ErrorNote, Loading, Markdown, Segmented, StatusIcon, clock, duration, humanize, plural, since } from "@kernel/ds";

const MID = "ux-tool-summaries";

type Kind = "step" | "skipped" | "failed" | "started" | "tool" | "say" | "thought" | "finished" | "gate" | "team" | "question" | "answer" | "wait" | "run" | "narration";

interface Item {
  seq: number | null; ts?: string; agent: string; phase: string; kind: Kind; text: string;
  tool?: string; type?: string; ok?: boolean; to?: string; status?: string; duration_s?: number; cost_usd?: number;
}
interface Timeline { run_id: string; status: string | null; title: string | null; workspace: string; items: Item[] }
interface Now { run_id: string; status: string | null; title: string | null; step: Item | null; said: Item | null; recent: Item[] }

const liveStatus = (s: string | null | undefined) => s === "running" || s === "pending" || s === "waiting_rate_limit";

function useTimeline(runId: string, live: boolean) {
  return useQuery({
    queryKey: [MID, "timeline", runId],
    queryFn: () => api.module<Timeline>(MID, `/runs/${encodeURIComponent(runId)}`),
    refetchInterval: live ? 3000 : false,
  });
}

/** Who did it, as people would say it. */
const who = (agent: string) => (agent ? humanize(agent) : "The factory");

function ToolIcon({ item }: { item: Item }) {
  const t = item.text;
  const cls = "mt-[3px] shrink-0 text-ink-3";
  if (t.startsWith("Edited") || t.startsWith("Wrote")) return <FilePen size={13} className={cls} />;
  if (t.startsWith("Read the page")) return <BookOpen size={13} className={cls} />;
  if (t.startsWith("Read") || t.startsWith("Listed")) return <FileText size={13} className={cls} />;
  if (t.startsWith("Searched")) return <Search size={13} className={cls} />;
  if (t.startsWith("Handed work")) return <Users size={13} className={cls} />;
  if (t.startsWith("Asked you")) return <HelpCircle size={13} className={cls} />;
  if (t.startsWith("Messaged") || t.startsWith("Checked the team") || t.startsWith("Read its messages")) return <Mail size={13} className={cls} />;
  return <Terminal size={13} className={cls} />;
}

/** Inline `code` in a sentence, rendered as code. */
function Sentence({ text }: { text: string }) {
  const parts = text.split(/(`[^`]+`)/g);
  return <>{parts.map((p, i) => p.startsWith("`") && p.endsWith("`") && p.length > 2
    ? <code key={i} className="rounded bg-sunk px-1 font-mono text-[11.5px] text-ink">{p.slice(1, -1)}</code>
    : <span key={i}>{p}</span>)}</>;
}

// ---------------------------------------------------------------------------
// Grouping: steps, then runs of one agent inside a step, then runs of actions
// ---------------------------------------------------------------------------

interface StepGroup { key: string; phase: string; title: string; type: string; start?: string; end?: string; blocks: Block[]; actions: number }
type Block = { kind: "agent"; agent: string; entries: Entry[] } | { kind: "item"; item: Item };
type Entry = { kind: "tools"; items: Item[] } | { kind: "item"; item: Item };

function group(items: Item[]): StepGroup[] {
  const steps: StepGroup[] = [];
  let cur: StepGroup | null = null;
  const open = (phase: string, title: string, type: string, ts?: string) => {
    cur = { key: `${phase}-${steps.length}`, phase, title, type, start: ts, blocks: [], actions: 0 };
    steps.push(cur);
    return cur;
  };
  for (const it of items) {
    if (it.kind === "started" || it.kind === "finished" && !it.text) {
      if (cur && it.ts) (cur as StepGroup).end = it.ts;
      continue;
    }
    if (it.kind === "step") { open(it.phase, it.text, it.type ?? "agent", it.ts); continue; }
    const g: StepGroup = cur ?? open(it.phase || "start", it.phase ? humanize(it.phase) : "Start", "agent", it.ts);
    if (it.ts) g.end = it.ts;
    const agentKinds: Kind[] = ["tool", "say", "thought", "narration"];
    if (agentKinds.includes(it.kind)) {
      if (it.kind === "tool") g.actions++;
      const last = g.blocks[g.blocks.length - 1];
      const block = last && last.kind === "agent" && last.agent === it.agent ? last : null;
      const b = block ?? (() => { const nb: Block = { kind: "agent", agent: it.agent, entries: [] }; g.blocks.push(nb); return nb; })();
      if (b.kind !== "agent") continue;
      const lastE = b.entries[b.entries.length - 1];
      if (it.kind === "tool" && lastE && lastE.kind === "tools") lastE.items.push(it);
      else b.entries.push(it.kind === "tool" ? { kind: "tools", items: [it] } : { kind: "item", item: it });
    } else {
      g.blocks.push({ kind: "item", item: it });
    }
  }
  return steps;
}

// ---------------------------------------------------------------------------
// The Summary tab
// ---------------------------------------------------------------------------

function SummaryTab({ runId, run }: { runId: string; run: RunView }) {
  const live = liveStatus(run?.item?.status);
  const q = useTimeline(runId, live);
  const [mode, setMode] = useState<"all" | "story">("all");
  const steps = useMemo(() => group(q.data?.items ?? []), [q.data]);
  const statusOf = useMemo(() => Object.fromEntries((run?.steps ?? []).map((s) => [s.id, s.status])), [run?.steps]);

  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={4} />;
  const items = q.data.items;
  if (!items.length) {
    return <EmptyState title={live ? "Nothing to tell yet" : "This run left no activity to summarise"}>
      {live ? "The summary fills in as the agents work: what they say, the files they read and change, the commands they run and the checks." : "Runs record what their agents did as they work; this one has no recorded steps."}
    </EmptyState>;
  }
  const actions = items.filter((i) => i.kind === "tool").length;
  const gates = items.filter((i) => i.kind === "gate");
  const agents = [...new Set(items.filter((i) => i.agent && ["tool", "say", "team"].includes(i.kind)).map((i) => i.agent))];
  const last = items[items.length - 1];

  return (
    <div className="max-w-[880px]">
      <div className="mb-5 flex flex-wrap items-center gap-x-4 gap-y-2">
        <p className="min-w-0 flex-1 text-[13px] text-ink-2">
          {plural(steps.filter((s) => s.type !== "gate").length, "step")}, {plural(actions, "action")}
          {agents.length ? ` by ${agents.map(humanize).join(", ")}` : ""}
          {gates.length ? `, ${plural(gates.length, "check")} (${gates.filter((g) => g.ok).length} passed)` : ""}.
          {live && last?.ts ? <span className="text-ink-3"> Last activity {since(last.ts)}.</span> : null}
        </p>
        <Segmented size="sm" value={mode} onChange={setMode} items={[{ id: "all", label: "Everything" }, { id: "story", label: "What they said" }]} />
      </div>
      <ol className="relative">
        {steps.map((s, i) => (
          <StepBlock key={s.key} step={s} status={statusOf[s.phase] ?? (live && i === steps.length - 1 ? "running" : "passed")} mode={mode} last={i === steps.length - 1} />
        ))}
      </ol>
    </div>
  );
}

function StepBlock({ step, status, mode, last }: { step: StepGroup; status: string; mode: "all" | "story"; last: boolean }) {
  const isGate = step.type === "gate";
  const verdict = step.blocks.find((b) => b.kind === "item" && b.item.kind === "gate");
  const took = step.start && step.end ? (new Date(step.end).getTime() - new Date(step.start).getTime()) / 1000 : null;
  if (isGate) {
    const v = verdict?.kind === "item" ? verdict.item : null;
    return (
      <li className="relative flex gap-3 pb-5 pl-0">
        <Rail last={last} />
        <span className="relative z-[1] mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center bg-page">
          <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden><rect x="2.6" y="2.6" width="8.8" height="8.8" transform="rotate(45 7 7)" rx="1.2"
            fill={v ? (v.ok ? "var(--color-pass)" : "var(--color-fail)") : "transparent"} stroke={v ? (v.ok ? "var(--color-pass)" : "var(--color-fail)") : "var(--color-ink-3)"} strokeWidth="1.6" /></svg>
        </span>
        <div className="min-w-0 flex-1 text-[13px]">
          <span className="font-medium text-ink">{step.title}</span>
          <span className={clsx("ml-2", v ? (v.ok ? "text-pass" : "text-fail") : "text-ink-3")}>{v ? (v.ok ? "Passed" : "Failed") : "Checking"}</span>
          {v?.text && <div className="mt-0.5 text-[12.5px] text-ink-2">{v.text.replace(/^(PASS|FAIL)\s+/, "")}</div>}
        </div>
      </li>
    );
  }
  const blocks = mode === "story"
    ? step.blocks.map((b) => (b.kind === "agent" ? { ...b, entries: b.entries.filter((e) => e.kind === "item") } : b)).filter((b) => b.kind !== "agent" || b.entries.length)
    : step.blocks;
  return (
    <li className="relative flex gap-3 pb-6">
      <Rail last={last} />
      <span className="relative z-[1] mt-[3px] flex h-5 w-5 shrink-0 items-start justify-center bg-page"><StatusIcon status={status} size={15} /></span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-baseline gap-x-3">
          <h3 className="text-[14.5px] font-[650] text-ink">{step.title}</h3>
          <span className="text-[12px] text-ink-3">
            {step.start ? clock(step.start) : ""}{took && took > 1 ? ` · ${duration(took)}` : ""}{step.actions ? ` · ${plural(step.actions, "action")}` : ""}
          </span>
        </div>
        <div className="mt-2 space-y-3">
          {blocks.length ? blocks.map((b, i) => b.kind === "agent" ? <AgentBlock key={i} agent={b.agent} entries={b.entries} /> : <EventRow key={i} item={b.item} />)
            : <div className="text-[12.5px] text-ink-3">{mode === "story" ? "Nothing said in this step." : "No activity recorded."}</div>}
        </div>
      </div>
    </li>
  );
}

function Rail({ last }: { last: boolean }) {
  return last ? null : <span className="absolute bottom-0 left-[9.5px] top-6 w-px bg-rule" aria-hidden />;
}

function AgentBlock({ agent, entries }: { agent: string; entries: Entry[] }) {
  return (
    <div>
      <div className="mb-1 text-[12px] font-medium text-ink-2">{who(agent)}</div>
      <div className="space-y-2 border-l-2 border-rule pl-3">
        {entries.map((e, i) => e.kind === "tools" ? <ToolRun key={i} items={e.items} /> : <AgentItem key={i} item={e.item} />)}
      </div>
    </div>
  );
}

function AgentItem({ item }: { item: Item }) {
  if (item.kind === "narration") {
    return (
      <div className="flex gap-2 rounded-[var(--radius-sm)] bg-brand-soft px-3 py-2 text-[13px] text-ink">
        <Sparkles size={14} className="mt-[3px] shrink-0 text-brand-ink" aria-label="Narration" />
        <span>{item.text}</span>
      </div>
    );
  }
  if (item.kind === "thought") return <div className="text-[13px] italic text-ink-2"><Markdown text={item.text} className="[&_p]:my-0.5" /></div>;
  return <Said text={item.text} />;
}

/** What an agent said; long hand-offs fold to their first lines. */
function Said({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const long = text.length > 650 || text.split("\n").length > 12;
  return (
    <div className="text-[13.5px] text-ink">
      <div className={clsx("relative", long && !open && "max-h-[190px] overflow-hidden")}>
        <Markdown text={text} className="[&_p]:my-1 [&>*:first-child]:mt-0 [&>*:last-child]:mb-0" />
        {long && !open && <div className="pointer-events-none absolute inset-x-0 bottom-0 h-14 bg-gradient-to-t from-page to-transparent" />}
      </div>
      {long && <button className="mt-1 text-[12.5px] text-brand-ink hover:underline" onClick={() => setOpen(!open)} aria-expanded={open}>{open ? "Show less" : "Show all of it"}</button>}
    </div>
  );
}

function ToolRun({ items }: { items: Item[] }) {
  const [open, setOpen] = useState(false);
  const limit = 4;
  const shown = open || items.length <= limit + 1 ? items : items.slice(0, limit);
  return (
    <ul className="space-y-0.5">
      {shown.map((it, i) => (
        <li key={i} className="flex gap-2 text-[12.5px] leading-[1.55] text-ink-2">
          <ToolIcon item={it} />
          <span className="min-w-0 flex-1 break-words"><Sentence text={it.text} /></span>
          {it.ts && <span className="shrink-0 pl-2 text-[11px] tabular-nums text-ink-3">{clock(it.ts)}</span>}
        </li>
      ))}
      {shown.length < items.length && (
        <li><button className="ml-5 text-[12px] text-brand-ink hover:underline" onClick={() => setOpen(true)}>Show {items.length - shown.length} more</button></li>
      )}
    </ul>
  );
}

function EventRow({ item }: { item: Item }) {
  const base = "flex gap-2 text-[13px]";
  switch (item.kind) {
    case "team":
      return (
        <div className={base}>
          <Mail size={14} className="mt-[3px] shrink-0 text-ink-3" />
          <div className="min-w-0 flex-1">
            <div className="text-[12px] text-ink-3">{who(item.agent)} <ArrowRight size={11} className="inline" /> {item.to === "everyone" ? "the team" : who(item.to ?? "")}</div>
            <div className="whitespace-pre-wrap text-ink-2">{item.text}</div>
          </div>
        </div>
      );
    case "gate":
      return <div className={clsx(base, item.ok ? "text-ink-2" : "text-fail")}>{item.ok ? <CheckCircle2 size={14} className="mt-[3px] shrink-0 text-pass" /> : <XCircle size={14} className="mt-[3px] shrink-0" />}<span>{item.text}</span></div>;
    case "question":
      return <div className={clsx(base, "rounded-[var(--radius-sm)] bg-wait-soft px-3 py-2 text-ink")}><HelpCircle size={14} className="mt-[3px] shrink-0 text-wait" /><div><div className="text-[12px] text-wait">Asked you</div><div className="whitespace-pre-wrap">{item.text}</div></div></div>;
    case "answer":
      return <div className={base}><MessageSquareReply size={14} className="mt-[3px] shrink-0 text-ink-3" /><span className="text-ink-2">You answered: <span className="text-ink">{item.text}</span></span></div>;
    case "failed":
      return <div className={clsx(base, "text-fail")}><XCircle size={14} className="mt-[3px] shrink-0" /><span className="whitespace-pre-wrap">{item.text}</span></div>;
    case "skipped":
      return <div className={clsx(base, "text-ink-3")}>Skipped{item.text ? `: ${item.text}` : ""}</div>;
    case "wait":
      return <div className={clsx(base, "text-warn")}><Clock size={14} className="mt-[3px] shrink-0" />{item.text}</div>;
    case "run":
      return <div className={clsx(base, item.status === "failed" ? "text-fail" : "text-ink-2")}>{item.status === "failed" ? <AlertTriangle size={14} className="mt-[3px] shrink-0" /> : <CheckCircle2 size={14} className="mt-[3px] shrink-0 text-pass" />}
        <span>{item.status === "finished" ? "The run finished." : item.status === "paused" ? "The run is waiting for you." : `The run ${item.status}.`}{item.text && item.status !== "finished" ? ` ${item.text}` : ""}</span></div>;
    default:
      return null;
  }
}

// ---------------------------------------------------------------------------
// Now: beside a run's overview, and on Home
// ---------------------------------------------------------------------------

function NowPanel({ runId, run }: { runId: string; run: RunView }) {
  const live = liveStatus(run?.item?.status);
  const q = useQuery({
    queryKey: [MID, "now", runId],
    queryFn: () => api.module<Now>(MID, `/runs/${encodeURIComponent(runId)}/now`),
    refetchInterval: live ? 3000 : false,
    enabled: live,
  });
  if (!live || !q.data || (!q.data.said && !q.data.recent.length)) return null;
  return (
    <Card>
      <div className="mb-2 flex items-center gap-2">
        <span className="live-dot h-2 w-2 rounded-full bg-run" aria-hidden />
        <h3 className="text-[13.5px] font-[650] text-ink">Now</h3>
        {q.data.step && <span className="min-w-0 truncate text-[12.5px] text-ink-3">{q.data.step.text}</span>}
      </div>
      <NowBody now={q.data} />
    </Card>
  );
}

function NowBody({ now, compact }: { now: Now; compact?: boolean }) {
  return (
    <div>
      {now.said && (
        <div className={clsx("text-[13px] text-ink", compact ? "line-clamp-2" : "line-clamp-4")}>
          <span className="font-medium">{who(now.said.agent)}: </span>{now.said.text.replace(/[`*#>]/g, "").replace(/\*\*/g, "")}
        </div>
      )}
      {now.recent.length > 0 && (
        <ul className="mt-2 space-y-0.5">
          {now.recent.slice(0, compact ? 2 : 5).map((it, i) => (
            <li key={i} className="flex gap-2 text-[12.5px] text-ink-2">
              <ToolIcon item={it} />
              <span className="min-w-0 flex-1 truncate"><Sentence text={it.text} /></span>
              {it.ts && <span className="shrink-0 text-[11px] text-ink-3">{since(it.ts)}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** On Home, only while something runs (Home gives it no title, so nothing shows when idle). */
function HomeCard() {
  const q = useQuery({ queryKey: [MID, "now-all"], queryFn: () => api.module<{ runs: Now[] }>(MID, "/now"), refetchInterval: 4000 });
  const runs = (q.data?.runs ?? []).filter((r) => r.said || r.recent.length);
  if (!runs.length) return null;
  return (
    <div>
      <div className="mb-3 flex items-end gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="text-[15px] font-[650] text-ink">What agents are doing</h2>
          <p className="mt-0.5 text-[13px] text-ink-2">The latest from each piece of work in progress, in plain words.</p>
        </div>
        <Link to="/activity" className="text-[13px] text-brand-ink hover:underline">Open activity</Link>
      </div>
      <Card padded={false} className="divide-y divide-rule">
        {runs.map((r) => (
          <Link key={r.run_id} to={`/work/${r.run_id}`} className="block px-4 py-3 transition-colors hover:bg-hover">
            <div className="mb-1 flex items-center gap-2">
              <span className="live-dot h-2 w-2 shrink-0 rounded-full bg-run" aria-hidden />
              <span className="min-w-0 flex-1 truncate text-[13.5px] font-medium text-ink">{r.title || r.run_id}</span>
              {r.step && <Badge tone="run">{r.step.text}</Badge>}
            </div>
            <NowBody now={r} compact />
          </Link>
        ))}
      </Card>
    </div>
  );
}

const mod: StudioModule = {
  id: MID,
  runTabs: [{ id: "summary", label: "Summary", component: SummaryTab }],
  runPanels: [NowPanel],
  homeCards: [{ id: "agents-now", component: HomeCard, span: 2 }],
};
export default mod;
