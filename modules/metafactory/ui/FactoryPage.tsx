// One factory: what it is and does, its modules against the catalog, upgrade, harvest,
// validate and retire.

import { useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowUpRight, CheckCircle2, ChevronDown, ChevronRight, CircleDashed, GitBranch, XCircle } from "lucide-react";
import {
  Badge, Button, Callout, Card, Checkbox, ChangeCount, Dialog, EmptyState, ErrorNote, Fact, Input, Loading, Page, PageHeader, PassBar,
  Section, Stat, Status, Tabs, TimeBars, dateTime, dayLabel, humanize, money, moneyAxis, plural, since, spendUnit, useToast,
} from "@kernel/ds";
import { mf, type FactoryDetail, type HarvestApplyResult, type LocalChange, type UpgradeResult } from "./mf";
import { CheckList, JobView, Path, ShortHash, StartCommands } from "./common";

type Tab = "overview" | "modules" | "upgrade" | "harvest" | "checks";

export default function FactoryPage() {
  const { id = "" } = useParams();
  const [sp, setSp] = useSearchParams();
  const tab = (sp.get("tab") as Tab) || "overview";
  const setTab = (t: Tab) => setSp(t === "overview" ? {} : { tab: t }, { replace: true });
  const q = useQuery({ queryKey: ["mf-factory", id], queryFn: () => mf.factory(id), refetchInterval: 10000 });
  if (q.isError) return <Page><PageHeader title="Factory" back={<Link to="/meta/factories" className="hover:underline">Factories</Link>} /><ErrorNote error={q.error} retry={() => q.refetch()} /></Page>;
  const f = q.data;
  if (!f) return <Page wide><Loading rows={5} /></Page>;
  if (!f.exists) {
    return (
      <Page>
        <PageHeader title={f.name} back={<Link to="/meta/factories" className="hover:underline">Factories</Link>} />
        <EmptyState title="This factory's folder is gone" action={<Link to="/meta/factories"><Button>Back to factories</Button></Link>}>
          Nothing is left at <Path>{f.path}</Path>. Use “Forget missing” on the Factories page to remove it from the list.
        </EmptyState>
      </Page>
    );
  }
  const behind = f.drift?.behind;
  return (
    <Page wide>
      <PageHeader
        back={<Link to="/meta/factories" className="hover:underline">Factories</Link>}
        title={<span className="inline-flex items-center gap-2.5">{f.name}{f.kind === "metafactory" && <Badge tone="brand">This app</Badge>}</span>}
        description={f.description || undefined}
        meta={<>
          <Path>{f.path}</Path>
          <span>kernel {f.kernel?.version}</span>
          <span>{plural(f.modules ?? 0, "module")}</span>
          <span>port {f.port ?? "–"}</span>
          {f.generated_at && <span>generated {since(f.generated_at)}</span>}
        </>}
        actions={<>
          {f.app?.running && f.app.url
            ? <a href={f.app.url} target="_blank" rel="noreferrer"><Button icon={<ArrowUpRight size={14} />} tabIndex={-1}>Open app</Button></a>
            : null}
          {behind && tab === "overview" && <Button variant="primary" onClick={() => setTab("upgrade")}>Review upgrade</Button>}
        </>}
      />
      <Tabs<Tab>
        className="mb-7"
        value={tab}
        onChange={setTab}
        items={[
          { id: "overview", label: "Overview" },
          { id: "modules", label: "Modules", count: f.module_list.length },
          { id: "upgrade", label: "Upgrade", count: behind ? "behind" : undefined },
          { id: "harvest", label: "Harvest", count: f.local?.pending || undefined },
          { id: "checks", label: "Validate" },
        ]}
      />
      {tab === "overview" && <Overview f={f} />}
      {tab === "modules" && <Modules f={f} />}
      {tab === "upgrade" && <Upgrade f={f} />}
      {tab === "harvest" && <Harvest f={f} />}
      {tab === "checks" && <Checks f={f} />}
    </Page>
  );
}

// ---------------------------------------------------------------------------
// Overview
// ---------------------------------------------------------------------------

function Overview({ f }: { f: FactoryDetail }) {
  const s = f.spend_30d;
  const series = (s?.series ?? []).map((x) => ({ key: x.key, label: dayLabel(x.key), value: x.usd, tooltip: `${dayLabel(x.key)}: ${money(x.usd)}, ${plural(x.sessions, "agent session")}` }));
  const r = f.runs;
  const gates = f.quality_30d?.gates ?? [];
  return (
    <div className="grid grid-cols-1 gap-x-10 xl:grid-cols-[minmax(0,1fr)_340px]">
      <div className="min-w-0">
        <Card className="mb-9 grid grid-cols-2 gap-6 md:grid-cols-4">
          <Stat label="Runs this week" value={r?.runs_7d ?? 0} sub={r?.last_activity ? `active ${since(r.last_activity)}` : "no runs yet"} />
          <Stat label="Spend this week" value={r?.spend_7d ? spendUnit(r.spend_7d) : "$0"} sub={r?.spend_7d?.sessions ? plural(r.spend_7d.sessions, "agent session") : "no agent sessions"} />
          <Stat label="Checks passed" value={r && r.checks_30d.passed + r.checks_30d.failed ? `${Math.round((100 * r.checks_30d.passed) / (r.checks_30d.passed + r.checks_30d.failed))}%` : "–"} sub="last 30 days" />
          <Stat label="Local changes" value={f.local?.pending ?? 0} sub={f.local?.pending ? "ready to harvest" : "as generated"} />
        </Card>
        <Section title="Recent runs" description={f.recent_runs.length ? undefined : "The factory has not run anything yet. Start it and run Configure first."}>
          {f.recent_runs.length > 0 && (
            <Card padded={false} className="divide-y divide-rule">
              {f.recent_runs.slice(0, 8).map((w) => (
                <div key={w.run_id} className="flex items-center gap-3 px-4 py-3">
                  <Status status={w.status} label="" />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[13.5px] text-ink">{w.title}</div>
                    <div className="text-[12px] text-ink-3">{humanize(w.workflow) !== w.title ? `${humanize(w.workflow)} · ` : ""}{since(w.finished_at ?? w.started_at ?? w.created_at)}</div>
                  </div>
                  <span className="text-[12.5px] tabular-nums text-ink-2">{spendUnit({ usd: w.cost_usd, premium_requests: w.premium_requests, input_tokens: w.tokens })}</span>
                  {f.app?.running && f.app.url && <a className="text-[12.5px] text-brand-ink hover:underline" href={`${f.app.url}/work/${w.run_id}`} target="_blank" rel="noreferrer">Open</a>}
                </div>
              ))}
            </Card>
          )}
        </Section>
        {s && (
          <Section title="Spend, last 30 days" description={s.by_provider.length ? s.by_provider.map((p) => `${humanize(p.key)} ${spendUnit(p)}`).join(" · ") : undefined}>
            <Card><TimeBars data={series} height={150} format={(x) => money(x)} axisFormat={moneyAxis} ariaLabel="Spend per day, last 30 days" /></Card>
          </Section>
        )}
        {gates.length > 0 && (
          <Section title="Checks, last 30 days" description="How often each check passed across this factory's runs.">
            <Card padded={false} className="divide-y divide-rule">
              {gates.map((g) => (
                <div key={g.gate + (g.label ?? "")} className="flex items-center gap-3 px-4 py-2.5 text-[13px]">
                  <span className="min-w-0 flex-1 truncate text-ink">{g.label ?? humanize(g.gate)}</span>
                  <span className="text-[12px] text-ink-3">{g.passed} passed, {g.failed} failed</span>
                  <PassBar passed={g.passed} failed={g.failed} />
                </div>
              ))}
            </Card>
          </Section>
        )}
        {f.kind !== "metafactory" && <Retire f={f} />}
      </div>
      <div className="min-w-0">
        <Section title="Health">
          <Card className="space-y-2.5 text-[13px]">
            <HealthLine ok={Boolean(f.configured)} text={f.configured ? "Configured: it knows how the project builds and tests" : "Not configured yet: run Configure in its app first"} />
            <HealthLine ok={f.validated !== false} unknown={f.validated == null} text={f.validated == null ? "Not validated at generation" : f.validated ? "Passed validation when generated" : "Failed validation when generated"} />
            <HealthLine ok={!f.drift?.behind} text={f.drift?.behind ? "Behind the catalog" : "Up to date with the catalog"} />
            <HealthLine ok={Boolean(f.app?.running)} unknown={!f.app?.running} text={f.app?.self ? "This is the app you are using" : f.app?.running ? "Its app is running" : f.app?.other ? `Not running (port ${f.port} is used by ${f.app.other})` : "Its app is not running"} />
          </Card>
        </Section>
        {!f.app?.running && (
          <Section title="Start its app">
            <StartCommands path={f.path} port={f.port} />
            <p className="mt-2 text-[12.5px] text-ink-3">Then open http://127.0.0.1:{f.port}.</p>
          </Section>
        )}
        <Section title="Workspaces">
          <div className="space-y-3">
            {f.config.workspaces.map((w) => (
              <div key={w.id} className="text-[13px]">
                <div className="flex items-center gap-2"><span className="font-medium text-ink">{w.id}</span><span className="text-ink-3">{[humanize(w.shape || "any shape"), ...(w.stack ?? []).map(humanize)].join(", ")}</span></div>
                <Path>{w.abs_path}</Path>{!w.exists && <span className="ml-2 text-[12px] text-fail">missing</span>}
              </div>
            ))}
          </div>
        </Section>
        {f.config.features.length > 0 && (
          <Section title="Features switched on">
            <div className="flex flex-wrap gap-1.5">{f.config.features.map((x) => <Badge key={x}>{humanize(x)}</Badge>)}</div>
          </Section>
        )}
        <Section title="Its history" description="Generations, upgrades, harvests and local commits in the factory's own repository.">
          <div className="space-y-2">
            {f.history.slice(0, 8).map((h) => (
              <div key={h.sha} className="text-[12.5px]">
                <div className="line-clamp-2 text-ink">{h.subject}</div>
                <div className="text-ink-3"><span className="font-mono">{h.sha}</span> · {since(h.at)}</div>
              </div>
            ))}
            {!f.history.length && <div className="text-[12.5px] text-ink-3">{f.git ? "No commits yet." : "This factory has no git repository of its own, so it cannot be upgraded or harvested."}</div>}
          </div>
        </Section>
      </div>
    </div>
  );
}

function HealthLine({ ok, unknown, text }: { ok: boolean; unknown?: boolean; text: string }) {
  return (
    <div className="flex items-start gap-2">
      {unknown ? <CircleDashed size={15} className="mt-0.5 shrink-0 text-ink-3" /> : ok ? <CheckCircle2 size={15} className="mt-0.5 shrink-0 text-pass" /> : <XCircle size={15} className="mt-0.5 shrink-0 text-warn" />}
      <span className="text-ink-2">{text}</span>
    </div>
  );
}

function Retire({ f }: { f: FactoryDetail }) {
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const toast = useToast();
  const nav = useNavigate();
  const qc = useQueryClient();
  const retire = useMutation({
    mutationFn: () => mf.retire(f.key),
    onSuccess: () => { toast(`Retired ${f.name}`, "pass"); qc.invalidateQueries({ queryKey: ["mf-portfolio"] }); nav("/meta/factories"); },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  return (
    <Section title="Retire this factory" description="Deletes the factory folder, its runs and its history, and removes it from the list. The project itself is not touched.">
      <Button variant="danger" onClick={() => { setTyped(""); setOpen(true); }}>Retire factory</Button>
      <Dialog open={open} onClose={() => setOpen(false)} title={`Retire ${f.name}?`}
        description="This cannot be undone. Harvest any local changes you want to keep first."
        footer={<>
          <Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
          <Button variant="danger" disabled={typed !== f.key} busy={retire.isPending} onClick={() => retire.mutate()}>Retire factory</Button>
        </>}>
        <p className="mb-3 text-[13px] text-ink-2">Everything under <Path>{f.path}</Path> will be deleted.{f.local?.pending ? ` It has ${plural(f.local.pending, "local change")} that has not been harvested.` : ""}</p>
        <label className="mb-1.5 block text-[13px] text-ink" htmlFor="retire-confirm">Type <span className="font-mono">{f.key}</span> to confirm</label>
        <Input id="retire-confirm" mono value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
      </Dialog>
    </Section>
  );
}

// ---------------------------------------------------------------------------
// Modules
// ---------------------------------------------------------------------------

function Modules({ f }: { f: FactoryDetail }) {
  const k = f.drift?.kernel;
  return (
    <>
      <Section title="Kernel">
        <Card className="flex flex-wrap items-center gap-x-10 gap-y-3">
          <Fact label="In this factory">{k?.factory.version} <ShortHash hash={k?.factory.hash} /></Fact>
          <Fact label="In the catalog">{k?.current.version} <ShortHash hash={k?.current.hash} /></Fact>
          <div className="flex-1" />
          {k?.behind ? <Badge tone="warn">Kernel changed since</Badge> : <Badge tone="pass">Same kernel</Badge>}
        </Card>
      </Section>
      <Section
        title="Modules"
        description="The version each module had when the factory was generated or last upgraded, against the catalog now."
        actions={f.kind !== "metafactory" && f.git ? <Link to={`/meta/factories/${f.key}/change`}><Button tabIndex={-1}>Change modules</Button></Link> : undefined}
      >
        <Card padded={false}>
          <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,1fr)_110px_110px_150px] gap-x-4 border-b border-rule px-4 py-2.5 text-[12px] text-ink-3">
            <span>Module</span><span>Category</span><span>In factory</span><span>In catalog</span><span>Status</span>
          </div>
          <div className="divide-y divide-rule">
            {f.module_list.map((m) => (
              <div key={m.id} className="grid grid-cols-[minmax(0,2fr)_minmax(0,1fr)_110px_110px_150px] items-center gap-x-4 px-4 py-2.5 text-[13px]">
                <div className="min-w-0">
                  <Link to={`/meta/catalog/${m.id}`} className="text-ink hover:underline">{m.icon ? `${m.icon} ` : ""}{m.title}</Link>
                  <div className="truncate font-mono text-[11.5px] text-ink-3">{m.id}</div>
                </div>
                <span className="text-ink-2">{humanize(m.category)}</span>
                <span className="tabular-nums text-ink-2">{m.version}</span>
                <span className="tabular-nums text-ink-2">{m.catalog_version ?? "–"}</span>
                <span>{m.status === "current" ? <Badge tone="pass">Up to date</Badge> : m.status === "changed" ? <Badge tone="warn">Changed in catalog</Badge> : <Badge tone="fail">Removed from catalog</Badge>}</span>
              </div>
            ))}
          </div>
        </Card>
      </Section>
    </>
  );
}

// ---------------------------------------------------------------------------
// Upgrade
// ---------------------------------------------------------------------------

function useLatestJob(target: string, kinds: string[]) {
  return useQuery({ queryKey: ["mf-jobs", target], queryFn: () => mf.jobs(target), staleTime: 2000 }).data?.find((j) => kinds.includes(j.kind));
}

function Upgrade({ f }: { f: FactoryDetail }) {
  const toast = useToast();
  const qc = useQueryClient();
  const latest = useLatestJob(f.key, ["upgrade", "upgrade-preview"]);
  const [jobId, setJobId] = useState<string | null>(null);
  const shown = jobId ?? latest?.id ?? null;
  const start = useMutation({
    mutationFn: (body: { dry_run?: boolean; prefer?: string | null }) => mf.upgrade(f.key, body),
    onSuccess: (j) => { setJobId(j.id); qc.invalidateQueries({ queryKey: ["mf-jobs", f.key] }); },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  const d = f.drift;
  const done = (j: { status: string; result: UpgradeResult | null }) => {
    if (j.result?.status === "upgraded") toast("Upgraded", "pass");
    qc.invalidateQueries({ queryKey: ["mf-factory", f.key] });
    qc.invalidateQueries({ queryKey: ["mf-portfolio"] });
  };
  return (
    <div className="max-w-[880px]">
      <Section title="Where it stands" description="Upgrading generates the factory again from the current kernel and catalog and merges that into it. Local changes are kept by a three-way merge; files changed on both sides may conflict.">
        {!d?.behind ? (
          <Callout tone="pass" title="Up to date">The factory has the current kernel and the current version of every one of its modules.</Callout>
        ) : (
          <Card padded={false} className="divide-y divide-rule">
            {d.kernel?.behind && (
              <div className="flex items-center gap-3 px-4 py-3 text-[13px]">
                <span className="flex-1 text-ink">Kernel</span>
                <span className="text-ink-2">{d.kernel.factory.version} <ShortHash hash={d.kernel.factory.hash} /></span>
                <span className="text-ink-3">to</span>
                <span className="text-ink">{d.kernel.current.version} <ShortHash hash={d.kernel.current.hash} /></span>
              </div>
            )}
            {d.modules.map((m) => (
              <div key={m.id} className="flex items-center gap-3 px-4 py-3 text-[13px]">
                <Link to={`/meta/catalog/${m.id}`} className="min-w-0 flex-1 hover:underline"><span className="text-ink">{f.module_list.find((x) => x.id === m.id)?.title ?? m.id}</span> <span className="font-mono text-[11.5px] text-ink-3">{m.id}</span></Link>
                {m.status === "removed" ? <Badge tone="fail">Removed from the catalog</Badge> : (
                  <span className="text-ink-2">{m.version} <span className="text-ink-3">to</span> <span className="text-ink">{m.catalog_version}</span>{m.version === m.catalog_version && <span className="ml-2 text-[12px] text-warn">changed without a version bump</span>}</span>
                )}
              </div>
            ))}
          </Card>
        )}
      </Section>
      {d?.behind && (
        <div className="mb-8 flex flex-wrap items-center gap-2">
          <Button variant="primary" busy={start.isPending && !start.variables?.dry_run} onClick={() => start.mutate({})}>Upgrade</Button>
          <Button busy={start.isPending && start.variables?.dry_run} onClick={() => start.mutate({ dry_run: true })}>Preview the upgrade</Button>
          <span className="text-[12.5px] text-ink-3">The preview changes nothing.</span>
        </div>
      )}
      {shown && (
        <Section title="Latest">
          <JobView<UpgradeResult> key={shown} id={shown} onDone={done}>
            {(r) => <UpgradeOutcome r={r} f={f} onPrefer={(prefer) => start.mutate({ prefer })} busy={start.isPending} />}
          </JobView>
        </Section>
      )}
    </div>
  );
}

function UpgradeOutcome({ r, f, onPrefer, busy }: { r: UpgradeResult; f: FactoryDetail; onPrefer: (p: "local" | "upstream") => void; busy: boolean }) {
  if (r.status === "up-to-date") return <Callout tone="pass" title="Already up to date">Nothing to upgrade.</Callout>;
  if (r.status === "error") return <Callout tone="fail" title="The upgrade could not start">{r.error}</Callout>;
  if (r.status === "upgraded") {
    return (
      <Callout tone="pass" title="Upgraded">
        The factory now has the current kernel and modules; its local changes were kept.
        {r.studio_rebuilt === true && " Its app's pages were rebuilt."}
        {typeof r.studio_rebuilt === "string" && ` Rebuilding its app's pages failed: ${r.studio_rebuilt}.`}
        {r.engine_synced === true && " Its engine's packages were updated."}
        {f.app?.running && " Restart its app to load the new version."}
      </Callout>
    );
  }
  if (r.status === "conflicts") {
    return (
      <div className="space-y-3">
        <Callout tone="warn" title={`${plural(r.conflicts?.length ?? 0, "file")} changed both here and in the catalog`}>
          Git could not combine them, so the merge was undone and nothing changed. Choose whose version wins for these files, or merge them by hand.
        </Callout>
        <ul className="space-y-1">{(r.conflicts ?? []).map((c) => <li key={c}><Path>{c}</Path></li>)}</ul>
        <div className="flex flex-wrap gap-2">
          <Button busy={busy} onClick={() => onPrefer("local")}>Upgrade, keep local changes</Button>
          <Button busy={busy} onClick={() => onPrefer("upstream")}>Upgrade, take the catalog's version</Button>
        </div>
        <p className="text-[12.5px] text-ink-3">“Keep local changes” keeps this factory's lines wherever both changed; “take the catalog's version” uses the new catalog lines there. Everything else merges normally either way. By hand: in <Path>{f.path}</Path> run <span className="font-mono">git merge upstream</span>, resolve, commit.</p>
      </div>
    );
  }
  // dry-run
  const inc = r.incoming ?? [];
  const counts = { added: inc.filter((x) => x.change === "added").length, changed: inc.filter((x) => x.change === "changed").length, removed: inc.filter((x) => x.change === "removed").length };
  return (
    <div className="space-y-4">
      <div className="text-[13px] text-ink">
        {plural(inc.length, "file")} would change ({counts.changed} changed, {counts.added} added, {counts.removed} removed). {plural(r.local?.length ?? 0, "file")} changed locally.
      </div>
      {(r.overlap?.length ?? 0) > 0 ? (
        <Callout tone="warn" title={`${plural(r.overlap!.length, "file")} changed on both sides`}>
          These may conflict. Git merges them line by line; if the same lines changed, you choose which side wins.
          <ul className="mt-1.5">{r.overlap!.map((p) => <li key={p}><Path>{p}</Path></li>)}</ul>
        </Callout>
      ) : <Callout tone="pass" title="No file changed on both sides">The upgrade should merge cleanly.</Callout>}
      <FileList title="Arriving from the kernel and catalog" items={inc.map((x) => ({ path: x.path, tag: x.change, note: originWords(x.origin) }))} />
    </div>
  );
}

function FileList({ title, items }: { title: string; items: { path: string; tag: string; note?: string }[] }) {
  const [open, setOpen] = useState(false);
  if (!items.length) return null;
  const shown = open ? items : items.slice(0, 8);
  return (
    <div>
      <div className="mb-1.5 text-[13px] font-medium text-ink">{title}</div>
      <ul className="divide-y divide-rule rounded-[var(--radius-sm)] border border-rule">
        {shown.map((i) => (
          <li key={i.path} className="flex items-center gap-3 px-3 py-1.5 text-[12.5px]">
            <Path className="min-w-0 flex-1 truncate">{i.path}</Path>
            {i.note && <span className="truncate text-ink-3">{i.note}</span>}
            <Badge tone={i.tag === "added" ? "pass" : i.tag === "removed" ? "fail" : "neutral"}>{i.tag}</Badge>
          </li>
        ))}
      </ul>
      {items.length > 8 && <button className="mt-1.5 text-[12.5px] text-brand-ink hover:underline" onClick={() => setOpen(!open)}>{open ? "Show fewer" : `Show all ${items.length}`}</button>}
    </div>
  );
}

function originWords(origin?: string | null): string {
  if (!origin) return "";
  const [kind, a] = origin.split(":");
  if (kind === "kernel") return "kernel";
  if (kind === "module") return `module ${a}`;
  if (kind === "template") return `template of ${a}`;
  if (kind === "generated") return "generated";
  return origin;
}

// ---------------------------------------------------------------------------
// Harvest
// ---------------------------------------------------------------------------

const CATEGORY: Record<string, { label: string; tone: "brand" | "neutral" | "warn" }> = {
  module: { label: "Module file", tone: "brand" },
  kernel: { label: "Kernel file", tone: "brand" },
  template: { label: "From a template", tone: "neutral" },
  "insert-modified": { label: "Shaped by inserts", tone: "warn" },
  generated: { label: "Generated", tone: "neutral" },
  project: { label: "Project knowledge", tone: "neutral" },
  new: { label: "New file", tone: "neutral" },
};

function whyNot(c: LocalChange): string {
  if (c.harvested_in) return `Already applied on ${c.harvested_in}.`;
  if (c.category === "template") return "Rendered from a template: change the template in the module by hand.";
  if (c.category === "generated") return c.note || "Written by the generator from the profile: change the profile or the generator instead.";
  if (c.category === "insert-modified") return c.note;
  if (c.category === "new") return "A new file with no obvious home in the catalog: move it into a module by hand if it is useful elsewhere.";
  if (c.category === "project") return "Project knowledge stays with the project.";
  return "";
}

function Harvest({ f }: { f: FactoryDetail }) {
  const q = useQuery({ queryKey: ["mf-changes", f.key], queryFn: () => mf.changes(f.key) });
  const latest = useLatestJob(f.key, ["harvest"]);
  const [picked, setPicked] = useState<Record<string, boolean>>({});
  const [jobId, setJobId] = useState<string | null>(null);
  const toast = useToast();
  const qc = useQueryClient();
  const apply = useMutation({
    mutationFn: (files: string[]) => mf.harvestApply(f.key, files),
    onSuccess: (j) => { setJobId(j.id); setPicked({}); },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  const changes = q.data?.changes ?? [];
  const pickable = useMemo(() => changes.filter((c) => c.mappable && !c.harvested_in), [changes]);
  const chosen = pickable.filter((c) => picked[c.path] ?? true);
  const shown = jobId ?? latest?.id ?? null;
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={3} />;
  return (
    <div className="max-w-[1080px]">
      <Section title="Local changes" description="What changed in this factory since it was generated, traced to where each file came from. Kernel and module files can go back to the catalog on a new branch, for review and tests before anything is merged.">
        {!changes.length ? (
          <EmptyState title="No local changes">When you or the factory's agents change its workflows, rules, checks or code, the changes show up here, ready to bring back to the catalog.</EmptyState>
        ) : (
          <div className="space-y-2.5">
            {changes.map((c) => <ChangeRow key={c.path} c={c} checked={c.mappable && !c.harvested_in ? (picked[c.path] ?? true) : false} onCheck={(v) => setPicked({ ...picked, [c.path]: v })} />)}
          </div>
        )}
      </Section>
      {pickable.length > 0 && (
        <div className="mb-8 flex flex-wrap items-center gap-3">
          <Button variant="primary" icon={<GitBranch size={14} />} disabled={!chosen.length} busy={apply.isPending} onClick={() => apply.mutate(chosen.map((c) => c.path))}>
            Apply {chosen.length === 1 ? "1 change" : `${chosen.length} changes`} to a catalog branch
          </Button>
          <span className="text-[12.5px] text-ink-3">Your checkout is not touched: the branch gets its own folder under .msf/harvest, and the modules it changes get a new version.</span>
        </div>
      )}
      {shown && (
        <Section title="Latest">
          <JobView<HarvestApplyResult> key={shown} id={shown} onDone={() => { qc.invalidateQueries({ queryKey: ["mf-changes", f.key] }); qc.invalidateQueries({ queryKey: ["mf-harvests"] }); qc.invalidateQueries({ queryKey: ["mf-factory", f.key] }); }}>
            {(r) => r.error ? <Callout tone="fail" title="Nothing was applied">{r.error}</Callout> : !r.branch ? <Callout title="Nothing to apply">{r.note}</Callout> : (
              <div className="space-y-2 text-[13px]">
                <Callout tone={r.conflicts?.length ? "warn" : "pass"} title={`Applied ${plural(r.applied?.length ?? 0, "change")} on ${r.branch}`}
                  action={<Link to="/meta/harvest"><Button size="sm">Review the branch</Button></Link>}>
                  {r.bumped?.length ? `New versions for ${r.bumped.join(", ")}. ` : ""}
                  {r.conflicts?.length ? `${plural(r.conflicts.length, "file")} had conflicting catalog changes and carry conflict markers: ${r.conflicts.join(", ")}.` : "Run the catalog tests on the branch, then merge it."}
                </Callout>
              </div>
            )}
          </JobView>
        </Section>
      )}
    </div>
  );
}

function ChangeRow({ c, checked, onCheck }: { c: LocalChange; checked: boolean; onCheck: (v: boolean) => void }) {
  const [open, setOpen] = useState(false);
  const cat = CATEGORY[c.category] ?? { label: humanize(c.category), tone: "neutral" as const };
  const can = c.mappable && !c.harvested_in;
  const lines = (c.diff ?? "").split("\n").filter((ln) => !/^(diff --git|index |--- |\+\+\+ |new file mode|deleted file mode)/.test(ln));
  return (
    <Card padded={false}>
      <div className="flex items-start gap-3 px-4 py-3">
        <div className="pt-0.5">{can ? <Checkbox checked={checked} onChange={onCheck} label={<span className="sr-only">Include {c.path}</span>} /> : <span className="inline-block h-4 w-4" />}</div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-[12.5px] text-ink">{c.path}</span>
            <Badge tone={cat.tone}>{cat.label}</Badge>
            <span className="text-[12px] text-ink-3">{c.status === "A" ? "added" : c.status === "D" ? "deleted" : "modified"}</span>
            {c.harvested_in && <Badge tone="pass">Harvested</Badge>}
          </div>
          <div className="mt-1 text-[12.5px] text-ink-2">
            {c.target ? <>Goes to <span className="font-mono text-[12px]">{c.target}</span>{c.origin !== "new" && <span className="text-ink-3"> (from {originWords(c.origin)})</span>}</> : <span className="text-ink-3">{whyNot(c)}</span>}
          </div>
          {c.target && !can && whyNot(c) && <div className="mt-0.5 text-[12.5px] text-ink-3">{whyNot(c)}</div>}
        </div>
        <button className="inline-flex shrink-0 items-center gap-1 text-[12.5px] text-ink-2 hover:text-ink" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}<ChangeCount additions={c.additions ?? 0} deletions={c.deletions ?? 0} />
        </button>
      </div>
      {open && (
        <div className="max-h-[420px] overflow-auto border-t border-rule py-1">
          {lines.length ? lines.map((ln, k) => (
            <div key={k} className={clsx("diff-line", ln.startsWith("+") ? "diff-add" : ln.startsWith("-") ? "diff-del" : ln.startsWith("@@") ? "diff-hunk" : "text-ink-2")}>{ln || " "}</div>
          )) : <div className="px-4 py-2 text-[12.5px] text-ink-3">No textual changes to show.</div>}
        </div>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------------------
// Validate
// ---------------------------------------------------------------------------

function Checks({ f }: { f: FactoryDetail }) {
  const latest = useLatestJob(f.key, ["validate"]);
  const [jobId, setJobId] = useState<string | null>(null);
  const toast = useToast();
  const qc = useQueryClient();
  const start = useMutation({
    mutationFn: () => mf.validate(f.key),
    onSuccess: (j) => { setJobId(j.id); qc.invalidateQueries({ queryKey: ["mf-jobs", f.key] }); },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  const shown = jobId ?? latest?.id ?? null;
  return (
    <div className="max-w-[880px]">
      <Section title="Validate" description="Runs the metafactory's checks on the factory as it is now: its workflows and teams load in its own engine, checks compile, every coding agent's files render, the app boots, and nothing leaks into the project's repositories. It takes a minute or two."
        actions={<Button variant="primary" busy={start.isPending} onClick={() => start.mutate()}>Validate</Button>}>
        {shown ? (
          <JobView<{ passed: boolean; checks: { name: string; passed: boolean; detail: string }[] }> key={shown} id={shown} onDone={(j) => toast(j.result?.passed ? "All checks passed" : "Some checks failed", j.result?.passed ? "pass" : "fail")}>
            {(r) => <CheckList checks={r.checks} />}
          </JobView>
        ) : <div className="text-[13px] text-ink-3">Not validated since the app started.</div>}
      </Section>
      {f.checks?.length ? (
        <Section title="When it was generated" description={f.generated_at ? dateTime(f.generated_at) : undefined}>
          <CheckList checks={f.checks} />
        </Section>
      ) : null}
    </div>
  );
}
