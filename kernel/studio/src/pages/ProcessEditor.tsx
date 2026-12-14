import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowDown, ArrowLeft, ArrowUp, Check, Eye, Play, Plus, Save, Trash2 } from "lucide-react";
import { api, type ProcessSpec, type Step } from "../lib/api";
import { Field, Lines, Problems, Prose, slug } from "../components/ui";
import { AssistButton, AssistPanel, useAssistOpen } from "../components/AssistPanel";

type Section = "steps" | "rules" | "settings" | "preview";

export default function ProcessEditor() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["process", id], queryFn: () => api.process(id) });
  const teams = useQuery({ queryKey: ["teams"], queryFn: api.teams });
  const [p, setP] = useState<ProcessSpec | null>(null);
  const [dirty, setDirty] = useState(false);
  const [section, setSection] = useState<Section>("steps");
  const [assist, setAssist] = useAssistOpen();
  useEffect(() => { if (q.data && !dirty) setP(q.data); }, [q.data, dirty]);
  const update = (patch: Partial<ProcessSpec>) => { setP((x) => (x ? { ...x, ...patch } : x)); setDirty(true); };
  const save = useMutation({ mutationFn: () => api.saveProcess(id, p!), onSuccess: (s) => { setDirty(false); setP(s); qc.invalidateQueries({ queryKey: ["processes"] }); qc.invalidateQueries({ queryKey: ["process", id] }); } });
  const del = useMutation({ mutationFn: () => api.deleteProcess(id), onSuccess: () => { qc.invalidateQueries({ queryKey: ["processes"] }); nav("/processes"); } });
  const preview = useQuery({ queryKey: ["compose", p?.default_team, id, dirty ? "d" : "s"], queryFn: () => api.compose({ team_id: p!.default_team! }, id), enabled: !!p?.default_team && !dirty && section === "preview" });

  if (!p) return <div className="p-6 text-ink-3">{q.isError ? (q.error as Error).message : "Loading…"}</div>;
  const team = teams.data?.find((t) => t.id === p.default_team);
  // Suggestions only: every role label across every team. A step names a KIND of person, not a role id.
  const suggestions = Array.from(new Set((teams.data ?? []).flatMap((t) => t.roles.filter((r) => r.id !== "lead" && !r.ref).map((r) => (r.label || r.id).toLowerCase())))).sort();
  const setStep = (i: number, patch: Partial<Step>) => update({ steps: p.steps.map((s, j) => (j === i ? { ...s, ...patch } : s)) });
  const move = (i: number, d: -1 | 1) => { const j = i + d; if (j < 0 || j >= p.steps.length) return; const n = p.steps.slice(); [n[i], n[j]] = [n[j], n[i]]; update({ steps: n }); };
  const add = () => { const title = `Step ${p.steps.length + 1}`; let sid = slug(title); while (p.steps.some((s) => s.id === sid)) sid += "_"; update({ steps: [...p.steps, { id: sid, title, instructions: "", assign: "", done_when: "" }] }); };
  const problems = p.problems ?? [];

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-11 shrink-0 items-center gap-3 border-b border-line px-3">
        <Link to="/processes" className="text-ink-3 hover:text-ink"><ArrowLeft size={15} /></Link>
        <input className="w-12 bg-transparent text-[18px] outline-none" value={p.icon ?? ""} placeholder="📋" onChange={(e) => update({ icon: e.target.value || null })} />
        <input className="shrink-0 bg-transparent text-[14px] font-semibold outline-none" size={Math.max(8, p.name.length + 1)} value={p.name} onChange={(e) => update({ name: e.target.value })} />
        <span className="mono min-w-0 truncate text-[11px] text-ink-3" title={p.id}>process · {p.id}</span>
        <div className="tabs ml-4" role="tablist">
          {([["steps", `Steps · ${p.steps.length}`], ["rules", "Rules"], ["settings", "Settings"], ["preview", "What the lead is told"]] as [Section, string][]).map(([k, l]) => (
            <div key={k} role="tab" aria-selected={section === k} className={clsx("tab", section === k && "active")} onClick={() => setSection(k)}>{k === "preview" ? <span className="flex items-center gap-1"><Eye size={12} /> {l}</span> : l}</div>
          ))}
        </div>
        <div className="ml-auto flex items-center gap-2">
          {problems.length ? <span className="text-[11.5px] text-warn">{problems.length} problem{problems.length > 1 ? "s" : ""}</span> : <span className="flex items-center gap-1 text-[11.5px] text-ok"><Check size={13} /> ready</span>}
          <AssistButton open={assist} onClick={() => setAssist(!assist)} />
          <button className="btn" onClick={() => save.mutate()} disabled={!dirty || save.isPending}><Save size={13} /> {dirty ? "Save" : "Saved"}</button>
          <button className="btn btn-primary" disabled={dirty || problems.length > 0} onClick={() => nav(`/launch?team=${p.default_team ?? "solo"}&process=${id}`)}><Play size={13} /> Run</button>
          <button className="btn btn-danger" onClick={() => confirm(`Delete process ${p.name}? Runs are kept.`) && del.mutate()}><Trash2 size={13} /></button>
        </div>
      </div>

      <div className="flex min-h-0 flex-1">
      <div className="min-h-0 min-w-0 flex-1 overflow-auto p-5">
        {section === "steps" && (
          <div className="max-w-3xl">
            <Problems problems={problems} />
            <div className="mb-4 flex items-start justify-between gap-4">
              <p className="text-ink-2">In order, in plain language. A process belongs to no team: say what <em>kind</em> of person should do each step's core work and the lead maps it onto whichever team runs it — or improvises when nobody fits.{p.memory === "fresh" ? " Each step gets a fresh session and reads the handoff notes of the steps before it." : " The lead runs the steps as one conversation; the engine hands it the next step when the previous one is done."}</p>
              <button className="btn btn-primary shrink-0" onClick={add}><Plus size={13} /> Add step</button>
            </div>
            {p.steps.map((s, i) => (
              <div key={s.id} className="panel mb-3 p-4">
                <div className="mb-2 flex items-center gap-2">
                  <span className="mono text-ink-3">{i + 1}.</span>
                  <input className="flex-1 bg-transparent text-[14px] font-semibold outline-none" value={s.title} placeholder="Step title" onChange={(e) => setStep(i, { title: e.target.value })} onBlur={() => { if (!s.instructions && /^step_\d+_*$/.test(s.id)) setStep(i, { id: slug(s.title) }); }} />
                  <input className="input w-56" list="assign-suggestions" value={s.assign ?? ""} placeholder="core work by… (e.g. test designer)" title="Who should do this step's core work — a kind of person, not a role id. Empty = the lead." onChange={(e) => setStep(i, { assign: e.target.value })} />
                  <button className="btn" onClick={() => move(i, -1)}><ArrowUp size={12} /></button>
                  <button className="btn" onClick={() => move(i, 1)}><ArrowDown size={12} /></button>
                  <button className="btn btn-danger" onClick={() => update({ steps: p.steps.filter((_, j) => j !== i) })}><Trash2 size={12} /></button>
                </div>
                <Prose rows={4} value={s.instructions ?? ""} onChange={(v) => setStep(i, { instructions: v })} placeholder="What happens in this step: whom to bring in, what to produce, what to watch for." />
                <div className="mt-2 grid grid-cols-[1fr_120px] gap-2">
                  <input className="input" placeholder="Done when… (how the owner knows the step is finished)" value={s.done_when ?? ""} onChange={(e) => setStep(i, { done_when: e.target.value })} />
                  <input className="input mono" type="number" placeholder="timeout s" value={s.timeout_s ?? ""} onChange={(e) => setStep(i, { timeout_s: e.target.value ? Number(e.target.value) : null })} />
                </div>
                <FlowRow s={s} onChange={(patch) => setStep(i, patch)} />
              </div>
            ))}
            {p.steps.length === 0 && <div className="panel p-6 text-center text-ink-3">No steps yet. A team paired with this process would just be left to decide for itself.</div>}
            <datalist id="assign-suggestions">{suggestions.map((x) => <option key={x} value={x} />)}</datalist>
            {p.steps.some((s) => s.assign) && p.fit && !dirty && (
              <div className="panel mt-4 p-3 text-[12px]">
                <div className="mb-2 text-[10.5px] uppercase tracking-wider text-ink-3">who would do the work, per team</div>
                <table className="w-full">
                  <thead><tr className="text-left text-ink-3"><th className="pb-1 font-normal">step</th>{Object.keys(p.fit).map((tid) => <th key={tid} className="pb-1 font-normal">{teams.data?.find((t) => t.id === tid)?.name ?? tid}</th>)}</tr></thead>
                  <tbody>
                    {p.steps.map((s, i) => (
                      <tr key={s.id} className="border-t border-line">
                        <td className="py-1">{s.title}<span className="text-ink-3"> — {s.assign || "lead"}</span></td>
                        {Object.entries(p.fit!).map(([tid, arr]) => <td key={tid} className={clsx("mono py-1", arr[i] ? "text-ok" : "text-ink-3")}>{s.assign ? (arr[i] ?? "lead improvises") : "lead"}</td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {section === "rules" && (
          <div className="max-w-3xl">
            <Field label="rules of this process — added to the team's own rules (one per line)"><Lines rows={8} value={p.rules} onChange={(v) => update({ rules: v })} placeholder={"The tests are the specification; nobody edits them to make code pass."} /></Field>
            <Field label="how the lead proves the work is done at the end of the process"><Prose rows={3} value={p.verification} onChange={(v) => update({ verification: v })} placeholder="Rebuild from clean, run the full suite, exercise the main flows yourself." /></Field>
          </div>
        )}

        {section === "settings" && (
          <div className="max-w-2xl">
            <Field label="description"><Prose rows={3} value={p.description} onChange={(v) => update({ description: v })} /></Field>
            <Field label="default team" hint="Which team is preselected at launch. Any team can run this process.">
              <select className="select" value={p.default_team ?? ""} onChange={(e) => update({ default_team: e.target.value || null })}>
                <option value="">— none (Solo Lead at launch) —</option>
                {teams.data?.map((t) => <option key={t.id} value={t.id}>{t.icon ?? ""} {t.name}</option>)}
              </select>
            </Field>
            <Field label="the lead's memory across the steps" hint="Either way the engine runs the steps in order and sits between them (judges, loops, notes, resume).">
              <select className="select" value={p.memory ?? "conversation"} onChange={(e) => update({ memory: e.target.value as ProcessSpec["memory"] })}>
                <option value="conversation">one conversation — the lead (and each sub-team lead) keeps its session across the steps</option>
                <option value="fresh">fresh session per step — each step starts clean and reads the handoff notes</option>
              </select>
              <p className="mt-1 text-[11px] text-ink-3">{p.memory === "fresh" ? "Long runs stay sharp and every step is independent." : "The lead remembers what it saw and decided earlier; the engine gives it the next step as the next message. Continuing a finished run resumes the same conversation. If the session can no longer be continued (context full, provider changed) that step starts fresh from the notes."}</p>
            </Field>
            <div className="grid grid-cols-2 gap-x-3">
              <Field label="colour"><input className="input mono" value={p.color ?? ""} onChange={(e) => update({ color: e.target.value || null })} /></Field>
              <Field label="tags"><input className="input mono" value={p.tags.join(", ")} onChange={(e) => update({ tags: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) })} /></Field>
            </div>
          </div>
        )}

        {section === "preview" && (
          <div className="max-w-4xl">
            {dirty ? <div className="text-ink-3">Save to preview.</div> : !p.default_team ? <div className="text-ink-3">Set a default team in Settings to preview.</div> : preview.isLoading ? <div className="text-ink-3">Composing…</div> : preview.data ? (
              <>
                <Problems problems={preview.data.problems} />
                <p className="mb-3 text-[12.5px] text-ink-2">Exactly what each session's owner will read, composed from <b>{team?.name}</b> and this process — the roster, the communication rules, the step, the ground rules. This is the whole "plumbing"; there is nothing else.</p>
                {preview.data.spec?.phases.map((ph, i) => (
                  <details key={ph.id} className="panel mb-2" open={i === 0}>
                    <summary className="cursor-pointer px-4 py-2 text-[13px]"><span className="mono text-ink-3">session {i + 1}</span> · <b>{ph.label ?? ph.id}</b> · owner {ph.agent}</summary>
                    <pre className="code m-3" style={{ maxHeight: "50vh" }}>{ph.context?.extra}</pre>
                  </details>
                ))}
              </>
            ) : <div className="text-err">{(preview.error as Error)?.message}</div>}
          </div>
        )}
      </div>
      {assist && <AssistPanel kind="process" id={id} current={p} onApply={(d) => update(d as Partial<ProcessSpec>)} onClose={() => setAssist(false)} />}
      </div>
    </div>
  );
}

type FlowKind = "once" | "only_if" | "for_each" | "repeat";
function flowOf(s: Step): FlowKind {
  if (s.for_each?.trim()) return "for_each";
  if (s.repeat_until?.trim() || (s.repeat_times ?? 0) > 1) return "repeat";
  if (s.only_if?.trim()) return "only_if";
  return "once";
}

function FlowRow({ s, onChange }: { s: Step; onChange: (p: Partial<Step>) => void }) {
  const kind = flowOf(s);
  const setKind = (k: FlowKind) => {
    const clear: Partial<Step> = { only_if: "", for_each: "", repeat_until: "", repeat_times: 0, for_each_concurrency: 1 };
    if (k === "only_if") onChange({ ...clear, only_if: s.only_if || " " });
    else if (k === "for_each") onChange({ ...clear, for_each: s.for_each || " ", for_each_concurrency: 1 });
    else if (k === "repeat") onChange({ ...clear, repeat_until: s.repeat_until || "", repeat_times: s.repeat_times || 3 });
    else onChange(clear);
  };
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 text-[12px]">
      <span className="text-ink-3">runs</span>
      <select className="select w-40" value={kind} onChange={(e) => setKind(e.target.value as FlowKind)}>
        <option value="once">once</option>
        <option value="only_if">only if…</option>
        <option value="for_each">for each…</option>
        <option value="repeat">repeatedly…</option>
      </select>
      {kind === "only_if" && <input className="input flex-1" value={s.only_if ?? ""} placeholder="e.g. more than 10 issues were found in the review" onChange={(e) => onChange({ only_if: e.target.value })} />}
      {kind === "for_each" && (
        <>
          <input className="input flex-1" value={s.for_each ?? ""} placeholder="e.g. document in the reference material" onChange={(e) => onChange({ for_each: e.target.value })} />
          <span className="text-ink-3">at once</span>
          <input className="input mono w-16" type="number" min={1} max={16} value={s.for_each_concurrency ?? 1} onChange={(e) => onChange({ for_each_concurrency: Number(e.target.value) })} />
        </>
      )}
      {kind === "repeat" && (
        <>
          <span className="text-ink-3">until</span>
          <input className="input flex-1" value={s.repeat_until ?? ""} placeholder="e.g. the reviewer passes the build (empty = a fixed number of times)" onChange={(e) => onChange({ repeat_until: e.target.value })} />
          <span className="text-ink-3">{s.repeat_until?.trim() ? "at most" : "exactly"}</span>
          <input className="input mono w-16" type="number" min={1} max={50} value={s.repeat_times ?? 3} onChange={(e) => onChange({ repeat_times: Number(e.target.value) })} />
          <span className="text-ink-3">times</span>
        </>
      )}
      {kind !== "once" && <span className="w-full text-[10.5px] text-ink-3">{kind === "repeat" && s.repeat_until?.trim() ? "Each round is a fresh session that reads the earlier rounds' notes. The owner can end its note with `VERDICT: done` or `VERDICT: again — why`; otherwise a judge decides from the note." : kind === "repeat" ? "Each round is a fresh session that reads the earlier rounds' notes." : kind === "for_each" ? "A judge enumerates the items from the notes and the workspace; each item runs as its own session." : "A judge decides from the notes so far and the workspace; the step is skipped when false."}</span>}
    </div>
  );
}
