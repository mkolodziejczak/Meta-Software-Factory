// What the factory is doing right now, across all work: each live run with its current step, its
// latest actions, how long and what it has spent; the queue; and a live feed of notable events.
// Calm when idle: it says so and shows what finished last.

import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Plus } from "lucide-react";
import { vi, type ActivityView, type LiveRun } from "../lib/v_insight";
import type { WorkItem } from "../lib/v";
import {
  Button, Card, Checkbox, EmptyState, ErrorNote, Loading, Page, PageHeader, Section, Segmented, Status, WorkLine,
  clock, duration, humanize, plural, since, spendUnit, statusMeta,
} from "../ds";
import { FEED_FILTERS, FeedList, filterLines, useFeed, useTick, type FeedFilter } from "./parts/insight-feed";
import { useWorkflowName } from "./parts/insight-common";

export default function Activity() {
  const q = useQuery({ queryKey: ["insight-activity"], queryFn: vi.activity, refetchInterval: 4000 });
  const feed = useFeed();
  const qc = useQueryClient();
  // A run starting or finishing shows at once, not at the next poll.
  useEffect(() => {
    const k = feed.lines[0]?.e.kind;
    if (k && (k.startsWith("run.") || k.startsWith("phase."))) qc.invalidateQueries({ queryKey: ["insight-activity"] });
  }, [feed.latestTs]); // eslint-disable-line react-hooks/exhaustive-deps
  const d = q.data;
  return (
    <Page wide>
      <PageHeader
        title="Activity"
        description="What the factory is doing right now, across all work."
        meta={d ? <Summary d={d} connected={feed.connected} /> : undefined}
      />
      {q.isError && !d ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !d ? <Loading rows={4} /> : (
        <div className="grid grid-cols-1 gap-x-10 xl:grid-cols-[minmax(0,1fr)_400px]">
          <div className="min-w-0">
            {d.live.length ? (
              <Section title="Working now">
                <div className="space-y-3">{d.live.map((r) => <LiveCard key={r.run_id} r={r} />)}</div>
              </Section>
            ) : <Idle d={d} />}
            {(d.queue.queued.length > 0 || d.live.length > 0) && <Queue d={d} />}
            {d.live.length > 0 && d.recent.length > 0 && (
              <Section title="Finished lately" actions={<Link to="/work" className="text-[13px] text-brand-ink hover:underline">All work</Link>}>
                <Card padded={false} className="divide-y divide-rule">{d.recent.slice(0, 3).map((w) => <FinishedRow key={w.run_id} w={w} />)}</Card>
              </Section>
            )}
          </div>
          <Feed feed={feed} titles={{ ...feed.titles, ...Object.fromEntries([...d.live, ...d.recent, ...d.queue.queued].map((w) => [w.run_id, w.title])) }} />
        </div>
      )}
    </Page>
  );
}

function Summary({ d, connected }: { d: ActivityView; connected: boolean }) {
  const waiting = d.live.filter((r) => r.status === "paused").length;
  const working = d.live.length - waiting;
  return (
    <>
      <span>{working ? `${working} working` : "Nothing working"}</span>
      {waiting > 0 && <span>{waiting} waiting for you</span>}
      <span>{d.queue.queued.length ? `${d.queue.queued.length} queued` : "Nothing queued"}</span>
      <span>Up to {plural(d.queue.max_concurrent, "run")} at once</span>
      <span className="inline-flex items-center gap-1.5" title={connected ? "New events appear as they happen" : "Reconnecting to the live event stream"}>
        <span className={clsx("h-2 w-2 rounded-full", connected ? "bg-pass" : "bg-rule-strong")} aria-hidden />
        {connected ? "Live" : "Reconnecting"}
      </span>
    </>
  );
}

function Idle({ d }: { d: ActivityView }) {
  const nav = useNavigate();
  return (
    <>
      <Section title="Working now">
        <EmptyState title="Nothing is running" action={<Button icon={<Plus size={14} />} onClick={() => nav("/work/new")}>Start new work</Button>}>
          The factory is idle. Runs appear here with their current step and what their agents are doing, as it happens.
        </EmptyState>
      </Section>
      <Section title="Last finished" actions={<Link to="/work" className="text-[13px] text-brand-ink hover:underline">All work</Link>}>
        {d.recent.length ? <Card padded={false} className="divide-y divide-rule">{d.recent.map((w) => <FinishedRow key={w.run_id} w={w} />)}</Card>
          : <div className="text-[13px] text-ink-3">No run has finished yet.</div>}
      </Section>
    </>
  );
}

/** Action text from the tool summaries: `code` in backticks reads as code. */
function ActionText({ text }: { text: string }) {
  const parts = text.split(/(`[^`]+`)/g);
  return <>{parts.map((p, i) => (p.startsWith("`") && p.endsWith("`") && p.length > 2
    ? <code key={i} className="rounded bg-sunk px-1 py-px font-mono text-[11.5px] text-ink">{p.slice(1, -1)}</code>
    : <span key={i}>{p}</span>))}</>;
}

function LiveCard({ r }: { r: LiveRun }) {
  useTick(1000);
  const wfName = useWorkflowName();
  const paused = r.status === "paused";
  const startedAt = r.started_at ?? r.created_at;
  const elapsed = startedAt ? (Date.now() - new Date(startedAt).getTime()) / 1000 : null;
  const stepFor = r.current_step_started_at ? (Date.now() - new Date(r.current_step_started_at).getTime()) / 1000 : null;
  const label = paused ? "Waiting for you" : r.status === "waiting_rate_limit" ? "Waiting for the usage limit" : r.current_step ? `Working on: ${r.current_step}` : statusMeta(r.status).label;
  const stepNames = Object.fromEntries(r.steps.map((s) => [s.id, s.label]));
  return (
    <Card padded={false} className={clsx(paused && "border-l-[3px] border-l-wait")}>
      <div className="px-4 pb-3 pt-3.5">
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <Link to={`/work/${r.run_id}`} className="block truncate text-[14.5px] font-medium text-ink hover:text-brand-ink hover:underline" title={r.title}>{r.title}</Link>
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[12.5px]">
              <Status status={r.status} label={label} />
              {stepFor != null && !paused && <span className="text-ink-3">for {duration(stepFor)}</span>}
            </div>
          </div>
          <div className="shrink-0 text-right">
            <div className="text-[13.5px] font-medium tabular-nums text-ink">{spendUnit({ usd: r.cost_usd, premium_requests: r.premium_requests, input_tokens: r.tokens })}</div>
            <div className="text-[12px] text-ink-3">spent so far</div>
          </div>
        </div>
        <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-ink-3">
          <span>{wfName(r.workflow)}</span>
          {elapsed != null && <span>running {duration(elapsed)}</span>}
          {r.parent_run_id && <Link to={`/work/${r.parent_run_id}`} className="hover:underline">part of another run</Link>}
          {r.last_event_at && <span>last activity {since(r.last_event_at)}</span>}
        </div>
        {r.steps.length > 0 && <div className="mt-3"><WorkLine steps={r.steps} size="compact" /></div>}
        {paused && <div className="mt-3"><Link to="/inbox"><Button size="sm" variant="primary">Answer in the Inbox</Button></Link></div>}
      </div>
      {r.actions.length > 0 && (
        <div className="border-t border-rule bg-sunk/60 px-4 py-2.5">
          <div className="mb-1 text-[12px] text-ink-3">Latest actions</div>
          <ol className="space-y-1">
            {[...r.actions].reverse().slice(0, 5).map((a, i) => (
              <li key={`${a.ts}-${i}`} className={clsx("flex gap-3 text-[12.5px]", i === 0 ? "text-ink" : "text-ink-2")}>
                <time className="w-[68px] shrink-0 whitespace-nowrap tabular-nums text-ink-3" dateTime={a.ts ?? undefined}>{clock(a.ts)}</time>
                <span className="w-24 shrink-0 truncate text-ink-3" title={a.step ? `${humanize(a.agent)} in ${stepNames[a.step] ?? a.step}` : humanize(a.agent)}>{humanize(a.agent)}</span>
                <span className="min-w-0 flex-1 truncate"><ActionText text={a.text} /></span>
              </li>
            ))}
          </ol>
        </div>
      )}
    </Card>
  );
}

function Queue({ d }: { d: ActivityView }) {
  const { queue } = d;
  const free = Math.max(0, queue.max_concurrent - queue.active);
  return (
    <Section title="Waiting to start"
      description={queue.queued.length
        ? `The factory runs up to ${plural(queue.max_concurrent, "run")} at once; these start as soon as one finishes.`
        : `Nothing is waiting. ${free ? `${plural(free, "more run")} can start right away` : "Every slot is busy, so new work will wait here"} (up to ${queue.max_concurrent} at once).`}>
      {queue.queued.length > 0 && (
        <Card padded={false} className="divide-y divide-rule">
          {queue.queued.map((w, i) => (
            <Link key={w.run_id} to={`/work/${w.run_id}`} className="flex items-center gap-3 px-4 py-2.5 text-[13px] hover:bg-hover">
              <span className="w-6 shrink-0 text-right tabular-nums text-ink-3">{i + 1}</span>
              <span className="min-w-0 flex-1 truncate text-ink">{w.title}</span>
              <span className="shrink-0 text-[12px] text-ink-3">queued {since(w.created_at)}</span>
            </Link>
          ))}
        </Card>
      )}
    </Section>
  );
}

function FinishedRow({ w }: { w: WorkItem }) {
  const wfName = useWorkflowName();
  return (
    <Link to={`/work/${w.run_id}`} className="flex items-center gap-3 px-4 py-3 transition-colors hover:bg-hover">
      <Status status={w.status} label="" />
      <div className="min-w-0 flex-1">
        <div className="truncate text-[13.5px] font-medium text-ink" title={w.title}>{w.title}</div>
        <div className="mt-0.5 flex flex-wrap gap-x-3 text-[12px] text-ink-3">
          <span>{statusMeta(w.status).label}</span>
          <span>{wfName(w.workflow)}</span>
          <span>{since(w.finished_at)}</span>
          {w.duration_s ? <span>took {duration(w.duration_s)}</span> : null}
        </div>
      </div>
      <span className="shrink-0 text-[12.5px] tabular-nums text-ink-2">{spendUnit({ usd: w.cost_usd, premium_requests: w.premium_requests, input_tokens: w.tokens })}</span>
    </Link>
  );
}

function Feed({ feed, titles }: { feed: ReturnType<typeof useFeed>; titles: Record<string, string> }) {
  const [filter, setFilter] = useState<FeedFilter>("all");
  const [problems, setProblems] = useState(false);
  const lines = filterLines(feed.lines, filter, problems);
  return (
    <Section title="Live feed" description="Steps, checks, questions and runs, across all work, newest first.">
      <div className="mb-2 flex flex-wrap items-center gap-3">
        <Segmented size="sm" items={FEED_FILTERS} value={filter} onChange={setFilter} />
        <Checkbox checked={problems} onChange={setProblems} label={<span className="text-[12.5px] text-ink-2">Only problems</span>} />
      </div>
      <Card className="max-h-[calc(100vh-220px)] overflow-y-auto" padded={false}>
        <div className="px-4 py-3">
          {feed.loading ? <Loading rows={3} /> : lines.length ? <FeedList lines={lines} titles={titles} />
            : <div className="py-2 text-[13px] text-ink-3">{feed.lines.length ? "Nothing matches this filter in the last three days." : "Nothing happened in the last three days. Events appear here as runs work."}</div>}
        </div>
      </Card>
    </Section>
  );
}
