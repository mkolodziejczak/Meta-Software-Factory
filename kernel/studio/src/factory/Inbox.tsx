import { useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { CalendarClock, Check, CheckCheck, CircleCheck, ListTodo, MessageCircleQuestion, RotateCcw, ShieldCheck, XCircle } from "lucide-react";
import { api, type SystemInfo } from "../lib/api";
import { vw, type InboxEntryFull } from "../lib/v_work";
import {
  Button, Card, EmptyState, ErrorNote, IconButton, Kbd, Loading, Markdown, Page, PageHeader, Segmented, Status, dateTime, plural, since, useToast,
} from "../ds";
import { AnswerForm, AnsweredNote, useInvalidateWork } from "./parts/work-answer";
import { displayTitle, roleName, stepName } from "./parts/work-bits";

type Filter = "needs" | "unread" | "all";

/** Needs you: an open question or approval, or a failure you have not looked at yet. */
const needsYou = (it: InboxEntryFull) => it.needs_you || (it.kind === "failed" && !it.read_at && !it.resolved_at);

export default function Inbox() {
  const qc = useQueryClient();
  const toast = useToast();
  const invalidate = useInvalidateWork();
  const [filter, setFilter] = useState<Filter>(() => {
    const c = qc.getQueryData<SystemInfo>(["system"])?.inbox;
    return c && !c.needs_you && c.unread ? "unread" : "needs";
  });
  const q = useQuery({
    queryKey: ["inbox-v", filter],
    queryFn: () => vw.inbox(filter === "needs" ? "open" : filter),
    refetchInterval: 5000,
    placeholderData: (prev) => prev,
  });
  const readAll = useMutation({ mutationFn: api.markInboxAllRead, onSuccess: () => { toast("Marked all as read", "pass"); invalidate(); } });
  const items = (q.data?.items ?? []).filter((it) => (filter === "needs" ? needsYou(it) : true));
  const unread = q.data?.unread ?? 0;
  const needs = q.data?.needs_you ?? 0;

  // Keyboard: j/k or arrows move between items, o or Enter opens its work, m marks it read.
  const list = useRef<HTMLOListElement>(null);
  const onKey = (e: KeyboardEvent<HTMLOListElement>) => {
    if ((e.target as HTMLElement).closest("textarea,input,button,a,select")) return;
    const els = Array.from(list.current?.querySelectorAll<HTMLElement>("[data-inbox-item]") ?? []);
    const i = els.indexOf(document.activeElement as HTMLElement);
    const move = (d: number) => { e.preventDefault(); els[Math.max(0, Math.min(els.length - 1, i + d))]?.focus(); };
    if (e.key === "j" || e.key === "ArrowDown") move(1);
    if (e.key === "k" || e.key === "ArrowUp") move(-1);
  };

  return (
    <Page>
      <PageHeader title="Inbox"
        description={needs ? `${plural(needs, "thing")} waiting for your decision. The work stays paused, costing nothing, until you answer.` : "Questions and approvals from the factory, failures, and finished work."}
        actions={<Button icon={<CheckCheck size={14} />} disabled={!unread || readAll.isPending} onClick={() => readAll.mutate()}>Mark all read</Button>} />
      <div className="mb-5 flex flex-wrap items-center gap-4">
        <Segmented value={filter} onChange={setFilter} items={[
          { id: "needs", label: <>Needs you{needs ? <span className="ml-1.5 tabular-nums text-ink-3">{needs}</span> : null}</> },
          { id: "unread", label: <>Unread{unread ? <span className="ml-1.5 tabular-nums text-ink-3">{unread}</span> : null}</> },
          { id: "all", label: "All" },
        ]} />
        <span className="hidden text-[12px] text-ink-3 md:inline"><Kbd>j</Kbd> <Kbd>k</Kbd> move, <Kbd>o</Kbd> open, <Kbd>m</Kbd> mark read</span>
      </div>
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !q.data ? <Loading rows={4} /> : items.length === 0 ? (
        <EmptyState title={filter === "needs" ? "Nothing needs you" : filter === "unread" ? "All read" : "The Inbox is empty"}
          action={filter === "needs" && unread ? <Button size="sm" onClick={() => setFilter("unread")}>Show {unread} unread</Button> : undefined}>
          {filter === "needs" ? "When an agent needs a decision only you can make, it asks here and waits." : "Finished work, failures, questions and schedule notices land here."}
        </EmptyState>
      ) : (
        <ol ref={list} onKeyDown={onKey} className="max-w-[860px] space-y-3" aria-label="Inbox">
          {items.map((it) => <Entry key={it.key} it={it} />)}
        </ol>
      )}
    </Page>
  );
}

const ICONS: Record<string, ReactNode> = {
  question: <MessageCircleQuestion size={16} className="text-wait" />,
  approval: <ShieldCheck size={16} className="text-wait" />,
  failed: <XCircle size={16} className="text-fail" />,
  delivered: <CircleCheck size={16} className="text-pass" />,
  schedule: <CalendarClock size={16} className="text-ink-3" />,
  due: <ListTodo size={16} className="text-warn" />,
};

function heading(it: InboxEntryFull): string {
  const q = it.question;
  switch (String(it.kind)) {
    case "question": return `${roleName(q?.asked_by ?? it.who)} asks`;
    case "approval": return `${roleName(q?.asked_by ?? it.who)} asks for your approval`;
    case "failed": return "Work failed";
    case "delivered": return "Work finished";
    case "schedule": return "Schedule";
    case "due": return "Backlog item due";
    case "spend": return "Spend limit reached";
    default: return stepName(it.kind);
  }
}

function Entry({ it }: { it: InboxEntryFull }) {
  const nav = useNavigate();
  const toast = useToast();
  const invalidate = useInvalidateWork();
  const [more, setMore] = useState(false);
  const read = useMutation({ mutationFn: () => api.markInboxRead(it.key), onSuccess: () => invalidate() });
  const resume = useMutation({
    mutationFn: () => api.resume(it.run_id!),
    onSuccess: () => { toast("Resumed", "pass"); read.mutate(); invalidate(it.run_id); nav(`/work/${it.run_id}`); },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  const q = it.question;
  const runLink = it.run_id ? `/work/${it.run_id}` : null;
  const open = () => { if (!it.read_at) read.mutate(); if (it.kind === "due") nav("/backlog"); else if (runLink) nav(runLink); };
  const onKey = (e: KeyboardEvent<HTMLLIElement>) => {
    if (e.target !== e.currentTarget) return;
    if (e.key === "o" || e.key === "Enter") { e.preventDefault(); open(); }
    if (e.key === "m" && !it.read_at) { e.preventDefault(); read.mutate(); }
  };
  const body = (it.body ?? "").trim();
  const failedOpen = it.kind === "failed" && it.run?.status === "failed";
  const accent = it.needs_you ? "border-l-wait" : it.kind === "failed" ? "border-l-fail" : !it.read_at ? "border-l-brand" : "border-l-transparent";

  return (
    <li data-inbox-item tabIndex={0} onKeyDown={onKey} aria-label={`${heading(it)}: ${it.run?.title ?? it.title}`}
      className="rounded-[var(--radius-md)] outline-none focus-visible:ring-2 focus-visible:ring-brand/40">
      <Card padded={false} className={clsx("border-l-[3px]", accent)}>
        <div className="px-5 py-4">
          <div className="flex items-start gap-3">
            <span className="mt-0.5 shrink-0">{ICONS[it.kind] ?? ICONS.schedule}</span>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-baseline gap-x-2 text-[13px]">
                <span className={clsx("font-medium", it.read_at ? "text-ink-2" : "text-ink")}>{heading(it)}</span>
                <span className="text-[12px] text-ink-3" title={dateTime(it.created_at)}>{since(it.created_at)}</span>
                {!it.read_at && <span className="text-[12px] font-medium text-brand-ink">New</span>}
              </div>
              <div className="mt-0.5 text-[12.5px] text-ink-3">
                {it.run ? <>
                  <Link className="text-ink-2 hover:underline" to={runLink!} onClick={() => !it.read_at && read.mutate()}>{displayTitle(it.run)}</Link>
                  {it.run.workflow_name ? `, ${it.run.workflow_name}` : ""}{it.step_label ? `, during ${stepName(it.step_label)}` : ""}
                </> : it.run_id ? <span>{it.title} (the work was deleted)</span> : it.kind === "due" ? <Link className="hover:underline" to="/backlog">{it.title}</Link> : <span>{it.title}</span>}
              </div>
            </div>
            {!it.read_at && <IconButton label="Mark read" onClick={() => read.mutate()}><Check size={15} /></IconButton>}
          </div>

          <div className="ml-7">
            {q ? (
              <>
                <div className="mt-3 max-w-[76ch] whitespace-pre-wrap text-[14px] text-ink">{q.text}</div>
                {it.context && q.status === "open" && (
                  <div className="mt-3 rounded-[var(--radius-sm)] border border-rule bg-sunk px-4 py-3">
                    <div className="mb-1 flex items-center gap-2 text-[12px] text-ink-3">
                      <span>From the hand-off note of {stepName(it.context.step_label)}</span>
                      <Link to={`${runLink}?tab=changes`} className="ml-auto text-brand-ink hover:underline">See the changes</Link>
                    </div>
                    <div className={clsx("[&_h1]:!text-[15px] [&_h2]:!text-[14px] [&_h3]:!text-[13.5px] [&_h1]:!mt-1 max-w-[76ch] overflow-hidden text-[13px]", !more && "max-h-[220px]")}><Markdown text={it.context.excerpt} /></div>
                    {(it.context.truncated || it.context.excerpt.length > 700) && (
                      <button type="button" className="mt-1 text-[12.5px] text-brand-ink hover:underline" onClick={() => setMore(!more)}>{more ? "Show less" : "Show more"}</button>
                    )}
                  </div>
                )}
                {q.status === "open" ? <div className="max-w-[76ch]"><AnswerForm q={q} runId={it.run_id} compact /></div> : <AnsweredNote q={q} />}
              </>
            ) : body ? (
              <div className="mt-2">
                {it.kind === "delivered" ? (
                  <div className={clsx("[&_h1]:!text-[15px] [&_h2]:!text-[14px] [&_h3]:!text-[13.5px] [&_h1]:!mt-1 max-w-[76ch] overflow-hidden text-[13px]", !more && "max-h-[132px] [mask-image:linear-gradient(to_bottom,black_70%,transparent)]")}><Markdown text={body} /></div>
                ) : <div className={clsx("max-w-[76ch] whitespace-pre-wrap text-[13px]", it.kind === "failed" ? "text-fail" : "text-ink-2", !more && "line-clamp-4")}>{body}</div>}
                {body.length > 300 && <button type="button" className="mt-1 text-[12.5px] text-brand-ink hover:underline" onClick={() => setMore(!more)}>{more ? "Show less" : "Show more"}</button>}
              </div>
            ) : null}

            {(failedOpen || it.kind === "delivered" || (it.kind === "failed" && it.run)) && (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                {failedOpen && <Button size="sm" icon={<RotateCcw size={13} />} busy={resume.isPending} onClick={() => resume.mutate()}>Resume</Button>}
                {it.kind === "failed" && it.run && it.run.status !== "failed" && <Status status={it.run.status} label={`Now: ${it.run.status === "completed" ? "done" : it.run.status.replace(/_/g, " ")}`} />}
                {runLink && it.run && <Link to={it.kind === "delivered" ? runLink : `${runLink}`} onClick={() => !it.read_at && read.mutate()}><Button size="sm" variant="ghost">{it.kind === "delivered" ? "Read the report" : "Open the work"}</Button></Link>}
              </div>
            )}
          </div>
        </div>
      </Card>
    </li>
  );
}
