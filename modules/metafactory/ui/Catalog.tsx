// The catalog: every module a factory can be built from, and for one module what it does to a
// factory, who uses it, and its files (viewable and editable).

import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Search } from "lucide-react";
import {
  Badge, Button, Callout, Card, Checkbox, CodeBlock, Dialog, EmptyState, ErrorNote, Fact, Field, Input, Loading, Markdown, Page, PageHeader, Section,
  Segmented, Select, Textarea, humanize, plural, useToast,
} from "@kernel/ds";
import { mf, type ModuleSpec } from "./mf";
import { Diamond } from "./common";

export function CatalogPage() {
  const q = useQuery({ queryKey: ["mf-catalog"], queryFn: mf.catalog });
  const [search, setSearch] = useState("");
  const [cat, setCat] = useState("all");
  const [creating, setCreating] = useState(false);
  if (q.isError) return <Page><ErrorNote error={q.error} retry={() => q.refetch()} /></Page>;
  const d = q.data;
  const s = search.trim().toLowerCase();
  const match = (m: ModuleSpec) => !s || [m.id, m.title, m.summary].some((x) => x.toLowerCase().includes(s));
  const total = d?.categories.reduce((n, c) => n + c.modules.length, 0) ?? 0;
  const cats = (d?.categories ?? []).filter((c) => cat === "all" || c.id === cat).map((c) => ({ ...c, modules: c.modules.filter(match) })).filter((c) => c.modules.length);
  return (
    <Page wide>
      <PageHeader
        title="Catalog"
        description={d ? `${plural(total, "module")} in ${d.categories.length} categories: everything a factory is built from. Open one to see what it does to a factory and to edit its files.` : " "}
        actions={<Button onClick={() => setCreating(true)}>New module</Button>}
      />
      <NewModuleDialog open={creating} onClose={() => setCreating(false)} />
      {!d ? <Loading rows={6} /> : (
        <>
          {Object.keys(d.problems).length > 0 && (
            <div className="mb-6"><Callout tone="fail" title={`${plural(Object.keys(d.problems).length, "module")} could not be read`}>
              {Object.entries(d.problems).map(([k, v]) => <div key={k}><span className="font-mono">{k}</span>: {v}</div>)}
            </Callout></div>
          )}
          <div className="mb-7 flex flex-wrap items-center gap-3">
            <div className="relative w-full max-w-sm">
              <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-3" />
              <Input aria-label="Search the catalog" className="pl-9" placeholder="Search modules" value={search} onChange={(e) => setSearch(e.target.value)} />
            </div>
            <div className="flex flex-wrap gap-1.5">
              {[{ id: "all", label: "All" }, ...d.categories.map((c) => ({ id: c.id, label: c.label }))].map((c) => (
                <button key={c.id} onClick={() => setCat(c.id)} aria-pressed={cat === c.id}
                  className={clsx("h-7 rounded-full border px-2.5 text-[12.5px] transition-colors", cat === c.id ? "border-brand bg-brand-soft text-brand-ink" : "border-rule-strong text-ink-2 hover:bg-hover")}>
                  {c.label}
                </button>
              ))}
            </div>
          </div>
          {!cats.length && <EmptyState title="No module matches">Try another word, or clear the search.</EmptyState>}
          {cats.map((c) => (
            <Section key={c.id} title={c.label} description={plural(c.modules.length, "module")}>
              <div className="grid grid-cols-1 gap-3 lg:grid-cols-2 2xl:grid-cols-3">
                {c.modules.map((m) => (
                  <Link key={m.id} to={`/meta/catalog/${m.id}`} className="block rounded-[var(--radius-md)] border border-rule bg-surface px-4 py-3.5 transition-colors hover:border-rule-strong hover:bg-hover">
                    <div className="flex items-center gap-2">
                      <span className="min-w-0 flex-1 truncate text-[14px] font-medium text-ink">{m.icon ? `${m.icon} ` : ""}{m.title}</span>
                      <span className="text-[12px] tabular-nums text-ink-3">{m.version}</span>
                    </div>
                    <div className="mt-0.5 font-mono text-[11.5px] text-ink-3">{m.id}</div>
                    <p className="mt-1.5 line-clamp-2 text-[12.5px] text-ink-2">{m.summary}</p>
                    <div className="mt-2 text-[12px] text-ink-3">{m.used_by ? `Used by ${plural(m.used_by, "factory", "factories")}` : "Not used yet"}</div>
                  </Link>
                ))}
              </div>
            </Section>
          ))}
        </>
      )}
    </Page>
  );
}

const KIND_LABEL: Record<string, string> = {
  team: "Team", workflow: "Workflow", launch: "Launch", agent: "Agent", rule: "Rule", check: "Check", skill: "Skill", knowledge: "Knowledge",
  template: "File", step: "Step", role: "Role", feature: "Feature", engine: "Engine", ui: "App", other: "Change",
};

export function ModulePage() {
  const { id = "" } = useParams();
  const q = useQuery({ queryKey: ["mf-module", id], queryFn: () => mf.module(id) });
  const [bumpOpen, setBumpOpen] = useState(false);
  if (q.isError) return <Page><PageHeader title={id} back={<Link to="/meta/catalog" className="hover:underline">Catalog</Link>} /><ErrorNote error={q.error} retry={() => q.refetch()} /></Page>;
  const m = q.data;
  if (!m) return <Page wide><Loading rows={5} /></Page>;
  const stale = m.used_by.filter((u) => !u.current);
  return (
    <Page wide>
      <PageHeader
        back={<Link to="/meta/catalog" className="hover:underline">Catalog</Link>}
        title={`${m.icon ? `${m.icon} ` : ""}${m.title}`}
        description={m.summary}
        meta={<><span className="font-mono">{m.id}</span><span>version {m.version}</span><span>{humanize(m.category)}</span>{m.origin && <span>from {m.origin}</span>}</>}
        actions={<Button onClick={() => setBumpOpen(true)}>Bump version</Button>}
      />
      {m.problem && <div className="mb-6"><Callout tone="fail" title="This module has a problem">{m.problem}</Callout></div>}
      <div className="grid grid-cols-1 gap-x-10 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0">
          <Section title="What it does to a factory">
            {m.effects.length ? (
              <ul className="divide-y divide-rule rounded-[var(--radius-md)] border border-rule bg-surface">
                {m.effects.map((e, i) => (
                  <li key={i} className="flex items-start gap-3 px-4 py-2.5">
                    <span className="mt-px w-[76px] shrink-0 text-[12px] text-ink-3">{KIND_LABEL[e.kind] ?? humanize(e.kind)}</span>
                    <span className="flex-1 text-[13px] text-ink">{e.kind === "check" && e.label ? <span className="inline-flex items-start gap-1.5"><span className="mt-1"><Diamond size={10} /></span><span>{e.text} <span className="text-ink-3">({e.label})</span></span></span> : e.text}</span>
                  </li>
                ))}
              </ul>
            ) : <div className="text-[13px] text-ink-3">It brings no content of its own.</div>}
          </Section>
          {m.description && <Section title="About"><Markdown text={m.description} className="max-w-[76ch] text-[13.5px]" /></Section>}
          {m.questions.length > 0 && (
            <Section title="Questions" description="Asked when a factory is generated; answers shape its templates and settings.">
              <Card padded={false} className="divide-y divide-rule">
                {m.questions.map((x) => (
                  <div key={x.id} className="px-4 py-3">
                    <div className="flex flex-wrap items-baseline gap-2"><span className="text-[13.5px] text-ink">{x.label}</span><span className="font-mono text-[11.5px] text-ink-3">{x.id}</span></div>
                    <div className="mt-0.5 text-[12.5px] text-ink-3">{humanize(x.kind)}{x.default != null ? `, default ${JSON.stringify(x.default)}` : ""}{x.choices.length ? `, one of ${x.choices.join(", ")}` : ""}{x.required ? ", required" : ""}</div>
                    {x.help && <div className="mt-0.5 text-[12.5px] text-ink-2">{x.help}</div>}
                  </div>
                ))}
              </Card>
            </Section>
          )}
          <Files id={m.id} files={m.files} version={m.version} onBump={() => setBumpOpen(true)} />
        </div>
        <div className="min-w-0">
          <Section title="Fits with">
            <Card className="space-y-3 text-[13px]">
              <Fact label="Needs">{m.requires.length ? <ModLinks ids={m.requires} /> : "nothing"}</Fact>
              <Fact label="Needed by">{m.required_by.length ? <ModLinks ids={m.required_by} /> : "no other module"}</Fact>
              <Fact label="Cannot be combined with">{m.conflicts.length || m.conflicted_by.length ? <ModLinks ids={[...new Set([...m.conflicts, ...m.conflicted_by])]} /> : "anything goes"}</Fact>
              {m.suggest_when && <Fact label="Suggested for">{suggestWords(m.suggest_when)}</Fact>}
              {m.kernel_features.length > 0 && <Fact label="Switches on">{m.kernel_features.map(humanize).join(", ")}</Fact>}
            </Card>
          </Section>
          <Section title="Used by" description={m.used_by.length ? (stale.length ? `${plural(stale.length, "factory", "factories")} on an older version` : "All on this version") : undefined}>
            {m.used_by.length ? (
              <Card padded={false} className="divide-y divide-rule">
                {m.used_by.map((u) => (
                  <Link key={u.key} to={`/meta/factories/${u.key}`} className="flex items-center gap-3 px-4 py-2.5 text-[13px] hover:bg-hover">
                    <span className="min-w-0 flex-1 truncate text-ink">{u.name}</span>
                    <span className="tabular-nums text-ink-3">{u.version}</span>
                    {u.current ? <Badge tone="pass">Current</Badge> : <Badge tone="warn">Older</Badge>}
                  </Link>
                ))}
              </Card>
            ) : <div className="text-[13px] text-ink-3">No generated factory uses it yet.</div>}
          </Section>
        </div>
      </div>
      <BumpDialog open={bumpOpen} onClose={() => setBumpOpen(false)} id={m.id} version={m.version} />
    </Page>
  );
}

function ModLinks({ ids }: { ids: string[] }) {
  return <span className="flex flex-wrap gap-x-2 gap-y-0.5">{ids.map((x) => <Link key={x} to={`/meta/catalog/${x}`} className="font-mono text-[12.5px] text-brand-ink hover:underline">{x}</Link>)}</span>;
}

function suggestWords(s: NonNullable<ModuleSpec["suggest_when"]>): string {
  const parts = [];
  if (s.shape.length) parts.push(`${s.shape.join(" or ")} projects`);
  if (s.stack.length) parts.push(`stack ${s.stack.join(" or ")}`);
  if (s.situation.length) parts.push(s.situation.join(" or "));
  if (s.workspaces_min) parts.push(`${s.workspaces_min}+ workspaces`);
  return parts.join(", ") || "every project";
}

function BumpDialog({ open, onClose, id, version }: { open: boolean; onClose: () => void; id: string; version: string }) {
  const [part, setPart] = useState<"patch" | "minor" | "major">("patch");
  const toast = useToast();
  const qc = useQueryClient();
  const next = useMemo(() => {
    const n = version.split(".").map((x) => parseInt(x, 10) || 0);
    while (n.length < 3) n.push(0);
    return part === "major" ? `${n[0] + 1}.0.0` : part === "minor" ? `${n[0]}.${n[1] + 1}.0` : `${n[0]}.${n[1]}.${n[2] + 1}`;
  }, [version, part]);
  const bump = useMutation({
    mutationFn: () => mf.bump(id, part),
    onSuccess: (r) => { toast(`Version ${r.to}`, "pass"); qc.invalidateQueries({ queryKey: ["mf-module", id] }); qc.invalidateQueries({ queryKey: ["mf-catalog"] }); onClose(); },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  return (
    <Dialog open={open} onClose={onClose} title="Bump version" description="Factories notice catalog changes by content; the version tells people what changed. Bump after every change you want factories to upgrade to."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" busy={bump.isPending} onClick={() => bump.mutate()}>Bump to {next}</Button></>}>
      <Segmented value={part} onChange={setPart} items={[{ id: "patch", label: "Fix (patch)" }, { id: "minor", label: "New behaviour (minor)" }, { id: "major", label: "Breaking (major)" }]} />
      <p className="mt-3 text-[13px] text-ink-2">{version} becomes <span className="font-medium text-ink">{next}</span>.</p>
    </Dialog>
  );
}

function Files({ id, files, version, onBump }: { id: string; files: string[]; version: string; onBump: () => void }) {
  const [path, setPath] = useState(files.includes("module.yaml") ? "module.yaml" : files[0]);
  const [draft, setDraft] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const toast = useToast();
  const qc = useQueryClient();
  const file = useQuery({ queryKey: ["mf-file", id, path], queryFn: () => mf.file(id, path), enabled: Boolean(path) });
  useEffect(() => { setDraft(null); }, [path]);
  const save = useMutation({
    mutationFn: () => mf.saveFile(id, path, draft ?? ""),
    onSuccess: (r) => {
      toast(`Saved ${path}`, "pass");
      setSaved(path); setDraft(null);
      qc.invalidateQueries({ queryKey: ["mf-file", id, path] }); qc.invalidateQueries({ queryKey: ["mf-module", id] });
      if (r.problems) toast(`The module has a problem now: ${r.problems}`, "fail");
    },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  const groups = useMemo(() => {
    const g: Record<string, string[]> = {};
    for (const f of files) { const top = f.includes("/") ? f.split("/")[0] : ""; (g[top] ??= []).push(f); }
    return Object.entries(g).sort(([a], [b]) => (a === "" ? -1 : b === "" ? 1 : a.localeCompare(b)));
  }, [files]);
  const editing = draft !== null;
  return (
    <Section title="Files" description={`${plural(files.length, "file")} in modules/${id}/. Changes apply to factories generated or upgraded afterwards.`}>
      {saved && !editing && (
        <div className="mb-3">
          <Callout tone="warn" title="Remember the version" action={<Button size="sm" onClick={() => { setSaved(null); onBump(); }}>Bump version</Button>}>
            You changed {saved}; the module is still version {version}. Bump it so people can see factories are behind for a reason.
          </Callout>
        </div>
      )}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[240px_minmax(0,1fr)]">
        <nav className="max-h-[560px] self-start overflow-auto rounded-[var(--radius-md)] border border-rule bg-surface py-1.5" aria-label="Module files">
          {groups.map(([top, list]) => (
            <div key={top || "root"} className="mb-1">
              {top && <div className="px-3 pb-0.5 pt-1.5 text-[11.5px] text-ink-3">{top}/</div>}
              {list.map((f) => (
                <button key={f} onClick={() => setPath(f)} aria-current={f === path ? "true" : undefined}
                  className={clsx("block w-full truncate px-3 py-1 text-left font-mono text-[12px]", f === path ? "bg-brand-soft text-brand-ink" : "text-ink-2 hover:bg-hover hover:text-ink", top && "pl-5")} title={f}>
                  {top ? f.slice(top.length + 1) : f}
                </button>
              ))}
            </div>
          ))}
        </nav>
        <div className="min-w-0">
          <div className="mb-2 flex items-center gap-2">
            <span className="min-w-0 flex-1 truncate font-mono text-[12.5px] text-ink">{path}</span>
            {editing ? (
              <>
                <Button size="sm" variant="ghost" onClick={() => setDraft(null)}>Cancel</Button>
                <Button size="sm" variant="primary" busy={save.isPending} disabled={draft === file.data?.content} onClick={() => save.mutate()}>Save file</Button>
              </>
            ) : <Button size="sm" disabled={!file.data} onClick={() => setDraft(file.data?.content ?? "")}>Edit</Button>}
          </div>
          {file.isError ? <ErrorNote error={file.error} /> : !file.data ? <Loading rows={2} /> : editing ? (
            <Textarea mono aria-label={`Edit ${path}`} rows={24} spellCheck={false} value={draft ?? ""} onChange={(e) => setDraft(e.target.value)} className="min-h-[420px] whitespace-pre" />
          ) : <CodeBlock text={file.data.content} maxHeight={560} />}
        </div>
      </div>
    </Section>
  );
}

// ---------------------------------------------------------------------------
// New module: a valid skeleton with working examples of the parts asked for
// ---------------------------------------------------------------------------

const CATEGORIES: { id: string; label: string; prefix: string }[] = [
  { id: "workflow", label: "Workflow", prefix: "workflow-" }, { id: "quality-gate", label: "Quality check", prefix: "gate-" },
  { id: "integration", label: "Integration", prefix: "integration-" }, { id: "ux", label: "App view", prefix: "ux-" },
  { id: "feature", label: "Feature", prefix: "feature-" }, { id: "extra", label: "Extra", prefix: "extra-" },
  { id: "autonomy", label: "Autonomy", prefix: "autonomy-" }, { id: "stack", label: "Stack", prefix: "stack-" },
  { id: "shape", label: "Shape", prefix: "shape-" }, { id: "situation", label: "Situation", prefix: "situation-" },
];
const PART_INFO: { id: string; label: string; hint: string }[] = [
  { id: "rules", label: "Rules", hint: "standards every agent follows" },
  { id: "skill", label: "Skill", hint: "guidance for plain coding-agent sessions" },
  { id: "process", label: "Workflow", hint: "steps a team works through" },
  { id: "pipeline", label: "Pipeline", hint: "fixed phases of agents and checks" },
  { id: "gate", label: "Check", hint: "a script that passes or fails the work" },
  { id: "engine", label: "Engine code", hint: "API routes and a factory command" },
  { id: "ui", label: "App page", hint: "a page in the factory's app" },
];
const DEFAULT_PARTS: Record<string, string[]> = {
  workflow: ["rules", "process"], "quality-gate": ["gate"], integration: ["rules", "skill", "engine"], ux: ["engine", "ui"],
};

function NewModuleDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const nav = useNavigate();
  const [category, setCategory] = useState("workflow");
  const [name, setName] = useState("");
  const [title, setTitle] = useState("");
  const [summary, setSummary] = useState("");
  const [parts, setParts] = useState<string[]>(DEFAULT_PARTS.workflow);
  useEffect(() => { if (open) { setName(""); setTitle(""); setSummary(""); } }, [open]);
  const prefix = CATEGORIES.find((c) => c.id === category)?.prefix ?? "";
  const slug = name.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  const id = slug.startsWith(prefix) ? slug : prefix + slug;
  const create = useMutation({
    mutationFn: () => mf.newModule({ id, category, title: title.trim(), summary: summary.trim(), parts }),
    onSuccess: (r) => {
      toast(`Created ${r.id}`, "pass");
      qc.invalidateQueries({ queryKey: ["mf-catalog"] });
      onClose();
      nav(`/meta/catalog/${r.id}`);
    },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  return (
    <Dialog open={open} onClose={onClose} width={620} title="New module"
      description="Creates the module's folder with a valid module.yaml, a working example of each part you choose, and a test. Replace the examples with the real content on the module's page or in your editor."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={!slug || !parts.length} busy={create.isPending} onClick={() => create.mutate()}>Create module</Button></>}>
      <Field label="Category" htmlFor="nm-cat">
        <Select id="nm-cat" value={category} onChange={(e) => { setCategory(e.target.value); setParts(DEFAULT_PARTS[e.target.value] ?? ["rules"]); }}>
          {CATEGORIES.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
        </Select>
      </Field>
      <Field label="Name" htmlFor="nm-name" hint={slug ? <>Its id will be <span className="font-mono">{id}</span>.</> : "Lowercase words; the category prefix is added."}>
        <Input id="nm-name" value={name} placeholder="release-notes" onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Title" htmlFor="nm-title"><Input id="nm-title" value={title} placeholder="Release notes" onChange={(e) => setTitle(e.target.value)} /></Field>
      <Field label="Summary" htmlFor="nm-sum" hint="One sentence: what a factory gets from it."><Input id="nm-sum" value={summary} onChange={(e) => setSummary(e.target.value)} /></Field>
      <Field label="Start with">
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {PART_INFO.map((p) => (
            <Checkbox key={p.id} checked={parts.includes(p.id)} onChange={(on) => setParts((x) => (on ? [...x, p.id] : x.filter((y) => y !== p.id)))}
              label={<span>{p.label}<span className="ml-1.5 text-ink-3">{p.hint}</span></span>} />
          ))}
        </div>
      </Field>
    </Dialog>
  );
}
