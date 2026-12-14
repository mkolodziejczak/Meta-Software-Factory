// Pieces the metafactory's pages share: jobs with live logs, check lists, a workflow drawn as
// its steps with the checks on each, and small formatting helpers.

import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { CheckCircle2, ChevronDown, ChevronRight, XCircle } from "lucide-react";
import { Callout, CopyButton, StatusIcon, duration, humanize } from "@kernel/ds";
import { mf, type CheckRef, type CheckResult, type Job, type PreviewWorkflow } from "./mf";

// ---------------------------------------------------------------------------
// Jobs
// ---------------------------------------------------------------------------

export function useJob<R = any>(id: string | null | undefined) {
  return useQuery({
    queryKey: ["mf-job", id],
    queryFn: () => mf.job(id as string) as Promise<Job<R>>,
    enabled: Boolean(id),
    refetchInterval: (q) => (!q.state.data || q.state.data.status === "running" ? 1200 : false),
  });
}

const jobWord = (s: string) => (s === "running" ? "Working" : s === "done" ? "Finished" : "Failed");

/** A long operation: what it is, its state, its live log, and (when done) its result. */
export function JobView<R = any>({ id, onDone, children, defaultLogOpen }: {
  id: string; onDone?: (job: Job<R>) => void; children?: (result: R, job: Job<R>) => ReactNode; defaultLogOpen?: boolean;
}) {
  const q = useJob<R>(id);
  const j = q.data;
  const fired = useRef(false);
  const [open, setOpen] = useState<boolean | null>(null);
  const logRef = useRef<HTMLPreElement>(null);
  useEffect(() => {
    if (j && j.status !== "running" && !fired.current) { fired.current = true; onDone?.(j); }
  }, [j, onDone]);
  useEffect(() => { const el = logRef.current; if (el) el.scrollTop = el.scrollHeight; }, [j?.log.length]);
  if (q.isError) return <Callout tone="fail" title="This job could not be read">{String((q.error as Error).message)}</Callout>;
  if (!j) return <div className="text-[13px] text-ink-3">Starting…</div>;
  const running = j.status === "running";
  const showLog = open ?? (running || defaultLogOpen || j.status === "failed");
  const secs = j.finished_at ? (new Date(j.finished_at).getTime() - new Date(j.started_at).getTime()) / 1000 : (Date.now() - new Date(j.started_at).getTime()) / 1000;
  return (
    <div className="rounded-[var(--radius-md)] border border-rule bg-surface">
      <div className="flex items-center gap-2.5 px-4 py-3">
        <StatusIcon status={running ? "running" : j.status === "done" ? "completed" : "failed"} size={15} />
        <span className="text-[13.5px] font-medium text-ink">{j.title ?? humanize(j.kind)}</span>
        <span className="text-[12.5px] text-ink-3">{jobWord(j.status)}{` · ${duration(secs)}`}</span>
        <span className="flex-1" />
        {j.log.length > 0 && (
          <button className="inline-flex items-center gap-1 text-[12.5px] text-ink-2 hover:text-ink" onClick={() => setOpen(!showLog)} aria-expanded={showLog}>
            {showLog ? <ChevronDown size={14} /> : <ChevronRight size={14} />}{showLog ? "Hide log" : `Show log (${j.log.length} lines)`}
          </button>
        )}
      </div>
      {showLog && j.log.length > 0 && (
        <div className="group relative border-t border-rule">
          <div className="absolute right-2 top-1.5 opacity-0 transition-opacity group-hover:opacity-100"><CopyButton text={j.log.join("\n")} label="Copy log" /></div>
          <pre ref={logRef} className="max-h-[280px] overflow-auto bg-sunk px-4 py-2.5 font-mono text-[11.5px] leading-[1.6] text-ink-2">{j.log.join("\n")}</pre>
        </div>
      )}
      {j.status === "failed" && j.error && <div className="border-t border-rule px-4 py-3"><Callout tone="fail" title="It stopped with an error">{j.error}</Callout></div>}
      {j.status === "done" && j.result != null && children && <div className="border-t border-rule px-4 py-3.5">{children(j.result, j)}</div>}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Checks
// ---------------------------------------------------------------------------

export function CheckList({ checks }: { checks: CheckResult[] }) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const passed = checks.filter((c) => c.passed).length;
  return (
    <div>
      <div className="mb-2 text-[13px] text-ink-2">{passed === checks.length ? `All ${checks.length} checks passed.` : `${checks.length - passed} of ${checks.length} checks failed.`}</div>
      <ul className="divide-y divide-rule rounded-[var(--radius-md)] border border-rule">
        {checks.map((c) => {
          const isOpen = open[c.name] ?? !c.passed;
          return (
            <li key={c.name} className="px-3.5 py-2.5">
              <button className="flex w-full items-start gap-2.5 text-left" onClick={() => setOpen({ ...open, [c.name]: !isOpen })} aria-expanded={isOpen} disabled={!c.detail}>
                {c.passed ? <CheckCircle2 size={15} className="mt-0.5 shrink-0 text-pass" aria-label="passed" /> : <XCircle size={15} className="mt-0.5 shrink-0 text-fail" aria-label="failed" />}
                <span className="flex-1 text-[13px] text-ink">{c.name[0].toUpperCase() + c.name.slice(1)}</span>
                <span className={clsx("text-[12px]", c.passed ? "text-pass" : "text-fail")}>{c.passed ? "Passed" : "Failed"}</span>
              </button>
              {isOpen && c.detail && <pre className="ml-6 mt-1.5 max-h-48 overflow-auto whitespace-pre-wrap font-mono text-[11.5px] text-ink-2">{c.detail}</pre>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// ---------------------------------------------------------------------------
// A workflow as its line of steps, the checks landing on each
// ---------------------------------------------------------------------------

function Circle({ filled }: { filled?: boolean }) {
  return <svg width="12" height="12" viewBox="0 0 14 14" aria-hidden><circle cx="7" cy="7" r="5.4" fill={filled ? "var(--color-brand)" : "var(--color-surface)"} stroke="var(--color-brand)" strokeWidth="1.7" /></svg>;
}

export function Diamond({ size = 10, tone = "brand" }: { size?: number; tone?: "brand" | "ink" }) {
  const c = tone === "brand" ? "var(--color-brand)" : "var(--color-ink-3)";
  return <svg width={size} height={size} viewBox="0 0 14 14" aria-hidden className="shrink-0"><rect x="2.6" y="2.6" width="8.8" height="8.8" transform="rotate(45 7 7)" rx="1.2" fill="var(--color-surface)" stroke={c} strokeWidth="1.7" /></svg>;
}

export function CheckChip({ c, titles }: { c: CheckRef; titles?: Record<string, string> }) {
  const from = c.module ? (titles?.[c.module] ?? c.module) : null;
  return (
    <span className="inline-flex items-center gap-1 rounded-[5px] border border-rule bg-sunk px-1.5 py-px text-[11.5px] text-ink-2" title={`${c.script}${from ? ` (from ${from})` : ""}`}>
      <Diamond size={9} />{c.label}
    </span>
  );
}

export function StepRail({ wf, titles, highlight }: { wf: PreviewWorkflow; titles?: Record<string, string>; highlight?: Set<string> }) {
  return (
    <ol className="relative">
      {wf.steps.map((s, i) => {
        const gate = s.type === "gate";
        const last = i === wf.steps.length - 1;
        const added = s.added_by && highlight?.has(s.added_by);
        const checks = gate ? [] : s.checks;
        return (
          <li key={`${s.id}-${i}`} className="relative flex gap-2.5 pb-2.5 last:pb-0">
            {!last && <span className="absolute left-[5.5px] top-[14px] h-[calc(100%-8px)] w-px bg-rule-strong" aria-hidden />}
            <span className="relative z-[1] mt-[3px] flex h-3 w-3 shrink-0 items-center justify-center">{gate ? <Diamond size={12} /> : <Circle />}</span>
            <div className="min-w-0 flex-1">
              <div className={clsx("text-[12.5px] leading-snug", gate ? "text-ink-2" : "text-ink", added && "font-medium")}>
                {gate && s.check ? s.check.label : s.title}
                {s.flow && <span className="ml-1.5 text-[11.5px] text-ink-3">{s.flow === "only_if" ? "when needed" : s.flow === "for_each" ? "for each item" : "repeats"}</span>}
                {s.inner ? <span className="ml-1.5 text-[11.5px] text-ink-3">{s.inner} inner steps</span> : null}
                {s.added_by && <span className="ml-1.5 text-[11.5px] text-ink-3">from {titles?.[s.added_by] ?? s.added_by}</span>}
              </div>
              {checks.length > 0 && <div className="mt-1 flex flex-wrap gap-1">{checks.map((c, k) => <CheckChip key={`${c.script}-${k}`} c={c} titles={titles} />)}</div>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

// ---------------------------------------------------------------------------
// Small things
// ---------------------------------------------------------------------------

export function Path({ children, className }: { children: ReactNode; className?: string }) {
  return <span className={clsx("break-all font-mono text-[12px] text-ink-2", className)}>{children}</span>;
}

/** The end of a long path (what tells folders apart), the whole path on hover. */
export function shortPath(p?: string | null, keep = 3): string {
  if (!p) return "";
  const sep = p.includes("\\") ? "\\" : "/";
  const parts = p.split(/[\\/]/).filter(Boolean);
  return parts.length <= keep + 1 ? p : `…${sep}${parts.slice(-keep).join(sep)}`;
}

export function ShortHash({ hash }: { hash?: string | null }) {
  return <span className="font-mono text-[12px] text-ink-2" title={hash ?? undefined}>{hash ? hash.slice(0, 8) : "–"}</span>;
}

export function LinkButton({ children, onClick, className }: { children: ReactNode; onClick: () => void; className?: string }) {
  return <button onClick={onClick} className={clsx("text-[13px] text-brand-ink hover:underline", className)}>{children}</button>;
}

/** Commands to start a factory's app, as people type them. */
export function StartCommands({ path, port }: { path: string; port?: number | null }) {
  const sep = path.includes("\\") ? "\\" : "/";
  const text = `cd "${path}${sep}engine"\nuv sync\nuv run factory serve${port ? ` --port ${port}` : ""}`;
  return (
    <div className="group relative rounded-[var(--radius-sm)] border border-rule bg-sunk">
      <div className="absolute right-1.5 top-1.5"><CopyButton text={text} label="Copy commands" /></div>
      <pre className="overflow-auto whitespace-pre-wrap break-all p-3 pr-10 font-mono text-[12px] leading-[1.6] text-ink">{text}</pre>
    </div>
  );
}

export function Pill({ on, children }: { on: boolean; children: ReactNode }) {
  return <span className={clsx("inline-flex items-center gap-1.5 text-[12.5px]", on ? "text-pass" : "text-ink-3")}>{children}</span>;
}

