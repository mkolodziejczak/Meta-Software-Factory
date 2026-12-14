// ChatGPT-style threads with a standing agent or a team. Every agent turn is a
// real run (open it for the full monitoring); the thread is the history.

import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ExternalLink, MessageSquarePlus, Send, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { fmtDate, fmtTime } from "../lib/format";

export default function ChatPage() {
  const [params, setParams] = useSearchParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const who = params.get("who") ?? "team:solo";
  const convId = params.get("c");
  const teams = useQuery({ queryKey: ["teams"], queryFn: api.teams });
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.agents });
  const procs = useQuery({ queryKey: ["processes"], queryFn: api.processes });
  const list = useQuery({ queryKey: ["conversations", who], queryFn: () => api.conversations(who), refetchInterval: 5000 });
  const conv = useQuery({ queryKey: ["conversation", convId], queryFn: () => api.conversation(convId!), enabled: !!convId, refetchInterval: (q) => (q.state.data?.turns?.some((t) => t.status === "pending" || t.status === "waiting") ? 2000 : false) });
  const [text, setText] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [processId, setProcessId] = useState("");
  const bottom = useRef<HTMLDivElement>(null);

  const agent = agents.data?.find((a) => `agent:${a.id}` === who);
  const team = teams.data?.find((t) => `team:${t.id}` === who);
  const label = agent ? `${agent.icon ?? "◆"} ${agent.label || agent.id}` : team ? `${team.icon ?? "👥"} ${team.name}` : who;
  const needsWorkspace = !agent && !conv.data?.workspace;
  const pending = conv.data?.turns?.some((t) => t.status === "pending") ?? false;

  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth" }); }, [conv.data?.turns?.length, pending]);

  const create = useMutation({
    mutationFn: () => api.createConversation({ who, process_id: processId || null, workspace: workspace || null }),
    onSuccess: (c) => { qc.invalidateQueries({ queryKey: ["conversations", who] }); setParams({ who, c: c.conv_id }); },
  });
  const send = useMutation({
    mutationFn: async () => {
      let id = convId;
      if (!id) {
        const c = await api.createConversation({ who, process_id: processId || null, workspace: workspace || null });
        id = c.conv_id;
        setParams({ who, c: id });
      }
      return api.sendMessage(id!, text, workspace || null);
    },
    onSuccess: () => { setText(""); qc.invalidateQueries({ queryKey: ["conversations", who] }); qc.invalidateQueries({ queryKey: ["conversation", convId] }); },
  });
  const del = useMutation({ mutationFn: (id: string) => api.deleteConversation(id), onSuccess: () => { qc.invalidateQueries({ queryKey: ["conversations", who] }); setParams({ who }); } });

  const turns = conv.data?.turns ?? [];
  const whoOptions = useMemo(() => [
    ...(agents.data ?? []).map((a) => ({ v: `agent:${a.id}`, l: `${a.icon ?? "◆"} ${a.label || a.id}`, g: "Standing agents" })),
    ...(teams.data ?? []).map((t) => ({ v: `team:${t.id}`, l: `${t.icon ?? "👥"} ${t.name}`, g: "Teams" })),
  ], [agents.data, teams.data]);

  return (
    <div className="grid h-full grid-cols-[280px_1fr]">
      <aside className="flex min-h-0 flex-col border-r border-line">
        <div className="border-b border-line p-3">
          <select className="select mb-2" value={who} onChange={(e) => setParams({ who: e.target.value })}>
            <optgroup label="Standing agents">{whoOptions.filter((o) => o.g === "Standing agents").map((o) => <option key={o.v} value={o.v}>{o.l}</option>)}</optgroup>
            <optgroup label="Teams">{whoOptions.filter((o) => o.g === "Teams").map((o) => <option key={o.v} value={o.v}>{o.l}</option>)}</optgroup>
          </select>
          <button className="btn w-full" onClick={() => setParams({ who })}><MessageSquarePlus size={13} /> New thread</button>
        </div>
        <div className="min-h-0 flex-1 overflow-auto">
          {list.data?.map((c) => (
            <button key={c.conv_id} className={clsx("block w-full border-b border-line px-3 py-2 text-left hover:bg-panel-2", convId === c.conv_id && "bg-panel-2")} onClick={() => setParams({ who, c: c.conv_id })}>
              <div className="truncate text-[12.5px]">{c.title || "(untitled)"}</div>
              <div className="truncate text-[10.5px] text-ink-3">{fmtDate(c.updated_at)} · {Math.floor((c.turn_count ?? 0) / 2)} exchange{Math.floor((c.turn_count ?? 0) / 2) === 1 ? "" : "s"}{c.process_id ? ` · ${c.process_id}` : ""}</div>
            </button>
          ))}
          {list.data?.length === 0 && <div className="p-3 text-[12px] text-ink-3">No threads with {label} yet.</div>}
        </div>
      </aside>

      <div className="flex min-h-0 flex-col">
        <div className="flex h-12 shrink-0 items-center gap-3 border-b border-line px-4">
          <span className="text-[13px] font-semibold">{label}</span>
          {conv.data?.title && <span className="truncate text-ink-2">— {conv.data.title}</span>}
          {conv.data?.process_id && <span className="chip">{conv.data.process_id}</span>}
          {conv.data?.workspace && <span className="mono truncate text-[11px] text-ink-3">{conv.data.workspace}</span>}
          <div className="ml-auto flex items-center gap-2">
            {agent && <Link className="btn" to={`/agents?id=${agent.id}`}>edit agent</Link>}
            {team && <Link className="btn" to={`/teams/${team.id}`}>edit team</Link>}
            {convId && <button className="btn btn-danger" onClick={() => confirm("Delete this thread? Runs are kept.") && del.mutate(convId)}><Trash2 size={12} /></button>}
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-auto px-6 py-4">
          {!convId && (
            <div className="mx-auto max-w-2xl pt-10 text-center text-ink-2">
              <div className="mb-2 text-[20px]">{agent?.icon ?? team?.icon ?? "💬"}</div>
              <div className="text-[15px] font-medium text-ink">Talk to {agent ? agent.label || agent.id : team?.name ?? who}</div>
              <p className="mt-1 text-[12.5px]">{agent ? "It answers from its memory and tools, in its own home — it will not run its process here; use Recipes for that. Every reply is a full session you can open." : "Each message is one session with the team: the lead replies, asking its standing agents or bringing in a role only when the question needs them. It does not run a process here. Earlier messages travel with it."}</p>
              {!agent && (
                <div className="mx-auto mt-4 grid max-w-md grid-cols-2 gap-2 text-left">
                  <div><label className="label">workspace (once per thread)</label><input className="input mono" value={workspace} onChange={(e) => setWorkspace(e.target.value)} placeholder="C:\path\to\project" /></div>
                  <div><label className="label">process (optional, as background)</label><select className="select" value={processId} onChange={(e) => setProcessId(e.target.value)}><option value="">none</option>{procs.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></div>
                </div>
              )}
            </div>
          )}
          {turns.map((t) => (
            <div key={t.turn_id} className={clsx("mb-3 flex", t.role === "user" ? "justify-end" : "justify-start")}>
              <div className={clsx("max-w-[80%] rounded-lg px-4 py-2.5 text-[13px] leading-relaxed", t.role === "user" ? "bg-accent/15 border border-accent/30" : "panel")}>
                <div className="mb-1 flex items-center gap-2 text-[10.5px] text-ink-3">
                  <span>{t.role === "user" ? "you" : label}</span><span className="mono">{fmtTime(t.created_at)}</span>
                  {t.run_id && <Link to={`/runs/${t.run_id}`} className="flex items-center gap-1 text-accent"><ExternalLink size={10} /> session</Link>}
                  {t.status === "failed" && <span className="text-err">failed</span>}
                </div>
                {t.status === "pending" ? (
                  <div className="flex items-center gap-2 text-ink-3"><span className="status-dot s-running" /> working… {t.live ? "" : "(queued)"}</div>
                ) : t.status === "waiting" ? (
                  <div className="flex flex-wrap items-center gap-2 text-wait">{t.text} <Link className="btn" to="/inbox">Answer in the Inbox</Link></div>
                ) : (
                  <div className="whitespace-pre-wrap">{t.text}</div>
                )}
              </div>
            </div>
          ))}
          <div ref={bottom} />
        </div>

        <form className="shrink-0 border-t border-line p-3" onSubmit={(e) => { e.preventDefault(); if (text.trim()) send.mutate(); }}>
          {needsWorkspace && convId && <input className="input mono mb-2" value={workspace} onChange={(e) => setWorkspace(e.target.value)} placeholder="workspace for this thread (absolute path)" required />}
          <div className="flex items-end gap-2">
            <textarea className="textarea flex-1" rows={3} value={text} onChange={(e) => setText(e.target.value)} placeholder={pending ? "waiting for the reply…" : `Message ${agent ? agent.label || agent.id : team?.name ?? ""}…  (Ctrl+Enter to send)`} disabled={pending} style={{ fontFamily: "var(--font-sans)" }} onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && text.trim()) send.mutate(); }} />
            <button type="submit" className="btn btn-primary" disabled={pending || send.isPending || !text.trim()}><Send size={13} /> Send</button>
          </div>
          {(send.isError || create.isError) && <div className="mt-2 text-err">{((send.error ?? create.error) as Error).message}</div>}
        </form>
      </div>
    </div>
  );
}
