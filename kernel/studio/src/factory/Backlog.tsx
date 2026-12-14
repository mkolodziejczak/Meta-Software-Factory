// Backlog: work that outlives a run. Every standing agent has one, and so does a team that keeps
// a memory. Their runs see the open items, pick up what the run is for and add what they find.
// Only you set due dates.

import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ChevronDown, ChevronRight, Plus, X } from "lucide-react";
import { api, type Backlog as BacklogT, type BacklogItem } from "../lib/api";
import { vc } from "../lib/v_config";
import { useFeatures } from "../modules/registry";
import { Badge, Button, Card, EmptyState, ErrorNote, Input, Loading, Page, PageHeader, Section, Select, Toggle, dateTime, humanize, plural, since, useToast } from "../ds";

const STATUSES: { id: BacklogItem["status"]; label: string }[] = [
  { id: "todo", label: "To do" }, { id: "doing", label: "Doing" }, { id: "blocked", label: "Blocked" }, { id: "done", label: "Done" }, { id: "dropped", label: "Dropped" },
];
const closed = (s: string) => s === "done" || s === "dropped";

export default function Backlog() {
  const has = useFeatures();
  const [params, setParams] = useSearchParams();
  const only = params.get("owner");
  const [showClosed, setShowClosed] = useState(false);
  const q = useQuery({ queryKey: ["backlogs"], queryFn: api.backlogs, refetchInterval: 10000, enabled: has("backlog") });
  if (!has("backlog")) return <Page><PageHeader title="Backlog" /><EmptyState title="The backlog is off in this factory">The metafactory switches it on with the backlog module.</EmptyState></Page>;
  const all = q.data ?? [];
  const shown = only ? all.filter((b) => b.owner === only) : all;
  const open = all.reduce((n, b) => n + b.open, 0);
  const overdue = all.reduce((n, b) => n + b.overdue, 0);
  return (
    <Page>
      <PageHeader title="Backlog" description="Work that outlives a run. Each standing agent has a backlog, and so does every team that keeps a memory. Their runs pick up the open items and add what they discover; only you set due dates."
        meta={q.data && <><span>{plural(open, "open item")}</span>{overdue > 0 && <span className="text-warn">{overdue} overdue</span>}</>}
        actions={<Toggle checked={showClosed} onChange={setShowClosed} label="Show done and dropped" />} />
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !q.data ? <Loading rows={4} /> : all.length === 0 ? (
        <EmptyState title="Nobody has a backlog yet" action={<Link to="/factory/standing-agents"><Button>Standing agents</Button></Link>}>Add a standing agent, or let a team remember across runs (on its About tab under Roles). Each gets a backlog.</EmptyState>
      ) : (
        <>
          {all.length > 1 && (
            <div className="mb-6 flex flex-wrap gap-1.5" role="group" aria-label="Whose backlog">
              <Chip on={!only} onClick={() => setParams({})}>Everyone</Chip>
              {all.map((b) => <Chip key={b.owner} on={only === b.owner} onClick={() => setParams({ owner: b.owner })}>{b.name}{b.open ? <span className="text-ink-3"> {b.open}</span> : null}{b.overdue ? <span className="text-warn"> {b.overdue} due</span> : null}</Chip>)}
            </div>
          )}
          {shown.map((b) => <OwnerBacklog key={b.owner} b={b} showClosed={showClosed} />)}
        </>
      )}
    </Page>
  );
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return <button type="button" aria-pressed={on} onClick={onClick} className={clsx("h-8 rounded-full border px-3 text-[13px] transition-colors", on ? "border-brand bg-brand-soft font-medium text-brand-ink" : "border-rule-strong bg-surface text-ink-2 hover:text-ink")}>{children}</button>;
}

function OwnerBacklog({ b, showClosed }: { b: BacklogT; showClosed: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const refresh = () => { qc.invalidateQueries({ queryKey: ["backlogs"] }); qc.invalidateQueries({ queryKey: ["inbox-counts"] }); };
  const add = useMutation({
    mutationFn: () => api.addBacklogItem(b.owner, { title: title.trim(), due: due || null }),
    onSuccess: () => { setTitle(""); setDue(""); refresh(); toast("Added", "pass"); },
    onError: (e) => toast(`Not added: ${(e as Error).message}`, "fail"),
  });
  const [kind, id] = b.owner.split(":");
  const items = b.items.filter((i) => showClosed || !closed(i.status));
  const hidden = b.items.length - items.length;
  return (
    <Section title={<Link className="hover:underline" to={kind === "team" ? `/factory/roles/${id}` : `/factory/standing-agents/${id}`}>{b.name}</Link>}
      description={<>{kind === "team" ? "Team" : "Standing agent"}, {plural(b.open, "open item")}{b.overdue ? `, ${b.overdue} overdue` : ""}. Kept in <span className="font-mono text-[12px]">{b.home}</span></>}>
      <Card padded={false}>
        <form className="flex flex-wrap items-center gap-2 border-b border-rule px-4 py-3" onSubmit={(e) => { e.preventDefault(); if (title.trim()) add.mutate(); }}>
          <div className="min-w-[240px] flex-1"><Input aria-label={`New item for ${b.name}`} placeholder="Add an item" value={title} onChange={(e) => setTitle(e.target.value)} /></div>
          <div className="w-[160px]"><Input aria-label="Due date (optional)" type="date" value={due} onChange={(e) => setDue(e.target.value)} title="Due date, optional" /></div>
          <Button type="submit" icon={<Plus size={14} />} busy={add.isPending} disabled={!title.trim()}>Add</Button>
        </form>
        {items.length === 0 ? <div className="px-4 py-4 text-[13px] text-ink-3">{hidden ? `Nothing open; ${plural(hidden, "closed item")} hidden.` : "Nothing here yet."}</div> : (
          <ul className="divide-y divide-rule">{items.map((i) => <ItemRow key={i.id} b={b} i={i} refresh={refresh} />)}</ul>
        )}
        {items.length > 0 && hidden > 0 && <div className="border-t border-rule px-4 py-2 text-[12.5px] text-ink-3">{plural(hidden, "closed item")} hidden.</div>}
      </Card>
    </Section>
  );
}

function ItemRow({ b, i, refresh }: { b: BacklogT; i: BacklogItem; refresh: () => void }) {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const patch = useMutation({
    mutationFn: (p: Parameters<typeof api.patchBacklogItem>[2]) => api.patchBacklogItem(b.owner, i.id, p),
    onSuccess: (_r, p) => { refresh(); toast(p.status ? `Marked ${STATUSES.find((s) => s.id === p.status)?.label.toLowerCase()}` : p.due !== undefined ? (p.due ? `Due ${p.due}` : "Due date cleared") : "Saved", "pass"); },
    onError: (e) => toast(`Not saved: ${(e as Error).message}`, "fail"),
  });
  const block = useMutation({
    mutationFn: (ids: string[]) => vc.setBlockedBy(b.owner, i.id, ids),
    onSuccess: (_r, ids) => { refresh(); toast(ids.length ? "Blockers saved" : "No longer blocked", "pass"); },
    onError: (e) => toast(`Not saved: ${(e as Error).message}`, "fail"),
  });
  const others = b.items.filter((x) => x.id !== i.id && !closed(x.status) && !i.blocked_by.includes(x.id));
  const titleOf = (id: string) => b.items.find((x) => x.id === id)?.title ?? id;
  return (
    <li className={clsx("px-4 py-3", closed(i.status) && "opacity-60")}>
      <div className="flex flex-wrap items-start gap-3">
        <div className="w-[132px] shrink-0">
          <Select aria-label="Status" className="text-[13px]" value={i.status} onChange={(e) => patch.mutate({ status: e.target.value as BacklogItem["status"] })}>
            {STATUSES.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
          </Select>
        </div>
        <div className="min-w-0 flex-1">
          <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="flex items-start gap-1.5 text-left">
            {open ? <ChevronDown size={14} className="mt-1 shrink-0 text-ink-3" /> : <ChevronRight size={14} className="mt-1 shrink-0 text-ink-3" />}
            <span className={clsx("text-[14px] text-ink", i.status === "done" && "line-through")}>{i.title}</span>
          </button>
          <div className="ml-5 mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12.5px] text-ink-3">
            {i.owner && <span>for {humanize(i.owner)}</span>}
            {i.blocked_by.length > 0 && <span className="text-warn">waits for {i.blocked_by.map(titleOf).join(", ")}</span>}
            <span>added by {i.created_by === "user" ? "you" : humanize(i.created_by || "someone")} {since(i.created_at)}</span>
            {i.last_run && <Link className="hover:text-ink hover:underline" to={`/work/${i.last_run}`}>last worked on in {i.last_run}</Link>}
          </div>
        </div>
        <div className="flex items-center gap-2">
          {i.overdue && <Badge tone="warn">Overdue</Badge>}
          <div className="w-[150px]"><Input aria-label="Due date" type="date" className={clsx("text-[13px]", i.overdue && "text-warn")} value={i.due ?? ""} onChange={(e) => patch.mutate({ due: e.target.value })} title="Due date (only you set it)" /></div>
        </div>
      </div>
      {open && (
        <div className="ml-[148px] mt-3 space-y-3 text-[13px]">
          {i.detail && <p className="whitespace-pre-wrap text-ink-2">{i.detail}</p>}
          <div>
            <div className="mb-1.5 text-[12.5px] font-medium text-ink">Waits for</div>
            <div className="flex flex-wrap items-center gap-1.5">
              {i.blocked_by.map((x) => (
                <span key={x} className="inline-flex h-7 items-center gap-1 rounded-full border border-rule-strong bg-surface pl-2.5 pr-1 text-[12.5px] text-ink">
                  {titleOf(x)}
                  <button type="button" aria-label={`No longer wait for ${titleOf(x)}`} className="rounded-full p-0.5 text-ink-3 hover:bg-hover hover:text-ink" onClick={() => block.mutate(i.blocked_by.filter((y) => y !== x))}><X size={12} /></button>
                </span>
              ))}
              {others.length > 0 ? (
                <div className="w-[260px]"><Select aria-label="Add something it waits for" className="h-7 text-[12.5px]" value="" onChange={(e) => e.target.value && block.mutate([...i.blocked_by, e.target.value])}>
                  <option value="">Add an item it waits for</option>
                  {others.map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}
                </Select></div>
              ) : i.blocked_by.length === 0 ? <span className="text-ink-3">Nothing; no other open item to wait for.</span> : null}
            </div>
          </div>
          {i.notes.length > 0 && (
            <div>
              <div className="mb-1 text-[12.5px] font-medium text-ink">Notes</div>
              <ul className="space-y-0.5 text-ink-2">{i.notes.map((n, k) => <li key={k}>{n}</li>)}</ul>
            </div>
          )}
          <div className="text-[12px] text-ink-3">Item {i.id}, last changed {dateTime(i.updated_at)}</div>
        </div>
      )}
    </li>
  );
}
