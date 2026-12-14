import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowLeft, ArrowRight, FolderSearch, Lock, Plus, Rocket, Save, Trash2 } from "lucide-react";
import { Field } from "@kernel/components/ui";
import { emptyProfile, mf, type Profile, type Resolution, type Workspace } from "./mf";
import { JobLog } from "./JobLog";

const STEPS = ["Project", "Modules", "Questions", "Coding agents", "Review"] as const;
const SHAPES = ["", "backend", "frontend", "mobile", "library", "cli"];
const CLIS = ["claude", "codex", "copilot", "pi"];

export default function Wizard() {
  const [step, setStep] = useState(0);
  const [p, setP] = useState<Profile>(emptyProfile());
  const [projectDir, setProjectDir] = useState("");
  const [out, setOut] = useState("");
  const [res, setRes] = useState<Resolution | null>(null);
  const [opts, setOpts] = useState({ build_studio: true, check: true, place: true });
  const [jobId, setJobId] = useState<string | null>(null);
  const catalog = useQuery({ queryKey: ["mf-catalog"], queryFn: mf.catalog });
  const set = (patch: Partial<Profile>) => setP((x) => ({ ...x, ...patch }));

  // Resolve on every change (debounced): the module list, implied ones, conflicts, questions.
  useEffect(() => {
    if (!p.name) { setRes(null); return; }
    const t = setTimeout(() => { mf.resolve(p).then(setRes).catch((e) => setRes({ ok: false, error: String(e) })); }, 250);
    return () => clearTimeout(t);
  }, [p]);

  // Pre-tick suggestions once, when they first appear for this project.
  const [suggestedApplied, setSuggestedApplied] = useState("");
  useEffect(() => {
    const key = JSON.stringify(p.workspaces.map((w) => [w.shape, w.stack])) + p.situation;
    if (res?.suggested && key !== suggestedApplied && p.workspaces.length) {
      setSuggestedApplied(key);
      const add = res.suggested.filter((s) => !p.modules.includes(s) && !(res.requested ?? []).includes(s));
      if (add.length) set({ modules: [...p.modules, ...add] });
    }
  }, [res?.suggested]); // eslint-disable-line react-hooks/exhaustive-deps

  const detect = useMutation({
    mutationFn: () => mf.detect(projectDir),
    onSuccess: (d) => {
      set({ name: p.name || (d.name ?? ""), title: p.title || (d.title ?? ""), situation: (d.situation as Profile["situation"]) ?? p.situation, workspaces: (d.workspaces as Workspace[]) ?? [] });
      if (!out) setOut(d.out);
    },
  });
  const save = useMutation({ mutationFn: () => mf.saveProfile(p.name, p) });
  const generate = useMutation({ mutationFn: () => mf.generate(p, out, opts), onSuccess: (j) => setJobId(j.id) });

  const required = useMemo(() => new Set(res?.requested ?? []), [res]);
  const implied = useMemo(() => new Set(res?.implied ?? []), [res]);
  const chosen = new Set(p.modules);
  const toggle = (id: string) => {
    if (chosen.has(id)) set({ modules: p.modules.filter((m) => m !== id) });
    else set({ modules: [...p.modules, id], exclude: p.exclude.filter((x) => x !== id) });
  };
  const ws = (i: number, patch: Partial<Workspace>) => set({ workspaces: p.workspaces.map((w, j) => (j === i ? { ...w, ...patch } : w)) });
  const canNext = step === 0 ? Boolean(p.name && out) : step === 1 ? Boolean(res?.ok) : true;

  return (
    <div className="mx-auto max-w-4xl px-6 py-6">
      <h1 className="text-[20px] font-semibold tracking-tight">New factory</h1>
      <p className="mb-4 text-ink-2">Describe the project, choose what its factory should have, and generate it. The factory is private: it is kept out of the project's git.</p>
      <div className="mb-5 flex gap-1">
        {STEPS.map((s, i) => (
          <button key={s} className={clsx("tab", i === step && "active")} onClick={() => setStep(i)} disabled={i > step && !canNext}>{i + 1}. {s}</button>
        ))}
      </div>

      {step === 0 && (
        <div className="panel p-5">
          <Field label="project folder" hint="The folder that holds the project: one repository, or a parent folder with several. Detect reads it (manifests only).">
            <div className="flex gap-2">
              <input className="input mono flex-1" value={projectDir} onChange={(e) => setProjectDir(e.target.value)} placeholder="C:\path\to\project" />
              <button className="btn" disabled={!projectDir || detect.isPending} onClick={() => detect.mutate()}><FolderSearch size={13} /> Detect</button>
            </div>
            {detect.isError && <div className="mt-1 text-[12px] text-err">{String(detect.error)}</div>}
          </Field>
          <div className="grid grid-cols-2 gap-x-4">
            <Field label="factory id" hint="lowercase, digits, dashes"><input className="input mono" value={p.name} onChange={(e) => set({ name: e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, "-") })} /></Field>
            <Field label="title"><input className="input" value={p.title} onChange={(e) => set({ title: e.target.value })} /></Field>
          </div>
          <Field label="description"><textarea className="input min-h-[60px]" value={p.description} onChange={(e) => set({ description: e.target.value })} /></Field>
          <div className="grid grid-cols-2 gap-x-4">
            <Field label="situation">
              <select className="select" value={p.situation} onChange={(e) => set({ situation: e.target.value as Profile["situation"] })}>
                <option value="brownfield">brownfield: existing code</option>
                <option value="greenfield">greenfield: starting from nothing</option>
              </select>
            </Field>
            <Field label="factory folder" hint="Usually <project>/.factory. Must not exist yet or be empty."><input className="input mono" value={out} onChange={(e) => setOut(e.target.value)} placeholder={projectDir ? `${projectDir}\\.factory` : ""} /></Field>
          </div>
          <div className="label mt-2">workspaces (relative to the folder that holds the factory)</div>
          {p.workspaces.map((w, i) => (
            <div key={i} className="mb-2 grid grid-cols-[110px_1fr_120px_1.3fr_28px] gap-2">
              <input className="input mono" value={w.id} onChange={(e) => ws(i, { id: e.target.value })} placeholder="id" />
              <input className="input mono" value={w.path} onChange={(e) => ws(i, { path: e.target.value })} placeholder="path" />
              <select className="select" value={w.shape} onChange={(e) => ws(i, { shape: e.target.value })}>{SHAPES.map((s) => <option key={s} value={s}>{s || "shape…"}</option>)}</select>
              <input className="input mono" value={w.stack.join(", ")} onChange={(e) => ws(i, { stack: e.target.value.split(/[,\s]+/).filter(Boolean) })} placeholder="stacks: go, react…" />
              <button className="btn" onClick={() => set({ workspaces: p.workspaces.filter((_, j) => j !== i) })}><Trash2 size={12} /></button>
            </div>
          ))}
          <button className="btn" onClick={() => set({ workspaces: [...p.workspaces, { id: `ws${p.workspaces.length + 1}`, path: ".", shape: "", stack: [], description: "" }] })}><Plus size={13} /> Workspace</button>
        </div>
      )}

      {step === 1 && (
        <div>
          {res && !res.ok && <div className="panel mb-3 border-err p-3 text-[12.5px] text-err">{res.error}</div>}
          {catalog.data?.categories.map((c) => (
            <div key={c.id} className="panel mb-3 p-4">
              <div className="mb-2 text-[13px] font-medium">{c.label}</div>
              <div className="grid grid-cols-2 gap-2">
                {c.modules.filter((m) => m.category !== "metafactory").map((m) => {
                  const locked = required.has(m.id);
                  const auto = implied.has(m.id);
                  const on = locked || auto || chosen.has(m.id);
                  return (
                    <label key={m.id} className={clsx("flex cursor-pointer gap-2 rounded border p-2", on ? "border-accent/60 bg-panel-2" : "border-line")} title={m.description || m.summary}>
                      <input type="checkbox" checked={on} disabled={locked || auto} onChange={() => toggle(m.id)} />
                      <div className="min-w-0">
                        <div className="text-[12.5px]">{m.icon} {m.title} <span className="mono text-[10.5px] text-ink-3">{m.id}</span>
                          {locked && <span className="ml-1 text-[10.5px] text-ink-3"><Lock size={10} className="inline" /> from the project</span>}
                          {auto && <span className="ml-1 text-[10.5px] text-ink-3">required by another</span>}
                          {res?.suggested?.includes(m.id) && !locked && <span className="ml-1 text-[10.5px] text-accent">suggested</span>}
                        </div>
                        <div className="text-[11.5px] text-ink-2">{m.summary}</div>
                      </div>
                    </label>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}

      {step === 2 && (
        <div>
          {!res?.questions?.length && <div className="panel p-4 text-ink-3">The chosen modules ask nothing.</div>}
          {res?.questions?.map((g) => (
            <div key={g.module} className="panel mb-3 p-4">
              <div className="mb-2 text-[13px] font-medium">{g.title} <span className="mono text-[10.5px] text-ink-3">{g.module}</span></div>
              {g.questions.map((q) => {
                const val = p.answers[g.module]?.[q.id] ?? q.default ?? "";
                const setA = (v: unknown) => set({ answers: { ...p.answers, [g.module]: { ...(p.answers[g.module] ?? {}), [q.id]: v } } });
                return (
                  <Field key={q.id} label={q.label} hint={q.help}>
                    {q.kind === "bool" ? <input type="checkbox" checked={Boolean(val)} onChange={(e) => setA(e.target.checked)} />
                      : q.kind === "choice" ? <select className="select" value={String(val)} onChange={(e) => setA(e.target.value)}>{q.choices.map((c) => <option key={c}>{c}</option>)}</select>
                      : q.kind === "int" ? <input className="input" type="number" value={Number(val)} onChange={(e) => setA(Number(e.target.value))} />
                      : q.kind === "list" ? <input className="input mono" value={(Array.isArray(val) ? val : []).join(", ")} onChange={(e) => setA(e.target.value.split(/[,\s]+/).filter(Boolean))} placeholder={q.choices.join(", ")} />
                      : q.kind === "text" ? <textarea className="input min-h-[60px]" value={String(val)} onChange={(e) => setA(e.target.value)} />
                      : <input className="input" value={String(val)} onChange={(e) => setA(e.target.value)} />}
                  </Field>
                );
              })}
            </div>
          ))}
        </div>
      )}

      {step === 3 && (
        <div className="panel p-5">
          <div className="grid grid-cols-2 gap-x-4">
            <Field label="default coding agent" hint="Empty: whichever is installed where the factory runs.">
              <select className="select" value={p.coding_agents.default} onChange={(e) => set({ coding_agents: { ...p.coding_agents, default: e.target.value } })}>
                <option value="">pick automatically</option>{CLIS.map((c) => <option key={c}>{c}</option>)}
              </select>
            </Field>
            <Field label="model" hint="Empty: the coding agent's default."><input className="input mono" value={p.coding_agents.model} onChange={(e) => set({ coding_agents: { ...p.coding_agents, model: e.target.value } })} /></Field>
          </div>
          <Field label="coding agents the factory must work with" hint="Each is checked at generation (interactive rendering).">
            <div className="flex gap-3">{CLIS.map((c) => (
              <label key={c} className="flex items-center gap-1"><input type="checkbox" checked={p.coding_agents.allowed.includes(c)} onChange={(e) => set({ coding_agents: { ...p.coding_agents, allowed: e.target.checked ? [...p.coding_agents.allowed, c] : p.coding_agents.allowed.filter((x) => x !== c) } })} /> {c}</label>
            ))}</div>
          </Field>
          <div className="grid grid-cols-2 gap-x-4">
            <Field label="interactive use" hint="Also render roles and skills for plain CLI sessions (factory interactive)."><label className="flex items-center gap-2"><input type="checkbox" checked={p.interactive} onChange={(e) => set({ interactive: e.target.checked })} /> {p.interactive ? "yes" : "no"}</label></Field>
            <Field label="port"><input className="input mono" type="number" value={p.port} onChange={(e) => set({ port: Number(e.target.value) })} /></Field>
          </div>
        </div>
      )}

      {step === 4 && (
        <div>
          <div className="panel mb-3 p-4">
            <div className="mb-2 text-[13px] font-medium">{p.title || p.name} → <span className="mono text-[12px]">{out}</span></div>
            <div className="mb-2 flex flex-wrap gap-1">{res?.resolved?.map((m) => <span key={m} className="chip">{m}</span>)}</div>
            <pre className="mono max-h-72 overflow-auto rounded bg-panel-2 p-3 text-[11px] text-ink-2">{res?.profile_yaml}</pre>
            <div className="mt-3 flex flex-wrap items-center gap-4 text-[12px]">
              <label className="flex items-center gap-1"><input type="checkbox" checked={opts.build_studio} onChange={(e) => setOpts({ ...opts, build_studio: e.target.checked })} /> build the studio</label>
              <label className="flex items-center gap-1"><input type="checkbox" checked={opts.check} onChange={(e) => setOpts({ ...opts, check: e.target.checked })} /> run the validation gates</label>
              <label className="flex items-center gap-1"><input type="checkbox" checked={opts.place} onChange={(e) => setOpts({ ...opts, place: e.target.checked })} /> exclude it from the project's git</label>
            </div>
            <div className="mt-3 flex gap-2">
              <button className="btn" disabled={!p.name || save.isPending} onClick={() => save.mutate()}><Save size={13} /> Save profile</button>
              <button className="btn btn-primary" disabled={!res?.ok || !out || generate.isPending || Boolean(jobId)} onClick={() => generate.mutate()}><Rocket size={13} /> Generate</button>
              {save.isSuccess && <span className="text-[12px] text-ok">saved {save.data?.saved}</span>}
            </div>
            {generate.isError && <div className="mt-2 text-[12px] text-err">{String(generate.error)}</div>}
          </div>
          {jobId && <JobLog id={jobId} />}
          {jobId && <div className="mt-2 text-[12px] text-ink-2">Start it: <span className="mono">cd {out}\engine && uv run factory serve</span>, then run <b>Configure</b> once.</div>}
        </div>
      )}

      <div className="mt-4 flex justify-between">
        <button className="btn" disabled={step === 0} onClick={() => setStep(step - 1)}><ArrowLeft size={13} /> Back</button>
        {step < STEPS.length - 1 && <button className="btn btn-primary" disabled={!canNext} onClick={() => setStep(step + 1)}>Next <ArrowRight size={13} /></button>}
      </div>
    </div>
  );
}
