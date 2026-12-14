import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowLeft, Save } from "lucide-react";
import { mf } from "./mf";

export function CatalogPage() {
  const q = useQuery({ queryKey: ["mf-catalog"], queryFn: mf.catalog });
  return (
    <div className="mx-auto max-w-5xl px-6 py-6">
      <h1 className="text-[20px] font-semibold tracking-tight">Catalog</h1>
      <p className="mb-4 text-ink-2">Every module a factory can be built from. Ask the Metafactory team (Threads) to write a new one or change one; or edit files here.</p>
      {q.data && Object.keys(q.data.problems).length > 0 && (
        <div className="panel mb-3 p-3 text-[12px] text-err">{Object.entries(q.data.problems).map(([k, v]) => <div key={k}><b>{k}</b>: {v}</div>)}</div>
      )}
      {q.data?.categories.map((c) => (
        <div key={c.id} className="mb-5">
          <div className="label">{c.label} · {c.modules.length}</div>
          <div className="grid grid-cols-2 gap-2">
            {c.modules.map((m) => (
              <Link key={m.id} to={`/meta/catalog/${m.id}`} className="panel block p-3 hover:border-line-2">
                <div className="text-[13px]">{m.icon} {m.title} <span className="mono text-[10.5px] text-ink-3">{m.id} · {m.version}</span></div>
                <div className="mt-1 text-[12px] text-ink-2">{m.summary}</div>
                <div className="mt-1 flex flex-wrap gap-1">{m.folders.map((f) => <span key={f} className="chip">{f}</span>)}</div>
              </Link>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

export function ModulePage() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["mf-module", id], queryFn: () => mf.module(id) });
  const [path, setPath] = useState<string | null>(null);
  const file = useQuery({ queryKey: ["mf-file", id, path], queryFn: () => mf.file(id, path!), enabled: Boolean(path) });
  const [text, setText] = useState("");
  const [dirty, setDirty] = useState(false);
  useEffect(() => { if (file.data) { setText(file.data.content); setDirty(false); } }, [file.data]);
  const save = useMutation({ mutationFn: () => mf.saveFile(id, path!, text), onSuccess: () => { setDirty(false); qc.invalidateQueries({ queryKey: ["mf-module", id] }); qc.invalidateQueries({ queryKey: ["mf-catalog"] }); } });
  const m = q.data;
  if (!m) return <div className="p-6 text-ink-3">Loading…</div>;
  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-line px-6 py-4">
        <Link to="/meta/catalog" className="text-[12px] text-ink-3 hover:text-ink"><ArrowLeft size={12} className="inline" /> Catalog</Link>
        <h1 className="text-[18px] font-semibold">{m.icon} {m.title} <span className="mono text-[12px] text-ink-3">{m.id} {m.version}</span></h1>
        <div className="text-ink-2">{m.summary}</div>
        <div className="mt-2 flex flex-wrap gap-3 text-[12px] text-ink-3">
          <span>category <b className="text-ink-2">{m.category}</b></span>
          {m.requires.length > 0 && <span>requires <b className="text-ink-2">{m.requires.join(", ")}</b></span>}
          {m.conflicts.length > 0 && <span>conflicts <b className="text-ink-2">{m.conflicts.join(", ")}</b></span>}
          {m.kernel_features.length > 0 && <span>features <b className="text-ink-2">{m.kernel_features.join(", ")}</b></span>}
          {m.inserts.length > 0 && <span>{m.inserts.length} insert(s)</span>}
          {m.origin && <span>from {m.origin}</span>}
        </div>
      </div>
      <div className="grid min-h-0 flex-1 grid-cols-[280px_1fr]">
        <div className="overflow-auto border-r border-line p-2">
          {m.files?.map((f) => (
            <div key={f} className={clsx("mono cursor-pointer truncate rounded px-2 py-1 text-[11.5px]", f === path ? "bg-panel-2 text-ink" : "text-ink-2 hover:bg-panel-2/60")} onClick={() => setPath(f)}>{f}</div>
          ))}
        </div>
        <div className="flex min-h-0 flex-col p-3">
          {!path ? (
            <div className="whitespace-pre-wrap text-[12.5px] text-ink-2">{m.description || "Pick a file."}</div>
          ) : (
            <>
              <div className="mb-2 flex items-center gap-2">
                <span className="mono text-[12px]">{path}</span>
                <button className="btn ml-auto" disabled={!dirty || save.isPending} onClick={() => save.mutate()}><Save size={12} /> {dirty ? "Save" : "Saved"}</button>
              </div>
              {save.data?.problems && <div className="mb-2 text-[12px] text-err">{save.data.problems}</div>}
              <textarea className="input mono min-h-0 flex-1 text-[12px]" spellCheck={false} value={text} onChange={(e) => { setText(e.target.value); setDirty(true); }} />
            </>
          )}
        </div>
      </div>
    </div>
  );
}
