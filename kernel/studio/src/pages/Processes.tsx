import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ListOrdered, Play, Plus } from "lucide-react";
import { api } from "../lib/api";
import { NewItemDialog } from "../components/ui";

export default function ProcessesPage() {
  const qc = useQueryClient();
  const nav = useNavigate();
  const procs = useQuery({ queryKey: ["processes"], queryFn: api.processes });
  const [creating, setCreating] = useState(false);
  return (
    <div className="mx-auto h-full max-w-6xl overflow-auto px-6 py-6">
      <div className="mb-5 flex items-end justify-between">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight">Processes</h1>
          <p className="text-ink-2">How the work gets done, when you want it done a particular way: ordered steps in prose. A process belongs to no team — pair it with any team, and the lead maps each step onto the people it actually has.</p>
        </div>
        <button className="btn btn-primary" onClick={() => setCreating(true)}><Plus size={14} /> New process</button>
      </div>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
        {procs.data?.map((p) => (
          <div key={p.id} className="panel flex flex-col p-4" style={{ borderTop: `3px solid ${p.color ?? "var(--color-line-2)"}` }}>
            <div className="flex items-start gap-3">
              <div className="text-[22px] leading-none">{p.icon ?? "📋"}</div>
              <div className="min-w-0 flex-1">
                <Link to={`/processes/${p.id}`} className="block truncate text-[15px] font-semibold hover:text-accent">{p.name}</Link>
                <p className="mt-1 line-clamp-3 text-[12px] text-ink-2">{p.description || "—"}</p>
              </div>
            </div>
            <ol className="mt-3 space-y-0.5 text-[11.5px] text-ink-2">
              {p.steps.slice(0, 6).map((s, i) => <li key={s.id} className="truncate"><span className="mono text-ink-3">{i + 1}.</span> {s.title}{s.assign ? <span className="text-ink-3"> · {s.assign}</span> : null}</li>)}
              {p.steps.length > 6 && <li className="text-ink-3">… {p.steps.length - 6} more</li>}
              {p.steps.length === 0 && <li className="text-ink-3">no steps yet</li>}
            </ol>
            <div className="mt-3 flex items-center gap-3 text-[11.5px] text-ink-3">
              <span>{p.default_team_name ? `usually run by ${p.default_team_name}` : "any team"}</span>
              <span>{p.runs ?? 0} runs</span>
              {(p.problems?.length ?? 0) > 0 && <span className="flex items-center gap-1 text-warn" title={p.problems!.join("\n")}><AlertTriangle size={12} /> {p.problems!.length}</span>}
            </div>
            <div className="mt-3 flex gap-2">
              <button className="btn btn-primary" disabled={(p.problems?.length ?? 0) > 0} onClick={() => nav(`/launch?team=${p.default_team ?? "solo"}&process=${p.id}`)}><Play size={13} /> Run</button>
              <Link className="btn" to={`/processes/${p.id}`}><ListOrdered size={13} /> Edit</Link>
            </div>
          </div>
        ))}
        {procs.data?.length === 0 && <div className="text-ink-3">No processes yet — teams run without one until you add some.</div>}
      </div>
      {creating && (
        <NewItemDialog
          kind="process"
          templates={(procs.data ?? []).map((p) => ({ id: p.id, name: p.name }))}
          onCreate={async (b) => { const p = await api.createProcess(b); qc.invalidateQueries({ queryKey: ["processes"] }); nav(`/processes/${p.id}`); }}
          onClose={() => setCreating(false)}
        />
      )}
    </div>
  );
}
