// Changing a definition with the assistant: say what should change, a coding agent proposes it in
// a copy of the library, you see what would change, Apply puts it into the editor, Save keeps it.

import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Check, MessageSquarePlus, Sparkles } from "lucide-react";
import { api, type AssistKind, type AssistProposal, type Turn } from "../../lib/api";
import { useRunEvents } from "../../lib/live";
import { Button, Callout, Drawer, IconButton, Markdown, Spinner, Textarea, humanize, plural } from "../../ds";

const HINTS: Record<AssistKind, string> = {
  team: "Add a security reviewer who checks every change that touches authentication; the lead consults it before the final report.",
  process: "After implementing, add a step that regenerates the OpenAPI client and checks it with the build floor.",
  agent: "It should keep a running list of open threads in its memory and re-read it at the start of every session.",
  recipe: "Run this every weekday at 7 and send the result to Slack.",
};

export function AssistButton({ onClick }: { onClick: () => void }) {
  return <Button icon={<Sparkles size={14} />} onClick={onClick}>Change with the assistant</Button>;
}

export function AssistDrawer({ open, onClose, kind, id, name, current, onApply }: {
  open: boolean; onClose: () => void; kind: AssistKind; id: string; name: string; current: object; onApply: (definition: Record<string, any>) => void;
}) {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: ["settings"], queryFn: api.settings, enabled: open });
  const agent = settings.data?.coding_agent;
  const [convId, setConvId] = useState<string | null>(null);
  const [fresh, setFresh] = useState(false);
  const [text, setText] = useState("");
  const [settled, setSettled] = useState<Record<string, "applied" | "discarded">>(loadSettled);
  const settle = (runId: string, v: "applied" | "discarded") => setSettled((s) => { const n = { ...s, [runId]: v }; saveSettled(n); return n; });
  const conv = useQuery({
    queryKey: ["assist", kind, id, convId, fresh],
    queryFn: () => (fresh ? Promise.resolve(null) : api.assist(kind, id, convId)),
    enabled: open,
    refetchInterval: (q) => (q.state.data?.turns?.some((t) => t.status === "pending") ? 2500 : false),
  });
  useEffect(() => { if (conv.data && !convId) setConvId(conv.data.conv_id); }, [conv.data, convId]);
  const turns = conv.data?.turns ?? [];
  const pending = turns.find((t) => t.status === "pending");
  const latest = [...turns].reverse().find((t) => t.proposal?.changed && t.proposal.definition && t.run_id && !settled[t.run_id]);
  const bottom = useRef<HTMLDivElement>(null);
  useEffect(() => { bottom.current?.scrollIntoView({ block: "end" }); }, [turns.length, !!pending, open]);
  const send = useMutation({
    mutationFn: () => api.assistSend(kind, id, { text, base: latest?.proposal?.definition ?? current, conversation_id: fresh ? null : convId }),
    onSuccess: (c) => { setText(""); setFresh(false); setConvId(c.conv_id); qc.setQueryData(["assist", kind, id, c.conv_id, false], c); },
  });
  const agentName = agent ? `${humanize(agent.provider)}${agent.model ? ` (${agent.model})` : ""}` : "the factory's coding agent";

  return (
    <Drawer open={open} onClose={onClose} width={560} title={<span className="inline-flex items-center gap-2"><Sparkles size={15} className="text-brand" />Change {name} with the assistant</span>}>
      <div className="flex h-full flex-col">
        <div className="mb-3 flex items-center gap-2 text-[12.5px] text-ink-3">
          <span className="flex-1">Each message is a session on {agentName}, in a copy of the library. Nothing changes until you apply and save.</span>
          {turns.length > 0 && <IconButton label="Start a new conversation" disabled={!!pending} onClick={() => { setFresh(true); setConvId(null); }}><MessageSquarePlus size={15} /></IconButton>}
        </div>
        <div className="min-h-0 flex-1 space-y-3">
          {turns.length === 0 && (
            <div className="rounded-[var(--radius-md)] bg-sunk px-4 py-3.5 text-[13px] text-ink-2">
              <p>Describe the change the way you would tell a colleague. The assistant reads the factory's other definitions, makes the change and checks it. You see what would change before anything does.</p>
              <p className="mt-2 text-ink-3">For example: “{HINTS[kind]}”</p>
            </div>
          )}
          {turns.map((t) => (
            <TurnView key={t.turn_id} t={t} current={current}
              state={t.run_id && settled[t.run_id] ? settled[t.run_id] : pending ? (latest?.turn_id === t.turn_id ? "revising" : "old") : latest?.turn_id === t.turn_id ? "open" : "old"}
              onApply={(d) => { onApply(d); settle(t.run_id!, "applied"); }}
              onDiscard={() => settle(t.run_id!, "discarded")} />
          ))}
          <div ref={bottom} />
        </div>
        <form className="sticky bottom-0 mt-4 border-t border-rule bg-surface pt-3" onSubmit={(e) => { e.preventDefault(); if (text.trim()) send.mutate(); }}>
          {latest && !pending && <div className="mb-1.5 text-[12px] text-ink-3">Your next message builds on the proposal above.</div>}
          <Textarea rows={3} aria-label="What should change" value={text} disabled={!!pending} onChange={(e) => setText(e.target.value)}
            placeholder={pending ? "The assistant is working…" : "What should change?"}
            onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && text.trim() && !pending) send.mutate(); }} />
          <div className="mt-2 flex items-center gap-2">
            {send.isError && <span className="min-w-0 flex-1 text-[12.5px] text-fail">{(send.error as Error).message}</span>}
            <span className="ml-auto text-[12px] text-ink-3">Ctrl+Enter sends</span>
            <Button type="submit" variant="primary" busy={send.isPending} disabled={!!pending || !text.trim()}>Send</Button>
          </div>
        </form>
      </div>
    </Drawer>
  );
}

type TurnState = "open" | "revising" | "old" | "applied" | "discarded";

function TurnView({ t, current, state, onApply, onDiscard }: { t: Turn & { proposal?: AssistProposal | null }; current: object; state: TurnState; onApply: (d: Record<string, any>) => void; onDiscard: () => void }) {
  if (t.role === "user") return <div className="ml-10 whitespace-pre-wrap rounded-[var(--radius-md)] bg-brand-soft px-3.5 py-2.5 text-[13px] text-ink">{t.text}</div>;
  return (
    <div className="mr-6 rounded-[var(--radius-md)] border border-rule px-3.5 py-3 text-[13px]">
      {t.status === "pending" ? <Working runId={t.run_id!} live={!!t.live} /> : t.text ? <Markdown text={t.text} /> : <span className="text-ink-3">{t.status === "failed" ? "The session failed." : "No reply."}</span>}
      {t.run_id && <Link to={`/work/${t.run_id}`} className="mt-2 inline-block text-[12px] text-ink-3 hover:text-ink hover:underline">Open the session</Link>}
      {t.proposal && t.status !== "pending" && <Proposal p={t.proposal} current={current} state={state} onApply={onApply} onDiscard={onDiscard} />}
    </div>
  );
}

function Working({ runId, live }: { runId: string; live: boolean }) {
  const { events } = useRunEvents(runId);
  const tools = events.filter((e) => e.kind === "agent.tool_use").slice(-3);
  return (
    <div>
      <Spinner label={live ? "Working on it" : "Waiting for a free slot"} />
      {tools.map((e) => <div key={e.id} className="mt-1 truncate font-mono text-[11.5px] text-ink-3">{e.message.replace(/[A-Z]:\\[^ ]*?\\library\\/gi, "").replace(/\/[^ ]*?\/library\//g, "")}</div>)}
    </div>
  );
}

function Proposal({ p, current, state, onApply, onDiscard }: { p: AssistProposal; current: object; state: TurnState; onApply: (d: Record<string, any>) => void; onDiscard: () => void }) {
  const changes = useMemo(() => (p.definition ? diff(current, p.definition) : []), [current, p.definition]);
  if (!p.changed && !p.problems.length) return null;
  return (
    <div className="mt-3 border-t border-rule pt-3">
      {p.problems.length > 0 && <div className="mb-2"><Callout tone="warn" title={`${plural(p.problems.length, "problem")} left in the proposal`}>{p.problems.slice(0, 4).join("; ")}</Callout></div>}
      {p.definition && p.changed && (
        <>
          <div className="mb-2 text-[12.5px] font-medium text-ink">{changes.length ? `Would change ${plural(changes.length, "thing")}` : "Same as what is in the editor now"}</div>
          <div className="max-h-80 space-y-2 overflow-auto">
            {changes.slice(0, 40).map((c) => (
              <div key={c.path} className="rounded-[var(--radius-sm)] bg-sunk px-3 py-2 text-[12.5px]">
                <div className="mb-0.5 text-[12px] text-ink-3">{c.path}</div>
                {c.before !== undefined && <div className="line-clamp-3 whitespace-pre-wrap text-fail line-through decoration-fail/50">{show(c.before)}</div>}
                {c.after !== undefined && <div className="line-clamp-6 whitespace-pre-wrap text-pass">{show(c.after)}</div>}
              </div>
            ))}
            {changes.length > 40 && <div className="text-[12px] text-ink-3">and {changes.length - 40} more</div>}
          </div>
          <div className={clsx("mt-3 flex items-center gap-2 text-[12.5px] text-ink-3")}>
            {state === "applied" ? <><Check size={14} className="text-pass" />Applied to the editor. Save to keep it.</>
              : state === "discarded" ? "Discarded."
                : state === "open" && changes.length ? <><Button size="sm" variant="primary" onClick={() => onApply(p.definition!)}>Apply to the editor</Button><Button size="sm" variant="ghost" onClick={onDiscard}>Discard</Button></>
                  : state === "revising" ? "Being revised by your next message."
                    : state === "old" ? "Replaced by a later proposal." : null}
          </div>
        </>
      )}
    </div>
  );
}

const SETTLED_KEY = "factory.assist.settled";
function loadSettled(): Record<string, "applied" | "discarded"> {
  try { return JSON.parse(localStorage.getItem(SETTLED_KEY) || "{}"); } catch { return {}; }
}
function saveSettled(s: Record<string, "applied" | "discarded">) {
  try { localStorage.setItem(SETTLED_KEY, JSON.stringify(Object.fromEntries(Object.entries(s).slice(-200)))); } catch { /* private window */ }
}

const show = (v: unknown) => (typeof v === "string" ? v || "(empty)" : v === null ? "(none)" : Array.isArray(v) && v.every((x) => typeof x === "string") ? v.join("\n") : JSON.stringify(v));

type Change = { path: string; before?: unknown; after?: unknown };
const DERIVED = new Set(["problems", "mode", "external_roles", "lead_ref", "processes", "runs", "fit", "default_team_name", "who", "who_name", "who_icon", "process_name", "schedule_text", "next_fire", "ready", "home_exists", "used_by", "layout", "fresh_context_per_step", "files"]);
const NAMES: Record<string, string> = { instructions: "instructions", done_when: "done when", assign: "who does it", check: "checks", only_if: "only if", for_each: "for each", repeat_until: "repeat until", repeat_times: "at most", may_delegate_to: "may delegate to", may_consult: "may consult", lead_instructions: "notes for the lead", description: "what it is for" };
const empty = (v: unknown) => v === undefined || v === null || v === "" || (Array.isArray(v) && v.length === 0) || (typeof v === "object" && v !== null && !Array.isArray(v) && Object.keys(v).length === 0);

/** What differs, as readable paths; lists of things with an id are matched by id ("roles › reviewer › instructions"). */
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
    for (const x of xa) if (!byB.has(x.id)) out.push({ path: `${path} › ${x.label || x.title || x.id} (removed)`.replace(/^ › /, ""), before: x.title || x.label || x.id });
    const order = (xs: any[]) => xs.filter((x) => byA.has(x.id) && byB.has(x.id)).map((x) => x.id).join(",");
    if (order(xa) !== order(xb)) out.push({ path: `${path || "(all)"} (new order)`, after: xb.map((x) => x.title || x.label || x.id).join(", then ") });
    return out;
  }
  if (a && b && typeof a === "object" && typeof b === "object") {
    const out: Change[] = [];
    for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) {
      if (!path && DERIVED.has(k)) continue;
      const name = NAMES[k] ?? k.replace(/_/g, " ");
      out.push(...diff((a as any)[k], (b as any)[k], path ? `${path} › ${name}` : name));
    }
    return out;
  }
  if (JSON.stringify(a ?? null) === JSON.stringify(b ?? null) || (empty(a) && empty(b))) return [];
  return [{ path: path || "(value)", before: empty(a) ? undefined : a, after: b }];
}
