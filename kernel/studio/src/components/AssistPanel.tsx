// The editor's assistant: say what you want changed, a coding agent proposes it,
// you see what would change and apply it (then save as usual). Every message is a
// session on the studio's coding agent, in a copy of the library — the real
// definitions change only when you apply and save.

import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Check, ExternalLink, MessageSquarePlus, Send, Sparkles, X } from "lucide-react";
import { api, type AssistKind, type AssistProposal, type Turn } from "../lib/api";
import { useRunEvents } from "../lib/live";
import { useStudioCodingAgent } from "./ui";

/** Whether the assistant panel is open, remembered across editors. */
export function useAssistOpen(): [boolean, (v: boolean) => void] {
  const [open, setOpen] = useState(() => { try { return localStorage.getItem("swarm.assist.open") === "1"; } catch { return false; } });
  return [open, (v: boolean) => { setOpen(v); try { localStorage.setItem("swarm.assist.open", v ? "1" : "0"); } catch { /* private window */ } }];
}

/** The header button that opens it. */
export function AssistButton({ open, onClick }: { open: boolean; onClick: () => void }) {
  return <button type="button" className={clsx("btn btn-assist", open && "on")} title="Describe a change; a coding agent proposes it" onClick={onClick}><Sparkles size={13} /> Set up with Assistant</button>;
}

const HINTS: Record<AssistKind, string> = {
  team: "Add a reviewer who checks every source; the researcher should report to it.",
  process: "Make this a test-first process: tests are written and reviewed before any code.",
  agent: "It should keep a running list of open threads in its memory and re-read it every morning.",
  recipe: "Run this every weekday at 7 and send the result to Slack.",
};

export function AssistPanel({ kind, id, current, onApply, onClose }: {
  kind: AssistKind;
  id: string;
  current: object;
  onApply: (definition: Record<string, any>) => void;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const studioAgent = useStudioCodingAgent().replace(/^studio default: /, "");
  const [convId, setConvId] = useState<string | null>(null);
  const [fresh, setFresh] = useState(false);  // "new conversation": ignore the last one until the first message
  const [text, setText] = useState("");
  // What became of each proposal: applied or discarded. The newest one still open is what the next message builds on.
  const [settled, setSettledState] = useState<Record<string, "applied" | "discarded">>(loadSettled);
  const setSettled = (f: (s: Record<string, "applied" | "discarded">) => Record<string, "applied" | "discarded">) =>
    setSettledState((s) => { const n = f(s); saveSettled(n); return n; });
  const key = ["assist", kind, id, convId, fresh];
  const conv = useQuery({
    queryKey: key,
    queryFn: () => (fresh ? Promise.resolve(null) : api.assist(kind, id, convId)),
    refetchInterval: (q) => (q.state.data?.turns?.some((t) => t.status === "pending") ? 2000 : false),
  });
  useEffect(() => { if (conv.data && !convId) setConvId(conv.data.conv_id); }, [conv.data, convId]);
  const turns = conv.data?.turns ?? [];
  const pending = turns.find((t) => t.status === "pending");
  const open = [...turns].reverse().find((t) => t.proposal?.changed && t.proposal.definition && !settled[t.run_id!]);
  const bottom = useRef<HTMLDivElement>(null);
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth" }); }, [turns.length, !!pending]);

  const send = useMutation({
    mutationFn: () => api.assistSend(kind, id, { text, base: open?.proposal?.definition ?? current, conversation_id: fresh ? null : convId }),
    onSuccess: (c) => { setText(""); setFresh(false); setConvId(c.conv_id); qc.setQueryData(["assist", kind, id, c.conv_id, false], c); },
  });

  return (
    <aside aria-label="Assistant" className="flex min-h-0 w-[400px] shrink-0 flex-col border-l border-line bg-panel">
      <div className="flex h-10 shrink-0 items-center gap-2 border-b border-line px-3">
        <Sparkles size={14} className="text-accent" />
        <span className="text-[13px] font-medium">Assistant</span>
        <span className="truncate text-[11px] text-ink-3">on {studioAgent}</span>
        <div className="ml-auto flex items-center gap-1">
          <button type="button" className="btn" style={{ padding: "1px 7px" }} title="New conversation" disabled={!!pending} onClick={() => { setFresh(true); setConvId(null); }}><MessageSquarePlus size={12} /></button>
          <button type="button" className="btn" style={{ padding: "1px 7px" }} title="Close" onClick={onClose}><X size={12} /></button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-auto px-3 py-3">
        {turns.length === 0 && (
          <div className="pt-4 text-[12.5px] text-ink-2">
            <p>Say what you want, the way you would tell a colleague. The assistant reads your other definitions for reference, makes the change, and checks it; you see what would change before anything does.</p>
            <p className="mt-2 text-ink-3">For example: <i>“{HINTS[kind]}”</i></p>
            <p className="mt-2 text-[11px] text-ink-3">Each message is a session on {studioAgent}. It works in a copy of your library: nothing changes until you apply and save.</p>
          </div>
        )}
        {turns.map((t) => (
          <TurnView key={t.turn_id} t={t} current={current} isOpen={!pending && open?.turn_id === t.turn_id} revising={!!pending && open?.turn_id === t.turn_id} settled={t.run_id ? settled[t.run_id] : undefined}
            onApply={(d) => { onApply(d); setSettled((s) => ({ ...s, [t.run_id!]: "applied" })); }}
            onDiscard={() => setSettled((s) => ({ ...s, [t.run_id!]: "discarded" }))} />
        ))}
        <div ref={bottom} />
      </div>

      <form className="shrink-0 border-t border-line p-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) send.mutate(); }}>
        {open && <div className="mb-1 text-[10.5px] text-ink-3">Builds on the proposal above (not applied yet).</div>}
        <textarea className="textarea" rows={3} value={text} disabled={!!pending} onChange={(e) => setText(e.target.value)}
          placeholder={pending ? "working…" : "What should change?  (Ctrl+Enter to send)"} style={{ fontFamily: "var(--font-sans)" }}
          onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && text.trim() && !pending) send.mutate(); }} />
        <div className="mt-1 flex items-center justify-end">
          <button type="submit" className="btn btn-primary" disabled={!!pending || send.isPending || !text.trim()}><Send size={12} /> Send</button>
        </div>
        {send.isError && <div className="mt-1 text-[11.5px] text-err">{(send.error as Error).message}</div>}
      </form>
    </aside>
  );
}

// Remembered per browser, so a reload does not offer an applied proposal again.
const SETTLED_KEY = "swarm.assist.settled";
function loadSettled(): Record<string, "applied" | "discarded"> {
  try { return JSON.parse(localStorage.getItem(SETTLED_KEY) || "{}"); } catch { return {}; }
}
function saveSettled(s: Record<string, "applied" | "discarded">) {
  try { localStorage.setItem(SETTLED_KEY, JSON.stringify(Object.fromEntries(Object.entries(s).slice(-200)))); } catch { /* private window */ }
}

function TurnView({ t, current, isOpen, revising, settled, onApply, onDiscard }: {
  t: Turn & { proposal?: AssistProposal | null };
  current: object;
  isOpen: boolean;
  revising: boolean;
  settled?: "applied" | "discarded";
  onApply: (d: Record<string, any>) => void;
  onDiscard: () => void;
}) {
  if (t.role === "user") return <div className="mb-2 ml-8 rounded-lg border border-accent/30 bg-accent/15 px-3 py-2 text-[12.5px] whitespace-pre-wrap">{t.text}</div>;
  return (
    <div className="mb-3 mr-4 rounded-lg border border-line bg-panel-2/40 px-3 py-2 text-[12.5px]">
      {t.status === "pending" ? <Working runId={t.run_id!} live={!!t.live} /> : <div className="whitespace-pre-wrap leading-relaxed">{t.text}</div>}
      {t.run_id && <Link to={`/runs/${t.run_id}`} className="mt-1 flex items-center gap-1 text-[10.5px] text-ink-3 hover:text-accent"><ExternalLink size={10} /> session</Link>}
      {t.proposal && t.status !== "pending" && <ProposalView p={t.proposal} current={current} isOpen={isOpen} revising={revising} settled={settled} onApply={onApply} onDiscard={onDiscard} />}
    </div>
  );
}

function Working({ runId, live }: { runId: string; live: boolean }) {
  const { events } = useRunEvents(runId);
  const steps = events.filter((e) => e.kind === "agent.tool_use").slice(-4);
  return (
    <div className="text-ink-3">
      <div className="flex items-center gap-2"><span className="status-dot s-running" /> working… {live ? "" : "(queued)"}</div>
      {steps.map((e) => <div key={e.id} className="mono mt-0.5 truncate text-[10.5px]">{shorten(e.message)}</div>)}
    </div>
  );
}

const shorten = (m: string) => m.replace(/[A-Z]:\\[^ ]*?\\library\\/gi, "").replace(/\/[^ ]*?\/library\//g, "");

function ProposalView({ p, current, isOpen, revising, settled, onApply, onDiscard }: {
  p: AssistProposal;
  current: object;
  isOpen: boolean;
  revising: boolean;
  settled?: "applied" | "discarded";
  onApply: (d: Record<string, any>) => void;
  onDiscard: () => void;
}) {
  const changes = useMemo(() => (p.definition ? diff(current, p.definition) : []), [current, p.definition]);
  if (!p.changed && !p.problems.length) return null;
  return (
    <div className="mt-2 border-t border-line pt-2">
      {p.problems.length > 0 && (
        <div className="mb-2 text-[11.5px] text-warn">{p.problems.length} problem{p.problems.length > 1 ? "s" : ""} left: {p.problems.slice(0, 3).join("; ")}</div>
      )}
      {p.definition && p.changed && (
        <>
          <div className="mb-1 text-[11px] font-medium text-ink-2">{changes.length ? `Would change ${changes.length} thing${changes.length > 1 ? "s" : ""}` : "Same as the editor"}</div>
          <div className="max-h-64 overflow-auto">
            {changes.slice(0, 40).map((c) => (
              <div key={c.path} className="mb-1.5 text-[11.5px]">
                <div className="mono text-[10.5px] text-ink-3">{c.path}</div>
                {c.before !== undefined && <div className="line-clamp-3 text-err/80 line-through">{show(c.before)}</div>}
                {c.after !== undefined && <div className="line-clamp-6 whitespace-pre-wrap text-ok">{show(c.after)}</div>}
              </div>
            ))}
            {changes.length > 40 && <div className="text-[11px] text-ink-3">… and {changes.length - 40} more</div>}
          </div>
          {settled ? (
            <div className="mt-1 flex items-center gap-1 text-[11px] text-ink-3">{settled === "applied" ? <><Check size={11} className="text-ok" /> applied — save the editor to keep it</> : "discarded"}</div>
          ) : isOpen && changes.length > 0 ? (
            <div className="mt-2 flex gap-2">
              <button type="button" className="btn btn-primary" onClick={() => onApply(p.definition!)}><Check size={12} /> Apply</button>
              <button type="button" className="btn" onClick={onDiscard}>Discard</button>
            </div>
          ) : revising ? <div className="mt-1 text-[11px] text-ink-3">being revised by your next message…</div>
            : !isOpen ? <div className="mt-1 text-[11px] text-ink-3">superseded by a later proposal</div> : null}
        </>
      )}
    </div>
  );
}

const show = (v: unknown) => (typeof v === "string" ? v || "(empty)" : v === null ? "(none)" : JSON.stringify(v));

type Change = { path: string; before?: unknown; after?: unknown };
const DERIVED = new Set(["problems", "mode", "external_roles", "lead_ref", "processes", "runs", "fit", "default_team_name", "who", "who_name", "who_icon", "process_name", "schedule_text", "next_fire", "ready", "home_exists", "used_by", "layout", "fresh_context_per_step"]);
const empty = (v: unknown) => v === undefined || v === null || v === "" || (Array.isArray(v) && v.length === 0) || (typeof v === "object" && v !== null && !Array.isArray(v) && Object.keys(v).length === 0);

/** What differs, as readable paths: lists of things with an id are matched by id ("roles › reviewer › instructions"). */
export function diff(a: unknown, b: unknown, path = ""): Change[] {
  if (empty(a) && empty(b)) return [];
  if (Array.isArray(a) || Array.isArray(b)) {
    const xa = (Array.isArray(a) ? a : []) as any[], xb = (Array.isArray(b) ? b : []) as any[];
    const ids = [...xa, ...xb].every((x) => x && typeof x === "object" && typeof x.id === "string");
    if (!ids) return JSON.stringify(xa) === JSON.stringify(xb) ? [] : [{ path: path || "(all)", before: xa.length ? xa : undefined, after: xb }];
    const out: Change[] = [];
    const byA = new Map(xa.map((x) => [x.id, x])), byB = new Map(xb.map((x) => [x.id, x]));
    for (const x of xb) {
      const p = `${path} › ${x.label || x.title || x.id}`.replace(/^ › /, "");
      if (!byA.has(x.id)) out.push({ path: `${p} (new)`, after: x.instructions || x.description || x.title || x.id });
      else out.push(...diff(byA.get(x.id), x, p));
    }
    for (const x of xa) if (!byB.has(x.id)) out.push({ path: `${path} › ${x.label || x.title || x.id} (removed)`.replace(/^ › /, ""), before: x.id });
    const order = (xs: any[]) => xs.filter((x) => byA.has(x.id) && byB.has(x.id)).map((x) => x.id).join(",");
    if (order(xa) !== order(xb)) out.push({ path: `${path || "(all)"} (order)`, after: xb.map((x) => x.id).join(" → ") });
    return out;
  }
  if (a && b && typeof a === "object" && typeof b === "object") {
    const out: Change[] = [];
    for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) {
      if (!path && DERIVED.has(k)) continue;
      out.push(...diff((a as any)[k], (b as any)[k], path ? `${path} › ${k}` : k));
    }
    return out;
  }
  if (JSON.stringify(a ?? null) === JSON.stringify(b ?? null) || (empty(a) && empty(b))) return [];
  return [{ path: path || "(value)", before: empty(a) ? undefined : a, after: b }];
}
