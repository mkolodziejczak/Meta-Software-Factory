import { useEffect, useState } from "react";
import { useNavigate, useParams, Link } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowLeft, Play, Workflow } from "lucide-react";
import { api, type InputSpec } from "../lib/api";
import { Field, Problems } from "../components/ui";

/** The factory's gated pipelines (harnesses): Configure, spec-to-build, explore, retro… */
export function PipelinesPage() {
  const q = useQuery({ queryKey: ["harnesses"], queryFn: api.harnesses });
  const pipelines = (q.data ?? []).filter((h) => h.kind === "pipeline");
  return (
    <div className="mx-auto max-w-4xl px-6 py-6">
      <h1 className="text-[20px] font-semibold tracking-tight">Pipelines</h1>
      <p className="mb-4 text-ink-2">Fixed sequences of agent steps with deterministic gates between them. Start with <b>Configure</b> once, so every run knows the project.</p>
      {!pipelines.length && <div className="panel p-4 text-ink-3">This factory has no pipelines.</div>}
      <div className="grid grid-cols-2 gap-2">
        {pipelines.map((h) => (
          <Link key={h.id} to={`/pipelines/${h.id}`} className="panel block p-3 hover:border-line-2">
            <div className="text-[13.5px]">{h.icon ?? <Workflow size={13} className="inline" />} {h.name} <span className="mono text-[10.5px] text-ink-3">{h.id}</span></div>
            <div className="mt-1 line-clamp-3 text-[12px] text-ink-2">{h.description}</div>
            <div className="mt-1 text-[11px] text-ink-3">{h.phases} phases · {h.agents} agents · {h.runs} runs{h.problems.length ? <span className="text-err"> · {h.problems.length} problem(s)</span> : null}</div>
          </Link>
        ))}
      </div>
    </div>
  );
}

export function PipelineLaunchPage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const h = useQuery({ queryKey: ["harness", id], queryFn: () => api.harness(id) });
  const sys = useQuery({ queryKey: ["system"], queryFn: api.system });
  const [workspace, setWorkspace] = useState("");
  const [inputs, setInputs] = useState<Record<string, unknown>>({});
  useEffect(() => { if (!workspace && sys.data?.factory?.default_workspace) setWorkspace(sys.data.factory.default_workspace); }, [sys.data, workspace]);
  const spec = h.data?.spec;
  const launch = useMutation({
    mutationFn: () => api.launch({ harness_id: id, workspace, inputs }),
    onSuccess: (d) => nav(`/runs/${d.state.run_id}`),
  });
  if (!spec) return <div className="p-6 text-ink-3">Loading…</div>;
  const set = (k: string, v: unknown) => setInputs({ ...inputs, [k]: v });
  return (
    <div className="mx-auto max-w-2xl px-6 py-6">
      <Link to="/pipelines" className="text-[12px] text-ink-3 hover:text-ink"><ArrowLeft size={12} className="inline" /> Pipelines</Link>
      <form className="panel mt-2 p-5" onSubmit={(e) => { e.preventDefault(); launch.mutate(); }}>
        <h1 className="mb-1 text-[18px] font-semibold">{spec.icon ?? ""} {spec.name}</h1>
        <p className="mb-4 whitespace-pre-wrap text-[12.5px] text-ink-2">{spec.description}</p>
        <Problems problems={h.data?.problems ?? []} />
        <Field label="workspace" hint="The folder the pipeline works in.">
          <input className="input mono" value={workspace} onChange={(e) => setWorkspace(e.target.value)} required />
        </Field>
        {(spec.inputs ?? []).map((inp: InputSpec) => (
          <Field key={inp.name} label={inp.label ?? inp.name} hint={inp.help ?? undefined}>
            {inp.kind === "text" ? <textarea className="textarea" rows={4} value={String(inputs[inp.name] ?? "")} onChange={(e) => set(inp.name, e.target.value)} required={inp.required} />
              : inp.kind === "choice" ? <select className="select" value={String(inputs[inp.name] ?? inp.default ?? "")} onChange={(e) => set(inp.name, e.target.value)}>{(inp.choices ?? []).map((c) => <option key={c}>{c}</option>)}</select>
              : inp.kind === "bool" ? <input type="checkbox" checked={Boolean(inputs[inp.name] ?? inp.default)} onChange={(e) => set(inp.name, e.target.checked)} />
              : inp.kind === "int" ? <input className="input" type="number" value={String(inputs[inp.name] ?? inp.default ?? "")} onChange={(e) => set(inp.name, Number(e.target.value))} />
              : <input className="input mono" value={String(inputs[inp.name] ?? "")} onChange={(e) => set(inp.name, e.target.value)} required={inp.required} />}
          </Field>
        ))}
        {launch.isError && <div className="mb-3 whitespace-pre-wrap text-err">{(launch.error as Error).message}</div>}
        <button type="submit" className="btn btn-primary" disabled={launch.isPending || (h.data?.problems?.length ?? 0) > 0}><Play size={14} /> {launch.isPending ? "Starting…" : "Start"}</button>
      </form>
    </div>
  );
}
