// Workflows: every process (steps in plain language, editable) and every pipeline (a fixed
// sequence, shown as its line). A process opens to its editor; the assistant can propose changes.

import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowDown, ArrowUp, ChevronDown, ChevronRight, Copy, Plus, Trash2 } from "lucide-react";
import { api, type TeamSpec } from "../../lib/api";
import { v, type Workflow } from "../../lib/v";
import { freeId, vc, type GateScript, type Process, type ProcessStep } from "../../lib/v_config";
import {
  Badge, Button, Callout, Card, Checkbox, Code, Dialog, EmptyState, ErrorNote, Field, IconButton, Input, Loading, PageHeader, Section, Segmented, Select, Tabs, Tag, Textarea, WorkLine,
  humanize, plural, useToast, type LineStep,
} from "../../ds";
import { ConfirmDialog, FactoryFrame, IndexRow, LinesInput, SaveBar } from "../parts/config-frame";
import { AssistButton, AssistDrawer } from "../parts/config-assist";

export default function Workflows() {
  const { id } = useParams();
  return <FactoryFrame>{id ? <WorkflowPage id={id} /> : <WorkflowIndex />}</FactoryFrame>;
}

// ---------------------------------------------------------------------------
// The list
// ---------------------------------------------------------------------------

function WorkflowIndex() {
  const q = useQuery({ queryKey: ["workflows"], queryFn: v.workflows });
  const [creating, setCreating] = useState(false);
  const processes = q.data?.filter((w) => w.kind === "process") ?? [];
  const pipelines = q.data?.filter((w) => w.kind === "pipeline") ?? [];
  return (
    <>
      <PageHeader title="Workflows" description="How work gets done here. A workflow is a sequence of steps in plain language that any team can follow; checks after a step keep the work honest."
        actions={<Button variant="primary" icon={<Plus size={15} />} onClick={() => setCreating(true)}>New workflow</Button>} />
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !q.data ? <Loading rows={4} /> : (
        <>
          <Section title="Workflows you can change" description="Steps in plain language. Open one to change its steps, who does them and which checks run after them.">
            {processes.length ? (
              <Card padded={false} className="divide-y divide-rule">
                {processes.map((w) => (
                  <IndexRow key={w.id} to={`/factory/workflows/${w.id}`} title={w.name} meta={`${plural(w.steps.length, "step")}${w.team_name ? `, usually by ${w.team_name}` : ""}`}>
                    {w.description && <p className="line-clamp-2 max-w-[76ch]">{w.description}</p>}
                    <div className="mt-2"><WorkLine size="compact" steps={processLine(w)} /></div>
                  </IndexRow>
                ))}
              </Card>
            ) : <EmptyState title="No workflows yet" action={<Button icon={<Plus size={14} />} onClick={() => setCreating(true)}>New workflow</Button>}>Write the steps your team follows, and the factory follows them on every piece of work.</EmptyState>}
          </Section>
          {pipelines.length > 0 && (
            <Section title="Fixed pipelines" description="Built-in sequences such as Configure and Explore. Their steps are fixed; you can see what they do.">
              <Card padded={false} className="divide-y divide-rule">
                {pipelines.map((w) => (
                  <IndexRow key={w.id} to={`/factory/workflows/${w.id}`} title={w.name} meta={plural(w.steps.filter((s) => (s.depth ?? 0) === 0).length, "step")}
                    aside={w.problems?.length ? <Badge tone="warn">{plural(w.problems.length, "problem")}</Badge> : undefined}>
                    {w.description && <p className="line-clamp-2 max-w-[76ch]">{w.description}</p>}
                    <div className="mt-2"><WorkLine size="compact" steps={pipelineLine(w)} /></div>
                  </IndexRow>
                ))}
              </Card>
            </Section>
          )}
        </>
      )}
      <NewWorkflowDialog open={creating} onClose={() => setCreating(false)} processes={processes} />
    </>
  );
}

function NewWorkflowDialog({ open, onClose, processes, from }: { open: boolean; onClose: () => void; processes: Workflow[]; from?: Workflow }) {
  const nav = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const [template, setTemplate] = useState(from?.id ?? "");
  useEffect(() => { if (open) { setName(from ? `${from.name} (copy)` : ""); setTemplate(from?.id ?? ""); } }, [open, from]);
  const m = useMutation({
    mutationFn: () => api.createProcess({ id: freeId(name, processes.map((p) => p.id)), name: name.trim(), template: template || null }),
    onSuccess: (p) => { qc.invalidateQueries({ queryKey: ["workflows"] }); toast(template ? "Copied" : "Created", "pass"); onClose(); nav(`/factory/workflows/${p.id}`); },
    onError: (e) => toast(`Not created: ${(e as Error).message}`, "fail"),
  });
  return (
    <Dialog open={open} onClose={onClose} title={from ? `Copy ${from.name}` : "New workflow"} description="It starts as a draft you can change step by step."
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={m.isPending} disabled={!name.trim()} onClick={() => m.mutate()}>{from ? "Make a copy" : "Create workflow"}</Button></>}>
      <Field label="Name" htmlFor="wf-name"><Input id="wf-name" autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="Bug fix with a regression test" onKeyDown={(e) => { if (e.key === "Enter" && name.trim()) m.mutate(); }} /></Field>
      {!from && (
        <Field label="Start from" htmlFor="wf-from" hint="A copy keeps the original's steps, rules and checks.">
          <Select id="wf-from" value={template} onChange={(e) => setTemplate(e.target.value)}>
            <option value="">Nothing, an empty workflow</option>
            {processes.map((p) => <option key={p.id} value={p.id}>A copy of {p.name}</option>)}
          </Select>
        </Field>
      )}
    </Dialog>
  );
}

/** A process as a line: each step a station, each check after it a diamond. */
function processLine(w: { steps: { id: string; title?: string; checks?: string[]; check?: string[] }[] }, gates?: GateScript[]): LineStep[] {
  const out: LineStep[] = [];
  for (const s of w.steps) {
    out.push({ id: s.id, label: s.title || s.id, type: "agent", status: "planned" });
    for (const c of (s as { checks?: string[] }).checks ?? (s as { check?: string[] }).check ?? []) out.push({ id: `${s.id}:${c}`, label: gateTitle(c, gates), type: "gate", status: "planned" });
  }
  return out;
}

function pipelineLine(w: Workflow): LineStep[] {
  return w.steps.map((s) => ({ id: s.id, label: stepLabel(w, s), type: s.type === "gate" ? "gate" : "agent", status: "planned", depth: s.depth }));
}

/** A pipeline step's name: its label, else its agent's, else its id in words. */
function stepLabel(w: Workflow, s: Workflow["steps"][number]): string {
  if (s.label && s.label !== s.id) return s.label;
  const a = s.agent ? w.agents?.find((x) => x.id === s.agent) : undefined;
  return a?.label || humanize(s.id);
}

function gateTitle(file: string, gates?: GateScript[]): string {
  const g = gates?.find((x) => x.name === file || x.id === file);
  return g?.title ?? humanize(file.replace(/\.py$/, ""));
}

// ---------------------------------------------------------------------------
// One workflow
// ---------------------------------------------------------------------------

function WorkflowPage({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["workflows"], queryFn: v.workflows });
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={5} />;
  const w = q.data.find((x) => x.id === id);
  if (!w) return <EmptyState title="This workflow does not exist" action={<Link to="/factory/workflows"><Button>All workflows</Button></Link>}>It may have been deleted or renamed.</EmptyState>;
  return w.kind === "pipeline" ? <PipelineView w={w} /> : <ProcessEditor id={id} all={q.data.filter((x) => x.kind === "process")} />;
}

const back = <Link to="/factory/workflows" className="hover:text-ink hover:underline">Workflows</Link>;

function PipelineView({ w }: { w: Workflow }) {
  const entry = useQuery({ queryKey: ["harness", w.id], queryFn: () => api.harness(w.id) });
  const gates = useQuery({ queryKey: ["config-gates"], queryFn: vc.gates });
  const agents = Object.fromEntries((w.agents ?? []).map((a) => [a.id, a]));
  const top = w.steps;
  return (
    <>
      <PageHeader back={back} title={w.name} description={w.description} meta={<><span>Fixed pipeline</span><span>{plural(top.filter((s) => (s.depth ?? 0) === 0).length, "step")}</span>{w.inputs.length > 0 && <span>Asks for {w.inputs.map((i) => i.label || humanize(i.name)).join(", ")}</span>}</>} />
      {w.problems?.length ? <div className="mb-6"><Callout tone="warn" title="This pipeline cannot run as it is">{w.problems.join("; ")}</Callout></div> : null}
      <Section title="The line">
        <Card><WorkLine steps={pipelineLine(w)} /><DefLegend pipeline /></Card>
      </Section>
      <Section title="Step by step" description="Agent steps do the work; checks are scripts that decide whether it may go on.">
        <Card padded={false} className="divide-y divide-rule">
          {top.map((s) => {
            const a = s.agent ? agents[s.agent] : undefined;
            const g = s.type === "gate" ? gates.data?.find((x) => x.id === s.id || x.title.toLowerCase() === (s.label ?? "").toLowerCase()) : undefined;
            return (
              <div key={`${s.id}-${s.depth}`} className="flex items-start gap-3 px-5 py-3" style={{ paddingLeft: 20 + (s.depth ?? 0) * 24 }}>
                <span className="mt-1"><Mark gate={s.type === "gate"} /></span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-baseline gap-x-3">
                    <span className="text-[14px] font-medium text-ink">{stepLabel(w, s)}</span>
                    <span className="text-[12.5px] text-ink-3">{stepKind(s.type)}{s.when ? `, only when ${s.when}` : ""}</span>
                  </div>
                  {a && <div className="mt-0.5 text-[13px] text-ink-2">{a.label || humanize(a.id)}{a.description ? `: ${a.description}` : ""}</div>}
                  {g?.summary && <div className="mt-0.5 text-[13px] text-ink-2">{g.summary}</div>}
                </div>
                {s.on_fail && s.type === "gate" && <Tag title="What happens when this check fails">{onFail(s.on_fail)}</Tag>}
              </div>
            );
          })}
        </Card>
      </Section>
      {entry.data && <p className="text-[12.5px] text-ink-3">Defined in <Code>{entry.data.dir}</Code>. Change it there, or ask the metafactory for a different module.</p>}
    </>
  );
}

/** The marks of a workflow's line when nothing has run: a step is a circle, a check a diamond. */
function DefLegend({ pipeline }: { pipeline?: boolean }) {
  return (
    <div className="mt-3 flex items-center gap-4 text-[12px] text-ink-3">
      <span className="inline-flex items-center gap-1.5"><Mark gate={false} />step</span>
      <span className="inline-flex items-center gap-1.5"><Mark gate />{pipeline ? "check" : "check after the step"}</span>
    </div>
  );
}

function Mark({ gate }: { gate: boolean }) {
  return gate
    ? <svg width="12" height="12" viewBox="0 0 14 14" aria-hidden><rect x="2.6" y="2.6" width="8.8" height="8.8" transform="rotate(45 7 7)" rx="1.2" fill="none" stroke="var(--color-ink-3)" strokeWidth="1.6" /></svg>
    : <svg width="12" height="12" viewBox="0 0 14 14" aria-hidden><circle cx="7" cy="7" r="5.6" fill="none" stroke="var(--color-ink-3)" strokeWidth="1.6" /></svg>;
}

function stepKind(t?: string): string {
  return ({ agent: "Agent step", gate: "Check", foreach: "For each item", until: "Repeats until done", debate: "Competing attempts", subharness: "Another workflow", group: "Group" } as Record<string, string>)[t ?? ""] ?? humanize(t);
}

function onFail(x: string): string {
  return ({ halt: "Stops the run", continue: "Noted, goes on", retry_previous: "Sends work back", escalate: "Asks a person" } as Record<string, string>)[x] ?? humanize(x);
}

// ---------------------------------------------------------------------------
// The process editor
// ---------------------------------------------------------------------------

type Tab = "steps" | "rules" | "about";

function ProcessEditor({ id, all }: { id: string; all: Workflow[] }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const toast = useToast();
  const q = useQuery({ queryKey: ["process", id], queryFn: () => api.process(id) as unknown as Promise<Process> });
  const teams = useQuery({ queryKey: ["teams"], queryFn: api.teams });
  const gates = useQuery({ queryKey: ["config-gates"], queryFn: vc.gates });
  const [p, setP] = useState<Process | null>(null);
  const [dirty, setDirty] = useState(false);
  const [tab, setTab] = useState<Tab>("steps");
  const [open, setOpen] = useState<string | null>(null);
  const [assist, setAssist] = useState(false);
  const [copying, setCopying] = useState(false);
  const [deleting, setDeleting] = useState(false);
  useEffect(() => { if (q.data && !dirty) setP(q.data); }, [q.data, dirty]);
  const update = (patch: Partial<Process>) => { setP((x) => (x ? { ...x, ...patch } : x)); setDirty(true); };
  const save = useMutation({
    mutationFn: () => api.saveProcess(id, p as any) as unknown as Promise<Process>,
    onSuccess: (s) => { setDirty(false); setP(s); qc.setQueryData(["process", id], s); qc.invalidateQueries({ queryKey: ["workflows"] }); toast("Workflow saved", "pass"); },
    onError: (e) => toast(`Not saved: ${(e as Error).message}`, "fail"),
  });
  const del = useMutation({
    mutationFn: () => api.deleteProcess(id),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["workflows"] }); toast("Workflow deleted", "pass"); nav("/factory/workflows"); },
    onError: (e) => toast(`Not deleted: ${(e as Error).message}`, "fail"),
  });
  const roleNames = useMemo(() => Array.from(new Set((teams.data ?? []).flatMap((t) => t.roles.filter((r) => r.id !== "lead" && !r.ref).map((r) => (r.label || humanize(r.id)).toLowerCase())))).sort(), [teams.data]);

  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!p) return <Loading rows={5} />;
  const problems = p.problems ?? [];
  const setStep = (i: number, patch: Partial<ProcessStep>) => update({ steps: p.steps.map((s, j) => (j === i ? { ...s, ...patch } : s)) });
  const move = (i: number, d: -1 | 1) => { const j = i + d; if (j < 0 || j >= p.steps.length) return; const n = p.steps.slice(); [n[i], n[j]] = [n[j], n[i]]; update({ steps: n }); };
  const addStep = () => {
    const sid = freeId(`step ${p.steps.length + 1}`, p.steps.map((s) => s.id));
    update({ steps: [...p.steps, { id: sid, title: "", instructions: "", assign: "", done_when: "", check: [] }] });
    setOpen(sid);
  };
  const team = teams.data?.find((t) => t.id === p.default_team);

  return (
    <>
      <PageHeader back={back} title={p.name || "Untitled workflow"} description={p.description || undefined}
        meta={<><span>{plural(p.steps.length, "step")}</span>{team && <span>Usually done by {team.name}</span>}<span>{p.memory === "fresh" ? "A fresh session per step" : "One conversation across the steps"}</span>{p.runs ? <span>Used in {plural(p.runs, "run")}</span> : null}</>}
        actions={<>
          <AssistButton onClick={() => setAssist(true)} />
          <IconButton label="Make a copy" onClick={() => setCopying(true)}><Copy size={15} /></IconButton>
          <IconButton label="Delete this workflow" onClick={() => setDeleting(true)}><Trash2 size={15} /></IconButton>
        </>} />
      {problems.length > 0 && !dirty && <div className="mb-6"><Callout tone="warn" title="This workflow has problems">{problems.join("; ")}</Callout></div>}
      <Tabs className="mb-6" value={tab} onChange={setTab} items={[{ id: "steps", label: "Steps", count: p.steps.length }, { id: "rules", label: "Rules and verification", count: p.rules.length || undefined }, { id: "about", label: "About" }]} />

      {tab === "steps" && (
        <>
          {p.steps.length > 0 && <Card className="mb-6"><WorkLine steps={processLine(p, gates.data)} onSelect={(sid) => { const s = sid.split(":")[0]; setOpen(s); document.getElementById(`step-${s}`)?.scrollIntoView({ behavior: "smooth", block: "start" }); }} /><DefLegend /></Card>}
          <div className="space-y-3">
            {p.steps.map((s, i) => (
              <StepCard key={s.id} s={s} i={i} n={p.steps.length} open={open === s.id} onToggle={() => setOpen(open === s.id ? null : s.id)}
                gates={gates.data ?? []} roleNames={roleNames} onChange={(patch) => setStep(i, patch)} onMove={(d) => move(i, d)}
                onRemove={() => { update({ steps: p.steps.filter((_, j) => j !== i) }); setOpen(null); }} />
            ))}
          </div>
          {p.steps.length === 0 && <EmptyState title="No steps yet">Without steps a team decides for itself how to do the work. Add the first step: what happens, who does it, and how they know it is done.</EmptyState>}
          <div className="mt-4"><Button icon={<Plus size={14} />} onClick={addStep}>Add a step</Button></div>
          <datalist id="wf-roles">{roleNames.map((x) => <option key={x} value={x} />)}</datalist>
        </>
      )}

      {tab === "rules" && (
        <div className="max-w-[76ch]">
          <Field label="Rules of this workflow" htmlFor="wf-rules" hint="One per line. Every role follows them while working on this workflow, on top of the team's own rules and the factory's standards.">
            <LinesInput id="wf-rules" rows={9} value={p.rules} onChange={(r) => update({ rules: r })} placeholder="The tests are the specification; nobody edits them to make code pass." />
          </Field>
          <Field label="How the lead proves the work is done" htmlFor="wf-verif" hint="What the lead does at the end before calling the work finished.">
            <Textarea id="wf-verif" rows={4} value={p.verification} onChange={(e) => update({ verification: e.target.value })} placeholder="Rebuild from clean, run the full suite, exercise the main flows yourself." />
          </Field>
        </div>
      )}

      {tab === "about" && (
        <div className="max-w-[76ch]">
          <Field label="Name" htmlFor="wf-n"><Input id="wf-n" value={p.name} onChange={(e) => update({ name: e.target.value })} /></Field>
          <Field label="What it is for" htmlFor="wf-d" hint="People read this when they choose a workflow for new work."><Textarea id="wf-d" rows={3} value={p.description} onChange={(e) => update({ description: e.target.value })} /></Field>
          <Field label="Usually done by" htmlFor="wf-t" hint="The team picked when you start work with this workflow. Any team can follow it.">
            <Select id="wf-t" value={p.default_team ?? ""} onChange={(e) => update({ default_team: e.target.value || null })}>
              <option value="">No team in particular</option>
              {teams.data?.map((t: TeamSpec) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </Select>
          </Field>
          <Field label="Memory across the steps" hint={p.memory === "fresh" ? "Each step starts clean and reads the notes of the steps before it. Long runs stay sharp." : "The lead keeps one conversation from step to step and remembers what it saw and decided."}>
            <Segmented value={p.memory ?? "conversation"} onChange={(m) => update({ memory: m })} items={[{ id: "conversation", label: "One conversation" }, { id: "fresh", label: "Fresh session per step" }]} />
          </Field>
          <p className="text-[12.5px] text-ink-3">Its id is <Code>{p.id}</Code>; agents and the command line use it.</p>
        </div>
      )}

      <SaveBar dirty={dirty} busy={save.isPending} onSave={() => save.mutate()} onDiscard={() => { setDirty(false); setP(q.data ?? null); }} label="Save workflow" />
      <AssistDrawer open={assist} onClose={() => setAssist(false)} kind="process" id={id} name={p.name} current={p} onApply={(d) => update({ ...(d as Partial<Process>), id })} />
      <NewWorkflowDialog open={copying} onClose={() => setCopying(false)} processes={all} from={all.find((x) => x.id === id)} />
      <ConfirmDialog open={deleting} onClose={() => setDeleting(false)} title={`Delete ${p.name}?`} confirm="Delete workflow" busy={del.isPending} onConfirm={() => del.mutate()}>
        Its file is removed from the factory. Work already done with it keeps its history.
      </ConfirmDialog>
    </>
  );
}

type Flow = "once" | "only_if" | "for_each" | "repeat";
function flowOf(s: ProcessStep): Flow {
  if (s.for_each?.trim()) return "for_each";
  if (s.repeat_until?.trim() || (s.repeat_times ?? 0) > 1) return "repeat";
  if (s.only_if?.trim()) return "only_if";
  return "once";
}
function flowWords(s: ProcessStep): string | null {
  const f = flowOf(s);
  if (f === "only_if") return `only if ${s.only_if!.trim()}`;
  if (f === "for_each") return `for each ${s.for_each!.trim()}`;
  if (f === "repeat") return s.repeat_until?.trim() ? `repeats until ${s.repeat_until.trim()} (at most ${s.repeat_times || 3} times)` : `${s.repeat_times} times`;
  return null;
}

function StepCard({ s, i, n, open, onToggle, gates, roleNames, onChange, onMove, onRemove }: {
  s: ProcessStep; i: number; n: number; open: boolean; onToggle: () => void; gates: GateScript[]; roleNames: string[];
  onChange: (p: Partial<ProcessStep>) => void; onMove: (d: -1 | 1) => void; onRemove: () => void;
}) {
  const checks = s.check ?? [];
  const flow = flowWords(s);
  const fid = `st-${s.id}`;
  return (
    <Card id={`step-${s.id}`} padded={false} className={clsx("scroll-mt-6", open && "border-rule-strong")}>
      <div className="flex items-start gap-3 px-4 py-3.5">
        <button type="button" onClick={onToggle} aria-expanded={open} className="flex min-w-0 flex-1 items-start gap-3 text-left">
          <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-sunk text-[12px] font-medium tabular-nums text-ink-2">{i + 1}</span>
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-2">
              <span className={clsx("text-[14.5px] font-medium", s.title ? "text-ink" : "text-ink-3")}>{s.title || "Untitled step"}</span>
              {open ? <ChevronDown size={14} className="text-ink-3" /> : <ChevronRight size={14} className="text-ink-3" />}
            </span>
            {!open && (
              <span className="mt-1 block text-[13px] text-ink-2">
                <span>{s.assign ? `By the ${s.assign}` : "By the lead"}</span>
                {flow && <span>, {flow}</span>}
                {s.done_when && <span className="mt-0.5 line-clamp-1 block text-ink-3">Done when {s.done_when.replace(/^[A-Z]/, (c) => c.toLowerCase())}</span>}
              </span>
            )}
            {!open && checks.length > 0 && <span className="mt-2 flex flex-wrap gap-1.5">{checks.map((c) => <Tag key={c} title="Checked after this step">{gateTitle(c, gates)}</Tag>)}</span>}
          </span>
        </button>
        <div className="flex shrink-0 items-center">
          <IconButton label="Move up" disabled={i === 0} onClick={() => onMove(-1)}><ArrowUp size={15} /></IconButton>
          <IconButton label="Move down" disabled={i === n - 1} onClick={() => onMove(1)}><ArrowDown size={15} /></IconButton>
          <IconButton label="Remove this step" onClick={onRemove}><Trash2 size={15} /></IconButton>
        </div>
      </div>
      {open && (
        <div className="border-t border-rule px-4 pb-2 pt-4 sm:pl-[52px]">
          <Field label="Title" htmlFor={`${fid}-t`}><Input id={`${fid}-t`} value={s.title} placeholder="Write the tests" autoFocus={!s.title} onChange={(e) => onChange({ title: e.target.value })} /></Field>
          <Field label="What happens" htmlFor={`${fid}-i`} hint="Whom to bring in, what to produce, what to watch for. Write it as you would brief a person.">
            <Textarea id={`${fid}-i`} rows={5} value={s.instructions ?? ""} onChange={(e) => onChange({ instructions: e.target.value })} />
          </Field>
          <div className="grid grid-cols-1 gap-x-4 md:grid-cols-2">
            <Field label="Who does it" htmlFor={`${fid}-a`} hint="A kind of person, matched to the team's roles when the work starts. Empty means the lead.">
              <Input id={`${fid}-a`} list="wf-roles" value={s.assign ?? ""} placeholder="the lead" onChange={(e) => onChange({ assign: e.target.value })} />
            </Field>
            <Field label="Done when" htmlFor={`${fid}-d`} hint="How whoever does it knows the step is finished.">
              <Input id={`${fid}-d`} value={s.done_when ?? ""} placeholder="Every new test fails for the right reason" onChange={(e) => onChange({ done_when: e.target.value })} />
            </Field>
          </div>
          <FlowField s={s} onChange={onChange} />
          <ChecksField value={checks} retries={s.check_retries ?? 2} gates={gates} onChange={(check) => onChange({ check })} onRetries={(check_retries) => onChange({ check_retries })} />
        </div>
      )}
    </Card>
  );
}

function FlowField({ s, onChange }: { s: ProcessStep; onChange: (p: Partial<ProcessStep>) => void }) {
  const kind = flowOf(s);
  const [shown, setShown] = useState<Flow>(kind);
  useEffect(() => { if (kind !== "once") setShown(kind); }, [kind]);
  const setKind = (k: Flow) => {
    setShown(k);
    const clear: Partial<ProcessStep> = { only_if: "", for_each: "", repeat_until: "", repeat_times: 0, for_each_concurrency: 1 };
    if (k === "repeat") onChange({ ...clear, repeat_times: s.repeat_times && s.repeat_times > 1 ? s.repeat_times : 3 });
    else onChange(clear);
  };
  const help = {
    once: "Runs once, in order.",
    only_if: "Before the step, a judge reads the notes so far and skips the step when this is not true.",
    for_each: "A judge lists the items from the notes and the workspace; each item gets its own session.",
    repeat: s.repeat_until?.trim() ? "Each round is a fresh session that reads the earlier rounds' notes. Whoever does it can end its note with VERDICT: done; otherwise a judge decides." : "Runs exactly this many times; each round reads the earlier rounds' notes.",
  }[shown];
  return (
    <Field label="How often it runs" hint={help}>
      <div className="flex flex-wrap items-center gap-2">
        <Segmented value={shown} onChange={setKind} items={[{ id: "once", label: "Once" }, { id: "only_if", label: "Only if" }, { id: "for_each", label: "For each" }, { id: "repeat", label: "Repeat until" }]} />
        {shown === "only_if" && <div className="min-w-[240px] flex-1"><Input aria-label="Only if" value={s.only_if ?? ""} placeholder="the review found more than ten issues" onChange={(e) => onChange({ only_if: e.target.value })} /></div>}
        {shown === "for_each" && <>
          <div className="min-w-[240px] flex-1"><Input aria-label="For each" value={s.for_each ?? ""} placeholder="task in the plan" onChange={(e) => onChange({ for_each: e.target.value })} /></div>
          <span className="text-[13px] text-ink-2">up to</span>
          <div className="w-[72px]"><Input aria-label="How many at once" type="number" min={1} max={16} value={s.for_each_concurrency ?? 1} onChange={(e) => onChange({ for_each_concurrency: Math.max(1, Number(e.target.value) || 1) })} /></div>
          <span className="text-[13px] text-ink-2">at once</span>
        </>}
        {shown === "repeat" && <>
          <div className="min-w-[240px] flex-1"><Input aria-label="Repeat until" value={s.repeat_until ?? ""} placeholder="the reviewer passes the build (empty: a fixed number of times)" onChange={(e) => onChange({ repeat_until: e.target.value })} /></div>
          <span className="text-[13px] text-ink-2">{s.repeat_until?.trim() ? "at most" : "exactly"}</span>
          <div className="w-[72px]"><Input aria-label="Times" type="number" min={1} max={50} value={s.repeat_times || 3} onChange={(e) => onChange({ repeat_times: Math.max(1, Math.min(50, Number(e.target.value) || 1)) })} /></div>
          <span className="text-[13px] text-ink-2">times</span>
        </>}
      </div>
    </Field>
  );
}

function ChecksField({ value, retries, gates, onChange, onRetries }: { value: string[]; retries: number; gates: GateScript[]; onChange: (v: string[]) => void; onRetries: (n: number) => void }) {
  const known = new Set(gates.map((g) => g.name));
  const unknown = value.filter((c) => !known.has(c));
  const [more, setMore] = useState(false);
  // Checks only pipelines use (Explore's inner steps, Configure's) are rarely right after a step: tucked away.
  const inner = (g: GateScript) => g.pipelines.length > 0 && g.workflows.length === 0 && !value.includes(g.name);
  const shown = gates.filter((g) => more || !inner(g));
  const hidden = gates.length - shown.length;
  return (
    <Field label="Checks after it" hint="Scripts that run when the step is done. A failing check sends the work back to whoever did it, with the reason.">
      {gates.length === 0 ? <div className="text-[13px] text-ink-3">This factory has no check scripts in its gates folder.</div> : (
        <div className="grid grid-cols-1 gap-x-6 gap-y-2.5 rounded-[var(--radius-sm)] border border-rule bg-sunk/60 p-3.5 md:grid-cols-2">
          {shown.map((g) => (
            <div key={g.name} className="min-w-0">
              <Checkbox checked={value.includes(g.name)} label={<span className="font-medium text-ink">{g.title}</span>}
                onChange={(on) => onChange(on ? [...value, g.name] : value.filter((x) => x !== g.name))} />
              {g.summary && <div className="ml-6 line-clamp-2 text-[12px] text-ink-3" title={g.summary}>{g.summary}</div>}
            </div>
          ))}
          {(hidden > 0 || more) && gates.some(inner) && (
            <button type="button" className="text-left text-[12.5px] text-ink-2 hover:text-ink md:col-span-2" onClick={() => setMore(!more)}>
              {more ? "Show fewer" : `Show ${plural(hidden, "more check")} that pipelines use`}
            </button>
          )}
        </div>
      )}
      {unknown.length > 0 && <div className="mt-2"><Callout tone="warn" title="Some checks are missing">{unknown.join(", ")} {unknown.length === 1 ? "is" : "are"} not in the gates folder. <button type="button" className="text-brand-ink underline" onClick={() => onChange(value.filter((x) => known.has(x)))}>Remove {unknown.length === 1 ? "it" : "them"}</button></Callout></div>}
      {value.length > 0 && (
        <div className="mt-3 flex items-center gap-2 text-[13px] text-ink-2">
          <span>If a check fails, send the work back up to</span>
          <div className="w-[64px]"><Input aria-label="Times to send the work back" type="number" min={1} max={10} value={retries} onChange={(e) => onRetries(Math.max(1, Math.min(10, Number(e.target.value) || 1)))} /></div>
          <span>times, then stop the work.</span>
        </div>
      )}
    </Field>
  );
}
