// Dependency updates: Project → Dependencies (the last scan per ecosystem, outdated by risk,
// advisories, "Update dependencies") and an Updates tab on the runs of the pipeline (batches with
// their outcome, packages current → target, what was skipped and why). Same data as
// GET /api/m/workflow-dependency-updates/latest and /runs/<id>, `factory deps` and `factory deps show`.

import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Package, RefreshCw, ShieldAlert } from "lucide-react";
import { api } from "@kernel/lib/api";
import type { RunView } from "@kernel/lib/v";
import type { StudioModule } from "@kernel/modules/types";
import {
  Badge, Button, Callout, Card, Code, EmptyState, ErrorNote, Loading, Markdown, Stat, Status, Tag,
  dateTime, humanize, plural, since, type Tone,
} from "@kernel/ds";

const MID = "workflow-dependency-updates";
const HARNESS = "dependency_updates";
const NEW_WORK = `/work/new?workflow=${HARNESS}`;

type Update = "patch" | "minor" | "major";
interface EcoRow { surface: string; path: string; ecosystem: string; label: string; tool: string; checked: boolean; audited: boolean; outdated: number; patch: number; minor: number; major: number; advisories: number; security: number }
interface Advisory { ecosystem: string; surface: string; package: string; id: string; severity: string; title: string; fixed_in: string | null }
interface RunMeta { run_id: string; status: string | null; created_at: string | null; finished_at: string | null }
interface Counts { outdated?: number; by_update?: Record<Update, number>; security?: number; advisories?: number; by_severity?: Record<string, number> }
interface PlannedPkg { name: string; current: string | null; target: string; latest: string | null; update: Update; dev: boolean; advisories: string[]; security?: boolean; transitive?: boolean; needs_major?: boolean; held_major?: string; now?: string | null; held_back?: string | null }
interface Batch { id: string; title: string; kind: "security" | "minor" | "major"; risk: string; ecosystem: string; tool: string; surface: string; status: string; reason: string | null; packages: PlannedPkg[]; breaking_changes: string[]; notes: string; summary: string | null }
interface Skipped { ecosystem: string; surface: string; name: string; current: string | null; latest: string | null; update: string | null; reason: string }
interface BatchesView { policy: { allow_major: boolean; max_batches: number; ignore: string[] } | null; items: Batch[]; skipped: Skipped[]; planned: boolean }
interface Latest {
  scan: {
    run: RunMeta; generated_at: string; counts: Counts; before: Counts; ecosystems: EcoRow[]; advisories: Advisory[]; notes: string[];
    outcome: { updated_batches: number; updated_packages: number; not_updated_batches: number; advisories_fixed: number | null };
  } | null;
  batches?: BatchesView; runs?: RunMeta[];
}
interface RunData {
  run: RunMeta; scanned: boolean;
  scan: { generated_at: string; counts: Counts; ecosystems: EcoRow[]; notes: string[] } | null;
  batches: BatchesView;
  audit_after: { before: number; after: number; fixed: Advisory[]; remaining: Advisory[]; new: Advisory[] } | null;
}

const SEVERITY_TONE: Record<string, Tone> = { critical: "fail", high: "fail", moderate: "warn", medium: "warn", low: "neutral" };
const BATCH_STATUS: Record<string, { status: string; label: string }> = {
  updated: { status: "passed", label: "Updated" },
  working: { status: "running", label: "Updating" },
  planned: { status: "pending", label: "Planned" },
  skipped: { status: "skipped", label: "Skipped" },
  reverted: { status: "failed", label: "Reverted" },
  failed: { status: "failed", label: "Failed" },
  not_run: { status: "cancelled", label: "Not run" },
};
const KIND_LABEL: Record<string, string> = { security: "Security fix", minor: "Patch and minor", major: "Major" };

function Num({ n, tone }: { n: number; tone?: string }) {
  return n ? <span className={`tabular-nums ${tone ?? "text-ink"}`}>{n}</span> : <span className="text-ink-3">–</span>;
}

function Versions({ from, to }: { from: string | null | undefined; to: string | null | undefined }) {
  return (
    <span className="whitespace-nowrap font-mono text-[12.5px]">
      <span className="text-ink-2">{from || "?"}</span>
      <span className="mx-1.5 text-ink-3" aria-label="to">→</span>
      <span className="text-ink">{to || "?"}</span>
    </span>
  );
}

function UpdateTag({ u }: { u: string | null | undefined }) {
  if (!u) return null;
  return u === "major" ? <Badge tone="warn">major</Badge> : <Tag>{u}</Tag>;
}

// ---------------------------------------------------------------------------
// Project → Dependencies
// ---------------------------------------------------------------------------

function DependenciesSection() {
  const nav = useNavigate();
  const q = useQuery({ queryKey: [MID, "latest"], queryFn: () => api.module<Latest>(MID, "/latest"), refetchInterval: 15000 });
  const [showNotes, setShowNotes] = useState(false);
  const start = <Button size="sm" icon={<RefreshCw size={13} />} onClick={() => nav(NEW_WORK)}>Update dependencies</Button>;
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={2} />;
  const s = q.data.scan;
  if (!s) {
    return (
      <EmptyState icon={<Package size={20} />} title="No dependency scan yet" action={start}>
        Updating dependencies starts with a scan: each ecosystem's own tool lists what is outdated and what has a known advisory.
        Then the updates go in batch by batch, security fixes first, each checked against the tests.
      </EmptyState>
    );
  }
  const c = s.counts;
  const by = c.by_update ?? { patch: 0, minor: 0, major: 0 };
  const running = s.run.status === "running" || s.run.status === "pending";
  const o = s.outcome;
  const after = [
    o.updated_packages ? `${plural(o.updated_packages, "package")} updated` : "",
    o.advisories_fixed ? `${plural(o.advisories_fixed, "advisory", "advisories")} fixed` : "",
    o.not_updated_batches ? `${plural(o.not_updated_batches, "batch", "batches")} left out` : "",
  ].filter(Boolean);
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2">
        <p className="min-w-0 flex-1 text-[13px] text-ink-2">
          Checked <span title={dateTime(s.generated_at)}>{since(s.generated_at)}</span> by{" "}
          <Link className="text-brand-ink hover:underline" to={`/work/${s.run.run_id}?tab=m:updates`}>{s.run.run_id}</Link>
          {running ? ", which is still updating." : after.length ? `, which then had ${after.join(", ")}.` : "."}
          {(s.before.outdated ?? 0) !== (c.outdated ?? 0) ? ` ${s.before.outdated} were outdated before it.` : ""}
        </p>
        {start}
      </div>

      <div className="mb-5 grid grid-cols-2 gap-x-8 gap-y-4 sm:grid-cols-4">
        <Stat label="Outdated" value={c.outdated ?? 0} sub={`${by.patch} patch, ${by.minor} minor`} />
        <Stat label="Major updates" value={by.major} sub="each needs its own batch" />
        <Stat label="Security fixes" value={c.security ?? 0} sub="outdated packages with an advisory" />
        <Stat label="Advisories" value={c.advisories ?? 0} sub={severityLine(c.by_severity)} />
      </div>

      <Card padded={false}>
        <table className="w-full text-[13px]">
          <thead>
            <tr className="border-b border-rule text-left text-[12px] text-ink-3">
              <th className="px-5 py-2.5 font-normal">Part</th>
              <th className="px-3 py-2.5 font-normal">Ecosystem</th>
              <th className="px-3 py-2.5 text-right font-normal">Patch</th>
              <th className="px-3 py-2.5 text-right font-normal">Minor</th>
              <th className="px-3 py-2.5 text-right font-normal">Major</th>
              <th className="px-3 py-2.5 text-right font-normal">Advisories</th>
              <th className="px-5 py-2.5 font-normal">Checked with</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-rule">
            {s.ecosystems.map((e) => (
              <tr key={`${e.surface}-${e.ecosystem}`}>
                <td className="px-5 py-2.5 font-medium text-ink" title={e.path}>{e.surface}</td>
                <td className="px-3 py-2.5 text-ink-2">{e.label}</td>
                {e.checked ? (
                  <>
                    <td className="px-3 py-2.5 text-right"><Num n={e.patch} /></td>
                    <td className="px-3 py-2.5 text-right"><Num n={e.minor} /></td>
                    <td className="px-3 py-2.5 text-right"><Num n={e.major} tone="text-warn" /></td>
                  </>
                ) : <td colSpan={3} className="px-3 py-2.5 text-right text-[12.5px] text-ink-3">not checked</td>}
                <td className="px-3 py-2.5 text-right">{e.audited ? <Num n={e.advisories} tone="text-fail" /> : <span className="text-[12.5px] text-ink-3">not checked</span>}</td>
                <td className="px-5 py-2.5"><Code>{e.tool}</Code></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      {s.advisories.length > 0 && (
        <div className="mt-5">
          <h3 className="mb-2 flex items-center gap-2 text-[13.5px] font-[650] text-ink"><ShieldAlert size={15} className="text-fail" aria-hidden />Security advisories</h3>
          <Card padded={false} className="divide-y divide-rule">
            {s.advisories.slice(0, 8).map((a, i) => <AdvisoryRow key={`${a.id}-${a.package}-${i}`} a={a} />)}
          </Card>
          {s.advisories.length > 8 && <p className="mt-2 text-[12.5px] text-ink-3">and {s.advisories.length - 8} more; <Code>factory deps</Code> lists them all.</p>}
        </div>
      )}

      {s.notes.length > 0 && (
        <div className="mt-4">
          <button type="button" className="inline-flex items-center gap-1 text-[12.5px] text-ink-2 hover:text-ink" onClick={() => setShowNotes(!showNotes)} aria-expanded={showNotes}>
            {showNotes ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
            {plural(s.notes.length, "thing")} could not be checked
          </button>
          {showNotes && <ul className="mt-2 max-w-[86ch] space-y-1 pl-5 text-[12.5px] text-ink-2">{s.notes.map((n, i) => <li key={i} className="list-disc">{n}</li>)}</ul>}
        </div>
      )}
    </div>
  );
}

function severityLine(by?: Record<string, number>): string {
  if (!by || !Object.keys(by).length) return "none known";
  const order = ["critical", "high", "moderate", "medium", "low", "unrated", "unknown"];
  return Object.entries(by).sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0])).map(([k, n]) => `${n} ${k}`).join(", ");
}

function AdvisoryRow({ a }: { a: Advisory }) {
  const link = /^https?:\/\//.test(a.id) ? a.id : null;
  const label = link ? link.replace(/^https?:\/\/(www\.)?/, "").replace(/^github\.com\/advisories\//, "") : a.id;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-2.5 text-[13px]">
      <Badge tone={SEVERITY_TONE[a.severity] ?? "neutral"}>{a.severity}</Badge>
      <span className="font-medium text-ink">{a.package || "?"}</span>
      <span className="text-[12.5px] text-ink-3">{a.surface}</span>
      <span className="min-w-0 flex-1 truncate text-ink-2" title={a.title}>{a.title}</span>
      {a.fixed_in && <span className="text-[12.5px] text-ink-2">fixed in <span className="font-mono">{a.fixed_in}</span></span>}
      {link ? <a className="font-mono text-[12px] text-brand-ink hover:underline" href={link} target="_blank" rel="noreferrer">{label}</a> : <span className="font-mono text-[12px] text-ink-3">{label}</span>}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Run → Updates
// ---------------------------------------------------------------------------

function UpdatesTab({ runId, run }: { runId: string; run: RunView }) {
  const nav = useNavigate();
  const mine = run.item.harness_id === HARNESS;
  const live = ["running", "pending", "paused", "waiting_rate_limit"].includes(run.item.status);
  const q = useQuery({ queryKey: [MID, "run", runId], queryFn: () => api.module<RunData>(MID, `/runs/${runId}`), enabled: mine, refetchInterval: live ? 4000 : false });
  if (!mine) {
    return (
      <EmptyState icon={<Package size={20} />} title="This work did not update dependencies"
        action={<Button size="sm" onClick={() => nav(NEW_WORK)}>Update dependencies</Button>}>
        The Updates tab shows the batches of an Update dependencies run: what was updated, what was skipped and why.
      </EmptyState>
    );
  }
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={4} />;
  const d = q.data;
  if (!d.scanned) return <EmptyState title="Not scanned yet">The scan runs first; the batches appear here once they are planned.</EmptyState>;
  const items = d.batches.items;
  const n = (k: string) => items.filter((b) => b.status === k).length;
  const pkgUpdated = items.filter((b) => b.status === "updated").reduce((t, b) => t + b.packages.filter((p) => !p.held_back).length, 0);
  const pol = d.batches.policy;
  return (
    <div className="max-w-[1080px]">
      <div className="mb-6 grid grid-cols-2 gap-x-8 gap-y-4 sm:grid-cols-4">
        <Stat label="Packages updated" value={pkgUpdated} sub={`of ${d.scan?.counts.outdated ?? 0} outdated`} />
        <Stat label="Batches updated" value={n("updated")} sub={`of ${plural(items.length, "batch", "batches")} planned`} />
        <Stat label="Skipped or reverted" value={n("skipped") + n("reverted") + n("failed")} sub={n("not_run") ? `${n("not_run")} not run` : "with the reasons below"} />
        <Stat label="Advisories" value={d.audit_after ? d.audit_after.after : d.scan?.counts.advisories ?? 0}
          sub={d.audit_after ? `${d.audit_after.fixed.length} fixed, ${d.audit_after.new.length} new` : "before the updates"} />
      </div>
      {pol && (
        <p className="mb-5 text-[13px] text-ink-2">
          Majors {pol.allow_major ? "included" : "held back"}, at most {plural(pol.max_batches, "batch", "batches")}
          {pol.ignore.length ? <>, leaving alone {pol.ignore.map((x, i) => <span key={x}>{i ? ", " : ""}<Code>{x}</Code></span>)}</> : null}.
        </p>
      )}

      {d.audit_after && d.audit_after.new.length > 0 && (
        <div className="mb-5"><Callout tone="fail" title="The updates brought in new advisories">
          {d.audit_after.new.map((a) => `${a.package} ${a.id} (${a.severity})`).join("; ")}
        </Callout></div>
      )}

      {items.length === 0 ? (
        <EmptyState title="Nothing to update">{d.batches.skipped.length ? "Every outdated package was left alone; the reasons are below." : "Every dependency was current when this run scanned."}</EmptyState>
      ) : (
        <div className="space-y-3">{items.map((b) => <BatchCard key={b.id} b={b} />)}</div>
      )}

      {d.batches.skipped.length > 0 && (
        <div className="mt-8">
          <h3 className="mb-1 text-[15px] font-[650] text-ink">Not planned</h3>
          <p className="mb-3 text-[13px] text-ink-2">Outdated, but left alone in this run.</p>
          <Card padded={false}>
            <table className="w-full text-[13px]">
              <thead><tr className="border-b border-rule text-left text-[12px] text-ink-3">
                <th className="px-5 py-2 font-normal">Package</th><th className="px-3 py-2 font-normal">Part</th><th className="px-3 py-2 font-normal">Versions</th><th className="px-5 py-2 font-normal">Why</th>
              </tr></thead>
              <tbody className="divide-y divide-rule">
                {d.batches.skipped.map((s, i) => (
                  <tr key={`${s.surface}-${s.name}-${i}`} className="align-top">
                    <td className="px-5 py-2.5 font-medium text-ink">{s.name}</td>
                    <td className="px-3 py-2.5 text-ink-2">{s.surface}</td>
                    <td className="px-3 py-2.5"><Versions from={s.current} to={s.latest} /> <UpdateTag u={s.update} /></td>
                    <td className="px-5 py-2.5 text-ink-2">{s.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </div>
      )}
    </div>
  );
}

function BatchCard({ b }: { b: Batch }) {
  const [open, setOpen] = useState(false);
  const st = BATCH_STATUS[b.status] ?? { status: b.status, label: humanize(b.status) };
  return (
    <Card padded={false}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-5 pt-4">
        <Status status={st.status} label={st.label} />
        <span className="min-w-0 flex-1 text-[14.5px] font-[650] text-ink">{b.title}</span>
        <Tag>{KIND_LABEL[b.kind] ?? humanize(b.kind)}</Tag>
        <Badge tone={b.risk === "high" ? "warn" : "neutral"}>{b.risk} risk</Badge>
      </div>
      {b.reason && ["skipped", "reverted", "failed"].includes(b.status) && (
        <p className="mx-5 mt-2 max-w-[90ch] text-[13px] text-ink-2"><span className="text-ink-3">Why: </span>{b.reason}</p>
      )}
      <table className="mt-3 w-full table-fixed text-[13px]">
        <colgroup><col className="w-[30%]" /><col className="w-[22%]" /><col className="w-[18%]" /><col /></colgroup>
        <tbody className="divide-y divide-rule border-t border-rule">
          {b.packages.map((p) => (
            <tr key={p.name} className="align-top">
              <td className="px-5 py-2 font-medium text-ink">
                {p.name}
                {p.dev && <span className="ml-2 text-[12px] font-normal text-ink-3">dev</span>}
                {p.transitive && <span className="ml-2 text-[12px] font-normal text-ink-3">indirect</span>}
              </td>
              <td className="px-3 py-2"><Versions from={p.current} to={p.target} /></td>
              <td className="px-3 py-2"><span className="inline-flex flex-wrap gap-1.5"><UpdateTag u={p.update} />{p.security && <Badge tone="fail"><ShieldAlert size={11} aria-hidden />security</Badge>}</span></td>
              <td className="px-5 py-2 text-[12.5px] text-ink-2">
                {p.held_back ? <span><span className="text-warn">Held back: </span>{p.held_back}</span>
                  : p.now ? <span>now <span className="font-mono text-ink">{p.now}</span></span>
                    : p.held_major ? <span className="text-ink-3">major {p.held_major} held back</span> : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {(b.breaking_changes.length > 0 || b.summary) && (
        <div className="border-t border-rule px-5 py-3">
          {b.breaking_changes.length > 0 && (
            <div className="mb-2">
              <div className="mb-1 text-[12.5px] text-ink-3">Breaking changes handled</div>
              <ul className="space-y-1 pl-5 text-[13px] text-ink-2">{b.breaking_changes.map((x, i) => <li key={i} className="list-disc">{x}</li>)}</ul>
            </div>
          )}
          {b.summary && (
            <>
              <button type="button" className="inline-flex items-center gap-1 text-[12.5px] text-brand-ink hover:underline" onClick={() => setOpen(!open)} aria-expanded={open}>
                {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}The updater's notes
              </button>
              {open && <div className="mt-2 max-w-[86ch]"><Markdown text={b.summary.replace(/^\s*# .*\n+/, "")} /></div>}
            </>
          )}
        </div>
      )}
    </Card>
  );
}

const mod: StudioModule = {
  id: MID,
  runTabs: [{ id: "updates", label: "Updates", component: UpdatesTab, when: (run) => run.item.harness_id === HARNESS }],
  projectSections: [{ id: "dependencies", title: "Dependencies", component: DependenciesSection }],
};
export default mod;
