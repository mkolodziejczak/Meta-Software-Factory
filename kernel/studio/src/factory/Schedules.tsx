// Saved tasks and their schedules: the week ahead, every saved task with its schedule in words,
// next and last run, a switch to pause it, "Run now", editing, and the history of scheduled runs.
// A saved task without a schedule is a run you start in one click.

import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { CalendarClock, CalendarOff, Pencil, Play, Plus, Trash2 } from "lucide-react";
import { api, type RecipeSpec, type StudioSettings } from "../lib/api";
import { vi, type SavedTask, type SchedulesView, type ScheduledRun } from "../lib/v_insight";
import { useFeatures } from "../modules/registry";
import {
  Button, Callout, Card, Dialog, EmptyState, ErrorNote, Field, IconButton, Input, Loading, Page, PageHeader, Section, Select, Status, Textarea,
  duration, since, spendUnit, useToast,
} from "../ds";
import { DataTable } from "./parts/insight-common";
import { SchedulePicker, cronProblem, inTz, scheduleWords } from "./parts/insight-schedule";
import { Switch } from "./parts/insight-switch";

const BLANK: RecipeSpec = {
  id: "", name: "", description: "", icon: null, team_id: "solo", agent_id: null, process_id: null, workspace: "", task: "", task_prompt: "",
  docs_path: "", inputs: {}, pinned: false, schedule: "", schedule_enabled: true, on_overlap: "skip", on_missed: "run_late", deliver: "none",
};

/** Only the fields a saved task is stored with (the server adds the rest when it reads one). */
function toSpec(r: RecipeSpec): RecipeSpec {
  const keys: (keyof RecipeSpec)[] = ["id", "name", "description", "icon", "color", "harness_id", "team_id", "agent_id", "process_id", "workspace", "task", "task_prompt",
    "docs_path", "inputs", "on_limit", "pinned", "schedule", "schedule_enabled", "on_overlap", "on_missed", "deliver"];
  return Object.fromEntries(keys.filter((k) => r[k] !== undefined).map((k) => [k, r[k]])) as unknown as RecipeSpec;
}

export default function Schedules() {
  const q = useQuery({ queryKey: ["insight-schedules"], queryFn: () => vi.schedules(7), refetchInterval: 15_000 });
  const [editing, setEditing] = useState<RecipeSpec | null>(null);
  const d = q.data;
  const off = d && (!d.feature || !d.setting);
  return (
    <Page wide>
      <PageHeader
        title="Schedules"
        description="Saved tasks the factory runs for you: on a schedule, or in one click when you need them."
        actions={d && !off ? <Button variant="primary" icon={<Plus size={15} />} onClick={() => setEditing({ ...BLANK })}>New saved task</Button> : undefined}
      />
      {q.isError && !d ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !d ? <Loading rows={4} /> : off ? <Off d={d} /> : (
        <>
          <WeekAhead d={d} onOpen={(id) => { const r = d.recipes.find((x) => x.id === id); if (r) setEditing(r); }} />
          <Tasks d={d} onEdit={setEditing} onNew={() => setEditing({ ...BLANK })} />
          <History d={d} />
        </>
      )}
      {editing && d && <TaskDialog initial={editing} d={d} onClose={() => setEditing(null)} />}
    </Page>
  );
}

function Off({ d }: { d: SchedulesView }) {
  const qc = useQueryClient();
  const toast = useToast();
  const turnOn = useMutation({
    mutationFn: async () => {
      const s = await api.settings();
      return api.saveSettings({ ...s, schedules_enabled: true } as StudioSettings);
    },
    onSuccess: () => { toast("Schedules switched on", "pass"); qc.invalidateQueries({ queryKey: ["insight-schedules"] }); qc.invalidateQueries({ queryKey: ["settings"] }); },
    onError: (e) => toast(`Could not switch schedules on: ${(e as Error).message}`, "fail"),
  });
  if (!d.feature) {
    return (
      <EmptyState icon={<CalendarOff size={20} />} title="This factory has no schedules">
        Schedules let the factory start saved tasks on its own, for example every weekday at 07:30. They are a feature of the factory, chosen when it
        was generated: add the schedules feature to this factory's profile in the metafactory and regenerate it to use them.
      </EmptyState>
    );
  }
  return (
    <EmptyState icon={<CalendarOff size={20} />} title="Schedules are switched off"
      action={<Button variant="primary" busy={turnOn.isPending} onClick={() => turnOn.mutate()}>Switch schedules on</Button>}>
      Nothing starts on its own while schedules are off; saved tasks keep their schedules and pick them up again when you switch them back on.
      The setting is also in <Link to="/factory/settings" className="text-brand-ink hover:underline">the factory's settings</Link>.
    </EmptyState>
  );
}

// ---------------------------------------------------------------------------
// The week ahead
// ---------------------------------------------------------------------------

function WeekAhead({ d, onOpen }: { d: SchedulesView; onOpen: (id: string) => void }) {
  const tz = d.timezone;
  const t = (iso: string) => inTz(iso, tz, { hour: "2-digit", minute: "2-digit" });
  const count = d.week.reduce((n, day) => n + day.items.reduce((m, i) => m + i.count, 0), 0);
  const label = (key: string, i: number) => {
    const at = new Date(`${key}T12:00:00`);
    return { label: i === 0 ? "Today" : i === 1 ? "Tomorrow" : at.toLocaleDateString([], { weekday: "long" }), sub: at.toLocaleDateString([], { day: "numeric", month: "short" }) };
  };
  return (
    <Section title="The week ahead" description={count ? `${count === 1 ? "One run starts" : `${count} runs start`} on their own in the next seven days. Times in ${tz}.` : `Nothing is scheduled for the next seven days. Times would be in ${tz}.`}>
      <div className="grid grid-cols-1 gap-px overflow-hidden rounded-[var(--radius-md)] border border-rule bg-rule sm:grid-cols-7">
        {d.week.map((day, i) => {
          const l = label(day.day, i);
          return (
            <div key={day.day} className={clsx("bg-surface px-3 py-2.5", count ? "min-h-[112px]" : "min-h-[64px]", i === 0 && "bg-brand-soft/40")}>
              <div className="flex items-baseline gap-1.5">
                <span className={clsx("text-[12.5px]", i === 0 ? "font-[650] text-ink" : "font-medium text-ink")}>{l.label}</span>
                <span className="text-[12px] text-ink-3">{l.sub}</span>
              </div>
              <ul className="mt-2 space-y-1.5">
                {day.items.map((u) => {
                  const when = u.count === 1 ? t(u.first) : u.count === 2 ? `${t(u.first)} and ${t(u.last)}` : `${u.count} times, ${t(u.first)} to ${t(u.last)}`;
                  return (
                    <li key={u.recipe}>
                      <button type="button" onClick={() => onOpen(u.recipe)} title={`${u.name}: ${when}. Open to edit.`}
                        className="block w-full rounded-[var(--radius-sm)] border-l-2 border-brand bg-brand-soft/50 px-2 py-1 text-left hover:bg-brand-soft">
                        <span className="block text-[11.5px] tabular-nums text-ink-2">{when}</span>
                        <span className="line-clamp-2 text-[12.5px] leading-snug text-ink">{u.name}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        })}
      </div>
    </Section>
  );
}

// ---------------------------------------------------------------------------
// Saved tasks
// ---------------------------------------------------------------------------

function useTaskActions() {
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const refresh = () => { qc.invalidateQueries({ queryKey: ["insight-schedules"] }); qc.invalidateQueries({ queryKey: ["home"] }); qc.invalidateQueries({ queryKey: ["recipes"] }); };
  const toggle = useMutation({
    mutationFn: (r: SavedTask) => api.saveRecipe(r.id, toSpec({ ...r, schedule_enabled: !(r.schedule_enabled ?? true) })),
    onSuccess: (r) => { toast(r.schedule_enabled ? `${r.name}: schedule on` : `${r.name}: schedule paused`, "pass"); refresh(); },
    onError: (e) => toast(`Not changed: ${(e as Error).message}`, "fail"),
  });
  const run = useMutation({
    mutationFn: ({ r, task }: { r: SavedTask; task?: string }) => api.runRecipe(r.id, { task: task ?? null }),
    onSuccess: (res) => { toast("Started", "pass"); refresh(); nav(`/work/${res.state.run_id}`); },
    onError: (e) => toast(`Not started: ${(e as Error).message}`, "fail"),
  });
  const del = useMutation({
    mutationFn: (r: SavedTask) => api.deleteRecipe(r.id),
    onSuccess: () => { toast("Saved task deleted", "pass"); refresh(); },
    onError: (e) => toast(`Not deleted: ${(e as Error).message}`, "fail"),
  });
  return { toggle, run, del };
}

function Tasks({ d, onEdit, onNew }: { d: SchedulesView; onEdit: (r: RecipeSpec) => void; onNew: () => void }) {
  const actions = useTaskActions();
  const [asking, setAsking] = useState<SavedTask | null>(null);
  const [deleting, setDeleting] = useState<SavedTask | null>(null);
  const sorted = [...d.recipes].sort((a, b) => Number(Boolean(b.schedule?.trim())) - Number(Boolean(a.schedule?.trim())));
  const scheduled = sorted.filter((r) => r.schedule?.trim()).length;
  return (
    <Section title="Saved tasks"
      description={d.recipes.length ? `${scheduled ? `${scheduled} on a schedule, ` : ""}${d.recipes.length - scheduled} started by hand. A saved task keeps who does the work, the workflow, where and what to do.` : undefined}>
      {!d.recipes.length ? (
        <EmptyState icon={<CalendarClock size={20} />} title="No saved tasks yet" action={<Button icon={<Plus size={14} />} onClick={onNew}>New saved task</Button>}>
          Save a task you give the factory often, like a nightly dependency check or a weekly report. Give it a schedule and it starts on its own.
        </EmptyState>
      ) : (
        <Card padded={false} className="divide-y divide-rule">
          {sorted.map((r) => (
            <TaskRow key={r.id} r={r} d={d} onEdit={() => onEdit(r)} onDelete={() => setDeleting(r)}
              onRun={() => (r.task.trim() ? actions.run.mutate({ r }) : setAsking(r))} running={actions.run.isPending && actions.run.variables?.r.id === r.id}
              onToggle={() => actions.toggle.mutate(r)} toggling={actions.toggle.isPending && actions.toggle.variables?.id === r.id} />
          ))}
        </Card>
      )}
      {asking && <AskTask r={asking} busy={actions.run.isPending} onClose={() => setAsking(null)} onRun={(task) => actions.run.mutate({ r: asking, task }, { onSettled: () => setAsking(null) })} />}
      <Dialog open={Boolean(deleting)} onClose={() => setDeleting(null)} title={`Delete “${deleting?.name ?? ""}”?`}
        description="The saved task and its schedule go away. Runs it already started stay in Work."
        footer={<>
          <Button onClick={() => setDeleting(null)}>Cancel</Button>
          <Button variant="danger" busy={actions.del.isPending} onClick={() => deleting && actions.del.mutate(deleting, { onSuccess: () => setDeleting(null) })}>Delete saved task</Button>
        </>}>
        <span className="sr-only">Confirm deleting</span>
      </Dialog>
    </Section>
  );
}

function decisionWords(r: SavedTask): string | null {
  const s = r.schedule_state;
  if (s.pending) return "Queued: it starts when its previous run ends.";
  if (s.error) return `The last scheduled start failed: ${s.error}`;
  if (s.last_decision === "skip") return "Last time it was skipped: the previous run was still going.";
  if (s.last_decision === "missed") return "Last time it was skipped: the factory was not running at that time.";
  return null;
}

function TaskRow({ r, d, onEdit, onDelete, onRun, running, onToggle, toggling }: {
  r: SavedTask; d: SchedulesView; onEdit: () => void; onDelete: () => void; onRun: () => void; running: boolean; onToggle: () => void; toggling: boolean;
}) {
  const scheduled = Boolean(r.schedule?.trim());
  const on = scheduled && r.schedule_enabled !== false;
  const words = scheduleWords(r.schedule);
  const note = decisionWords(r);
  const last = r.last_run;
  const invalid = scheduled && Boolean(r.schedule_text?.startsWith("invalid"));
  return (
    <div className="flex flex-wrap items-start gap-x-6 gap-y-3 px-5 py-4">
      <div className="min-w-[280px] flex-1">
        <div className="flex items-center gap-2">
          {r.icon && <span className="text-[17px] leading-none" aria-hidden>{r.icon}</span>}
          <span className="truncate text-[14.5px] font-medium text-ink">{r.name}</span>
          {scheduled && !on && <span className="rounded-full bg-sunk px-2 py-0.5 text-[11.5px] text-ink-2">Paused</span>}
          {r.ready === false && <span className="rounded-full bg-warn-soft px-2 py-0.5 text-[11.5px] text-warn" title="Its team, agent or workflow is missing">Cannot start</span>}
        </div>
        {r.description && <p className="mt-1 line-clamp-2 max-w-[76ch] text-[13px] text-ink-2">{r.description}</p>}
        <div className="mt-2 flex items-center gap-1.5 text-[13px]">
          <CalendarClock size={14} className={on ? "text-brand-ink" : "text-ink-3"} aria-hidden />
          <span className={invalid ? "text-fail" : on ? "text-ink" : "text-ink-2"}>
            {invalid ? `The schedule cannot be read (${r.schedule}); edit it.` : words ?? "Not scheduled: start it when you need it"}
          </span>
        </div>
        <div className="mt-1 text-[12.5px] text-ink-3">
          {r.who_name}{r.process_name ? `, ${r.process_name}` : ", the lead decides how"}
          {r.task.trim() ? <span title={r.task}>. Task: {r.task.split("\n")[0].slice(0, 90)}{r.task.length > 90 ? "…" : ""}</span> : ". Asks what to do when started"}
          {r.deliver === "slack" && ". Final note to Slack"}
        </div>
        {note && <div className={clsx("mt-1.5 text-[12.5px]", r.schedule_state.error ? "text-fail" : "text-ink-2")}>{note}</div>}
      </div>
      <dl className="grid w-[300px] shrink-0 grid-cols-[76px_1fr] gap-x-3 gap-y-1.5 text-[12.5px]">
        <dt className="text-ink-3">Next run</dt>
        <dd className="text-ink">{on && r.next_fire ? inTz(r.next_fire, d.timezone, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : <span className="text-ink-3">{scheduled ? "Paused" : "When you start it"}</span>}</dd>
        <dt className="text-ink-3">Last run</dt>
        <dd className="min-w-0">
          {last ? (
            <Link to={`/work/${last.run_id}`} className="group inline-flex max-w-full items-center gap-2 hover:underline">
              <Status status={last.status} />
              <span className="truncate text-ink-3 group-hover:text-ink">{since(last.finished_at ?? last.created_at)}</span>
            </Link>
          ) : <span className="text-ink-3">Not run yet</span>}
        </dd>
      </dl>
      <div className="flex w-[264px] shrink-0 items-center justify-end gap-1">
        {scheduled && (
          <div className="mr-2">
            <Switch checked={on} onChange={onToggle} disabled={toggling || invalid} title={on ? "Pause the schedule" : "Switch the schedule on"}
              label={<span className="text-[12.5px] text-ink-2">{on ? "On" : "Paused"}</span>} />
          </div>
        )}
        <Button size="sm" icon={<Play size={13} />} busy={running} disabled={r.ready === false} onClick={onRun}>{scheduled ? "Run now" : r.task.trim() ? "Start" : "Start…"}</Button>
        <IconButton label={`Edit ${r.name}`} onClick={onEdit}><Pencil size={15} /></IconButton>
        <IconButton label={`Delete ${r.name}`} onClick={onDelete}><Trash2 size={15} /></IconButton>
      </div>
    </div>
  );
}

function AskTask({ r, busy, onClose, onRun }: { r: SavedTask; busy: boolean; onClose: () => void; onRun: (task: string) => void }) {
  const [task, setTask] = useState("");
  return (
    <Dialog open onClose={onClose} title={r.name} description={`${r.who_name}${r.process_name ? `, ${r.process_name}` : ""}`}
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" icon={<Play size={13} />} busy={busy} disabled={!task.trim()} onClick={() => onRun(task)}>Start</Button></>}>
      <Field label={r.task_prompt || "What should it do?"} htmlFor="ask-task">
        <Textarea id="ask-task" rows={6} value={task} onChange={(e) => setTask(e.target.value)} autoFocus />
      </Field>
    </Dialog>
  );
}

// ---------------------------------------------------------------------------
// Editing a saved task
// ---------------------------------------------------------------------------

function slug(name: string): string {
  const s = name.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 56);
  return /^[a-z]/.test(s) ? s : `task_${s}`.replace(/_+$/, "");
}

function TaskDialog({ initial, d, onClose }: { initial: RecipeSpec; d: SchedulesView; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const has = useFeatures();
  const isNew = !initial.id;
  const teams = useQuery({ queryKey: ["teams"], queryFn: api.teams });
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.agents, enabled: has("standing_agents") });
  const procs = useQuery({ queryKey: ["processes"], queryFn: api.processes });
  const pipelines = useQuery({ queryKey: ["harnesses"], queryFn: api.harnesses });
  const pipelineList = (pipelines.data ?? []).filter((h) => h.kind === "pipeline");
  const factory = useQuery({ queryKey: ["factory-info"], queryFn: api.factory });
  const [r, setR] = useState<RecipeSpec>(() => toSpec({ ...BLANK, ...initial }));
  const [touched, setTouched] = useState(false);
  const workspaces = factory.data?.workspaces ?? [];
  const known = ["", ...workspaces.map((w) => w.abs_path)];
  const [customWs, setCustomWs] = useState(() => Boolean(initial.workspace) && !known.includes(initial.workspace));
  const who = r.harness_id ? `pipeline:${r.harness_id}` : r.agent_id ? `agent:${r.agent_id}` : `team:${r.team_id ?? "solo"}`;
  const setWho = (v: string) => setR(
    v.startsWith("pipeline:") ? { ...r, harness_id: v.slice(9), agent_id: null, team_id: null, process_id: null }
      : v.startsWith("agent:") ? { ...r, harness_id: null, agent_id: v.slice(6), team_id: null }
        : { ...r, harness_id: null, agent_id: null, team_id: v.slice(5) });
  const isPipeline = Boolean(r.harness_id);
  // A pipeline runs without a task (it has its own inputs), so it can always be scheduled.
  const hasTask = Boolean(r.task.trim()) || isPipeline;
  const schedule = hasTask ? (r.schedule ?? "") : "";
  const nameError = touched && !r.name.trim() ? "Give it a name" : null;
  const cronError = schedule.trim() ? cronProblem(schedule) : null;
  const id = isNew ? (() => {
    const base = slug(r.name || "task");
    let n = 2;
    let cand = base;
    while (d.recipes.some((x) => x.id === cand)) cand = `${base}_${n++}`;
    return cand;
  })() : initial.id;
  const save = useMutation({
    mutationFn: () => api.saveRecipe(id, toSpec({ ...r, id, name: r.name.trim(), schedule })),
    onSuccess: (saved) => {
      toast(isNew ? `Saved “${saved.name}”` : `Saved changes to “${saved.name}”`, "pass");
      qc.invalidateQueries({ queryKey: ["insight-schedules"] });
      qc.invalidateQueries({ queryKey: ["recipes"] });
      qc.invalidateQueries({ queryKey: ["home"] });
      onClose();
    },
    onError: (e) => toast(`Not saved: ${(e as Error).message}`, "fail"),
  });
  const submit = () => {
    setTouched(true);
    if (!r.name.trim() || cronError) return;
    save.mutate();
  };
  return (
    <Dialog open onClose={onClose} width={680} title={isNew ? "New saved task" : `Edit “${initial.name}”`}
      description="Who does the work, how, where and what: saved so it runs in one click or on a schedule."
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={save.isPending} onClick={submit}>{isNew ? "Create saved task" : "Save changes"}</Button></>}>
      <form onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <div className="grid grid-cols-[72px_1fr] gap-x-3">
          <Field label="Icon" htmlFor="t-icon"><Input id="t-icon" value={r.icon ?? ""} maxLength={4} onChange={(e) => setR({ ...r, icon: e.target.value || null })} placeholder="🗓️" /></Field>
          <Field label="Name" htmlFor="t-name" error={nameError}><Input id="t-name" value={r.name} autoFocus onChange={(e) => setR({ ...r, name: e.target.value })} placeholder="Nightly dependency check" /></Field>
        </div>
        <Field label="Description" htmlFor="t-desc" hint="Optional: a line to recognise it by.">
          <Input id="t-desc" value={r.description} onChange={(e) => setR({ ...r, description: e.target.value })} />
        </Field>
        <div className="grid grid-cols-1 gap-x-3 sm:grid-cols-2">
          <Field label="Who does it" htmlFor="t-who">
            <Select id="t-who" value={who} onChange={(e) => setWho(e.target.value)}>
              <optgroup label="Teams">{(teams.data ?? []).map((t) => <option key={t.id} value={`team:${t.id}`}>{t.name}{t.id === "solo" ? " (one agent, no team)" : ""}</option>)}</optgroup>
              {(agents.data?.length ?? 0) > 0 && <optgroup label="Standing agents">{agents.data!.map((a) => <option key={a.id} value={`agent:${a.id}`}>{a.label || a.id}</option>)}</optgroup>}
              {pipelineList.length > 0 && <optgroup label="Pipelines (their own agents)">{pipelineList.map((h) => <option key={h.id} value={`pipeline:${h.id}`}>{h.name}</option>)}</optgroup>}
              {!teams.data?.some((t) => `team:${t.id}` === who) && !agents.data?.some((a) => `agent:${a.id}` === who) && !pipelineList.some((h) => `pipeline:${h.id}` === who) && <option value={who}>{who.split(":")[1]} (missing)</option>}
            </Select>
          </Field>
          {isPipeline ? (
            <Field label="Workflow"><div className="flex h-9 items-center text-[13px] text-ink-2">The pipeline's own steps</div></Field>
          ) : (
            <Field label="Workflow" htmlFor="t-wf">
              <Select id="t-wf" value={r.process_id ?? ""} onChange={(e) => setR({ ...r, process_id: e.target.value || null })}>
                <option value="">None: the lead decides how</option>
                {(procs.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </Select>
            </Field>
          )}
        </div>
        <Field label="Where" htmlFor="t-ws" hint={customWs ? "A folder on this machine." : undefined}>
          <div className="flex flex-col gap-2">
            <Select id="t-ws" value={customWs ? "__other" : r.workspace} onChange={(e) => {
              if (e.target.value === "__other") { setCustomWs(true); return; }
              setCustomWs(false);
              setR({ ...r, workspace: e.target.value });
            }}>
              <option value="">{workspaces.length > 1 ? "The whole project (default)" : "The project (default)"}</option>
              {workspaces.map((w) => <option key={w.id} value={w.abs_path}>{w.id}{w.description ? `: ${w.description}` : ""}</option>)}
              <option value="__other">Another folder…</option>
            </Select>
            {customWs && <Input mono aria-label="Folder" value={r.workspace} onChange={(e) => setR({ ...r, workspace: e.target.value })} placeholder="C:\path\to\folder" />}
          </div>
        </Field>
        <Field label="What to do" htmlFor="t-task" hint={isPipeline ? "Optional for a pipeline: passed as its task when it takes one." : hasTask ? "Runs with exactly this task each time." : "Leave empty to be asked each time you start it. A scheduled task needs it."}>
          <Textarea id="t-task" rows={4} value={r.task} onChange={(e) => setR({ ...r, task: e.target.value })} placeholder="Check the dependencies for known vulnerabilities and open a summary." />
        </Field>
        {!hasTask && !isPipeline && (
          <Field label="What to ask when started" htmlFor="t-prompt">
            <Input id="t-prompt" value={r.task_prompt} onChange={(e) => setR({ ...r, task_prompt: e.target.value })} placeholder="Which issue? Paste the link or describe it." />
          </Field>
        )}
        <SchedulePicker key={hasTask ? "on" : "off"} value={schedule} disabled={!hasTask} timezone={d.timezone} onChange={(v) => setR({ ...r, schedule: v })} />
        {hasTask && schedule.trim() && (
          <div className="mb-4 rounded-[var(--radius-md)] border border-rule bg-sunk px-4 pt-3">
            <div className="grid grid-cols-1 gap-x-4 sm:grid-cols-2">
              <Field label="If its previous run is still going" htmlFor="t-overlap">
                <Select id="t-overlap" value={r.on_overlap ?? "skip"} onChange={(e) => setR({ ...r, on_overlap: e.target.value as RecipeSpec["on_overlap"] })}>
                  <option value="skip">Skip this time</option>
                  <option value="queue">Start when that one ends</option>
                  <option value="run">Run both at once</option>
                </Select>
              </Field>
              <Field label="If the factory was not running then" htmlFor="t-missed">
                <Select id="t-missed" value={r.on_missed ?? "run_late"} onChange={(e) => setR({ ...r, on_missed: e.target.value as RecipeSpec["on_missed"] })}>
                  <option value="run_late">Run it late (up to 6 hours)</option>
                  <option value="skip">Skip it</option>
                </Select>
              </Field>
            </div>
            <div className="mb-3">
              <Switch checked={r.schedule_enabled !== false} onChange={(v) => setR({ ...r, schedule_enabled: v })} label="Schedule on" description="Switch off to pause it without losing the schedule." />
            </div>
          </div>
        )}
        <Field label="When it finishes" htmlFor="t-deliver" hint={r.deliver === "slack" ? "Slack must be connected in the factory's settings." : undefined}>
          <Select id="t-deliver" value={r.deliver ?? "none"} onChange={(e) => setR({ ...r, deliver: e.target.value as RecipeSpec["deliver"] })}>
            <option value="none">Keep the result in Work and the Inbox</option>
            <option value="slack">Also post the final note to Slack</option>
          </Select>
        </Field>
        {!isNew && hasTask && (
          <Callout tone="neutral" title="Start it from a script">
            <code className="mt-1 block overflow-x-auto whitespace-pre font-mono text-[11.5px] text-ink">{`curl -X POST ${location.origin}/api/recipes/${initial.id}/run -H "Content-Type: application/json" -d "{}"`}</code>
          </Callout>
        )}
        <button type="submit" className="hidden" aria-hidden tabIndex={-1} />
      </form>
    </Dialog>
  );
}

// ---------------------------------------------------------------------------
// History
// ---------------------------------------------------------------------------

function History({ d }: { d: SchedulesView }) {
  const names = Object.fromEntries(d.recipes.map((r) => [r.id, r.name]));
  return (
    <Section title="Runs of saved tasks" description="The latest runs started from a saved task, on a schedule or by hand.">
      <DataTable<ScheduledRun>
        caption="Runs of saved tasks"
        rows={d.history.slice(0, 25)}
        rowKey={(h) => h.run_id}
        empty="No saved task has run yet."
        columns={[
          { key: "when", label: "Started", render: (h) => <span className="whitespace-nowrap text-ink-2" title={h.created_at ?? ""}>{inTz(h.created_at, d.timezone, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</span> },
          { key: "task", label: "Saved task", render: (h) => <span className="text-ink">{names[h.recipe] ?? `${h.recipe} (deleted)`}</span> },
          { key: "how", label: "How", render: (h) => <span className="text-ink-2">{h.trigger === "schedule" ? "On schedule" : "By hand"}</span> },
          { key: "status", label: "Outcome", render: (h) => <Link to={`/work/${h.run_id}`} className="hover:underline"><Status status={h.status} /></Link> },
          { key: "took", label: "Took", align: "right", render: (h) => (h.duration_s ? duration(h.duration_s) : "–") },
          { key: "spend", label: "Spend", align: "right", render: (h) => spendUnit({ usd: h.cost_usd, premium_requests: h.premium_requests, input_tokens: h.tokens }) },
        ]}
      />
    </Section>
  );
}
