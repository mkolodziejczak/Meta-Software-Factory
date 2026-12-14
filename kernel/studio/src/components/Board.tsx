import { useMemo, useState } from "react";
import clsx from "clsx";
import type { BoardTask, TaskStatus } from "../lib/api";
import { elapsed } from "../lib/format";

const COLUMNS: { key: TaskStatus; label: string }[] = [
  { key: "todo", label: "To do" },
  { key: "in_progress", label: "In progress" },
  { key: "blocked", label: "Blocked" },
  { key: "review", label: "Review" },
  { key: "done", label: "Done" },
  { key: "failed", label: "Failed" },
];

const SOURCE_LABEL: Record<BoardTask["source"], string> = { foreach: "work item", subagent: "subagent", declared: "declared", todo: "todo" };

export function Board({ tasks }: { tasks: BoardTask[] }) {
  const [filter, setFilter] = useState<"all" | BoardTask["source"]>("all");
  const [group, setGroup] = useState<"status" | "agent">("status");
  const [open, setOpen] = useState<BoardTask | null>(null);
  const shown = useMemo(() => (filter === "all" ? tasks : tasks.filter((t) => t.source === filter)), [tasks, filter]);
  const owners = useMemo(() => Array.from(new Set(tasks.map((t) => t.owner || "unassigned"))), [tasks]);
  const columns = useMemo(() => {
    if (group === "status") return COLUMNS.map((c) => ({ key: c.key, label: c.label, dot: c.key, items: shown.filter((t) => t.status === c.key) }));
    return owners.map((o) => ({ key: o, label: o === "unassigned" ? "unassigned" : `@${o}`, dot: null as string | null, items: shown.filter((t) => (t.owner || "unassigned") === o) }));
  }, [group, shown, owners]);
  const cancelled = tasks.filter((t) => t.status === "cancelled").length;

  if (tasks.length === 0) {
    return <div className="flex h-full items-center justify-center text-ink-3">No tasks yet — cards appear as the lead delegates, as agents declare work, and as process steps start.</div>;
  }
  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2 px-1">
        <span className="flex gap-1">
          <button className={clsx("chip", group === "status" && "border-accent text-ink")} onClick={() => setGroup("status")}>by status</button>
          <button className={clsx("chip", group === "agent" && "border-accent text-ink")} onClick={() => setGroup("agent")}>by agent</button>
        </span>
        <span className="mx-1 text-ink-3">|</span>
        {(["all", "foreach", "subagent", "declared", "todo"] as const).map((f) => (
          <button key={f} className={clsx("chip", filter === f && "border-accent text-ink")} onClick={() => setFilter(f)}>
            {f === "all" ? `all ${tasks.length}` : `${SOURCE_LABEL[f]} ${tasks.filter((t) => t.source === f).length}`}
          </button>
        ))}
        <span className="ml-auto text-[11px] text-ink-3">{owners.length} agent{owners.length === 1 ? "" : "s"} · {tasks.filter((t) => t.status === "done").length}/{tasks.length} done{cancelled ? ` · ${cancelled} cancelled` : ""}</span>
      </div>
      <div className="flex min-h-0 flex-1 gap-2 overflow-x-auto pb-1">
        {columns.map((col) => (
          <div key={col.key} className="kanban-col">
            <div className="panel-h">
              <span className="flex items-center gap-2">{col.dot && <span className={clsx("status-dot", `s-${col.dot}`)} />} {col.label}</span>
              <span className="mono text-ink-2">{col.items.length}</span>
            </div>
            <div className="flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto p-1.5">
              {col.items.map((t) => (
                <button key={t.id} className="card text-left" onClick={() => setOpen(t)} style={{ borderLeft: `3px solid ${statusColor(t.status)}` }}>
                  <div className="flex items-start gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="truncate font-medium">{t.title}</div>
                      <div className="mt-0.5 flex flex-wrap items-center gap-1 text-[10.5px] text-ink-3">
                        {group === "agent" && <span className={clsx("chip", `s-${t.status}`)} style={{ padding: "0 5px", borderColor: statusColor(t.status), background: "transparent" }}>{t.status.replace("_", " ")}</span>}
                        {group === "status" && <span className="mono text-ink-2">@{t.owner || "unassigned"}</span>}
                        <span className="chip" style={{ padding: "0 5px" }}>{SOURCE_LABEL[t.source]}</span>
                        {t.phase_id && <span>· {t.phase_id}{t.item && t.source !== "foreach" ? `[${t.item}]` : ""}</span>}
                      </div>
                    </div>
                    <span className="mono text-[10.5px] text-ink-3">{t.status === "in_progress" ? elapsed(t.started_at) : t.finished_at ? elapsed(t.started_at, t.finished_at) : ""}</span>
                  </div>
                  {t.parent && <div className="mt-1 text-[10.5px] text-ink-3">↳ child of {t.parent}</div>}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
      {open && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-6" onClick={() => setOpen(null)}>
          <div className="panel max-h-[80vh] w-[640px] max-w-full overflow-auto p-4" onClick={(e) => e.stopPropagation()}>
            <div className="mb-2 flex items-start justify-between gap-3">
              <div><div className="text-[15px] font-semibold">{open.title}</div><div className="mono text-[11px] text-ink-3">{open.id}</div></div>
              <span className="chip"><span className={clsx("status-dot", `s-${open.status}`)} /> {open.status}</span>
            </div>
            <div className="grid grid-cols-2 gap-2 text-[12px]">
              <F k="handled by" v={open.owner ?? "unassigned"} /><F k="source" v={SOURCE_LABEL[open.source]} />
              <F k="phase" v={open.phase_id ?? "–"} /><F k="item" v={open.item ?? "–"} />
              <F k="created" v={new Date(open.created_at).toLocaleTimeString()} /><F k="updated" v={new Date(open.updated_at).toLocaleTimeString()} />
            </div>
            {open.detail && <><div className="label mt-3">detail</div><pre className="code">{open.detail}</pre></>}
            {Object.keys(open.data).length > 0 && <><div className="label mt-3">data</div><pre className="code">{JSON.stringify(open.data, null, 2)}</pre></>}
          </div>
        </div>
      )}
    </div>
  );
}

function statusColor(s: TaskStatus): string {
  return { todo: "var(--color-line-2)", in_progress: "var(--color-run)", blocked: "var(--color-wait)", review: "var(--color-warn)", done: "var(--color-ok)", failed: "var(--color-err)", cancelled: "var(--color-skip)" }[s];
}

function F({ k, v }: { k: string; v: string }) {
  return <div><div className="label">{k}</div><div className="mono">{v}</div></div>;
}
