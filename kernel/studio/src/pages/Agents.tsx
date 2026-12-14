// Standing agents: defined once, living in their own home folder, usable by any
// team. You give them tasks directly; other agents reach them by consult/delegate.

import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { MessageSquare, Play, Plus, Save, Send, Trash2 } from "lucide-react";
import { api, type SharedAgent } from "../lib/api";
import { CopyId, useStudioCodingAgent } from "../components/ui";
import { AssistButton, AssistPanel, useAssistOpen } from "../components/AssistPanel";

const BLANK = (id: string): SharedAgent => ({ id, label: "", description: "", home: `~/${id}`, instructions: "", rules: [], remit: "", tools: null, provider: null, model: null });

export function AgentsPanel() {
  const qc = useQueryClient();
  const nav = useNavigate();
  const [params] = useSearchParams();
  const q = useQuery({ queryKey: ["agents"], queryFn: api.agents });
  const providers = useQuery({ queryKey: ["providers"], queryFn: api.providers });
  const studioAgent = useStudioCodingAgent();
  const [sel, setSel] = useState<string | null>(params.get("id"));
  const [draft, setDraft] = useState<SharedAgent | null>(null);
  const [dirty, setDirty] = useState(false);
  const [ask, setAsk] = useState("");
  const [askKind, setAskKind] = useState<"consult" | "delegate">("consult");
  const [assist, setAssist] = useAssistOpen();

  useEffect(() => {
    if (!sel && q.data?.[0]) setSel(q.data[0].id);
  }, [q.data, sel]);
  useEffect(() => {
    const a = q.data?.find((x) => x.id === sel);
    if (a && !dirty) setDraft(a);
  }, [q.data, sel, dirty]);

  const save = useMutation({
    mutationFn: () => api.saveAgent(draft!.id, draft!),
    onSuccess: () => { setDirty(false); qc.invalidateQueries({ queryKey: ["agents"] }); },
  });
  const del = useMutation({
    mutationFn: (id: string) => api.deleteAgent(id),
    onSuccess: () => { setSel(null); setDraft(null); setDirty(false); qc.invalidateQueries({ queryKey: ["agents"] }); },
  });
  const askM = useMutation({
    mutationFn: () => api.askAgent(draft!.id, ask, askKind),
    onSuccess: (d) => nav(`/runs/${d.state.run_id}`),
  });

  const set = (patch: Partial<SharedAgent>) => { setDraft((d) => (d ? { ...d, ...patch } : d)); setDirty(true); };
  const create = () => {
    let n = (q.data?.length ?? 0) + 1;
    let id = `agent_${n}`;
    while (q.data?.some((a) => a.id === id)) id = `agent_${++n}`;
    setSel(id); setDraft(BLANK(id)); setDirty(true);
  };

  return (
    <div className={clsx("grid min-h-0 flex-1", assist && draft ? "grid-cols-[280px_1fr_auto]" : "grid-cols-[280px_1fr]")}>
      <aside className="overflow-auto border-r border-line p-3">
        <p className="mb-3 text-[12px] text-ink-2">Agents that exist on their own — a home folder for memory and data, their own tools. Give them tasks directly, or let teams consult them.</p>
        <button className="btn btn-primary mb-2 w-full" onClick={create}><Plus size={13} /> New standing agent</button>
        {q.data?.map((a) => (
          <button key={a.id} className={clsx("mb-1 flex w-full items-center gap-2 rounded px-3 py-2 text-left", sel === a.id ? "bg-panel-2" : "hover:bg-panel-2/60")} style={{ borderLeft: `3px solid ${a.color ?? "var(--color-line-2)"}` }} onClick={() => { setSel(a.id); setDirty(false); }}>
            <span className="text-[16px]">{a.icon ?? "◆"}</span>
            <span className="min-w-0 flex-1">
              <div className="truncate text-[12.5px]">{a.label || a.id}</div>
              <CopyId id={a.id} />
              <div className="truncate text-[10.5px] text-ink-3">{a.used_by?.length ? `used by ${a.used_by.join(", ")}` : "not referenced yet"}</div>
            </span>
          </button>
        ))}
        {q.data?.length === 0 && !draft && <div className="text-[12px] text-ink-3">No shared agents yet.</div>}
      </aside>

      <div className="min-h-0 overflow-auto p-5">
        {draft ? (
          <div className="max-w-3xl">
            <div className="mb-4 flex items-center gap-3">
              <input className="w-16 bg-transparent text-[24px] outline-none" value={draft.icon ?? ""} placeholder="◆" onChange={(e) => set({ icon: e.target.value || null })} />
              <input className="flex-1 bg-transparent text-[18px] font-semibold outline-none" value={draft.label ?? ""} placeholder={draft.id} onChange={(e) => set({ label: e.target.value })} />
              <AssistButton open={assist} onClick={() => setAssist(!assist)} />
              <button className="btn" disabled={!dirty || save.isPending} onClick={() => save.mutate()}><Save size={13} /> {dirty ? "Save" : "Saved"}</button>
              <button className="btn" disabled={dirty} title="Chat-style thread; every reply is a session" onClick={() => nav(`/chat?who=agent:${draft.id}`)}><MessageSquare size={13} /> Threads</button>
              <button className="btn btn-primary" disabled={dirty} title={dirty ? "Save first" : "It leads its own run in its home"} onClick={() => nav(`/launch?agent=${draft.id}`)}><Play size={13} /> Give it a task</button>
              <button className="btn btn-danger" onClick={() => confirm(`Delete standing agent ${draft.id}? Its home folder is kept.`) && del.mutate(draft.id)}><Trash2 size={13} /></button>
            </div>
            {save.isError && <div className="mb-3 text-err">{(save.error as Error).message}</div>}

            <div className="grid grid-cols-2 gap-x-4">
              <F label="id (what other agents call it: `swarm ask <id>`)"><input className="input mono" value={draft.id} onChange={(e) => set({ id: e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "_") })} /></F>
              <F label="home folder — its memory and workspace" hint={draft.home_exists ? "exists" : "created on first run; agents/<id>/memory/ is copied in as a seed"}><input className="input mono" value={draft.home} onChange={(e) => set({ home: e.target.value })} /></F>
            </div>
            <F label="what it knows and does (one line — other leads read this when deciding to ask it)"><input className="input" value={draft.description} onChange={(e) => set({ description: e.target.value })} /></F>
            <F label="instructions (its brief — including how it should keep its memory)"><textarea className="textarea" rows={12} value={draft.instructions} onChange={(e) => set({ instructions: e.target.value })} style={{ fontFamily: "var(--font-sans)" }} /></F>
            <F label="remit — what a `delegate` channel may ask it to do (consults never act, regardless)"><textarea className="textarea" rows={2} value={draft.remit} onChange={(e) => set({ remit: e.target.value })} style={{ fontFamily: "var(--font-sans)" }} /></F>
            <F label="prime — what it should check or re-read at the start of every session (beyond its memory and journal, which the engine always puts in front of it)"><textarea className="textarea" rows={2} value={draft.prime ?? ""} onChange={(e) => set({ prime: e.target.value })} style={{ fontFamily: "var(--font-sans)" }} placeholder="Look at today's calendar first. Re-read the open threads list." /></F>
            <F label="rules it always follows (one per line)"><textarea className="textarea" rows={4} value={draft.rules.join("\n")} onChange={(e) => set({ rules: e.target.value.split("\n").map((s) => s.replace(/^\s*[-•]\s*/, "")).filter((s) => s.trim()) })} style={{ fontFamily: "var(--font-sans)" }} /></F>

            <details className="mt-2">
              <summary className="cursor-pointer text-[12px] text-ink-3">Provider, model, tools, MCP servers, colour</summary>
              <F label="permissions" hint={draft.permission_mode === "default" ? "Read-only towards the world: only the tools listed below are allowed (list its MCP servers as mcp__<server>, `Bash(swarm *)` for notify/ask, and Write/Edit for its own home)." : "The agent may use any tool without asking."}>
                <select className="select" value={draft.permission_mode ?? ""} onChange={(e) => set({ permission_mode: (e.target.value || null) as SharedAgent["permission_mode"] })}>
                  <option value="">as the run's default (usually: anything, no prompts)</option>
                  <option value="default">only the tools listed — everything else refused</option>
                  <option value="accept_edits">file edits allowed, other tools only if listed</option>
                  <option value="bypass">anything, no prompts</option>
                </select>
              </F>
              <div className="mt-2 grid grid-cols-2 gap-x-4">
                <F label="coding agent"><select className="select" value={draft.provider ?? ""} onChange={(e) => set({ provider: e.target.value || null })}><option value="">{studioAgent}</option>{providers.data?.map((p) => <option key={p.id} value={p.id}>{p.label}{p.installed ? "" : " (not installed)"}</option>)}</select></F>
                <F label="model"><input className="input mono" value={draft.model ?? ""} onChange={(e) => set({ model: e.target.value || null })} placeholder="provider default" /></F>
                <F label="tools"><input className="input mono" value={(draft.tools ?? []).join(", ")} onChange={(e) => set({ tools: e.target.value.trim() ? e.target.value.split(",").map((s) => s.trim()).filter(Boolean) : null })} placeholder="Read, Write, Edit, Bash, WebSearch" /></F>
                <F label="MCP config (file in agents/<id>/, e.g. mcp.json with calendar + mail servers)"><input className="input mono" value={draft.mcp_config ?? ""} onChange={(e) => set({ mcp_config: e.target.value || null })} /></F>
                <F label="colour"><input className="input mono" value={draft.color ?? ""} onChange={(e) => set({ color: e.target.value || null })} placeholder="#0e7490" /></F>
              </div>
            </details>

            <JournalPanel agentId={draft.id} dirty={dirty} />

            <div className="panel mt-6 p-4">
              <div className="mb-1 flex items-center gap-2 text-[13px] font-medium"><MessageSquare size={14} className="text-accent" /> Quick question or instruction</div>
              <div className="mb-2 text-[11.5px] text-ink-3">A short one-off session — the same channels other agents use. For real work, use <b>Give it a task</b> above: it leads a full run, optionally following a process.</div>
              <div className="mb-2 flex gap-2">
                <button className={clsx("chip", askKind === "consult" && "border-accent text-ink")} onClick={() => setAskKind("consult")}>ask — answers only</button>
                <button className={clsx("chip", askKind === "delegate" && "border-warn text-ink")} onClick={() => setAskKind("delegate")}>tell — may act within its remit</button>
              </div>
              <textarea className="textarea" rows={3} value={ask} onChange={(e) => setAsk(e.target.value)} placeholder={askKind === "consult" ? "When am I free for five days in October?" : "Draft a reply to the venue and put it in inbox/ for me to review."} style={{ fontFamily: "var(--font-sans)" }} />
              <div className="mt-2 flex items-center justify-between text-[11.5px] text-ink-3">
                <span>Runs a session in <span className="mono">{draft.home}</span>; you are taken to the run.{dirty ? " Save first." : ""}</span>
                <button className="btn btn-primary" disabled={!ask.trim() || dirty || askM.isPending} onClick={() => askM.mutate()}><Send size={12} /> {askKind === "consult" ? "Ask" : "Tell"}</button>
              </div>
              {askM.isError && <div className="mt-2 text-err">{(askM.error as Error).message}</div>}
            </div>
          </div>
        ) : (
          <div className="p-5 text-ink-3">Select or create a standing agent.</div>
        )}
      </div>
      {assist && draft && <AssistPanel key={draft.id} kind="agent" id={draft.id} current={draft} onApply={(d) => set({ ...(d as Partial<SharedAgent>), id: draft.id })} onClose={() => setAssist(false)} />}
    </div>
  );
}

function F({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="mb-3">
      <label className="label">{label}</label>
      {children}
      {hint && <div className="mt-0.5 text-[10.5px] text-ink-3">{hint}</div>}
    </div>
  );
}

function JournalPanel({ agentId, dirty }: { agentId: string; dirty: boolean }) {
  const q = useQuery({ queryKey: ["agent-journal", agentId], queryFn: () => api.agentJournal(agentId), enabled: !dirty, refetchInterval: 15000 });
  const [showPrime, setShowPrime] = useState(false);
  if (dirty) return null;
  const j = q.data;
  return (
    <div className="panel mt-6 p-4">
      <div className="mb-1 flex items-center justify-between">
        <div className="text-[13px] font-medium">Memory & past sessions</div>
        <button className="btn" style={{ padding: "1px 8px" }} onClick={() => setShowPrime(!showPrime)}>{showPrime ? "hide" : "what it is primed with"}</button>
      </div>
      <div className="mb-2 text-[11.5px] text-ink-3">
        Every session starts with its <span className="mono">memory/</span> files and the journal of what it did before, assembled by the engine; every session ends with a journal entry written for it. {j?.home_exists ? <>Home <span className="mono">{j.home}</span> · {j.memory_files.length} memory file{j.memory_files.length === 1 ? "" : "s"}.</> : <>Its home does not exist yet — it is created on the first run.</>}
      </div>
      {showPrime && j?.prime_preview && <pre className="code mb-3" style={{ maxHeight: "40vh" }}>{j.prime_preview}</pre>}
      {j?.entries.length ? (
        <div className="max-h-72 overflow-auto">
          {j.entries.map((e) => (
            <div key={e.run_id} className="border-t border-line py-1.5 text-[12px]">
              <div className="flex items-center gap-2 text-[10.5px] text-ink-3">
                <span className={clsx("status-dot", `s-${e.status}`)} /><span className="mono">{e.ts.slice(0, 16).replace("T", " ")}</span><span className="chip" style={{ padding: "0 5px" }}>{e.kind}</span>
                <a className="text-accent" href={`/runs/${e.run_id}`}>{e.run_id}</a>
                {e.cost_usd != null && <span className="mono">${e.cost_usd.toFixed(2)}</span>}
              </div>
              <div className="truncate text-ink-2">{e.task.split("\n")[0]}</div>
              <div className="line-clamp-2 text-ink-3">{e.summary}</div>
            </div>
          ))}
        </div>
      ) : (
        <div className="text-[12px] text-ink-3">No sessions yet.</div>
      )}
    </div>
  );
}
