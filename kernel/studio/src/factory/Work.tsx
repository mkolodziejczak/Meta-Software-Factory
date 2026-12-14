import { useDeferredValue, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Pin, Plus, Search } from "lucide-react";
import { vw, type WorkBucket, type WorkListItem } from "../lib/v_work";
import { collect } from "../modules/registry";
import {
  Button, Card, ChangeCount, EmptyState, ErrorNote, Input, Loading, Page, PageHeader, Segmented, Select, Status, Tabs,
  dateTime, duration, plural, since,
} from "../ds";
import { displayTitle, isActive, spendOf } from "./parts/work-bits";

const BUCKETS: { id: WorkBucket; label: string }[] = [
  { id: "all", label: "All" }, { id: "active", label: "In progress" }, { id: "done", label: "Done" }, { id: "failed", label: "Failed" },
];

export default function Work() {
  const nav = useNavigate();
  const sources = collect("workSources");
  const [params, setParams] = useSearchParams();
  const source = params.get("source") ?? "all";
  const current = sources.find((s) => s.id === source);
  return (
    <Page>
      <PageHeader
        title="Work"
        description="Everything the factory has been given, newest first."
        actions={<Button variant="primary" icon={<Plus size={15} />} onClick={() => nav("/work/new")}>New work</Button>}
      />
      {sources.length > 0 && (
        <Tabs className="mb-6" value={current ? source : "all"} onChange={(id) => setParams(id === "all" ? {} : { source: id })}
          items={[{ id: "all", label: "All work" }, ...sources.map((s) => ({ id: s.id, label: s.title ?? s.id }))]} />
      )}
      {current ? <current.component /> : <WorkList />}
    </Page>
  );
}

function WorkList() {
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const status = (params.get("status") as WorkBucket) || "all";
  const workflow = params.get("workflow") ?? "";
  const [text, setText] = useState(params.get("q") ?? "");
  const q = useDeferredValue(text.trim());
  const set = (k: string, val: string) => {
    const next = new URLSearchParams(params);
    if (val && !(k === "status" && val === "all")) next.set(k, val); else next.delete(k);
    setParams(next, { replace: true });
  };
  const list = useQuery({
    queryKey: ["work-list", status, workflow, q],
    queryFn: () => vw.work({ status, workflow, q }),
    refetchInterval: (query) => (query.state.data?.counts.active ? 3000 : 8000),
    placeholderData: (prev) => prev,
  });
  if (list.isError) return <ErrorNote error={list.error} retry={() => list.refetch()} />;
  const d = list.data;
  const filtered = status !== "all" || workflow || q;
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Segmented value={status} onChange={(s) => set("status", s)}
          items={BUCKETS.map((b) => ({ id: b.id, label: <>{b.label}{d ? <span className="ml-1.5 tabular-nums text-ink-3">{d.counts[b.id]}</span> : null}</> }))} />
        <Select aria-label="Workflow" className="!w-auto min-w-[180px]" value={workflow} onChange={(e) => set("workflow", e.target.value)}>
          <option value="">Every workflow</option>
          {d?.workflows.map((w) => <option key={w.id} value={w.id}>{w.name ?? w.id}</option>)}
        </Select>
        <div className="relative min-w-[220px] flex-1">
          <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-3" />
          <Input aria-label="Search work" className="pl-8" placeholder="Search by title, task or id" value={text}
            onChange={(e) => { setText(e.target.value); set("q", e.target.value.trim()); }} />
        </div>
      </div>
      {!d ? <Loading rows={5} /> : d.counts.all === 0 ? (
        <EmptyState title="No work yet" action={<Button variant="primary" icon={<Plus size={14} />} onClick={() => nav("/work/new")}>New work</Button>}>
          Give the factory a task, a spec or an issue. It works through the workflow you pick, with checks between the steps, and shows you what it changed.
        </EmptyState>
      ) : d.items.length === 0 ? (
        <EmptyState title="Nothing matches"
          action={filtered ? <Button size="sm" onClick={() => { setText(""); setParams({}, { replace: true }); }}>Clear the filters</Button> : undefined}>
          {status === "active" ? "Nothing is in progress right now." : status === "failed" ? "No work has failed." : "Try another workflow or other words."}
        </EmptyState>
      ) : (
        <Card padded={false} className="divide-y divide-rule">
          {d.items.map((it) => <WorkRow key={it.run_id} item={it} />)}
        </Card>
      )}
      {d && d.items.length > 0 && <div className="mt-3 text-[12.5px] text-ink-3">{filtered ? `${plural(d.items.length, "item")} of ${d.counts.all}` : plural(d.counts.all, "item")}</div>}
    </>
  );
}

function WorkRow({ item }: { item: WorkListItem }) {
  const active = isActive(item.status);
  const when = active ? `started ${since(item.started_at ?? item.created_at)}` : since(item.finished_at ?? item.created_at);
  return (
    <Link to={`/work/${item.run_id}`} className="block px-4 py-3 transition-colors hover:bg-hover focus-visible:bg-hover">
      <div className="flex items-start gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="truncate text-[14px] font-medium text-ink">{displayTitle(item)}</span>
            {item.pinned && <Pin size={12} className="shrink-0 text-ink-3" aria-label="Pinned" />}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[12.5px] text-ink-3">
            <Status status={item.status} />
            <span className="text-ink-2">{item.workflow_name ?? item.workflow}</span>
            <span title={dateTime(item.started_at ?? item.created_at)}>{when}</span>
            {item.duration_s ? <span>{active ? "running for" : "took"} {duration(item.duration_s)}</span> : null}
            {item.changes && item.changes.files > 0 && (
              <span className="inline-flex items-center gap-1.5">{plural(item.changes.files, "file")} <ChangeCount additions={item.changes.additions} deletions={item.changes.deletions} /></span>
            )}
            {item.recipe && <span>scheduled</span>}
          </div>
          {item.status === "failed" && item.error && <p className="mt-1 line-clamp-1 text-[12.5px] text-fail">{item.error}</p>}
        </div>
        <div className="shrink-0 pt-0.5 text-right text-[13px] tabular-nums text-ink-2">{spendOf(item)}</div>
      </div>
    </Link>
  );
}
