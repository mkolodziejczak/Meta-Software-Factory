// The list of conversations: title, who, the last message and when.

import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { Loader2, MessageSquare, Search } from "lucide-react";
import { api, type Conversation } from "../../lib/api";
import { ErrorNote, Input, Skeleton, since } from "../../ds";
import { plainText, useWho } from "./ask-who";

/** How many rows fetch their last message (the list API carries titles only). */
const PREVIEWS = 40;

export function ThreadList({ activeId }: { activeId?: string }) {
  const list = useQuery({ queryKey: ["conversations"], queryFn: () => api.conversations(), refetchInterval: 5000 });
  const who = useWho();
  const [filter, setFilter] = useState("");
  const rows = useMemo(() => {
    const f = filter.trim().toLowerCase();
    const all = list.data ?? [];
    return f ? all.filter((c) => `${c.title ?? ""} ${who.label(c.who)}`.toLowerCase().includes(f)) : all;
  }, [list.data, filter, who]);

  if (list.isError) return <div className="p-4"><ErrorNote error={list.error} retry={() => list.refetch()} /></div>;
  if (!list.data) return <div className="space-y-2 p-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-14 w-full" />)}</div>;
  if (!list.data.length) {
    return (
      <div className="px-5 py-6 text-[13px] text-ink-2">
        <MessageSquare size={18} className="mb-2 text-ink-3" />
        No conversations yet. Start one to ask how something works, why a run did what it did, or what to do next.
      </div>
    );
  }
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {list.data.length > 6 && (
        <div className="relative px-3 pb-2">
          <Search size={14} className="pointer-events-none absolute left-[22px] top-[11px] text-ink-3" />
          <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Find a conversation" aria-label="Find a conversation" className="h-8 pl-8 text-[13px]" />
        </div>
      )}
      <ul className="min-h-0 flex-1 overflow-y-auto px-2 pb-3" aria-label="Conversations">
        {rows.map((c, i) => <ThreadRow key={c.conv_id} c={c} active={c.conv_id === activeId} whoLabel={who.label(c.who)} preview={i < PREVIEWS} />)}
        {!rows.length && <li className="px-3 py-4 text-[13px] text-ink-3">Nothing matches “{filter}”.</li>}
      </ul>
    </div>
  );
}

function ThreadRow({ c, active, whoLabel, preview }: { c: Conversation; active: boolean; whoLabel: string; preview: boolean }) {
  // The last message, cached until the conversation changes.
  const detail = useQuery({
    queryKey: ["ask-preview", c.conv_id, c.updated_at],
    queryFn: () => api.conversation(c.conv_id),
    enabled: preview && (c.turn_count ?? 0) > 0,
    staleTime: Infinity,
  });
  const turns = detail.data?.turns ?? [];
  const last = [...turns].reverse().find((t) => t.text || t.status === "pending");
  const pending = turns.some((t) => t.status === "pending");
  const waiting = turns.some((t) => t.status === "waiting");
  const lastText = last?.status === "pending" ? "Thinking…" : last?.status === "failed" ? "No answer: the run that should reply failed" : last ? `${last.role === "user" ? "You: " : ""}${plainText(last.text)}` : (c.turn_count ?? 0) === 0 ? "No messages yet" : "";
  return (
    <li>
      <Link to={`/ask/${c.conv_id}`} aria-current={active ? "page" : undefined}
        className={clsx("mb-0.5 block rounded-[var(--radius-sm)] px-3 py-2.5 transition-colors", active ? "bg-brand-soft" : "hover:bg-hover")}>
        <div className="flex items-baseline gap-2">
          <span className={clsx("min-w-0 flex-1 truncate text-[13.5px]", active ? "font-medium text-brand-ink" : "font-medium text-ink")}>{c.title || "New conversation"}</span>
          <span className="shrink-0 text-[11.5px] text-ink-3">{since(c.updated_at)}</span>
        </div>
        <div className="mt-0.5 flex items-center gap-1.5 text-[12px] text-ink-3">
          <span className="shrink-0">{whoLabel}</span>
          {pending && <span className="inline-flex items-center gap-1 text-run"><Loader2 size={11} className="animate-spin" />answering</span>}
          {waiting && <span className="text-wait">needs your answer</span>}
        </div>
        {preview && lastText && !pending && <div className="mt-0.5 line-clamp-2 text-[12.5px] text-ink-2">{lastText}</div>}
      </Link>
    </li>
  );
}
