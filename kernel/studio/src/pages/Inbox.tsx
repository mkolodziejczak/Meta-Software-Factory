import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { CalendarClock, CheckCheck, MessageCircleQuestion, RotateCcw, Send, ShieldCheck, Sun, XCircle } from "lucide-react";
import { api, type InboxItem, type SystemInfo } from "../lib/api";
import { fmtDate } from "../lib/format";

type Filter = "needs" | "unread" | "all";

const ICON: Record<InboxItem["kind"], React.ReactNode> = {
  question: <MessageCircleQuestion size={15} className="text-wait" />,
  approval: <ShieldCheck size={15} className="text-wait" />,
  failed: <XCircle size={15} className="text-err" />,
  delivered: <Sun size={15} className="text-ok" />,
  schedule: <RotateCcw size={15} className="text-ink-3" />,
  due: <CalendarClock size={15} className="text-warn" />,
};

export default function InboxPage() {
  const qc = useQueryClient();
  // Open on what the menu's badge counts: what needs you, else what is unread.
  const [filter, setFilter] = useState<Filter>(() => {
    const counts = qc.getQueryData<SystemInfo>(["system"])?.inbox;
    return !counts?.needs_you && counts?.unread ? "unread" : "needs";
  });
  const inbox = useQuery({
    queryKey: ["inbox", filter],
    queryFn: () => api.inbox(filter === "all" ? "all" : filter === "unread" ? "unread" : "open"),
    refetchInterval: 5000,
  });
  const readAll = useMutation({
    mutationFn: api.markInboxAllRead,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["inbox"] }); qc.invalidateQueries({ queryKey: ["system"] }); },
  });

  const items = (inbox.data?.items ?? []).filter((i) => (filter === "needs" ? i.kind === "question" || i.kind === "approval" : true));
  const needs = inbox.data?.needs_you ?? 0;
  const unread = inbox.data?.unread ?? 0;

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-end justify-between border-b border-line px-5 py-3">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight">Inbox</h1>
          <p className="text-[12.5px] text-ink-2">
            {needs > 0
              ? `${needs} thing${needs === 1 ? "" : "s"} waiting on you — a run stays paused, costing nothing, until you answer.`
              : "Questions from your agents, finished work, and anything that failed."}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {(["needs", "unread", "all"] as Filter[]).map((f) => (
            <button key={f} className={clsx("chip", filter === f && "border-ink-3 text-ink")} onClick={() => setFilter(f)}>
              {f === "needs" ? `needs you${needs ? ` · ${needs}` : ""}` : f === "unread" ? `unread${unread ? ` · ${unread}` : ""}` : f}
            </button>
          ))}
          <button className="btn" disabled={readAll.isPending || !(inbox.data?.unread ?? 0)} onClick={() => readAll.mutate()}>
            <CheckCheck size={12} /> mark all read
          </button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-auto px-5 py-4">
        {inbox.isError && <div className="text-err">{(inbox.error as Error).message}</div>}
        {!items.length && !inbox.isLoading && (
          <div className="text-[12.5px] text-ink-3">
            {filter === "needs" ? "Nothing needs you. Agents ask here when a decision is yours to make." : "Empty."}
            {filter === "needs" && unread > 0 && <> <button className="text-accent hover:underline" onClick={() => setFilter("unread")}>{unread} unread</button> elsewhere: finished work and failures.</>}
          </div>
        )}
        <div className="mx-auto flex max-w-3xl flex-col gap-2">
          {items.map((it) => <Card key={it.key} item={it} />)}
        </div>
      </div>
    </div>
  );
}

function Card({ item }: { item: InboxItem }) {
  const qc = useQueryClient();
  const q = item.question;
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["inbox"] });
    qc.invalidateQueries({ queryKey: ["system"] });
    qc.invalidateQueries({ queryKey: ["runs"] });
  };
  const answer = useMutation({
    mutationFn: (body: { answer?: string; decision?: string }) => api.answerQuestion(q!.id, body),
    onSuccess: () => { setText(""); invalidate(); },
  });
  const read = useMutation({ mutationFn: () => api.markInboxRead(item.key), onSuccess: invalidate });
  const resume = useMutation({ mutationFn: () => api.resume(item.run_id!), onSuccess: invalidate });

  const unanswered = q && q.status === "open";
  const body = (item.body ?? "").trim();
  const long = body.length > 700;

  return (
    <div className={clsx("panel p-4", !item.read_at && "border-l-2 border-l-accent")}>
      <div className="mb-2 flex items-start gap-2">
        <span className="mt-0.5">{ICON[item.kind]}</span>
        <div className="min-w-0 flex-1">
          <div className="text-[13.5px] font-medium">{item.title}</div>
          <div className="mt-0.5 flex items-center gap-2 text-[10.5px] text-ink-3">
            <span>{fmtDate(item.created_at)}</span>
            {item.who && <span className="mono">{item.who}</span>}
            {item.run_id && <Link className="mono text-accent" to={`/runs/${item.run_id}`}>{item.run_id}</Link>}
            {q && !unanswered && <span className="text-ok">answered</span>}
            {q?.status === "expired" && <span className="text-warn">expired unanswered</span>}
          </div>
        </div>
        {!item.read_at && <button className="btn" title="mark read" onClick={() => read.mutate()}><CheckCheck size={12} /></button>}
        {item.kind === "failed" && item.run_id && (
          <button className="btn" disabled={resume.isPending} onClick={() => resume.mutate()}><RotateCcw size={12} /> resume</button>
        )}
      </div>

      {body && item.kind !== "question" && item.kind !== "approval" && (
        <div className="text-[12.5px] text-ink-2">
          <div className={clsx("whitespace-pre-wrap", long && !open && "line-clamp-6")}>{body}</div>
          {long && <button className="mt-1 text-[11px] text-accent" onClick={() => setOpen(!open)}>{open ? "less" : "more"}</button>}
        </div>
      )}

      {q && (
        <div className="text-[12.5px]">
          <div className="whitespace-pre-wrap text-ink">{q.text}</div>
          {!unanswered && (q.answer || q.decision) && (
            <div className="mt-2 border-l-2 border-line pl-2 text-ink-2">
              {q.decision && <span className="mono mr-2 text-ok">{q.decision}</span>}
              {q.answer}
            </div>
          )}
          {unanswered && (
            <div className="mt-3">
              {q.kind === "approval" ? (
                <div className="flex flex-wrap items-center gap-2">
                  <button className="btn btn-primary" disabled={answer.isPending} onClick={() => answer.mutate({ decision: "approve", answer: text || "approved" })}>approve</button>
                  <button className="btn" disabled={answer.isPending} onClick={() => answer.mutate({ decision: "reject", answer: text || "rejected" })}>reject</button>
                  <button className="btn" disabled={answer.isPending || !text.trim()} onClick={() => answer.mutate({ decision: "revise", answer: text })}>revise…</button>
                  <input className="input flex-1" placeholder="a note with your decision (required to revise)" value={text} onChange={(e) => setText(e.target.value)} />
                </div>
              ) : (
                <>
                  {!!q.options?.length && (
                    <div className="mb-2 flex flex-wrap gap-2">
                      {q.options.map((o) => (
                        <button key={o} className="chip" disabled={answer.isPending} onClick={() => answer.mutate({ answer: o })}>{o}</button>
                      ))}
                    </div>
                  )}
                  <div className="flex items-start gap-2">
                    <textarea
                      className="textarea flex-1" rows={2} value={text} placeholder="your answer — it becomes the next message in the agent's session"
                      onChange={(e) => setText(e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && text.trim()) answer.mutate({ answer: text }); }}
                    />
                    <button className="btn btn-primary" disabled={answer.isPending || !text.trim()} onClick={() => answer.mutate({ answer: text })}>
                      <Send size={12} /> answer
                    </button>
                  </div>
                </>
              )}
              {answer.isError && <div className="mt-1 text-err">{(answer.error as Error).message}</div>}
              {answer.data?.resumed === false && <div className="mt-1 text-[11px] text-ink-3">Recorded. The run was not paused, so nothing to resume.</div>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
