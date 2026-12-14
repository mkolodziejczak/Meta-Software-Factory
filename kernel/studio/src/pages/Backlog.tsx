// Work that outlives a run: one backlog per standing agent, and per team that
// keeps a memory. Agents add, update and close items from their runs; only you
// set due dates.

import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Plus } from "lucide-react";
import { api, type Backlog, type BacklogItem } from "../lib/api";
import { fmtDate } from "../lib/format";

const STATUSES: BacklogItem["status"][] = ["todo", "doing", "blocked", "done", "dropped"];

export default function BacklogPage() {
  const [params, setParams] = useSearchParams();
  const only = params.get("owner");
  const [closed, setClosed] = useState(false);
  const q = useQuery({ queryKey: ["backlogs"], queryFn: api.backlogs, refetchInterval: 10000 });
  const all = q.data ?? [];
  const shown = only ? all.filter((b) => b.owner === only) : all;
  return (
    <div className="mx-auto h-full max-w-5xl overflow-auto px-6 py-6">
      <div className="mb-5 flex items-end justify-between gap-4">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight">Backlog</h1>
          <p className="text-ink-2">Work that outlives a run. Every standing agent has one, and so does a team that keeps a memory. Their runs see the open items, pick up what the run is for and add what they discover. Only you set due dates.</p>
        </div>
        <label className="flex shrink-0 items-center gap-2 text-[12px] text-ink-2"><input type="checkbox" checked={closed} onChange={(e) => setClosed(e.target.checked)} /> show done and dropped</label>
      </div>
      <div className="mb-4 flex flex-wrap gap-1.5 text-[12px]">
        <button className={clsx("btn", !only && "btn-primary")} onClick={() => setParams({})}>everyone</button>
        {all.map((b) => (
          <button key={b.owner} className={clsx("btn", only === b.owner && "btn-primary")} onClick={() => setParams({ owner: b.owner })}>
            {b.icon ?? ""} {b.name} {b.open ? <span className="text-ink-3">· {b.open}</span> : null}{b.overdue ? <span className="text-warn"> · {b.overdue} due</span> : null}
          </button>
        ))}
      </div>
      {q.isError && <div className="text-err">{(q.error as Error).message}</div>}
      {all.length === 0 && !q.isLoading && <div className="text-ink-3">No backlogs yet. Add a standing agent, or turn on team memory for a team.</div>}
      <div className="space-y-4">{shown.map((b) => <OwnerPanel key={b.owner} b={b} closed={closed} />)}</div>
    </div>
  );
}

function OwnerPanel({ b, closed }: { b: Backlog; closed: boolean }) {
  const qc = useQueryClient();
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const refresh = () => qc.invalidateQueries({ queryKey: ["backlogs"] });
  const add = useMutation({ mutationFn: () => api.addBacklogItem(b.owner, { title, due: due || null }), onSuccess: () => { setTitle(""); setDue(""); refresh(); } });
  const patch = useMutation({ mutationFn: ({ id, p }: { id: string; p: Parameters<typeof api.patchBacklogItem>[2] }) => api.patchBacklogItem(b.owner, id, p), onSuccess: refresh });
  const items = b.items.filter((i) => closed || (i.status !== "done" && i.status !== "dropped"));
  const [kind, id] = b.owner.split(":");
  return (
    <div className="panel p-4">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <span className="text-[18px]">{b.icon ?? (kind === "team" ? "👥" : "🧠")}</span>
        <Link to={kind === "team" ? `/teams/${id}` : `/agents?id=${id}`} className="text-[14px] font-semibold hover:text-accent">{b.name}</Link>
        <span className="text-[11px] text-ink-3">{kind === "team" ? "team" : "standing agent"} · <span className="mono">{b.home}</span></span>
      </div>
      <form className="mb-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (title.trim()) add.mutate(); }}>
        <input className="input flex-1" placeholder="Add an item…" value={title} onChange={(e) => setTitle(e.target.value)} />
        <input type="date" className="input w-auto" value={due} onChange={(e) => setDue(e.target.value)} title="due (optional)" />
        <button className="btn" disabled={!title.trim() || add.isPending}><Plus size={13} /> add</button>
      </form>
      {(add.isError || patch.isError) && <div className="mb-2 text-err">{((add.error ?? patch.error) as Error).message}</div>}
      {items.length === 0 ? <div className="text-[12px] text-ink-3">Nothing open.</div> : (
        <table className="w-full text-[12.5px]">
          <tbody>
            {items.map((i) => (
              <tr key={i.id} className={clsx("border-t border-line align-top", (i.status === "done" || i.status === "dropped") && "opacity-55")}>
                <td className="w-[110px] py-1.5 pr-2">
                  <select className="select py-0.5 text-[12px]" value={i.status} onChange={(e) => patch.mutate({ id: i.id, p: { status: e.target.value as BacklogItem["status"] } })}>{STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}</select>
                </td>
                <td className="py-1.5 pr-2">
                  <div className={clsx(i.status === "done" && "line-through")}>{i.title}</div>
                  {i.detail && <div className="text-[11.5px] text-ink-2">{i.detail}</div>}
                  <div className="text-[11px] text-ink-3">
                    <span className="mono">{i.id}</span> · <OwnerField value={i.owner} onSave={(v) => patch.mutate({ id: i.id, p: { owner: v } })} />{i.blocked_by.length ? ` · blocked by ${i.blocked_by.join(", ")}` : ""} · added by {i.created_by || "?"} {fmtDate(i.created_at)}
                    {i.last_run && <> · last touched in <Link to={`/runs/${i.last_run}`} className="mono text-accent">{i.last_run}</Link></>}
                  </div>
                  {i.notes.length > 0 && <details className="text-[11px] text-ink-3"><summary className="cursor-pointer">{i.notes.length} note{i.notes.length === 1 ? "" : "s"}</summary>{i.notes.map((n, k) => <div key={k}>{n}</div>)}</details>}
                </td>
                <td className="w-[150px] py-1.5">
                  <input type="date" className={clsx("input py-0.5 text-[12px]", i.overdue && "text-warn")} value={i.due ?? ""} onChange={(e) => patch.mutate({ id: i.id, p: { due: e.target.value } })} title="due date (only you set it)" />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

// Who the item is for: a role or agent id, empty = whoever leads. Saved on blur or Enter.
function OwnerField({ value, onSave }: { value: string; onSave: (v: string) => void }) {
  const [v, setV] = useState(value);
  const commit = () => { if (v.trim() !== value) onSave(v.trim()); };
  return (
    <input
      className="w-[120px] border-b border-dashed border-line bg-transparent text-[11px] outline-none focus:border-accent"
      value={v} placeholder="owner: whoever leads" title="who it is for (a role or agent id)"
      onChange={(e) => setV(e.target.value)} onBlur={commit} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }}
    />
  );
}
