// Who said what to whom: delegations to subagents and their replies, consults
// of standing agents and their answers, and the handoff notes between steps.
// All derived from the event stream + child runs — no extra instrumentation.

import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowRight, CornerDownLeft, FileText, Link2 } from "lucide-react";
import { api, type RunRow, type SwarmEvent } from "../lib/api";
import { fmtTime } from "../lib/format";

export interface Msg {
  id: string;
  ts: string;
  from: string;
  to: string;
  kind: "delegate" | "reply" | "consult" | "answer" | "tell" | "handoff" | "message" | "question" | "bus-answer" | "report" | "broadcast" | "task" | "channel" | "notice";
  title: string;
  body: string;
  phase?: string | null;
  item?: string | null;
  round?: number | null;
  path?: string;
  childRun?: string;
  pending?: boolean;
}

export function deriveMessages(events: SwarmEvent[], children: RunRow[], stepOwners: Record<string, string>): Msg[] {
  const out: Msg[] = [];
  const open = new Map<string, Msg>();
  for (const e of events) {
    if (e.kind === "agent.tool_use" && ["Agent", "Task"].includes(e.data.tool)) {
      const inp = e.data.input ?? {};
      const sub = String(inp.subagent_type || inp.agent || "subagent");
      const m: Msg = {
        id: e.id, ts: e.ts, from: e.agent_id ?? "lead", to: sub, kind: "delegate",
        title: String(inp.description || (String(inp.prompt || "").split("\n")[0] || "delegation")).slice(0, 120),
        body: String(inp.prompt || inp.description || ""), phase: e.phase_id, item: e.item, round: e.round, pending: true,
      };
      out.push(m);
      if (e.data.tool_use_id) open.set(e.data.tool_use_id, m);
    } else if (e.kind === "agent.tool_result" && e.data.tool_use_id && open.has(e.data.tool_use_id)) {
      const m = open.get(e.data.tool_use_id)!;
      m.pending = false;
      out.push({ id: e.id, ts: e.ts, from: m.to, to: m.from, kind: "reply", title: `${m.to} → ${m.from}${e.data.is_error ? " (error)" : ""}`, body: String(e.data.output || ""), phase: e.phase_id, item: e.item, round: e.round });
      open.delete(e.data.tool_use_id);
    } else if (e.kind === "message.sent") {
      const k = String(e.data.msg_kind || "message");
      const toBoard = String(e.data.to) === "*";
      out.push({ id: e.id, ts: e.ts, from: String(e.data.sender), to: toBoard ? "board" : String(e.data.to), kind: toBoard ? "notice" : k === "answer" ? "bus-answer" : (k as Msg["kind"]), title: String(e.data.text || "").split("\n")[0].slice(0, 160), body: String(e.data.text || ""), phase: e.phase_id, item: e.item, round: e.round });
    } else if (e.kind === "channel.opened") {
      out.push({ id: e.id, ts: e.ts, from: String(e.data.opened_by || "lead"), to: `${e.data.sender} → ${e.data.to}`, kind: "channel", title: `channel opened: ${e.data.sender} → ${e.data.to} (${e.data.chan_kind})${e.data.note ? " — " + e.data.note : ""}`, body: "", phase: e.phase_id });
    } else if (e.kind === "artifact.written" && String(e.data.artifact || "").startsWith("handoff_")) {
      const step = String(e.data.artifact).replace(/^handoff_/, "");
      out.push({ id: e.id, ts: e.ts, from: e.agent_id ?? stepOwners[step] ?? "lead", to: "next step", kind: "handoff", title: `handoff note · ${step}`, body: "", phase: e.phase_id, path: e.data.path });
    }
  }
  for (const c of children) {
    const agent = c.harness_id.replace(/^(ask|tell)_/, "");
    const isTell = c.kind === "delegate";
    out.push({ id: `q-${c.run_id}`, ts: c.created_at, from: "lead", to: agent, kind: isTell ? "tell" : "consult", title: `${isTell ? "task for" : "question to"} ${agent}`, body: c.question ?? "", childRun: c.run_id, pending: !c.finished_at });
    if (c.answer) out.push({ id: `a-${c.run_id}`, ts: c.finished_at ?? c.created_at, from: agent, to: "lead", kind: "answer", title: `${agent} answered`, body: c.answer, childRun: c.run_id });
  }
  return out.sort((a, b) => a.ts.localeCompare(b.ts));
}

export function Communication({ events, children, runId, stepOwners }: { events: SwarmEvent[]; children: RunRow[]; runId: string; stepOwners: Record<string, string> }) {
  const msgs = useMemo(() => deriveMessages(events, children, stepOwners), [events, children, stepOwners]);
  const participants = useMemo(() => {
    const m = new Map<string, number>();
    for (const x of msgs) { m.set(x.from, (m.get(x.from) ?? 0) + 1); if (x.to !== "next step") m.set(x.to, (m.get(x.to) ?? 0) + 1); }
    return Array.from(m.entries()).sort((a, b) => b[1] - a[1]);
  }, [msgs]);
  const [filter, setFilter] = useState<string | null>(null);
  const [showNotices, setShowNotices] = useState(true);
  const shown = (filter ? msgs.filter((m) => m.from === filter || m.to === filter) : msgs).filter((m) => showNotices || m.kind !== "notice");
  const pairs = useMemo(() => {
    const m = new Map<string, number>();
    for (const x of msgs) if (["delegate", "consult", "tell", "message", "question", "report", "broadcast", "task"].includes(x.kind)) { const k = `${x.from} → ${x.to}`; m.set(k, (m.get(k) ?? 0) + 1); }
    return Array.from(m.entries());
  }, [msgs]);
  const direct = msgs.filter((m) => ["message", "question", "bus-answer", "report", "broadcast", "task"].includes(m.kind)).length;
  const notices = msgs.filter((m) => m.kind === "notice").length;

  if (msgs.length === 0) return <div className="flex h-full items-center justify-center text-ink-3">No exchanges yet — delegations, direct messages between roles, consults of standing agents and handoff notes appear here as they happen.</div>;
  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex flex-wrap items-center gap-1 px-1">
        <button className={clsx("chip", !filter && "border-accent text-ink")} onClick={() => setFilter(null)}>everyone</button>
        {participants.map(([p, n]) => <button key={p} className={clsx("chip", filter === p && "border-accent text-ink")} onClick={() => setFilter(filter === p ? null : p)}>{p} <span className="text-ink-3">{n}</span></button>)}
        {notices > 0 && <button className={clsx("chip", showNotices && "border-ink-3 text-ink")} onClick={() => setShowNotices(!showNotices)}>📌 board {notices}</button>}
        <span className="ml-auto text-[11px] text-ink-3">{direct ? `${direct} direct · ` : ""}{pairs.map(([k, n]) => `${k} ×${n}`).join(" · ")}</span>
      </div>
      <div className="panel min-h-0 flex-1 overflow-auto p-3">
        {shown.map((m) => <Bubble key={m.id} m={m} runId={runId} />)}
      </div>
    </div>
  );
}

function Bubble({ m, runId }: { m: Msg; runId: string }) {
  const [open, setOpen] = useState(false);
  if (m.kind === "notice") {
    // Ambient: a full-width pinned note, not a conversation bubble.
    return (
      <div className="mb-2 flex items-start gap-2 rounded border border-dashed border-line-2 bg-panel-2/40 px-3 py-1.5 text-[12px]" onClick={() => setOpen(!open)}>
        <span className="text-[11px]">📌</span>
        <span className="mono shrink-0 text-[10.5px] text-ink-3">{fmtTime(m.ts)}</span>
        <span className="shrink-0 font-medium text-ink-2">{m.from}</span>
        <span className={clsx("min-w-0 flex-1 cursor-pointer", !open && "truncate")}>{open ? m.body : m.title}</span>
        {m.phase && <span className="shrink-0 text-[10.5px] text-ink-3">{m.phase}</span>}
      </div>
    );
  }
  const right = m.kind === "reply" || m.kind === "answer" || m.kind === "bus-answer";
  const isBus = ["message", "question", "bus-answer", "report", "broadcast", "task"].includes(m.kind);
  const tone = m.kind === "channel" ? "border-dashed border-line-2 bg-transparent" : isBus ? "border-ok/40" : m.kind === "consult" || m.kind === "answer" ? "border-wait/50" : m.kind === "tell" ? "border-warn/50" : m.kind === "handoff" ? "border-line-2" : "border-accent/40";
  const note = useQuery({ queryKey: ["artifact", runId, m.path], queryFn: () => api.artifact(runId, m.path!), enabled: open && !!m.path });
  const body = m.kind === "handoff" ? (note.data ?? "") : m.body;
  return (
    <div className={clsx("mb-2 flex", right ? "justify-end" : "justify-start")}>
      <div className={clsx("max-w-[78%] rounded-lg border bg-panel-2 px-3 py-2 text-[12px]", tone)}>
        <div className="mb-1 flex items-center gap-2 text-[10.5px] text-ink-3">
          <span className="mono">{fmtTime(m.ts)}</span>
          {m.kind === "handoff" ? <FileText size={11} /> : m.kind === "consult" || m.kind === "answer" || m.kind === "tell" ? <Link2 size={11} className="text-wait" /> : right ? <CornerDownLeft size={11} /> : <ArrowRight size={11} className="text-accent" />}
          <span className="font-medium text-ink-2">{m.from}</span><span>→</span><span className="font-medium text-ink-2">{m.to}</span>
          <span className={clsx("chip", isBus && "border-ok/50 text-ok")} style={{ padding: "0 5px", fontSize: 10 }}>{isBus ? `direct · ${m.kind === "bus-answer" ? "answer" : m.kind}` : m.kind}</span>
          {m.phase && <span>· {m.phase}{m.item ? `[${m.item}]` : ""}{m.round != null ? `#${m.round}` : ""}</span>}
          {m.pending && <span className="text-run">· in progress</span>}
          {m.childRun && <Link to={`/runs/${m.childRun}`} className="text-accent">open session ↗</Link>}
        </div>
        <div className="cursor-pointer" onClick={() => setOpen(!open)}>
          <div className={clsx(!open && "line-clamp-2")}>{m.title}{m.kind !== "handoff" && m.body && m.body !== m.title ? <span className="text-ink-2"> — {open ? "" : m.body.slice(0, 160)}</span> : null}</div>
          {open && body && <pre className="code mt-2" style={{ maxHeight: "40vh" }}>{body}</pre>}
          {open && m.kind === "handoff" && note.isLoading && <div className="text-ink-3">loading note…</div>}
        </div>
      </div>
    </div>
  );
}
