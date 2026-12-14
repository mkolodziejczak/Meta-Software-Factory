// Pieces the insight screens (Activity, Quality, Spend, Schedules) share: the period filter kept in
// the URL, names in words, and a chart that can switch to the table of its numbers.

import { useState } from "react";
import type { ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { v } from "../../lib/v";
import { Segmented, humanize } from "../../ds";

export type Period = "7d" | "30d" | "90d";
export const PERIODS: { id: Period; label: string }[] = [
  { id: "7d", label: "7 days" },
  { id: "30d", label: "30 days" },
  { id: "90d", label: "90 days" },
];

/** A filter value kept in the URL (so a view can be linked and survives a reload). */
export function useParam<T extends string>(name: string, fallback: T, allowed: readonly T[]): [T, (v: T) => void] {
  const [sp, setSp] = useSearchParams();
  const raw = sp.get(name) as T | null;
  const value = raw && allowed.includes(raw) ? raw : fallback;
  const set = (next: T) => {
    const n = new URLSearchParams(sp);
    if (next === fallback) n.delete(name);
    else n.set(name, next);
    setSp(n, { replace: true });
  };
  return [value, set];
}

export function usePeriod(fallback: Period = "30d"): [Period, (p: Period) => void] {
  return useParam<Period>("period", fallback, PERIODS.map((p) => p.id));
}

export function PeriodPicker({ value, onChange }: { value: Period; onChange: (p: Period) => void }) {
  return <Segmented items={PERIODS} value={value} onChange={onChange} />;
}

export function periodWords(p: Period): string {
  return { "7d": "the last 7 days", "30d": "the last 30 days", "90d": "the last 90 days" }[p];
}

const PROVIDERS: Record<string, string> = { claude: "Claude Code", codex: "Codex", copilot: "Copilot CLI", pi: "Pi", unknown: "Unknown coding agent" };
export const providerName = (id: string) => PROVIDERS[id] ?? humanize(id);

/** Workflow ids in the words the factory gives them ("tdd" -> "Test-first (TDD)"). */
export function useWorkflowName(): (id: string | null | undefined) => string {
  const wf = useQuery({ queryKey: ["workflows"], queryFn: v.workflows, staleTime: 60_000 });
  const names = Object.fromEntries((wf.data ?? []).map((w) => [w.id, w.name]));
  return (id) => {
    if (!id) return "–";
    if (id === "no process") return "No workflow";
    if (id === "conversation") return "Conversation";
    return names[id] ?? humanize(id);
  };
}

/** "Mon 14" for short ranges, "14 Dec" for long ones. */
export function axisDay(key: string, long: boolean): string {
  const d = new Date(`${key}T12:00:00`);
  if (Number.isNaN(d.getTime())) return key;
  return long ? d.toLocaleDateString([], { day: "numeric", month: "short" }) : d.toLocaleDateString([], { weekday: "short", day: "numeric" });
}

export function weekLabel(key: string): string {
  const d = new Date(`${key}T12:00:00`);
  if (Number.isNaN(d.getTime())) return key;
  return `Week of ${d.toLocaleDateString([], { day: "numeric", month: "short" })}`;
}

export function percent(r: number | null | undefined): string {
  if (r == null) return "–";
  const p = r * 100;
  return `${p >= 99.5 || p < 0.5 || Number.isInteger(p) ? Math.round(p) : p.toFixed(0)}%`;
}

export interface Column<R> { key: string; label: ReactNode; render: (r: R) => ReactNode; align?: "left" | "right"; className?: string }

/** A plain, quiet table: hairline rows, numbers right-aligned and tabular. */
export function DataTable<R>({ rows, columns, rowKey, empty = "Nothing here yet.", caption, className }: {
  rows: R[]; columns: Column<R>[]; rowKey: (r: R) => string; empty?: ReactNode; caption?: string; className?: string;
}) {
  if (!rows.length) return <div className="text-[13px] text-ink-3">{empty}</div>;
  return (
    <div className={clsx("overflow-x-auto rounded-[var(--radius-md)] border border-rule bg-surface", className)}>
      <table className="w-full border-collapse text-[13px]">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead>
          <tr className="border-b border-rule bg-sunk text-left text-[12px] text-ink-2">
            {columns.map((c) => <th key={c.key} scope="col" className={clsx("px-4 py-2 font-medium", c.align === "right" && "text-right", c.className)}>{c.label}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={rowKey(r)} className="border-b border-rule align-top last:border-b-0">
              {columns.map((c) => <td key={c.key} className={clsx("px-4 py-2.5 text-ink", c.align === "right" && "text-right tabular-nums", c.className)}>{c.render(r)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** A chart with a switch to the same numbers as a table (the accessible twin of every chart). */
export function ChartOrTable({ chart, table, legend, label }: { chart: ReactNode; table: ReactNode; legend?: ReactNode; label: string }) {
  const [view, setView] = useState<"chart" | "table">("chart");
  return (
    <div>
      <div className="mb-3 flex items-center gap-3">
        <div className="min-w-0 flex-1">{view === "chart" ? legend : null}</div>
        <Segmented size="sm" items={[{ id: "chart", label: "Chart" }, { id: "table", label: "Table" }]} value={view} onChange={setView} />
      </div>
      <div aria-label={label}>{view === "chart" ? chart : table}</div>
    </div>
  );
}

/** Keeps the previous render while a filter change refetches: dimmed, no layout jump. */
export function Refetching({ busy, children }: { busy: boolean; children: ReactNode }) {
  return <div className={clsx("transition-opacity", busy && "opacity-60")} aria-busy={busy}>{children}</div>;
}

/** A row of headline numbers, separated by hairlines. */
export function StatRow({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={clsx("grid grid-cols-2 gap-px overflow-hidden rounded-[var(--radius-md)] border border-rule bg-rule md:grid-cols-4", className)}>
      {children}
    </div>
  );
}

export function StatCell({ children }: { children: ReactNode }) {
  return <div className="min-w-0 bg-surface px-5 py-4">{children}</div>;
}

export function Explain({ children }: { children: ReactNode }) {
  return <p className="mt-3 max-w-[76ch] text-[12.5px] leading-relaxed text-ink-3">{children}</p>;
}

export function LinkText({ children }: { children: ReactNode }) {
  return <span className="text-[13px] text-brand-ink hover:underline">{children}</span>;
}
