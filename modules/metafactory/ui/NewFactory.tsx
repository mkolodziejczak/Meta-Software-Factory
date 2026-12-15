// New factory: a guided flow from a project folder (or a preset) to a generated factory, with a
// live preview of the workflows, roles and checks the choices produce.

import { useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { AlertTriangle, ChevronDown, ChevronRight, FolderSearch, Lock, Plus, Save, Trash2 } from "lucide-react";
import {
  Badge, Button, Callout, Card, Checkbox, CodeBlock, Dialog, Field, Input, Loading, Page, PageHeader, Section, Segmented, Select,
  Spinner, Textarea, Toggle, humanize, plural, useToast,
} from "@kernel/ds";
import {
  CLIS, SHAPES, compact, emptyProfile, fromPartial, mf, picksOf, withPicks,
  type CheckResult, type ModuleSpec, type Preview, type Profile, type Question, type Resolution, type Workspace,
} from "./mf";
import { JobView, CheckList, Path, StartCommands, StepRail } from "./common";

const STEPS = ["Project", "Identity", "Workspaces", "Modules", "Questions", "Coding agents", "Review"] as const;
export const PICKABLE = ["workflow", "quality-gate", "integration", "autonomy", "feature", "extra", "ux"];
const FROM_PROJECT = ["core", "shape", "stack", "situation"];
const NAME_RE = /^[a-z][a-z0-9-]{0,63}$/;

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

export default function NewFactory() {
  const [sp] = useSearchParams();
  const toast = useToast();
  const qc = useQueryClient();
  const [step, setStep] = useState(0);
  const [p, setP] = useState<Profile>(emptyProfile());
  const [picks, setPicks] = useState<string[]>([]);
  const [startFrom, setStartFrom] = useState<string>("");
  const [projectDir, setProjectDir] = useState("");
  const [out, setOut] = useState("");
  const [opts, setOpts] = useState({ build_studio: true, check: true, place: true });
  const [jobId, setJobId] = useState<string | null>(null);
  const [saveOpen, setSaveOpen] = useState(false);
  const set = (patch: Partial<Profile>) => setP((x) => ({ ...x, ...patch }));

  const catalog = useQuery({ queryKey: ["mf-catalog"], queryFn: mf.catalog, staleTime: 60000 });
  const presets = useQuery({ queryKey: ["mf-presets"], queryFn: mf.presets, staleTime: 30000 });
  const modules = useMemo(() => Object.fromEntries((catalog.data?.categories ?? []).flatMap((c) => c.modules).map((m) => [m.id, m])) as Record<string, ModuleSpec>, [catalog.data]);
  const titles = useMemo(() => Object.fromEntries(Object.values(modules).map((m) => [m.id, m.title])), [modules]);

  // A free port, once.
  useEffect(() => { mf.suggestPort().then((r) => setP((x) => (x.port === 8711 ? { ...x, port: r.port } : x))).catch(() => {}); }, []);

  // Start from a preset given in the URL (?preset=<id>&source=preset|saved).
  const [applied, setApplied] = useState("");
  useEffect(() => {
    const id = sp.get("preset");
    const key = `${sp.get("source") ?? "preset"}:${id}`;
    if (!id || !presets.data || applied === key) return;
    setApplied(key);
    applyPreset(key);
  }, [sp, presets.data]); // eslint-disable-line react-hooks/exhaustive-deps

  function applyPreset(key: string) {
    setStartFrom(key);
    if (!key) return;
    const [source, id] = key.split(":");
    const pr = presets.data?.find((x) => x.id === id && x.source === source);
    if (!pr) return;
    const full = fromPartial(pr.profile);
    setP((cur) => ({
      ...full,
      // A built-in preset describes a kind of project, not this one: keep what is already known about the project.
      ...(source === "preset" ? { name: cur.name, title: cur.title, description: cur.description } : {}),
      workspaces: cur.workspaces.length ? cur.workspaces : full.workspaces,
      situation: cur.workspaces.length ? cur.situation : full.situation,
      port: cur.port,
    }));
    setPicks(picksOf(pr.profile));
    setSuggestedFor("");
  }

  const effective = useMemo(() => withPicks(p, picks), [p, picks]);
  const forServer = useMemo(() => ({ ...effective, name: NAME_RE.test(effective.name) ? effective.name : "new-factory" }), [effective]);
  const debounced = useDebounced(forServer, 350);
  const res = useQuery({ queryKey: ["mf-resolve", debounced], queryFn: () => mf.resolve(debounced), placeholderData: keepPreviousData });
  const preview = useQuery({ queryKey: ["mf-preview", debounced], queryFn: () => mf.preview(debounced), placeholderData: keepPreviousData, staleTime: 60000 });
  const r = res.data;

  // Pre-tick suggestions when the project's shape, stacks or situation change.
  const [suggestedFor, setSuggestedFor] = useState("");
  const shapeKey = JSON.stringify([p.situation, p.workspaces.map((w) => [w.shape, w.stack])]);
  useEffect(() => {
    if (!r?.suggested || suggestedFor === shapeKey || !Object.keys(modules).length) return;
    if (debounced.situation !== p.situation || JSON.stringify(debounced.workspaces.map((w) => [w.shape, w.stack])) !== JSON.stringify(p.workspaces.map((w) => [w.shape, w.stack]))) return;
    setSuggestedFor(shapeKey);
    const add = r.suggested.filter((s) => PICKABLE.includes(modules[s]?.category) && !picks.includes(s));
    if (add.length) setPicks((x) => [...x, ...add.filter((a) => !x.includes(a))]);
  }, [r?.suggested, shapeKey, modules]); // eslint-disable-line react-hooks/exhaustive-deps

  const detect = useMutation({
    mutationFn: () => mf.detect(projectDir.trim()),
    onSuccess: (d) => {
      setP((x) => ({ ...x, name: x.name || d.name, title: x.title || d.title, situation: d.situation, workspaces: d.workspaces, port: d.port }));
      setOut(d.out);
      setProjectDir(d.project_dir);
      toast(`Found ${plural(d.workspaces.length, "workspace")}`, "pass");
    },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  const generate = useMutation({
    mutationFn: () => mf.generate(effective, out.trim(), opts),
    onSuccess: (j) => setJobId(j.id),
    onError: (e) => toast(String((e as Error).message), "fail"),
  });

  const problems: (string | null)[] = [
    !out.trim() ? "Choose where the factory goes." : null,
    !NAME_RE.test(p.name) ? "Give the factory an id: lowercase letters, digits and dashes." : null,
    !p.workspaces.length ? "Add at least one workspace." : new Set(p.workspaces.map((w) => w.id)).size !== p.workspaces.length ? "Workspace ids must differ." : null,
    r && !r.ok ? r.error ?? "The modules do not resolve." : null,
    null, null, null,
  ];
  const firstProblem = (upto: number) => problems.slice(0, upto + 1).find(Boolean) ?? null;
  const detected = detect.data;

  return (
    <Page wide>
      <PageHeader title="New factory" description="Describe the project, choose what its factory should do, and generate it. The factory is private: it stays out of the project's git history." />
      <ol className="mb-7 flex flex-wrap items-center gap-1.5" aria-label="Steps">
        {STEPS.map((s, i) => (
          <li key={s} className="flex items-center gap-1.5">
            {i > 0 && <span className="h-px w-4 bg-rule-strong" aria-hidden />}
            <button onClick={() => setStep(i)} aria-current={i === step ? "step" : undefined}
              className={clsx("inline-flex h-8 items-center gap-2 rounded-full px-3 text-[13px] transition-colors",
                i === step ? "bg-brand-soft font-medium text-brand-ink" : "text-ink-2 hover:bg-hover hover:text-ink")}>
              <span className={clsx("flex h-5 w-5 items-center justify-center rounded-full text-[11px]", i === step ? "bg-brand text-on-brand" : i < step ? "bg-pass-soft text-pass" : "bg-sunk text-ink-3")}>{i + 1}</span>
              {s}
            </button>
          </li>
        ))}
      </ol>
      <div className="grid grid-cols-1 gap-10 xl:grid-cols-[minmax(0,1fr)_440px]">
        <div className="min-w-0 max-w-[720px]">
          {step === 0 && (
            <>
              <Section title="Start from" description="A preset fills in ways of working, checks and integrations for a kind of project. You can change everything afterwards.">
                <Select aria-label="Start from" value={startFrom} onChange={(e) => applyPreset(e.target.value)}>
                  <option value="">Nothing: choose everything myself</option>
                  {(["preset", "saved"] as const).map((src) => {
                    const items = (presets.data ?? []).filter((x) => x.source === src);
                    return items.length ? (
                      <optgroup key={src} label={src === "preset" ? "Presets" : "Saved profiles"}>
                        {items.map((x) => <option key={x.id} value={`${src}:${x.id}`}>{x.title}</option>)}
                      </optgroup>
                    ) : null;
                  })}
                </Select>
                {startFrom && <p className="mt-2 text-[13px] text-ink-2">{presets.data?.find((x) => `${x.source}:${x.id}` === startFrom)?.description}</p>}
                <p className="mt-2 text-[12.5px] text-ink-3"><Link to="/meta/presets" className="text-brand-ink hover:underline">See all presets</Link></p>
              </Section>
              <Section title="Project folder" description="The folder that holds the project: one repository, or a parent folder with several. Detect reads its manifests (nothing else) to guess workspaces, shapes and stacks.">
                <div className="flex gap-2">
                  <Input mono aria-label="Project folder" value={projectDir} onChange={(e) => setProjectDir(e.target.value)} placeholder="C:\path\to\project or /path/to/project"
                    onKeyDown={(e) => { if (e.key === "Enter" && projectDir.trim()) detect.mutate(); }} />
                  <Button icon={<FolderSearch size={14} />} disabled={!projectDir.trim()} busy={detect.isPending} onClick={() => detect.mutate()}>Detect</Button>
                </div>
                {detected && (
                  <div className="mt-3 space-y-2">
                    <div className="text-[13px] text-ink-2">
                      {detected.is_repo ? "One repository" : detected.repos ? `${plural(detected.repos, "repository", "repositories")} inside` : "Not a git repository"}; {plural(detected.workspaces.length, "workspace")}: {detected.workspaces.map((w) => `${w.id} (${[w.shape || "shape unknown", ...w.stack].join(", ")})`).join("; ")}. Looks {detected.situation}.
                    </div>
                    {detected.existing_factory && <Callout tone="warn" title="This folder already has a factory">Generating needs an empty folder. Choose another factory folder below, or upgrade the existing one from <Link to="/meta/factories" className="underline">Factories</Link>.</Callout>}
                  </div>
                )}
              </Section>
              <Field label="Factory folder" hint="Where the factory is written: usually .factory inside the project folder. Workspace paths are relative to the folder that holds it." htmlFor="out">
                <Input id="out" mono value={out} onChange={(e) => setOut(e.target.value)} placeholder="C:\path\to\project\.factory" />
              </Field>
              <Field label="Situation">
                <Segmented value={p.situation} onChange={(v) => set({ situation: v })} items={[{ id: "brownfield", label: "Existing codebase" }, { id: "greenfield", label: "Starting from scratch" }]} />
              </Field>
            </>
          )}

          {step === 1 && (
            <Section title="Identity" description="How the factory is called in its app and on this machine.">
              <Field label="Id" htmlFor="name" hint="Lowercase letters, digits and dashes. Used in folder names and the registry." error={p.name && !NAME_RE.test(p.name) ? "Use lowercase letters, digits and dashes, starting with a letter." : undefined}>
                <Input id="name" mono value={p.name} onChange={(e) => set({ name: e.target.value })} placeholder="acme-portal" />
              </Field>
              <Field label="Name" htmlFor="title" hint="Shown at the top of its app.">
                <Input id="title" value={p.title} onChange={(e) => set({ title: e.target.value })} placeholder="Acme portal" />
              </Field>
              <Field label="Description" htmlFor="desc" hint="One or two sentences: what the project is. Agents read it.">
                <Textarea id="desc" rows={3} value={p.description} onChange={(e) => set({ description: e.target.value })} />
              </Field>
              <Field label="Port" htmlFor="port" hint="Its app serves on http://127.0.0.1:<port>. Each factory needs its own to run at the same time as others.">
                <Input id="port" type="number" className="w-32" value={p.port} onChange={(e) => set({ port: Number(e.target.value) || 0 })} />
              </Field>
            </Section>
          )}

          {step === 2 && <Workspaces p={p} set={set} stacks={(catalog.data?.categories.find((c) => c.id === "stack")?.modules ?? [])} />}

          {step === 3 && (catalog.data ? <ModulesStep r={r} picks={picks} setPicks={setPicks} catalog={catalog.data.categories} modules={modules} /> : <Loading rows={4} />)}

          {step === 4 && <QuestionsStep r={r} p={p} set={set} />}

          {step === 5 && (
            <Section title="Coding agents" description="Which coding-agent CLIs the factory's team may run on. Every workflow works on all four; you pick per run, team or role later in its settings.">
              <Field label="Default">
                <Segmented value={p.coding_agents.default || "claude"} onChange={(v) => set({ coding_agents: { ...p.coding_agents, default: v, allowed: p.coding_agents.allowed.includes(v) ? p.coding_agents.allowed : [...p.coding_agents.allowed, v] } })}
                  items={CLIS.map((c) => ({ id: c.id, label: c.label }))} />
              </Field>
              <Field label="Allowed">
                <div className="flex flex-wrap gap-x-5 gap-y-2">
                  {CLIS.map((c) => (
                    <Checkbox key={c.id} label={c.label} checked={p.coding_agents.allowed.includes(c.id)} disabled={c.id === p.coding_agents.default}
                      onChange={(v) => set({ coding_agents: { ...p.coding_agents, allowed: v ? [...p.coding_agents.allowed, c.id] : p.coding_agents.allowed.filter((x) => x !== c.id) } })} />
                  ))}
                </div>
              </Field>
              <Field label="Model" htmlFor="model" hint="Optional. Leave empty to use each CLI's own default.">
                <Input id="model" className="max-w-sm" value={p.coding_agents.model} onChange={(e) => set({ coding_agents: { ...p.coding_agents, model: e.target.value } })} />
              </Field>
              <div className="mt-2">
                <Toggle checked={p.interactive} onChange={(v) => set({ interactive: v })} label="Also for plain CLI sessions"
                  description="Renders the team's roles, skills and standards for each allowed CLI, so you can use them interactively in the project (local-only files, never committed)." />
              </div>
            </Section>
          )}

          {step === 6 && (
            <>
              <Section title="Review" description="The profile the factory is generated from. Generating is deterministic: the same profile and catalog give the same factory.">
                {r?.ok && r.profile_yaml ? <CodeBlock text={r.profile_yaml} maxHeight={360} /> : r && !r.ok ? <Callout tone="fail" title="The modules do not resolve">{r.error}</Callout> : <Loading rows={2} />}
              </Section>
              <Section title="Generate">
                <div className="mb-4 text-[13px] text-ink-2">Into <Path>{out || "(choose a factory folder in step 1)"}</Path></div>
                <div className="mb-5 space-y-3">
                  <Toggle checked={opts.build_studio} onChange={(v) => setOpts({ ...opts, build_studio: v })} label="Build its app" description={opts.build_studio ? "Compiles the factory's pages with the chosen modules (needs Node; about a minute)." : "Off: its app has no pages until built (cd studio, npm install, npm run build), so validation's boot check fails."} />
                  <Toggle checked={opts.check} onChange={(v) => setOpts({ ...opts, check: v })} label="Validate it" description="Its workflows load, checks compile, every coding agent's files render, the app boots, nothing leaks into the project." />
                  <Toggle checked={opts.place} onChange={(v) => setOpts({ ...opts, place: v })} label="Keep it out of the project's git" description="Adds the factory folder to each workspace repository's local exclude file (never committed)." />
                </div>
                {firstProblem(3) && <div className="mb-3"><Callout tone="warn" title="Not ready yet">{firstProblem(3)}</Callout></div>}
                <div className="flex flex-wrap gap-2">
                  <Button variant="primary" disabled={Boolean(firstProblem(3)) || Boolean(jobId && generate.isSuccess)} busy={generate.isPending} onClick={() => generate.mutate()}>Generate factory</Button>
                  <Button icon={<Save size={14} />} disabled={!r?.ok} onClick={() => setSaveOpen(true)}>Save as preset</Button>
                </div>
              </Section>
              {jobId && (
                <Section title="Generating">
                  <JobView<GenResult> id={jobId} onDone={(j) => { qc.invalidateQueries({ queryKey: ["mf-portfolio"] }); if (j.status === "done") toast(j.result?.passed === false ? "Generated, but some checks failed" : "Generated", j.result?.passed === false ? "fail" : "pass"); }}>
                    {(g) => <Generated g={g} />}
                  </JobView>
                </Section>
              )}
            </>
          )}

          <div className="mt-8 flex items-center gap-2 border-t border-rule pt-5">
            {step > 0 && <Button variant="ghost" onClick={() => setStep(step - 1)}>Back</Button>}
            <span className="flex-1" />
            {step < STEPS.length - 1 && (
              <>
                {problems[step] && <span className="mr-2 text-[12.5px] text-ink-3">{problems[step]}</span>}
                <Button variant="primary" onClick={() => setStep(step + 1)}>Next: {STEPS[step + 1].toLowerCase()}</Button>
              </>
            )}
          </div>
        </div>
        <PreviewPanel preview={preview.data} loading={preview.isFetching} titles={titles} picks={picks} error={preview.error} />
      </div>
      <SaveDialog open={saveOpen} onClose={() => setSaveOpen(false)} profile={effective} />
    </Page>
  );
}

interface GenResult { out: string; key: string; passed: boolean | null; checks: CheckResult[] | null; warnings: string[]; port: number; url: string; placed: Record<string, boolean> }

function Generated({ g }: { g: GenResult }) {
  return (
    <div className="space-y-4">
      <Callout tone={g.passed === false ? "warn" : "pass"} title={g.passed === false ? "Generated, but some checks failed" : "Your factory is ready"}
        action={<Link to={`/meta/factories/${g.key}`}><Button size="sm">See it in Factories</Button></Link>}>
        Written to <Path>{g.out}</Path>.
      </Callout>
      {g.warnings.length > 0 && <Callout tone="warn" title="Warnings">{g.warnings.join(" ")}</Callout>}
      {g.checks && <CheckList checks={g.checks} />}
      <div>
        <div className="mb-1.5 text-[13.5px] font-medium text-ink">Open the factory</div>
        <p className="mb-2 text-[13px] text-ink-2">Start its app, open <a className="text-brand-ink underline" href={g.url} target="_blank" rel="noreferrer">{g.url}</a>, and run <span className="font-medium text-ink">Configure</span> first: it learns how the project builds and tests.</p>
        <StartCommands path={g.out} port={g.port} />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Workspaces
// ---------------------------------------------------------------------------

function Workspaces({ p, set, stacks }: { p: Profile; set: (x: Partial<Profile>) => void; stacks: ModuleSpec[] }) {
  const ws = (i: number, patch: Partial<Workspace>) => set({ workspaces: p.workspaces.map((w, j) => (j === i ? { ...w, ...patch } : w)) });
  const add = () => set({ workspaces: [...p.workspaces, { id: p.workspaces.length ? `app-${p.workspaces.length + 1}` : "app", path: p.workspaces.length ? "" : ".", shape: "", stack: [], description: "" }] });
  return (
    <Section title="Workspaces" description="Each folder the factory works in, usually one git repository. Shape and stack choose the standards and checks each gets."
      actions={<Button size="sm" icon={<Plus size={14} />} onClick={add}>Add workspace</Button>}>
      {!p.workspaces.length && <Callout title="No workspace yet">Detect a project folder in step 1, or add one by hand.</Callout>}
      <div className="space-y-4">
        {p.workspaces.map((w, i) => (
          <Card key={i}>
            <div className="grid grid-cols-[1fr_1.4fr_auto] gap-3">
              <Field label="Id" className="mb-3"><Input mono value={w.id} onChange={(e) => ws(i, { id: e.target.value })} /></Field>
              <Field label="Path" className="mb-3"><Input mono value={w.path} onChange={(e) => ws(i, { path: e.target.value })} placeholder="." /></Field>
              <div className="pt-6"><Button variant="ghost" size="sm" aria-label={`Remove workspace ${w.id}`} icon={<Trash2 size={14} />} onClick={() => set({ workspaces: p.workspaces.filter((_, j) => j !== i) })}>Remove</Button></div>
            </div>
            <Field label="Shape" className="mb-3">
              <Segmented size="sm" value={w.shape || "none"} onChange={(v) => ws(i, { shape: v === "none" ? "" : v })} items={[...SHAPES.map((s) => ({ id: s.id, label: s.label })), { id: "none", label: "Not sure" }]} />
            </Field>
            <Field label="Stack" className="mb-3" hint="Pick every language and framework it uses.">
              <div className="flex flex-wrap gap-1.5">
                {stacks.map((m) => {
                  const id = m.id.replace(/^stack-/, "");
                  const on = w.stack.includes(id);
                  return (
                    <button key={m.id} type="button" aria-pressed={on} onClick={() => ws(i, { stack: on ? w.stack.filter((s) => s !== id) : [...w.stack, id] })}
                      className={clsx("h-7 rounded-full border px-2.5 text-[12.5px] transition-colors", on ? "border-brand bg-brand-soft text-brand-ink" : "border-rule-strong text-ink-2 hover:bg-hover")}>
                      {m.title}
                    </button>
                  );
                })}
              </div>
            </Field>
            <Field label="Description" className="mb-0" hint="Optional: what lives here.">
              <Input value={w.description} onChange={(e) => ws(i, { description: e.target.value })} />
            </Field>
          </Card>
        ))}
      </div>
    </Section>
  );
}

// ---------------------------------------------------------------------------
// Modules
// ---------------------------------------------------------------------------

function ModulesStep({ r, picks, setPicks, catalog, modules }: {
  r: Resolution | undefined; picks: string[]; setPicks: (f: (x: string[]) => string[]) => void; catalog: { id: string; label: string; modules: ModuleSpec[] }[]; modules: Record<string, ModuleSpec>;
}) {
  const resolved = new Set(r?.resolved ?? []);
  const requested = new Set(r?.requested ?? []);
  const implied = new Set(r?.implied ?? []);
  const suggested = new Set(r?.suggested ?? []);
  const fromProject = (r?.resolved ?? []).filter((id) => FROM_PROJECT.includes(modules[id]?.category));
  const chosen = new Set([...(r?.resolved ?? []), ...picks]);
  const conflictWith = (m: ModuleSpec) => [...chosen].find((c) => c !== m.id && (m.conflicts.includes(c) || (modules[c]?.conflicts ?? []).includes(m.id)));
  return (
    <>
      {r && !r.ok && <div className="mb-5"><Callout tone="fail" title="These choices do not work together">{r.error}</Callout></div>}
      <Section title="From your project" description="Always included: the core, and what the workspaces' shapes, stacks and situation call for.">
        <div className="flex flex-wrap gap-1.5">
          {fromProject.map((id) => <Badge key={id} title={modules[id]?.summary}><Lock size={11} />{modules[id]?.title ?? id}</Badge>)}
        </div>
      </Section>
      {catalog.filter((c) => PICKABLE.includes(c.id)).map((c) => (
        <Section key={c.id} title={c.label}>
          <div className="divide-y divide-rule rounded-[var(--radius-md)] border border-rule bg-surface">
            {c.modules.map((m) => {
              const isImplied = implied.has(m.id) && !picks.includes(m.id);
              const isRequested = requested.has(m.id) && !picks.includes(m.id);
              const locked = isImplied || isRequested;
              const conflict = !chosen.has(m.id) ? conflictWith(m) : undefined;
              const on = picks.includes(m.id) || resolved.has(m.id);
              const neededBy = (r?.required_by?.[m.id] ?? []).map((x) => modules[x]?.title ?? x);
              return (
                <div key={m.id} className={clsx("flex items-start gap-3 px-4 py-3", conflict && "opacity-60")}>
                  <div className="pt-0.5">
                    <Checkbox checked={on} disabled={locked || Boolean(conflict)} label={<span className="sr-only">{m.title}</span>}
                      onChange={(v) => setPicks((x) => (v ? [...x, m.id] : x.filter((y) => y !== m.id)))} />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[13.5px] font-medium text-ink">{m.icon ? `${m.icon} ` : ""}{m.title}</span>
                      {suggested.has(m.id) && <Badge tone="brand">Suggested</Badge>}
                      {isImplied && <Badge><Lock size={11} />Needed by {neededBy.join(", ") || "another module"}</Badge>}
                      {isRequested && !isImplied && <Badge><Lock size={11} />From your project</Badge>}
                      {conflict && <Badge tone="warn"><AlertTriangle size={11} />Conflicts with {modules[conflict]?.title ?? conflict}</Badge>}
                    </div>
                    <p className="mt-0.5 text-[12.5px] text-ink-2">{m.summary}</p>
                  </div>
                  <Link to={`/meta/catalog/${m.id}`} target="_blank" className="shrink-0 pt-0.5 text-[12.5px] text-ink-3 hover:text-ink hover:underline">Details</Link>
                </div>
              );
            })}
          </div>
        </Section>
      ))}
    </>
  );
}

// ---------------------------------------------------------------------------
// Questions
// ---------------------------------------------------------------------------

function QuestionsStep({ r, p, set }: { r: Resolution | undefined; p: Profile; set: (x: Partial<Profile>) => void }) {
  const groups = r?.questions ?? [];
  const answer = (mid: string, qid: string, v: unknown) => {
    const cur = { ...(p.answers[mid] ?? {}) };
    if (v === undefined || v === "") delete cur[qid];
    else cur[qid] = v;
    const answers = { ...p.answers, [mid]: cur };
    if (!Object.keys(cur).length) delete answers[mid];
    set({ answers });
  };
  if (!groups.length) return <Section title="Questions"><div className="text-[13px] text-ink-3">None of the chosen modules has questions. Their defaults apply.</div></Section>;
  return (
    <>
      <p className="mb-6 text-[13.5px] text-ink-2">Some modules need a few answers. Defaults are filled in; change only what differs for this project.</p>
      {groups.map((g) => (
        <Section key={g.module} title={g.title}>
          <Card>
            {g.questions.map((q) => <QuestionField key={q.id} q={q} value={p.answers[g.module]?.[q.id]} onChange={(v) => answer(g.module, q.id, v)} />)}
          </Card>
        </Section>
      ))}
    </>
  );
}

export function QuestionField({ q, value, onChange }: { q: Question; value: unknown; onChange: (v: unknown) => void }) {
  const v = value ?? q.default;
  const hint = q.help || undefined;
  if (q.kind === "bool") return <div className="mb-4"><Toggle checked={Boolean(v)} onChange={onChange} label={q.label} description={hint} /></div>;
  if (q.kind === "choice") {
    return <Field label={q.label} hint={hint}><Select value={String(v ?? "")} onChange={(e) => onChange(e.target.value)}>{!q.required && <option value="">Default</option>}{q.choices.map((c) => <option key={c} value={c}>{c}</option>)}</Select></Field>;
  }
  if (q.kind === "list" && q.choices.length) {
    const arr = Array.isArray(v) ? (v as string[]) : [];
    return (
      <Field label={q.label} hint={hint}>
        <div className="flex flex-wrap gap-x-5 gap-y-2">{q.choices.map((c) => <Checkbox key={c} label={humanize(c)} checked={arr.includes(c)} onChange={(on) => onChange(on ? [...arr, c] : arr.filter((x) => x !== c))} />)}</div>
      </Field>
    );
  }
  if (q.kind === "list") return <Field label={q.label} hint={hint ?? "Separate with commas."}><Input value={Array.isArray(v) ? (v as string[]).join(", ") : String(v ?? "")} onChange={(e) => onChange(e.target.value.split(",").map((s) => s.trim()).filter(Boolean))} /></Field>;
  if (q.kind === "int") return <Field label={q.label} hint={hint}><Input type="number" className="w-40" value={v == null ? "" : String(v)} onChange={(e) => onChange(e.target.value === "" ? undefined : Number(e.target.value))} /></Field>;
  if (q.kind === "text") return <Field label={q.label} hint={hint}><Textarea rows={3} value={String(v ?? "")} onChange={(e) => onChange(e.target.value)} /></Field>;
  return <Field label={q.label} hint={hint}><Input value={String(v ?? "")} onChange={(e) => onChange(e.target.value)} /></Field>;
}

// ---------------------------------------------------------------------------
// The live preview
// ---------------------------------------------------------------------------

export function PreviewPanel({ preview, loading, titles, picks, error }: { preview?: Preview; loading: boolean; titles: Record<string, string>; picks: string[]; error: unknown }) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const highlight = useMemo(() => new Set(picks), [picks]);
  const p = preview;
  const roles = (p?.teams ?? []).reduce((n, t) => n + t.roles.length, 0);
  return (
    <aside className="min-w-0 xl:sticky xl:top-6 xl:max-h-[calc(100vh-48px)] xl:self-start xl:overflow-y-auto" aria-label="Preview">
      <div className="rounded-[var(--radius-lg)] border border-rule bg-surface">
        <div className="flex items-center gap-2 border-b border-rule px-5 py-3.5">
          <h2 className="flex-1 text-[15px] font-[650] text-ink">What the factory will have</h2>
          {loading && <Spinner label="Updating" />}
        </div>
        <div className="px-5 py-4">
          {error ? <Callout tone="fail" title="The preview could not be built">{String((error as Error).message)}</Callout> : !p ? <Loading rows={3} /> : !p.ok ? (
            <Callout tone="fail" title="These choices do not generate">{p.error}</Callout>
          ) : (
            <>
              <div className="mb-4 grid grid-cols-4 gap-3 text-center">
                <Count n={p.workflows?.length ?? 0} label="workflows" />
                <Count n={roles} label="roles" />
                <Count n={p.gates?.length ?? 0} label="checks" />
                <Count n={p.modules?.length ?? 0} label="modules" />
              </div>
              {p.warnings.length > 0 && (
                <div className="mb-4 space-y-1.5 rounded-[var(--radius-md)] bg-warn-soft px-3.5 py-2.5">
                  {p.warnings.map((w) => <div key={w} className="flex gap-2 text-[12.5px] text-ink-2"><AlertTriangle size={13} className="mt-0.5 shrink-0 text-warn" />{w}</div>)}
                </div>
              )}
              <PanelBlock title="Workflows" hint="Each step in order; the diamonds are the checks that run after it.">
                <div className="space-y-2">
                  {(p.workflows ?? []).map((w, i) => {
                    const isOpen = open[w.id] ?? i < 2;
                    const checks = w.steps.reduce((n, s) => n + (s.type === "gate" ? 1 : s.checks.length), 0);
                    return (
                      <div key={w.id} className="rounded-[var(--radius-md)] border border-rule">
                        <button className="flex w-full items-center gap-2 px-3 py-2.5 text-left hover:bg-hover" onClick={() => setOpen({ ...open, [w.id]: !isOpen })} aria-expanded={isOpen}>
                          {isOpen ? <ChevronDown size={14} className="text-ink-3" /> : <ChevronRight size={14} className="text-ink-3" />}
                          <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-ink" title={w.description || w.name}>{w.icon ? `${w.icon} ` : ""}{w.name}</span>
                          <span className="shrink-0 text-[11.5px] text-ink-3">{w.kind === "pipeline" ? "pipeline" : "team workflow"} · {plural(w.steps.length, "step")} · {plural(checks, "check")}</span>
                        </button>
                        {isOpen && <div className="border-t border-rule px-3 py-3"><StepRail wf={w} titles={titles} highlight={highlight} /></div>}
                      </div>
                    );
                  })}
                </div>
              </PanelBlock>
              <PanelBlock title="Teams">
                {(p.teams ?? []).map((t) => (
                  <div key={t.id} className="mb-2.5">
                    <div className="text-[13px] font-medium text-ink">{t.name}</div>
                    <div className="mt-1 flex flex-wrap gap-1">
                      {t.roles.map((r) => <span key={r.id} title={r.description + (r.added_by ? ` (from ${titles[r.added_by] ?? r.added_by})` : "")}
                        className={clsx("rounded-[5px] border px-1.5 py-px text-[11.5px]", r.added_by ? "border-brand/40 bg-brand-soft text-brand-ink" : "border-rule text-ink-2")}>{r.label}</span>)}
                    </div>
                  </div>
                ))}
              </PanelBlock>
              <PanelBlock title="Rules every agent reads">
                <ul className="space-y-0.5 text-[12.5px] text-ink-2">{(p.rules ?? []).map((r) => <li key={r.file}>{r.title}</li>)}</ul>
                {(p.ground_rules?.length ?? 0) > 0 && <div className="mt-1.5 text-[12px] text-ink-3">plus {plural(p.ground_rules!.length, "ground rule")} added to workflows and teams</div>}
              </PanelBlock>
              {(p.features?.length ?? 0) > 0 && (
                <PanelBlock title="Switched on in its app">
                  <div className="flex flex-wrap gap-1">{p.features!.map((f) => <Badge key={f.id}>{f.label}</Badge>)}</div>
                </PanelBlock>
              )}
              <div className="text-[12px] text-ink-3">About {p.file_count?.toLocaleString()} files, kernel included.</div>
            </>
          )}
        </div>
      </div>
    </aside>
  );
}

function Count({ n, label }: { n: number; label: string }) {
  return <div className="rounded-[var(--radius-sm)] bg-sunk px-2 py-2"><div className="text-[18px] font-[650] tabular-nums text-ink">{n}</div><div className="text-[11.5px] text-ink-3">{label}</div></div>;
}

function PanelBlock({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <div className="mb-4">
      <div className="mb-1.5 text-[13px] font-[650] text-ink">{title}</div>
      {hint && <div className="mb-2 text-[12px] text-ink-3">{hint}</div>}
      {children}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Save as preset
// ---------------------------------------------------------------------------

function SaveDialog({ open, onClose, profile }: { open: boolean; onClose: () => void; profile: Profile }) {
  const [name, setName] = useState("");
  const toast = useToast();
  const qc = useQueryClient();
  useEffect(() => { if (open) setName(profile.name || ""); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = useMutation({
    mutationFn: () => mf.saveProfile(name.trim(), compact(profile) as unknown as Profile),
    onSuccess: () => { toast("Saved as a preset", "pass"); qc.invalidateQueries({ queryKey: ["mf-presets"] }); onClose(); },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  return (
    <Dialog open={open} onClose={onClose} title="Save as preset" description="Saves these choices as a starting point for other factories. It appears on the Presets page and in “Start from”."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={!name.trim()} busy={save.isPending} onClick={() => save.mutate()}>Save preset</Button></>}>
      <Field label="Name" htmlFor="preset-name" hint="Kept on this machine under .msf/profiles."><Input id="preset-name" value={name} onChange={(e) => setName(e.target.value)} /></Field>
    </Dialog>
  );
}
