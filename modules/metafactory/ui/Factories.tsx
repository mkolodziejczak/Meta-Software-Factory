import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpCircle, Download, ShieldCheck, Trash2 } from "lucide-react";
import { mf, type FactoryEntry, type HarvestChange } from "./mf";
import { JobLog } from "./JobLog";

export function FactoriesPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["mf-factories"], queryFn: mf.factories, refetchInterval: 15000 });
  const [job, setJob] = useState<string | null>(null);
  const [harvestOf, setHarvestOf] = useState<string | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["mf-factories"] });
  const upgrade = useMutation({ mutationFn: (a: { path: string; prefer?: string }) => mf.upgrade(a.path, a.prefer), onSuccess: (j) => setJob(j.id) });
  const validate = useMutation({ mutationFn: (path: string) => mf.validate(path), onSuccess: (j) => setJob(j.id) });
  const retire = useMutation({ mutationFn: (path: string) => mf.retire(path), onSuccess: refresh });
  const prune = useMutation({ mutationFn: mf.prune, onSuccess: refresh });
  return (
    <div className="mx-auto max-w-5xl px-6 py-6">
      <h1 className="text-[20px] font-semibold tracking-tight">Factories</h1>
      <p className="mb-4 text-ink-2">Every factory generated on this machine. <b>Upgrade</b> brings in the current kernel and modules (three-way merge with the factory's own changes); <b>Harvest</b> takes its local improvements back into the catalog.</p>
      {q.data?.some((f) => !f.exists) && <button className="btn mb-3" onClick={() => prune.mutate()}>Forget missing factories</button>}
      {!q.data?.length && <div className="panel p-4 text-ink-3">None yet. Start with New factory.</div>}
      {q.data?.map((f) => <Row key={f.path} f={f} onUpgrade={(prefer) => upgrade.mutate({ path: f.path, prefer })} onValidate={() => validate.mutate(f.path)} onHarvest={() => setHarvestOf(f.path)} onRetire={() => { if (confirm(`Delete ${f.path} and forget it? This cannot be undone.`)) retire.mutate(f.path); }} />)}
      {job && <div className="mt-3"><JobLog id={job} onDone={refresh} /></div>}
      {harvestOf && <Harvest path={harvestOf} onClose={() => setHarvestOf(null)} onJob={setJob} />}
    </div>
  );
}

function Row({ f, onUpgrade, onValidate, onHarvest, onRetire }: { f: FactoryEntry; onUpgrade: (prefer?: string) => void; onValidate: () => void; onHarvest: () => void; onRetire: () => void }) {
  const behind = f.drift?.behind;
  return (
    <div className="panel mb-2 p-3">
      <div className="flex items-center gap-2">
        <div className="min-w-0">
          <div className="text-[13.5px] font-medium">{f.name} <span className="mono text-[11px] text-ink-3">{f.kind} · kernel {f.kernel.version}+{f.kernel.hash}</span></div>
          <div className="mono truncate text-[11px] text-ink-3">{f.path}{f.exists ? "" : "  (missing)"}</div>
        </div>
        <div className="ml-auto flex shrink-0 gap-1">
          <button className="btn" disabled={!f.exists} onClick={onValidate}><ShieldCheck size={12} /> Validate</button>
          <button className="btn" disabled={!f.exists || !behind} onClick={() => onUpgrade()} title={behind ? "" : "up to date"}><ArrowUpCircle size={12} /> Upgrade</button>
          <button className="btn" disabled={!f.exists} onClick={onHarvest}><Download size={12} /> Harvest</button>
          <button className="btn btn-danger" onClick={onRetire}><Trash2 size={12} /></button>
        </div>
      </div>
      <div className="mt-2 flex flex-wrap gap-1 text-[11px]">
        {f.modules.map((m) => {
          const d = f.drift?.modules?.find((x) => x.id === m.id);
          return <span key={m.id} className={d ? "chip border-warn text-warn" : "chip"} title={d ? d.status : ""}>{m.id} {m.version}{d?.catalog_version ? ` → ${d.catalog_version}` : ""}</span>;
        })}
      </div>
      <div className="mt-1 text-[11.5px] text-ink-3">
        generated {new Date(f.generated_at).toLocaleString()} · {f.validated === null ? "not validated" : f.validated ? <span className="text-ok">validated</span> : <span className="text-err">validation failed</span>}
        {behind && <span className="text-warn"> · behind the catalog{f.drift?.kernel.behind ? " (kernel)" : ""}</span>}
      </div>
    </div>
  );
}

function Harvest({ path, onClose, onJob }: { path: string; onClose: () => void; onJob: (id: string) => void }) {
  const q = useQuery({ queryKey: ["mf-harvest", path], queryFn: () => mf.harvest(path) });
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [open, setOpen] = useState<string | null>(null);
  const apply = useMutation({ mutationFn: () => mf.harvestApply(path, [...picked]), onSuccess: (j) => onJob(j.id) });
  const changes: HarvestChange[] = q.data?.changes ?? [];
  return (
    <div className="panel mt-4 p-4">
      <div className="mb-2 flex items-center"><div className="text-[13.5px] font-medium">Harvest · <span className="mono text-[11.5px]">{path}</span></div><button className="btn ml-auto" onClick={onClose}>Close</button></div>
      {q.data?.error && <div className="text-err">{q.data.error}</div>}
      {!changes.length && q.data && <div className="text-ink-3">The factory has no local changes since it was generated.</div>}
      {changes.map((c) => (
        <div key={c.path} className="border-t border-line py-1.5">
          <div className="flex items-center gap-2 text-[12px]">
            <input type="checkbox" disabled={!c.mappable} checked={picked.has(c.path)} onChange={(e) => { const s = new Set(picked); if (e.target.checked) s.add(c.path); else s.delete(c.path); setPicked(s); }} />
            <span className="mono w-5 text-ink-3">{c.status}</span>
            <span className="mono cursor-pointer truncate" onClick={() => setOpen(open === c.path ? null : c.path)}>{c.path}</span>
            <span className="chip ml-auto">{c.category}</span>
            {c.target && <span className="mono truncate text-[10.5px] text-ink-3">→ {c.target}</span>}
          </div>
          {c.note && <div className="ml-12 text-[11px] text-warn">{c.note}</div>}
          {open === c.path && <pre className="mono mt-1 max-h-72 overflow-auto rounded bg-panel-2 p-2 text-[11px]">{c.diff}</pre>}
        </div>
      ))}
      {changes.length > 0 && (
        <div className="mt-3 flex items-center gap-2">
          <button className="btn btn-primary" disabled={!picked.size || apply.isPending} onClick={() => apply.mutate()}>Apply {picked.size} to a catalog branch</button>
          <span className="text-[11.5px] text-ink-3">Creates a branch in a separate worktree (your checkout is untouched); module versions are bumped. Project-specific changes (knowledge, generated files) stay in the factory.</span>
        </div>
      )}
    </div>
  );
}
