// One-click runs of a saved configuration: who, which process (or none),
// where, and what to ask. A recipe with a fixed task runs on click; one
// without asks for the task first.

import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Pencil, Pin, Play, Plus, Trash2 } from "lucide-react";
import { api, type RecipeSpec } from "../lib/api";
import { Field, Prose, slug } from "../components/ui";
import { AssistButton, AssistPanel, useAssistOpen } from "../components/AssistPanel";

const BLANK: RecipeSpec = { id: "", name: "", description: "", icon: "⚡", team_id: "solo", agent_id: null, process_id: null, workspace: "", task: "", task_prompt: "", docs_path: "", inputs: {}, pinned: false, schedule: "", schedule_enabled: true, on_overlap: "skip", on_missed: "run_late", deliver: "none" };

export default function RecipesPage() {
  const qc = useQueryClient();
  const nav = useNavigate();
  const recipes = useQuery({ queryKey: ["recipes"], queryFn: api.recipes });
  const [editing, setEditing] = useState<RecipeSpec | null>(null);
  const [asking, setAsking] = useState<RecipeSpec | null>(null);
  const [task, setTask] = useState("");
  const run = useMutation({
    mutationFn: ({ r, t }: { r: RecipeSpec; t?: string }) => api.runRecipe(r.id, { task: t ?? null }),
    onSuccess: (d) => nav(`/runs/${d.state.run_id}`),
  });
  const del = useMutation({ mutationFn: (id: string) => api.deleteRecipe(id), onSuccess: () => qc.invalidateQueries({ queryKey: ["recipes"] }) });
  const pin = useMutation({ mutationFn: (r: RecipeSpec) => api.saveRecipe(r.id, { ...r, pinned: !r.pinned }), onSuccess: () => qc.invalidateQueries({ queryKey: ["recipes"] }) });

  const click = (r: RecipeSpec) => {
    if (r.task.trim()) run.mutate({ r });
    else { setAsking(r); setTask(""); }
  };

  return (
    <div className="mx-auto h-full max-w-6xl overflow-auto px-6 py-6">
      <div className="mb-5 flex items-end justify-between">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight">Recipes</h1>
          <p className="text-ink-2">Runs you do often, saved as one click: who, which process (or none), where, and what to ask. Save one from any launch form too.</p>
        </div>
        <button className="btn btn-primary" onClick={() => setEditing({ ...BLANK })}><Plus size={14} /> New recipe</button>
      </div>
      {run.isError && <div className="mb-3 whitespace-pre-wrap text-err">{(run.error as Error).message}</div>}

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
        {recipes.data?.map((r) => (
          <div key={r.id} className={clsx("panel flex flex-col p-4", !r.ready && "opacity-60")} style={{ borderTop: `3px solid ${r.color ?? "var(--color-accent)"}` }}>
            <div className="flex items-start gap-3">
              <div className="text-[24px] leading-none">{r.icon ?? "⚡"}</div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2"><span className="truncate text-[15px] font-semibold">{r.name}</span>{r.pinned && <Pin size={11} className="text-accent" />}</div>
                <p className="mt-1 line-clamp-2 text-[12px] text-ink-2">{r.description || "—"}</p>
              </div>
            </div>
            <div className="mt-3 space-y-0.5 text-[11.5px] text-ink-3">
              <div>{r.who_icon ?? ""} {r.who_name}{r.process_name ? <span> · {r.process_name}</span> : <span> · lead decides</span>}</div>
              <div className="mono truncate">{r.workspace || "(agent's home / asked)"}</div>
              <div className="truncate">{r.task ? `task: ${r.task.split("\n")[0]}` : `asks: ${r.task_prompt || "what do you want done?"}`}</div>
              {(r.schedule || r.deliver === "slack") && <div className="truncate">{r.schedule ? `${r.schedule_enabled === false ? "paused · " : ""}${r.schedule_text ?? r.schedule}${r.next_fire && r.schedule_enabled !== false ? ` · next ${new Date(r.next_fire).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })}` : ""}` : ""}{r.deliver === "slack" ? `${r.schedule ? " · " : ""}→ Slack` : ""}</div>}
            </div>
            <div className="mt-3 flex items-center gap-2">
              <button className="btn btn-primary" disabled={!r.ready || run.isPending} onClick={() => click(r)}><Play size={13} /> {r.task ? "Run" : "Run…"}</button>
              <button className="btn" onClick={() => setEditing(r)}><Pencil size={12} /></button>
              <button className="btn" title={r.pinned ? "unpin" : "pin to top"} onClick={() => pin.mutate(r)}><Pin size={12} /></button>
              <button className="btn btn-danger ml-auto" onClick={() => confirm(`Delete recipe ${r.name}?`) && del.mutate(r.id)}><Trash2 size={12} /></button>
              <span className="text-[11px] text-ink-3">{r.runs ?? 0} runs</span>
            </div>
          </div>
        ))}
        {recipes.data?.length === 0 && <div className="text-ink-3">No recipes yet.</div>}
      </div>

      {asking && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-6" onClick={() => setAsking(null)}>
          <form className="panel w-[560px] max-w-full p-5" onClick={(e) => e.stopPropagation()} onSubmit={(e) => { e.preventDefault(); run.mutate({ r: asking, t: task }); setAsking(null); }}>
            <div className="mb-1 text-[15px] font-semibold">{asking.icon} {asking.name}</div>
            <div className="mb-3 text-[12px] text-ink-3">{asking.who_name}{asking.process_name ? ` · ${asking.process_name}` : ""}{asking.workspace ? ` · ${asking.workspace}` : ""}</div>
            <Field label={asking.task_prompt || "what do you want done?"}><Prose rows={6} value={task} onChange={setTask} /></Field>
            <div className="flex justify-end gap-2"><button type="button" className="btn" onClick={() => setAsking(null)}>Cancel</button><button type="submit" className="btn btn-primary" disabled={!task.trim()}><Play size={13} /> Run</button></div>
          </form>
        </div>
      )}

      {editing && <RecipeDialog initial={editing} onClose={() => setEditing(null)} onSaved={(saved) => {
        setEditing(null);
        // Show it at once: a refetch alone can lose to a slower load still in flight.
        qc.setQueryData<RecipeSpec[]>(["recipes"], (old) => (old ? [...old.filter((x) => x.id !== saved.id), saved] : [saved]));
        qc.invalidateQueries({ queryKey: ["recipes"] });
      }} />}
    </div>
  );
}

export function RecipeDialog({ initial, onClose, onSaved }: { initial: RecipeSpec; onClose: () => void; onSaved: (saved: RecipeSpec) => void }) {
  const teams = useQuery({ queryKey: ["teams"], queryFn: api.teams });
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.agents });
  const procs = useQuery({ queryKey: ["processes"], queryFn: api.processes });
  const [r, setR] = useState<RecipeSpec>({ ...initial, id: initial.id || "" });
  const who = r.agent_id ? `agent:${r.agent_id}` : `team:${r.team_id ?? "solo"}`;
  const setWho = (v: string) => setR(v.startsWith("agent:") ? { ...r, agent_id: v.slice(6), team_id: null } : { ...r, agent_id: null, team_id: v.slice(5) });
  const save = useMutation({ mutationFn: () => api.saveRecipe(r.id, r), onSuccess: (saved) => onSaved(saved) });
  const [assist, setAssist] = useAssistOpen();
  const [applied, setApplied] = useState(0);  // remounts the schedule picker when the assistant changes the schedule
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-6" onClick={onClose}>
      <div className="panel flex max-h-[92vh] max-w-full overflow-hidden" onClick={(e) => e.stopPropagation()}>
      <form className="w-[620px] max-w-full overflow-auto p-5" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        <div className="mb-3 flex items-center justify-between">
          <div className="text-[15px] font-semibold">{initial.id ? "Edit recipe" : "New recipe"}</div>
          <span title={r.id ? "" : "name it first"}><AssistButton open={assist && !!r.id} onClick={() => r.id && setAssist(!assist)} /></span>
        </div>
        <div className="grid grid-cols-[60px_1fr_1fr] gap-x-3">
          <Field label="icon"><input className="input" value={r.icon ?? ""} onChange={(e) => setR({ ...r, icon: e.target.value || null })} /></Field>
          <Field label="name"><input className="input" value={r.name} required onChange={(e) => setR({ ...r, name: e.target.value, id: initial.id || slug(e.target.value) })} /></Field>
          <Field label="id"><input className="input mono" value={r.id} required disabled={!!initial.id} onChange={(e) => setR({ ...r, id: slug(e.target.value) })} /></Field>
        </div>
        <Field label="description"><input className="input" value={r.description} onChange={(e) => setR({ ...r, description: e.target.value })} /></Field>
        <div className="grid grid-cols-2 gap-x-3">
          <Field label="who">
            <select className="select" value={who} onChange={(e) => setWho(e.target.value)}>
              <optgroup label="Teams">{teams.data?.map((t) => <option key={t.id} value={`team:${t.id}`}>{t.icon ?? ""} {t.name}{t.id === "solo" ? " (no team)" : ""}</option>)}</optgroup>
              {(agents.data?.length ?? 0) > 0 && <optgroup label="Standing agents">{agents.data?.map((a) => <option key={a.id} value={`agent:${a.id}`}>{a.icon ?? ""} {a.label || a.id}</option>)}</optgroup>}
            </select>
          </Field>
          <Field label="process"><select className="select" value={r.process_id ?? ""} onChange={(e) => setR({ ...r, process_id: e.target.value || null })}><option value="">none — the lead decides</option>{procs.data?.map((p) => <option key={p.id} value={p.id}>{p.icon ?? ""} {p.name}</option>)}</select></Field>
        </div>
        <div className="grid grid-cols-2 gap-x-3">
          <Field label="workspace" hint="empty = the agent's home (standing agents) or asked at run time"><input className="input mono" value={r.workspace} onChange={(e) => setR({ ...r, workspace: e.target.value })} /></Field>
          <Field label="reference material (optional)"><input className="input mono" value={r.docs_path} onChange={(e) => setR({ ...r, docs_path: e.target.value })} /></Field>
        </div>
        <Field label="fixed task (leave empty to be asked on each run)"><Prose rows={4} value={r.task} onChange={(v) => setR({ ...r, task: v })} /></Field>
        {!r.task.trim() && <Field label="what to ask for when run"><input className="input" value={r.task_prompt} onChange={(e) => setR({ ...r, task_prompt: e.target.value })} placeholder="e.g. Which feature? Paste the spec." /></Field>}
        <SchedulePicker key={applied} value={r.schedule ?? ""} disabled={!r.task.trim()} onChange={(v) => setR({ ...r, schedule: v })} />
        {r.schedule?.trim() && r.task.trim() && (
          <div className="grid grid-cols-[auto_1fr_1fr] items-end gap-x-3">
            <label className="mb-4 flex items-center gap-2 text-[12.5px]"><input type="checkbox" checked={r.schedule_enabled !== false} onChange={(e) => setR({ ...r, schedule_enabled: e.target.checked })} /> on</label>
            <Field label="if the previous run is still going"><select className="select" value={r.on_overlap ?? "skip"} onChange={(e) => setR({ ...r, on_overlap: e.target.value as RecipeSpec["on_overlap"] })}><option value="skip">skip this one</option><option value="queue">run it when that one ends</option><option value="run">run both</option></select></Field>
            <Field label="if the server was down at the time"><select className="select" value={r.on_missed ?? "run_late"} onChange={(e) => setR({ ...r, on_missed: e.target.value as RecipeSpec["on_missed"] })}><option value="run_late">run it late (within 6 h)</option><option value="skip">skip it</option></select></Field>
          </div>
        )}
        <Field label="deliver the final note" hint="Slack needs the webhook in Settings"><select className="select" value={r.deliver ?? "none"} onChange={(e) => setR({ ...r, deliver: e.target.value as RecipeSpec["deliver"] })}><option value="none">nowhere — read it in Runs and the Inbox</option><option value="slack">to Slack</option></select></Field>
        {initial.id && (
          <Field label="run it from a script or another tool" hint={r.task.trim() ? "uses the fixed task" : "send the task in the body"}>
            <code className="mono block overflow-x-auto whitespace-pre rounded bg-panel-2 p-2 text-[11px]">{`curl -X POST ${location.origin}/api/recipes/${initial.id}/run -H "Content-Type: application/json" -d '${r.task.trim() ? "{}" : '{"task": "..."}'}'`}</code>
          </Field>
        )}
        {save.isError && <div className="mb-2 text-err">{(save.error as Error).message}</div>}
        <div className="flex justify-end gap-2"><button type="button" className="btn" onClick={onClose}>Cancel</button><button type="submit" className="btn btn-primary" disabled={save.isPending || !r.id || !r.name}>Save</button></div>
      </form>
      {assist && r.id && <AssistPanel key={r.id} kind="recipe" id={r.id} current={r} onApply={(d) => { setR({ ...r, ...(d as Partial<RecipeSpec>), id: r.id }); setApplied((n) => n + 1); }} onClose={() => setAssist(false)} />}
      </div>
    </div>
  );
}

// A schedule picker for the common shapes; anything else stays editable as raw cron.
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
type Mode = "none" | "daily" | "weekdays" | "weekly" | "monthly" | "custom";

function parseCron(expr: string): { mode: Mode; time: string; day: number; date: number } {
  const base = { time: "09:00", day: 1, date: 1 };
  const e = expr.trim();
  if (!e) return { mode: "none", ...base };
  const parts = e.split(/\s+/);
  if (parts.length !== 5) return { mode: "custom", ...base };
  const [m, h, dom, mon, dow] = parts;
  if (!/^\d+$/.test(m) || !/^\d+$/.test(h) || mon !== "*") return { mode: "custom", ...base };
  const time = `${h.padStart(2, "0")}:${m.padStart(2, "0")}`;
  if (dom === "*" && dow === "*") return { mode: "daily", ...base, time };
  if (dom === "*" && dow === "1-5") return { mode: "weekdays", ...base, time };
  if (dom === "*" && /^[0-7]$/.test(dow)) return { mode: "weekly", ...base, time, day: Number(dow) % 7 };
  if (/^\d+$/.test(dom) && dow === "*") return { mode: "monthly", ...base, time, date: Number(dom) };
  return { mode: "custom", ...base };
}

function buildCron(mode: Mode, time: string, day: number, date: number): string {
  const [h, m] = (time || "09:00").split(":").map((x) => String(Number(x)));
  switch (mode) {
    case "daily": return `${m} ${h} * * *`;
    case "weekdays": return `${m} ${h} * * 1-5`;
    case "weekly": return `${m} ${h} * * ${day}`;
    case "monthly": return `${m} ${h} ${date} * *`;
    default: return "";
  }
}

function SchedulePicker({ value, disabled, onChange }: { value: string; disabled: boolean; onChange: (v: string) => void }) {
  const parsed = parseCron(value);
  const [mode, setMode] = useState<Mode>(parsed.mode);
  const set = (next: Partial<{ mode: Mode; time: string; day: number; date: number }>) => {
    const v = { ...parsed, mode, ...next };
    if (next.mode) setMode(next.mode);
    if (v.mode !== "custom") onChange(buildCron(v.mode, v.time, v.day, v.date));
  };
  return (
    <Field label="schedule (studio timezone)" hint={disabled ? "needs a fixed task above" : mode === "custom" ? "cron: minute hour day-of-month month day-of-week, e.g. 0 7 * * 1-5" : undefined}>
      <div className="flex items-center gap-2">
        <select className="select w-auto" value={mode} disabled={disabled} onChange={(e) => set({ mode: e.target.value as Mode })}>
          <option value="none">not scheduled</option>
          <option value="daily">every day</option>
          <option value="weekdays">every weekday</option>
          <option value="weekly">every week on…</option>
          <option value="monthly">every month on the…</option>
          <option value="custom">custom (cron)</option>
        </select>
        {mode === "weekly" && <select className="select w-auto" value={parsed.day} disabled={disabled} onChange={(e) => set({ day: Number(e.target.value) })}>{DAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}</select>}
        {mode === "monthly" && <select className="select w-auto" value={parsed.date} disabled={disabled} onChange={(e) => set({ date: Number(e.target.value) })}>{Array.from({ length: 28 }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}{n === 1 ? "st" : n === 2 ? "nd" : n === 3 ? "rd" : "th"}</option>)}</select>}
        {mode !== "none" && mode !== "custom" && <><span className="text-ink-3">at</span><input type="time" className="input w-auto" value={parsed.mode === mode ? parsed.time : "09:00"} disabled={disabled} onChange={(e) => set({ time: e.target.value })} /></>}
        {mode === "custom" && <input className="input mono flex-1" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} placeholder="0 7 * * 1-5" />}
      </div>
    </Field>
  );
}
