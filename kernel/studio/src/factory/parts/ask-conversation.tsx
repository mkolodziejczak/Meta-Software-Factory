// One conversation: the person's messages and the agent's replies (each reply is a real run),
// a composer (Ctrl+Enter sends), rename and delete. A draft (/ask/new) becomes a conversation
// when its first message is sent, so no empty threads pile up.

import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, Check, CircleAlert, Loader2, Pencil, Send, Trash2, X } from "lucide-react";
import { api, type Conversation, type Turn } from "../../lib/api";
import { useSystem } from "../../modules/registry";
import { Button, Callout, Dialog, ErrorNote, IconButton, Input, Kbd, Loading, Markdown, Select, Textarea, clock, dateTime, since, useToast } from "../../ds";
import { useWho, type WhoOption } from "./ask-who";

const EXAMPLES = [
  "How is this project built and tested?",
  "What did the last piece of work change, and why?",
  "Where would I start to add a new feature here?",
  "Which parts of the code are risky to change?",
];

// ---------------------------------------------------------------------------
// An existing conversation
// ---------------------------------------------------------------------------

export function ConversationView({ id }: { id: string }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const toast = useToast();
  const who = useWho();
  const sys = useSystem();
  const conv = useQuery({
    queryKey: ["conversation", id],
    queryFn: () => api.conversation(id),
    refetchInterval: (q) => (q.state.data?.turns?.some((t) => t.status === "pending" || t.status === "waiting") ? 2500 : 15000),
  });
  const [confirmDelete, setConfirmDelete] = useState(false);
  const del = useMutation({
    mutationFn: () => api.deleteConversation(id),
    onSuccess: () => { toast("Conversation deleted", "pass"); qc.invalidateQueries({ queryKey: ["conversations"] }); nav("/ask"); },
    onError: (e) => toast(`Not deleted: ${(e as Error).message}`, "fail"),
  });

  if (conv.isError) return <div className="p-8"><ErrorNote error={conv.error} retry={() => conv.refetch()} /></div>;
  if (!conv.data) return <div className="p-8"><Loading rows={3} /></div>;
  const c = conv.data;
  const turns = c.turns ?? [];
  const w = who.find(c.who);
  const pending = turns.some((t) => t.status === "pending");

  return (
    <div className="flex h-full min-h-0 flex-col">
      <ConversationHeader c={c} who={w} whoLabel={who.label(c.who)} onDelete={() => setConfirmDelete(true)} />
      <Messages turns={turns} who={w} whoLabel={who.label(c.who)} empty={<Intro who={w} />} />
      <Composer
        key={id}
        disabled={pending}
        placeholder={pending ? "Waiting for the reply…" : `Message ${who.label(c.who)}`}
        onSend={async (text) => {
          const f = sys.data?.factory;
          const ws = c.workspace || (w?.kind === "agent" ? null : f?.default_workspace || f?.workspaces?.[0]?.abs_path || null);
          const updated = await api.sendMessage(id, text, ws);
          qc.setQueryData(["conversation", id], updated);
          qc.invalidateQueries({ queryKey: ["conversations"] });
        }}
        needsWorkspace={!c.workspace && w?.kind !== "agent"}
      />
      <Dialog open={confirmDelete} onClose={() => setConfirmDelete(false)} title="Delete this conversation?"
        description="The messages go away. The runs that wrote the replies stay in Work."
        footer={<><Button variant="ghost" onClick={() => setConfirmDelete(false)}>Cancel</Button><Button variant="danger" busy={del.isPending} onClick={() => del.mutate()}>Delete conversation</Button></>}>
        <div className="text-[13.5px] text-ink">{c.title || "New conversation"}</div>
      </Dialog>
    </div>
  );
}

function ConversationHeader({ c, who, whoLabel, onDelete }: { c: Conversation; who?: WhoOption; whoLabel: string; onDelete: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(c.title ?? "");
  useEffect(() => { if (!editing) setTitle(c.title ?? ""); }, [c.title, editing]);
  const rename = useMutation({
    mutationFn: (t: string) => api.renameConversation(c.conv_id, t),
    onSuccess: () => {
      toast("Renamed", "pass");
      setEditing(false);
      qc.invalidateQueries({ queryKey: ["conversation", c.conv_id] });
      qc.invalidateQueries({ queryKey: ["conversations"] });
    },
    onError: (e) => toast(`Not renamed: ${(e as Error).message}`, "fail"),
  });
  const save = () => { const t = title.trim(); if (t && t !== c.title) rename.mutate(t); else setEditing(false); };
  return (
    <div className="flex shrink-0 items-center gap-3 border-b border-rule bg-surface px-6 py-3.5">
      <WhoMark who={who} />
      <div className="min-w-0 flex-1">
        {editing ? (
          <form className="flex items-center gap-1.5" onSubmit={(e) => { e.preventDefault(); save(); }}>
            <Input autoFocus value={title} onChange={(e) => setTitle(e.target.value)} aria-label="Conversation title" className="h-8 max-w-[520px] text-[14px]"
              onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setEditing(false); } }} />
            <IconButton label="Save title" type="submit" disabled={rename.isPending}><Check size={15} /></IconButton>
            <IconButton label="Cancel" type="button" onClick={() => setEditing(false)}><X size={15} /></IconButton>
          </form>
        ) : (
          <h1 className="truncate text-[15.5px] font-[650] text-ink" title={c.title ?? undefined}>{c.title || "New conversation"}</h1>
        )}
        <div className="truncate text-[12.5px] text-ink-3">
          With {whoLabel}{who ? ` · ${who.answers.toLowerCase()}` : ""} · started {since(c.created_at)}
        </div>
      </div>
      {!editing && <IconButton label="Rename" onClick={() => setEditing(true)}><Pencil size={15} /></IconButton>}
      <IconButton label="Delete conversation" onClick={onDelete}><Trash2 size={15} /></IconButton>
    </div>
  );
}

export function WhoMark({ who, size = 32 }: { who?: WhoOption; size?: number }) {
  return (
    <span className="flex shrink-0 items-center justify-center rounded-full border border-rule bg-sunk text-[15px]" style={{ width: size, height: size }} aria-hidden>
      {who?.icon || (who?.name ?? "?").slice(0, 1).toUpperCase()}
    </span>
  );
}

// ---------------------------------------------------------------------------
// Messages
// ---------------------------------------------------------------------------

function Messages({ turns, who, whoLabel, empty }: { turns: Turn[]; who?: WhoOption; whoLabel: string; empty: ReactNode }) {
  const end = useRef<HTMLDivElement>(null);
  const last = turns[turns.length - 1];
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [turns.length, last?.status]);
  return (
    <div className="min-h-0 flex-1 overflow-y-auto" aria-live="polite">
      <div className="mx-auto max-w-[780px] px-6 py-6">
        {turns.length === 0 ? empty : turns.map((t) => t.role === "user" ? <UserMessage key={t.turn_id} t={t} /> : <AgentMessage key={t.turn_id} t={t} who={who} whoLabel={whoLabel} />)}
        <div ref={end} />
      </div>
    </div>
  );
}

function UserMessage({ t }: { t: Turn }) {
  return (
    <div className="mb-5 flex justify-end">
      <div className="max-w-[85%]">
        <div className="whitespace-pre-wrap rounded-[var(--radius-md)] rounded-br-[4px] bg-brand-soft px-4 py-2.5 text-[14px] leading-relaxed text-ink">{t.text}</div>
        <div className="mt-1 text-right text-[11.5px] text-ink-3" title={dateTime(t.created_at)}>You · {clock(t.created_at)}</div>
      </div>
    </div>
  );
}

function AgentMessage({ t, who, whoLabel }: { t: Turn; who?: WhoOption; whoLabel: string }) {
  const runLink = t.run_id ? <Link to={`/work/${t.run_id}`} className="inline-flex items-center gap-0.5 text-brand-ink hover:underline">{t.status === "pending" ? "Watch it work" : "Open the run"}<ArrowUpRight size={12} /></Link> : null;
  return (
    <div className="mb-6 flex gap-3">
      <WhoMark who={who} size={28} />
      <div className="min-w-0 flex-1">
        <div className="mb-1 flex flex-wrap items-baseline gap-x-2 text-[12px] text-ink-3">
          <span className="font-medium text-ink-2">{whoLabel}</span>
          <span title={dateTime(t.created_at)}>{clock(t.created_at)}</span>
          {runLink}
        </div>
        {t.status === "pending" ? (
          <div className="inline-flex items-center gap-2 rounded-[var(--radius-md)] border border-rule bg-surface px-4 py-2.5 text-[13.5px] text-ink-2">
            <Loader2 size={14} className="animate-spin text-run" />
            {t.live ? "Thinking… reading the project to answer" : "Queued: it starts when a slot is free"}
          </div>
        ) : t.status === "waiting" ? (
          <Callout tone="wait" title="It needs an answer from you first" action={<Link to="/inbox"><Button size="sm">Answer in Inbox</Button></Link>}>
            {t.text || "The agent asked a question while answering."}
          </Callout>
        ) : t.status === "failed" ? (
          <div className="flex gap-2 rounded-[var(--radius-md)] bg-fail-soft px-4 py-3 text-[13.5px]">
            <CircleAlert size={16} className="mt-0.5 shrink-0 text-fail" />
            <div className="min-w-0">
              <div className="font-medium text-ink">No answer: the run that should reply failed</div>
              {t.text && <div className="mt-1 whitespace-pre-wrap text-ink-2">{t.text}</div>}
              <div className="mt-1 text-ink-2">Open the run to see what went wrong, then send your message again.</div>
            </div>
          </div>
        ) : (
          <div className="rounded-[var(--radius-md)] rounded-tl-[4px] border border-rule bg-surface px-4 py-3 text-[14px]">
            <Markdown text={t.text || "(an empty reply)"} className="[&>*:first-child]:mt-0 [&>*:last-child]:mb-0" />
          </div>
        )}
      </div>
    </div>
  );
}

function Intro({ who }: { who?: WhoOption }) {
  return (
    <div className="py-6 text-[13.5px] text-ink-2">
      <div className="mb-3 flex items-center gap-3">
        <WhoMark who={who} size={40} />
        <div>
          <div className="text-[15px] font-[650] text-ink">Ask {who?.name ?? "the team"}</div>
          {who && <div className="text-[12.5px] text-ink-3">{who.answers}</div>}
        </div>
      </div>
      <p className="max-w-[62ch]">
        Ask about the project or past work: how something works, why a run made a choice, what is risky, what to do next.
        Every reply is a real run that reads the code and the factory's knowledge, so it takes a minute and costs like one.
        Earlier messages travel with each new one.
      </p>
      <p className="mt-2 max-w-[62ch]">It answers; it does not change code. For changes, <Link to="/work/new" className="text-brand-ink hover:underline">start new work</Link>.</p>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Composer
// ---------------------------------------------------------------------------

function Composer({ onSend, disabled, placeholder, needsWorkspace, examples }: {
  onSend: (text: string) => Promise<void>; disabled?: boolean; placeholder: string; needsWorkspace?: boolean; examples?: boolean;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { ref.current?.focus(); }, []);
  const send = async () => {
    const t = text.trim();
    if (!t || busy || disabled) return;
    setBusy(true);
    setError(null);
    try {
      await onSend(t);
      setText("");
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="shrink-0 border-t border-rule bg-surface">
      <form className="mx-auto max-w-[780px] px-6 py-4" onSubmit={(e) => { e.preventDefault(); void send(); }}>
        {examples && !text && (
          <div className="mb-3 flex flex-wrap gap-1.5">
            {EXAMPLES.map((x) => (
              <button key={x} type="button" onClick={() => { setText(x); ref.current?.focus(); }}
                className="rounded-full border border-rule bg-surface px-3 py-1 text-[12.5px] text-ink-2 transition-colors hover:border-rule-strong hover:text-ink">{x}</button>
            ))}
          </div>
        )}
        {error && <div className="mb-3"><Callout tone="fail" title="Not sent">{error}</Callout></div>}
        <div className={`rounded-[var(--radius-md)] border border-rule-strong focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/15 ${disabled ? "bg-sunk" : "bg-surface"}`}>
          <Textarea ref={ref} rows={3} value={text} disabled={disabled} placeholder={placeholder} aria-label="Message"
            className="resize-none border-0! bg-transparent! text-[14px] shadow-none! ring-0! outline-none!"
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void send(); } }} />
          <div className="flex items-center gap-3 px-3 pb-2.5">
            <span className="min-w-0 flex-1 truncate text-[12px] text-ink-3">
              {disabled ? "You can write again when the reply is in." : <><Kbd>Ctrl</Kbd> <Kbd>Enter</Kbd> to send{needsWorkspace ? " · it reads the factory's main workspace" : ""}</>}
            </span>
            <Button type="submit" variant="primary" size="sm" icon={<Send size={13} />} busy={busy} disabled={disabled || !text.trim()}>Send</Button>
          </div>
        </div>
      </form>
    </div>
  );
}

function describeError(e: unknown): string {
  const m = String((e as Error)?.message ?? e);
  if (m.includes("still answering")) return "It is still answering your previous message. Wait for the reply, then send this one.";
  if (m.includes("workspace")) return `${m}. Pick the workspace the agent should read.`;
  if (m.includes("problems")) {
    try { return `The team cannot run: ${(JSON.parse(m).problems as string[]).join("; ")}. Fix it under Factory, Roles.`; } catch { /* fall through */ }
  }
  return m;
}

// ---------------------------------------------------------------------------
// A new conversation (draft until the first message)
// ---------------------------------------------------------------------------

export function NewConversation({ initialWho }: { initialWho?: string | null }) {
  const nav = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const who = useWho();
  const sys = useSystem();
  const f = sys.data?.factory;
  const workspaces = (f?.workspaces ?? []).filter((w) => w.exists);
  const [value, setValue] = useState<string>(initialWho ?? "");
  const [workspace, setWorkspace] = useState<string>("");
  useEffect(() => { if (!value && who.fallback) setValue(initialWho && who.find(initialWho) ? initialWho : who.fallback); }, [who.fallback, initialWho, value, who]);
  const defaultWs = f?.default_workspace || workspaces[0]?.abs_path || "";
  const chosen = who.find(value);
  if (who.loading) return <div className="p-8"><Loading rows={2} /></div>;
  if (!who.options.length) {
    return <div className="p-8"><Callout tone="warn" title="Nobody to ask yet">This factory has no team. Add one under <Link className="text-brand-ink underline" to="/factory/roles">Factory, Roles</Link>.</Callout></div>;
  }
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-3 border-b border-rule bg-surface px-6 py-3">
        <h1 className="text-[15.5px] font-[650] text-ink">New conversation</h1>
        <label className="ml-auto flex items-center gap-2 text-[13px] text-ink-2">
          Ask
          <Select value={value} onChange={(e) => setValue(e.target.value)} className="h-8 w-auto min-w-[200px] text-[13px]" aria-label="Who to ask">
            {who.options.some((o) => o.kind === "team") && <optgroup label="Teams">{who.options.filter((o) => o.kind === "team").map((o) => <option key={o.value} value={o.value}>{o.name}</option>)}</optgroup>}
            {who.options.some((o) => o.kind === "agent") && <optgroup label="Standing agents">{who.options.filter((o) => o.kind === "agent").map((o) => <option key={o.value} value={o.value}>{o.name}</option>)}</optgroup>}
          </Select>
        </label>
        {workspaces.length > 1 && chosen?.kind !== "agent" && (
          <label className="flex items-center gap-2 text-[13px] text-ink-2">
            about
            <Select value={workspace || defaultWs} onChange={(e) => setWorkspace(e.target.value)} className="h-8 w-auto text-[13px]" aria-label="Workspace">
              {f?.default_workspace && !workspaces.some((w) => w.abs_path === f.default_workspace) && <option value={f.default_workspace}>All repositories</option>}
              {workspaces.map((w) => <option key={w.id} value={w.abs_path}>{w.id}</option>)}
            </Select>
          </label>
        )}
      </div>
      <Messages turns={[]} who={chosen} whoLabel={who.label(value)} empty={<Intro who={chosen} />} />
      <Composer
        examples
        placeholder={`Message ${who.label(value)}`}
        onSend={async (text) => {
          const ws = chosen?.kind === "agent" ? null : (workspace || defaultWs || null);
          const c = await api.createConversation({ who: value, workspace: ws });
          try {
            const sent = await api.sendMessage(c.conv_id, text, ws);
            qc.setQueryData(["conversation", c.conv_id], sent);
          } catch (e) {
            await api.deleteConversation(c.conv_id).catch(() => undefined);
            throw e;
          }
          qc.invalidateQueries({ queryKey: ["conversations"] });
          toast("Sent; the answer is on its way", "pass");
          nav(`/ask/${c.conv_id}`, { replace: true });
        }}
      />
    </div>
  );
}

