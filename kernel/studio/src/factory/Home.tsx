import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { CalendarClock, CheckCircle2, Plus } from "lucide-react";
import { api } from "../lib/api";
import { v, type HomeData, type InboxEntry, type WorkItem } from "../lib/v";
import { collect } from "../modules/registry";
import {
  Button, Card, ChangeCount, EmptyState, ErrorNote, Loading, Page, PageHeader, Section, Stat, Status, TimeBars, WorkLine,
  dateTime, dayLabel, duration, humanize, money, moneyAxis, plural, since, spendUnit, statusMeta, useToast, weekday,
} from "../ds";

function greeting(): string {
  const h = new Date().getHours();
  return h < 5 ? "Good night" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export default function Home() {
  const q = useQuery({ queryKey: ["home"], queryFn: v.home, refetchInterval: 6000 });
  const nav = useNavigate();
  const cards = collect("homeCards");
  if (q.isError) return <Page><ErrorNote error={q.error} retry={() => q.refetch()} /></Page>;
  const d = q.data;
  return (
    <Page wide>
      <PageHeader
        title={greeting()}
        description={d ? headline(d) : " "}
        actions={<Button variant="primary" icon={<Plus size={15} />} onClick={() => nav("/work/new")}>New work</Button>}
      />
      {!d ? <Loading rows={4} /> : (
        <div className="grid grid-cols-1 gap-x-10 xl:grid-cols-[minmax(0,1fr)_360px]">
          <div className="min-w-0">
            {d.needs_you.length > 0 && <NeedsYou items={d.needs_you} />}
            <Section title="Working now" description={d.running.length ? undefined : "Nothing is running."}
              actions={d.running.length ? <Link to="/activity" className="text-[13px] text-brand-ink hover:underline">Open activity</Link> : undefined}>
              {d.running.length ? <div className="space-y-2">{d.running.map((w) => <RunningRow key={w.run_id} item={w} />)}</div>
                : <EmptyState title="The factory is idle" action={<Button icon={<Plus size={14} />} onClick={() => nav("/work/new")}>Give it work</Button>}>Hand it a task, a spec or an issue; it picks the team and the workflow you choose.</EmptyState>}
            </Section>
            <Section title="Recently finished" actions={<Link to="/work" className="text-[13px] text-brand-ink hover:underline">All work</Link>}>
              {d.recent.length ? (
                <Card padded={false} className="divide-y divide-rule">{d.recent.map((w) => <FinishedRow key={w.run_id} item={w} />)}</Card>
              ) : <div className="text-[13px] text-ink-3">Finished work shows up here with what it changed.</div>}
            </Section>
            {cards.filter((c) => c.span === 2).map((C) => <Section key={C.id} title={C.title}><C.component /></Section>)}
          </div>
          <div className="min-w-0">
            <HealthCard d={d} />
            <SpendCard d={d} />
            {d.upcoming.length > 0 && <UpcomingCard d={d} />}
            {cards.filter((c) => c.span !== 2).map((C) => <Section key={C.id} title={C.title}><C.component /></Section>)}
          </div>
        </div>
      )}
    </Page>
  );
}

function headline(d: HomeData): string {
  const parts: string[] = [];
  if (d.needs_you.length) parts.push(`${plural(d.needs_you.length, "thing")} need${d.needs_you.length === 1 ? "s" : ""} you`);
  if (d.running.length) parts.push(`${d.running.length} in progress`);
  if (!parts.length) parts.push(d.counts.runs_7d ? `${plural(d.counts.runs_7d, "run")} this week, nothing waiting on you` : "Nothing waiting on you");
  return `${d.factory.name}: ${parts.join(", ")}.`;
}

function NeedsYou({ items }: { items: InboxEntry[] }) {
  return (
    <Section title="Needs you" description="The factory stopped here and waits for your decision.">
      <div className="space-y-2.5">{items.map((it) => <NeedRow key={it.key} it={it} />)}</div>
    </Section>
  );
}

function NeedRow({ it }: { it: InboxEntry }) {
  const qc = useQueryClient();
  const toast = useToast();
  const q = it.question;
  const answer = useMutation({
    mutationFn: (body: { answer?: string; decision?: string }) => api.answerQuestion(q!.id, body),
    onSuccess: (r) => { toast(r.resumed ? "Answered; the run continues" : "Answered", "pass"); qc.invalidateQueries({ queryKey: ["home"] }); qc.invalidateQueries({ queryKey: ["inbox-counts"] }); },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  const failed = it.kind === "failed";
  return (
    <Card className={clsx("border-l-[3px]", failed ? "border-l-fail" : "border-l-wait")} padded={false}>
      <div className="px-4 py-3.5">
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <div className="text-[12.5px] text-ink-3">{failed ? "A run failed" : q?.kind === "approval" ? "Approval" : "Question"} · <Link className="hover:underline" to={`/work/${it.run_id}`}>{it.title}</Link> · {since(it.created_at)}</div>
            <div className="mt-1 whitespace-pre-wrap text-[14px] text-ink">{q?.text ?? it.body ?? it.title}</div>
          </div>
        </div>
        {q && q.status === "open" && (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {q.kind === "approval" ? (
              <>
                <Button size="sm" variant="primary" busy={answer.isPending} onClick={() => answer.mutate({ decision: "approve", answer: "approve" })}>Approve</Button>
                <Button size="sm" onClick={() => answer.mutate({ decision: "reject", answer: "reject" })}>Reject</Button>
              </>
            ) : q.options?.length ? q.options.map((o) => <Button key={o} size="sm" onClick={() => answer.mutate({ answer: o })}>{o}</Button>) : null}
            <Link to="/inbox" className="ml-1 text-[13px] text-brand-ink hover:underline">{q.kind === "approval" || q.options?.length ? "Answer in words" : "Answer"}</Link>
          </div>
        )}
        {failed && <div className="mt-3"><Link to={`/work/${it.run_id}`}><Button size="sm">Open the run</Button></Link></div>}
      </div>
    </Card>
  );
}

function RunningRow({ item }: { item: WorkItem }) {
  const run = useQuery({ queryKey: ["run-lite", item.run_id], queryFn: () => v.run(item.run_id), refetchInterval: 5000 });
  const current = run.data?.steps.find((s) => s.status === "running");
  return (
    <Link to={`/work/${item.run_id}`} className="block rounded-[var(--radius-md)] border border-rule bg-surface px-4 py-3.5 transition-colors hover:border-rule-strong">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="truncate text-[14px] font-medium text-ink">{item.title}</div>
          <div className="mt-0.5 text-[12.5px] text-ink-2">
            <Status status={item.status} label={item.status === "running" && current ? `Working on: ${current.label}` : undefined} />
            <span className="ml-3 text-ink-3">{humanize(item.workflow)} · started {since(item.started_at ?? item.created_at)}</span>
          </div>
        </div>
        <div className="shrink-0 text-right text-[12.5px] tabular-nums text-ink-2">{spendUnit({ usd: item.cost_usd, premium_requests: item.premium_requests, input_tokens: item.tokens })}</div>
      </div>
      {run.data?.steps.length ? <div className="mt-3"><WorkLine steps={run.data.steps} size="compact" /></div> : null}
    </Link>
  );
}

function FinishedRow({ item }: { item: WorkItem }) {
  const m = statusMeta(item.status);
  return (
    <Link to={`/work/${item.run_id}`} className="block px-4 py-3.5 transition-colors hover:bg-hover">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <Status status={item.status} label="" />
            <span className="truncate text-[14px] font-medium text-ink">{item.title}</span>
          </div>
          {item.summary ? <p className="mt-1 line-clamp-2 text-[13px] text-ink-2">{item.summary}</p>
            : item.error ? <p className="mt-1 line-clamp-2 text-[13px] text-fail">{item.error}</p> : null}
          <div className="mt-1.5 flex flex-wrap items-center gap-x-3 text-[12px] text-ink-3">
            <span>{m.label}</span>
            <span>{humanize(item.workflow)}</span>
            <span>{since(item.finished_at)}</span>
            {item.duration_s ? <span>took {duration(item.duration_s)}</span> : null}
            {item.changes && item.changes.files > 0 && <span className="inline-flex items-center gap-1.5">{plural(item.changes.files, "file")} <ChangeCount additions={item.changes.additions} deletions={item.changes.deletions} /></span>}
          </div>
        </div>
        <div className="shrink-0 text-right text-[12.5px] tabular-nums text-ink-2">{spendUnit({ usd: item.cost_usd, premium_requests: item.premium_requests, input_tokens: item.tokens })}</div>
      </div>
    </Link>
  );
}

function HealthCard({ d }: { d: HomeData }) {
  const h = d.health;
  const checks = Object.entries(h.latest_checks);
  const names: Record<string, string> = { build_floor: "Builds", regression_floor: "Tests (no regressions)", smoke: "Cold boot", e2e_floor: "End-to-end", baseline: "Baseline recorded" };
  return (
    <Section title="Project health" actions={<Link to="/project" className="text-[13px] text-brand-ink hover:underline">Project</Link>}>
      <Card>
        {!h.configured ? (
          <div className="text-[13px] text-ink-2">
            <div className="font-medium text-ink">Not configured yet</div>
            <p className="mt-1">Configure learns how the project builds and tests. Every check depends on it.</p>
            <Link to="/project"><Button size="sm" variant="primary" className="mt-3">Configure the factory</Button></Link>
          </div>
        ) : (
          <>
            <div className="text-[12.5px] text-ink-3">{plural(h.surfaces.length, "surface")} known · configured {since(h.configured.at)}</div>
            <div className="mt-3 space-y-2">
              {checks.length ? checks.map(([k, c]) => (
                <Link key={k} to={`/work/${c.run_id}`} className="flex items-center gap-2 text-[13px] hover:underline" title={c.reason}>
                  {c.passed ? <CheckCircle2 size={15} className="text-pass" /> : <Status status="failed" label="" />}
                  <span className="flex-1 text-ink">{names[k] ?? humanize(k)}</span>
                  <span className="text-[12px] text-ink-3">{since(c.at)}</span>
                </Link>
              )) : <div className="text-[13px] text-ink-3">No checks have run yet.</div>}
            </div>
          </>
        )}
      </Card>
    </Section>
  );
}

function SpendCard({ d }: { d: HomeData }) {
  const s = d.spend;
  const data = s.series.map((x) => ({ key: x.key, label: weekday(x.key), value: x.usd, tooltip: `${dayLabel(x.key)}: ${money(x.usd)}, ${plural(x.sessions, "agent session")}` }));
  return (
    <Section title="Spend this week" actions={<Link to="/spend" className="text-[13px] text-brand-ink hover:underline">Spend</Link>}>
      <Card>
        <Stat label="Last 7 days" value={money(s.total.usd)} sub={s.by_provider.length ? s.by_provider.map((p) => `${humanize(p.key)} ${spendUnit(p)}`).join(" · ") : "No agent sessions yet"} />
        <div className="mt-4"><TimeBars data={data} height={120} format={(x) => money(x)} axisFormat={moneyAxis} ariaLabel="Spend per day, last 7 days" labelEvery={1} /></div>
      </Card>
    </Section>
  );
}

function UpcomingCard({ d }: { d: HomeData }) {
  return (
    <Section title="Coming up" actions={<Link to="/schedules" className="text-[13px] text-brand-ink hover:underline">Schedules</Link>}>
      <Card padded={false} className="divide-y divide-rule">
        {d.upcoming.map((u, i) => (
          <div key={`${u.recipe}-${i}`} className="flex items-center gap-3 px-4 py-2.5 text-[13px]">
            <CalendarClock size={15} className="text-ink-3" />
            <span className="min-w-0 flex-1 truncate text-ink">{u.name}</span>
            <span className="text-[12px] text-ink-3" title={u.describe}>{dateTime(u.at)}</span>
          </div>
        ))}
      </Card>
    </Section>
  );
}
