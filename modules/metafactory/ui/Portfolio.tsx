// Every generated factory at a glance: health, activity, spend, whether it is behind the
// catalog or has local changes worth harvesting, and whether its app is running.

import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowUpRight, Factory, Plus } from "lucide-react";
import {
  Badge, Button, Card, EmptyState, ErrorNote, Loading, Page, PageHeader, PassBar, Section, Stat, Status,
  money, plural, since, spendUnit, useToast,
} from "@kernel/ds";
import { mf, type FactoryRow } from "./mf";
import { Path, shortPath } from "./common";

const COLS = "grid grid-cols-[minmax(0,2.3fr)_minmax(0,1.35fr)_minmax(0,1.2fr)_minmax(0,0.8fr)_minmax(0,1.3fr)_minmax(0,0.95fr)] items-start gap-x-5";

export default function Portfolio() {
  const q = useQuery({ queryKey: ["mf-portfolio"], queryFn: mf.portfolio, refetchInterval: 8000 });
  const nav = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const prune = useMutation({
    mutationFn: mf.prune,
    onSuccess: (r) => { toast(r.forgotten.length ? `Forgot ${plural(r.forgotten.length, "missing factory", "missing factories")}` : "Nothing to forget", "pass"); qc.invalidateQueries({ queryKey: ["mf-portfolio"] }); },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  if (q.isError) return <Page><ErrorNote error={q.error} retry={() => q.refetch()} /></Page>;
  const d = q.data;
  const present = (d?.factories ?? []).filter((f) => f.exists).sort(order);
  const missing = (d?.factories ?? []).filter((f) => !f.exists);
  const t = d?.totals;
  return (
    <Page wide>
      <PageHeader
        title="Factories"
        description={t ? headline(t) : " "}
        actions={<Button variant="primary" icon={<Plus size={15} />} onClick={() => nav("/meta/new")}>New factory</Button>}
      />
      {!d ? <Loading rows={5} /> : (
        <>
          <Card className="mb-9 grid grid-cols-2 gap-6 md:grid-cols-5">
            <Stat label="Apps running" value={t!.apps_running} sub={`of ${plural(t!.factories, "factory", "factories")}`} />
            <Stat label="Runs this week" value={t!.runs_7d} sub={t!.working || t!.waiting ? `${t!.working} working, ${t!.waiting} waiting for people` : "nothing running now"} />
            <Stat label="Spend this week" value={money(t!.spend_7d_usd)} sub="across all factories" />
            <Stat label="Behind the catalog" value={t!.behind} sub={t!.behind ? "can be upgraded" : "all up to date"} />
            <Stat label="Changes to harvest" value={t!.to_harvest} sub={t!.to_harvest ? plural(t!.to_harvest, "factory", "factories") + " improved locally" : "no local improvements"} />
          </Card>
          <Section title="All factories" description="Read from each factory's folder: its runs, its lock and its own git history.">
            {present.length ? (
              <Card padded={false}>
                <div className={clsx(COLS, "border-b border-rule px-5 py-2.5 text-[12px] text-ink-3")}>
                  <span>Factory</span><span>Health</span><span>Activity</span><span>Spend, 7 days</span><span>Catalog</span><span>App</span>
                </div>
                <div className="divide-y divide-rule">{present.map((f) => <Row key={f.key} f={f} />)}</div>
              </Card>
            ) : (
              <EmptyState icon={<Factory size={20} />} title="No factories yet" action={<Button variant="primary" icon={<Plus size={14} />} onClick={() => nav("/meta/new")}>New factory</Button>}>
                Describe a project, choose its modules, and generate a factory for it. It shows up here with its runs, spend and health.
              </EmptyState>
            )}
          </Section>
          {missing.length > 0 && (
            <Section title="Missing" description="These factories are in the registry, but their folders are gone (deleted or moved)."
              actions={<Button size="sm" busy={prune.isPending} onClick={() => prune.mutate()}>Forget missing</Button>}>
              <Card padded={false} className="divide-y divide-rule">
                {missing.map((f) => (
                  <div key={f.key} className="flex items-center gap-4 px-5 py-3">
                    <span className="text-[13.5px] text-ink">{f.name}</span>
                    <Path className="min-w-0 flex-1 truncate">{f.path}</Path>
                    {f.generated_at && <span className="text-[12px] text-ink-3">generated {since(f.generated_at)}</span>}
                  </div>
                ))}
              </Card>
            </Section>
          )}
        </>
      )}
    </Page>
  );
}

function headline(t: { factories: number; behind: number; to_harvest: number; apps_running: number }): string {
  if (!t.factories) return "Factories you generate show up here.";
  const parts = [`${plural(t.factories, "factory", "factories")} on this machine`];
  if (t.behind) parts.push(`${t.behind} behind the catalog`);
  if (t.to_harvest) parts.push(`${t.to_harvest} with local changes to harvest`);
  return parts.join(", ") + ".";
}

function order(a: FactoryRow, b: FactoryRow): number {
  if ((a.kind === "metafactory") !== (b.kind === "metafactory")) return a.kind === "metafactory" ? 1 : -1;
  const la = a.runs?.last_activity ?? a.generated_at ?? "";
  const lb = b.runs?.last_activity ?? b.generated_at ?? "";
  return lb.localeCompare(la);
}

function Row({ f }: { f: FactoryRow }) {
  const nav = useNavigate();
  const r = f.runs;
  const checks = r?.checks_30d;
  const drift = f.drift;
  const behindWhat = drift ? [drift.kernel?.behind ? "kernel" : null, drift.modules.length ? plural(drift.modules.length, "module") : null].filter(Boolean).join(", ") : "";
  return (
    <div className={clsx(COLS, "cursor-pointer px-5 py-4 transition-colors hover:bg-hover")} onClick={(e) => { if (!(e.target as HTMLElement).closest("a,button")) nav(`/meta/factories/${f.key}`); }}>
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <Link to={`/meta/factories/${f.key}`} className="truncate text-[14px] font-medium text-ink hover:underline">{f.name}</Link>
          {f.kind === "metafactory" && <Badge tone="brand">This app</Badge>}
        </div>
        <div className="mt-0.5 truncate" title={f.project}><Path>{shortPath(f.project)}</Path></div>
        {f.description && <div className="mt-1 line-clamp-1 text-[12.5px] text-ink-3" title={f.description}>{f.description}</div>}
      </div>
      <div className="min-w-0 space-y-1.5">
        {r?.last_run ? <Status status={r.last_run.status} label={`Last run ${statusWord(r.last_run.status)}`} /> : <span className="text-[12.5px] text-ink-3">No runs yet</span>}
        {checks && checks.passed + checks.failed > 0 ? (
          <div className="flex items-center gap-2 text-[12px] text-ink-3"><span>Checks</span><PassBar passed={checks.passed} failed={checks.failed} /></div>
        ) : null}
        {!f.configured && f.kind !== "metafactory" && <div className="text-[12px] text-warn">Not configured yet</div>}
      </div>
      <div className="min-w-0 text-[12.5px]">
        <div className="text-ink">{r ? plural(r.runs_7d, "run") + " this week" : "–"}</div>
        <div className="mt-0.5 text-ink-3">{r?.last_activity ? `active ${since(r.last_activity)}` : f.generated_at ? `generated ${since(f.generated_at)}` : ""}</div>
        {r && (r.working > 0 || r.waiting > 0) && (
          <div className="mt-1">{r.working > 0 ? <Status status="running" label={`${r.working} working`} /> : <Status status="paused" label={`${r.waiting} waiting for you`} />}</div>
        )}
      </div>
      <div className="text-[12.5px] tabular-nums text-ink">{r?.spend_7d ? spendUnit(r.spend_7d) : "–"}</div>
      <div className="min-w-0 space-y-1.5 text-[12.5px]">
        {drift?.behind ? <Badge tone="warn" title={`Behind on ${behindWhat}`}>Behind: {behindWhat}</Badge> : <Badge tone="pass">Up to date</Badge>}
        {f.local && f.local.pending > 0 && <div className="text-brand-ink">{plural(f.local.pending, "local change")} to harvest</div>}
      </div>
      <div className="min-w-0 text-[12.5px]">
        {f.app?.self ? <span className="text-pass">You are in it</span> : f.app?.running && f.app.url ? (
          <a href={f.app.url} target="_blank" rel="noreferrer"><Button size="sm" icon={<ArrowUpRight size={13} />} tabIndex={-1}>Open</Button></a>
        ) : (
          <>
            <div className="text-ink-3">Not running</div>
            {f.port ? <div className="mt-0.5 text-[12px] text-ink-3">{f.app?.other ? `port ${f.port} is used by ${f.app.other}` : `port ${f.port}`}</div> : null}
          </>
        )}
      </div>
    </div>
  );
}

function statusWord(s: string): string {
  return s === "completed" ? "finished" : s === "failed" ? "failed" : s === "cancelled" ? "cancelled" : s.replace(/_/g, " ");
}
