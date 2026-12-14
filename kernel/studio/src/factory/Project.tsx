// Project: what the factory knows about the project it works on. Its workspaces, how each part
// builds and tests (learned by Configure), the failures that were there before it came, the map
// of the codebase (from Explore) and the knowledge documents every agent reads.

import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, FileText, Map as MapIcon, RefreshCw, XCircle } from "lucide-react";
import { v, type ProjectData, type Surface, type Workflow } from "../lib/v";
import { vc, type CodebaseData } from "../lib/v_config";
import { collect } from "../modules/registry";
import {
  Badge, Button, Callout, Card, Code, Command, EmptyState, ErrorNote, Loading, Page, PageHeader, Section, Status, Tag,
  dateTime, humanize, plural, since,
} from "../ds";
import { MarkdownDoc } from "./parts/config-doc";
import { LaunchDialog } from "./parts/config-launch";

export default function Project() {
  const { doc } = useParams();
  return doc ? <DocPage name={doc} /> : <ProjectHome />;
}

const CHECK_NAMES: Record<string, string> = { build_floor: "Builds", regression_floor: "Tests, no regressions", smoke: "Cold boot", e2e_floor: "End-to-end", baseline: "Baseline recorded" };

function ProjectHome() {
  const q = useQuery({ queryKey: ["project"], queryFn: v.project, refetchInterval: 15000 });
  const cb = useQuery({ queryKey: ["config-codebase"], queryFn: vc.codebase, refetchInterval: 30000 });
  const wf = useQuery({ queryKey: ["workflows"], queryFn: v.workflows });
  const active = useQuery({ queryKey: ["work", "active"], queryFn: () => v.work({ status: "active" }), refetchInterval: 5000 });
  const [launch, setLaunch] = useState<Workflow | null>(null);
  const sections = collect("projectSections");
  const d = q.data;
  const configure = wf.data?.find((w) => w.id === "configure" && w.kind === "pipeline");
  const explore = wf.data?.find((w) => w.id === "explore" && w.kind === "pipeline");
  const running = (h: string) => active.data?.items.find((i) => i.harness_id === h);
  const configuring = running("configure");
  const configured = d?.health.configured;
  return (
    <Page>
      <PageHeader title="Project" description="What the factory knows about the project it works on: how each part builds and tests, what was already failing, a map of the code and the knowledge every agent reads first."
        meta={configured ? <><span>Configured {since(configured.at)}</span><Link className="hover:text-ink hover:underline" to={`/work/${configured.run_id}`}>by run {configured.run_id}</Link></> : undefined}
        actions={configure && (configuring
          ? <Link to={`/work/${configuring.run_id}`}><Button icon={<RefreshCw size={14} className="animate-spin" />}>Configure is running</Button></Link>
          : <Button variant={configured ? "secondary" : "primary"} icon={<RefreshCw size={14} />} onClick={() => setLaunch(configure)}>{configured ? "Run Configure again" : "Configure the factory"}</Button>)} />
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !d ? <Loading rows={5} /> : (
        <>
          {!configured && (
            <div className="mb-8">
              <Callout tone="warn" title="Not configured yet" action={configure ? <Button size="sm" variant="primary" onClick={() => setLaunch(configure)}>Configure the factory</Button> : undefined}>
                Configure builds every part of the project, finds the real test commands, records what already fails and writes down the project's structure and conventions. Every check depends on it.
              </Callout>
            </div>
          )}
          <Workspaces d={d} />
          <Surfaces d={d} />
          <Baseline d={d} />
          <Codebase cb={cb.data} error={cb.error} explore={explore} exploring={running("explore")?.run_id} onUpdate={() => explore && setLaunch(explore)} />
          <Knowledge d={d} />
          {sections.map((S) => <Section key={S.id} title={S.title}><S.component /></Section>)}
        </>
      )}
      {launch && (
        <LaunchDialog open onClose={() => setLaunch(null)} harnessId={launch.id} inputs={launch.inputs}
          title={launch.id === "configure" ? (configured ? "Run Configure again" : "Configure the factory") : "Update the codebase map"}
          start={launch.id === "configure" ? "Run Configure" : "Update the map"}
          description={launch.id === "configure"
            ? "An agent builds and tests every part of the project, records the baseline and rewrites the knowledge documents. You approve the result in the Inbox."
            : "An agent reads the code again and rewrites the map: architecture, a directory map and notes per part."} />
      )}
    </Page>
  );
}

function Workspaces({ d }: { d: ProjectData }) {
  return (
    <Section title={d.workspaces.length === 1 ? "Workspace" : "Workspaces"} description={d.workspaces.length > 1 ? "The repositories this factory serves." : undefined}>
      {d.workspaces.length === 0 ? <p className="text-[13px] text-ink-3">No workspaces are set; the factory works in the folders work is given.</p> : (
        <Card padded={false} className="divide-y divide-rule">
          {d.workspaces.map((w) => (
            <div key={w.id} className="flex flex-wrap items-center gap-x-5 gap-y-1 px-5 py-3">
              <span className="min-w-[120px] text-[14px] font-medium text-ink">{w.id}</span>
              <span className="text-[13px] text-ink-2">{humanize(w.shape)}</span>
              <span className="flex flex-wrap gap-1.5">{w.stack.map((s) => <Tag key={s}>{humanize(s)}</Tag>)}</span>
              <span className="min-w-0 flex-1 truncate text-right font-mono text-[12px] text-ink-3" title={w.abs_path}>{w.abs_path}</span>
              {!w.exists && <Status status="failed" label="Folder missing" />}
            </div>
          ))}
        </Card>
      )}
    </Section>
  );
}

function Surfaces({ d }: { d: ProjectData }) {
  const checks = Object.entries(d.health.latest_checks);
  const surfaces = d.health.surfaces;
  return (
    <Section title="How it builds and tests" description="Per part of the project, the commands Configure proved. Checks run them after every step that changes code.">
      {checks.length > 0 && (
        <div className="mb-4 flex flex-wrap gap-x-6 gap-y-2">
          {checks.map(([k, c]) => (
            <Link key={k} to={`/work/${c.run_id}`} title={c.reason} className="inline-flex items-center gap-1.5 text-[13px] hover:underline">
              {c.passed ? <CheckCircle2 size={15} className="text-pass" aria-label="passed" /> : <XCircle size={15} className="text-fail" aria-label="failed" />}
              <span className="text-ink">{CHECK_NAMES[k] ?? humanize(k)}</span>
              <span className="text-[12px] text-ink-3">{since(c.at)}</span>
            </Link>
          ))}
        </div>
      )}
      {surfaces.length === 0 ? <EmptyState title="Nothing known yet">Configure finds how each part of the project builds and tests.</EmptyState> : (
        <div className="space-y-3">{surfaces.map((s, i) => <SurfaceCard key={`${s.repo}-${i}`} s={s} workspaces={d.workspaces.map((w) => w.abs_path)} />)}</div>
      )}
    </Section>
  );
}

const norm = (p: string) => p.replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();

function SurfaceCard({ s, workspaces }: { s: Surface; workspaces: string[] }) {
  const ownFolder = s.cwd && s.cwd !== "." && !workspaces.some((w) => norm(w) === norm(s.cwd));
  const rows: [string, string[] | null | undefined][] = [["Build", s.build], ["Test", s.test], ["End-to-end", s.e2e], ["Cold boot", s.smoke]];
  return (
    <Card>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <span className="text-[15px] font-[650] text-ink">{s.repo}</span>
        {s.kind && <span className="text-[12.5px] text-ink-3">{humanize(s.kind)}</span>}
        {ownFolder && <Code>{s.cwd}</Code>}
        <span className="ml-auto">{s.ok === true ? <Status status="passed" label="Builds and tests" /> : s.ok === false ? <Status status="failed" label="Could not be stood up" /> : <Status status="pending" label="Not proved" />}</span>
      </div>
      <dl className="grid grid-cols-[110px_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-[13px]">
        {rows.map(([k, argv]) => (
          <div key={k} className="contents">
            <dt className="text-ink-3">{k}</dt>
            <dd className="min-w-0 break-all"><Command argv={argv} /></dd>
          </div>
        ))}
      </dl>
      {s.notes && <p className="mt-3 max-w-[76ch] border-t border-rule pt-3 text-[13px] text-ink-2">{s.notes}</p>}
    </Card>
  );
}

function Baseline({ d }: { d: ProjectData }) {
  const b = d.baseline;
  return (
    <Section title="Baseline" description="Tests that already failed before the factory changed anything. They do not count as regressions.">
      {!b ? <p className="text-[13px] text-ink-3">No baseline recorded yet. Configure records it.</p>
        : b.failures.length === 0 && b.skipped.length === 0 ? <p className="inline-flex items-center gap-2 text-[13.5px] text-ink-2"><CheckCircle2 size={15} className="text-pass" />Every test passed when the baseline was recorded.</p>
          : (
            <Card>
              {b.failures.length > 0 && <><div className="mb-1.5 text-[13px] font-medium text-ink">{plural(b.failures.length, "failing test")}</div><ul className="space-y-0.5 font-mono text-[12.5px] text-ink-2">{b.failures.slice(0, 40).map((f) => <li key={f} className="truncate" title={f}>{f}</li>)}{b.failures.length > 40 && <li>and {b.failures.length - 40} more</li>}</ul></>}
              {b.skipped.length > 0 && <div className="mt-3 text-[13px] text-ink-2">{plural(b.skipped.length, "part")} could not be run: {b.skipped.join(", ")}</div>}
            </Card>
          )}
    </Section>
  );
}

function Codebase({ cb, error, explore, exploring, onUpdate }: { cb?: CodebaseData; error: unknown; explore?: Workflow; exploring?: string; onUpdate: () => void }) {
  const f = cb?.freshness;
  const action = explore ? (exploring
    ? <Link to={`/work/${exploring}`}><Button size="sm" icon={<RefreshCw size={13} className="animate-spin" />}>Updating the map</Button></Link>
    : <Button size="sm" icon={<MapIcon size={13} />} onClick={onUpdate}>{cb?.docs.length ? "Update the map" : "Map the codebase"}</Button>) : undefined;
  return (
    <Section title="Codebase map" description="Where things are and how the code fits together, so agents start from a map instead of searching." actions={action}>
      {error ? <ErrorNote error={error} /> : !cb ? <Loading rows={2} /> : cb.docs.length === 0 ? (
        <EmptyState title="No map yet">{explore ? "Explore reads the code and writes an architecture overview, a directory map and notes per part." : "This factory has no Explore pipeline; the metafactory adds it with the Explore module."}</EmptyState>
      ) : (
        <>
          {f && (
            <div className="mb-3">
              {f.stale ? (
                <Callout tone="warn" title="The map is behind the code">
                  {f.repos.filter((r) => r.stale).map((r) => `${r.id}: ${plural(r.commits_since, "commit")} and ${plural(r.changed_count, "changed file")} since it was drawn`).join("; ")}.{explore ? " Update the map so agents do not trust old directions." : ""}
                </Callout>
              ) : (
                <p className="inline-flex items-center gap-2 text-[13px] text-ink-2"><CheckCircle2 size={15} className="text-pass" />Up to date with the code. Drawn {since(f.generated_at)}{f.depth ? `, ${f.depth} depth` : ""}{f.run_id ? <> by <Link className="hover:underline" to={`/work/${f.run_id}`}>{f.run_id}</Link></> : null}.</p>
              )}
            </div>
          )}
          <Card padded={false} className="divide-y divide-rule">
            {[...cb.docs].sort((a, b) => Number(a.path.includes("/")) - Number(b.path.includes("/")) || a.path.localeCompare(b.path)).map((x) => <DocRow key={x.path} to={`/project/${encodeURIComponent(`codebase/${x.path}`)}`} title={x.title} sub={`codebase/${x.path}`} at={x.updated_at} />)}
          </Card>
        </>
      )}
    </Section>
  );
}

function Knowledge({ d }: { d: ProjectData }) {
  return (
    <Section title="Knowledge" description="Documents every agent reads before it starts. Configure writes them; correct them when they are wrong.">
      {d.docs.length === 0 ? <p className="text-[13px] text-ink-3">No knowledge documents yet. Configure writes project.md and conventions.md.</p> : (
        <Card padded={false} className="divide-y divide-rule">
          {[...d.docs].sort((a, b) => docRank(a.name) - docRank(b.name) || a.name.localeCompare(b.name)).map((x) => <DocRow key={x.name} to={`/project/${encodeURIComponent(x.name)}`} title={DOC_TITLES[x.name] ?? humanize(x.name.replace(/\.md$/, ""))} sub={x.name} at={x.updated_at} />)}
        </Card>
      )}
    </Section>
  );
}

const docRank = (n: string) => ["project.md", "conventions.md"].indexOf(n) + 1 || (n === "README.md" ? 99 : 50);
const DOC_TITLES: Record<string, string> = { "project.md": "The project", "conventions.md": "Conventions", "README.md": "About this folder" };

function DocRow({ to, title, sub, at }: { to: string; title: string; sub: string; at: string }) {
  return (
    <Link to={to} className="flex items-center gap-3 px-5 py-3 transition-colors hover:bg-hover">
      <FileText size={15} className="shrink-0 text-ink-3" />
      <span className="min-w-0 flex-1"><span className="text-[14px] text-ink">{title}</span><span className="ml-3 font-mono text-[12px] text-ink-3">{sub}</span></span>
      <span className="shrink-0 text-[12px] text-ink-3" title={dateTime(at)}>changed {since(at)}</span>
    </Link>
  );
}

function DocPage({ name }: { name: string }) {
  const map = name.startsWith("codebase/");
  const title = map ? humanize(name.split("/").pop()!.replace(/\.md$/, "").toLowerCase()) : DOC_TITLES[name] ?? humanize(name.replace(/\.md$/, ""));
  return (
    <Page>
      <PageHeader back={<Link to="/project" className="hover:text-ink hover:underline">Project</Link>} title={title} meta={<><span><Code>knowledge/{name}</Code></span>{map && <Badge>Codebase map</Badge>}</>} />
      {map && <p className="-mt-3 mb-5 max-w-[76ch] text-[13px] text-ink-3">Explore rewrites the map when it runs; edits here last until then.</p>}
      <div className="max-w-[86ch]">
        <MarkdownDoc queryKey={["project-doc", name]} load={() => v.projectDoc(name)} save={(c) => v.saveProjectDoc(name, c)} saveLabel="Save document" savedToast="Document saved" invalidate={[["project"], ["config-codebase"]]} />
      </div>
    </Page>
  );
}
