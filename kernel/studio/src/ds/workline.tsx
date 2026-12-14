// The work line: a run drawn as the production line it is. Stations are the agent steps,
// diamonds are the gates (inspection points) between them. Compact in lists, full on a run page.

import clsx from "clsx";
import { statusMeta } from "./format";

export interface LineStep {
  id: string;
  label: string;
  type: string; // agent | gate | foreach | until | ...
  status: string; // pending | running | passed | failed | skipped
  depth?: number;
  agent?: string | null;
  gates?: { passed: boolean; reason: string }[];
  checks?: string[];
}

const fillFor = (status: string) =>
  status === "passed" ? "var(--color-pass)"
    : status === "failed" ? "var(--color-fail)"
      : status === "running" ? "var(--color-run)"
        : "transparent";

const strokeFor = (status: string) =>
  status === "passed" ? "var(--color-pass)"
    : status === "failed" ? "var(--color-fail)"
      : status === "running" ? "var(--color-run)"
        : status === "skipped" ? "var(--color-rule-strong)"
          : "var(--color-ink-3)";

/** Top-level stations only: loops and fan-outs collapse into the step that owns them. */
export function lineStations(steps: LineStep[]): LineStep[] {
  return steps.filter((s) => (s.depth ?? 0) === 0);
}

function Mark({ s, size }: { s: LineStep; size: number }) {
  const isGate = s.type === "gate";
  return isGate ? (
    <svg width={size} height={size} viewBox="0 0 14 14" aria-hidden>
      <rect x="2.6" y="2.6" width="8.8" height="8.8" transform="rotate(45 7 7)" rx="1.2" fill={fillFor(s.status)} stroke={strokeFor(s.status)} strokeWidth="1.6" strokeDasharray={s.status === "skipped" ? "2 2" : undefined} />
    </svg>
  ) : (
    <svg width={size} height={size} viewBox="0 0 14 14" aria-hidden>
      <circle cx="7" cy="7" r="5.6" fill={fillFor(s.status)} stroke={strokeFor(s.status)} strokeWidth="1.6" strokeDasharray={s.status === "skipped" ? "2 2" : undefined} className={s.status === "running" ? "live-dot" : undefined} />
    </svg>
  );
}

const done = (st: string) => st === "passed" || st === "skipped";

export function WorkLine({ steps, size = "full", selected, onSelect, className }: {
  steps: LineStep[]; size?: "compact" | "full"; selected?: string | null; onSelect?: (id: string) => void; className?: string;
}) {
  const stations = lineStations(steps);
  if (!stations.length) return null;
  const title = (s: LineStep) => `${s.label}: ${statusMeta(s.status).label}${s.gates?.length ? ` (${s.gates[s.gates.length - 1].reason})` : ""}`;
  if (size === "compact") {
    return (
      <div className={clsx("flex items-center", className)} role="list" aria-label="Steps of this run">
        {stations.map((s, i) => (
          <div key={s.id} role="listitem" className="flex items-center" title={title(s)}>
            {i > 0 && <span className={clsx("h-[2px] w-3", done(stations[i - 1].status) ? "bg-pass/60" : "bg-rule-strong")} />}
            <Mark s={s} size={s.type === "gate" ? 9 : 10} />
          </div>
        ))}
      </div>
    );
  }
  const node = 16;
  const dense = stations.length > 9; // long workflows: narrower stations so the line fits
  return (
    <div className={clsx("flex w-full overflow-x-auto pb-1", className)} role="list" aria-label="Steps of this run">
      {stations.map((s, i) => {
        const left = i > 0 ? (done(stations[i - 1].status) ? "bg-pass/50" : "bg-rule-strong") : "bg-transparent";
        const right = i < stations.length - 1 ? (done(s.status) ? "bg-pass/50" : "bg-rule-strong") : "bg-transparent";
        return (
          <div key={s.id} role="listitem" className={clsx("flex flex-col items-center", dense ? "min-w-[64px]" : "min-w-[92px]", s.type === "gate" ? "flex-[0.7]" : "flex-1")}>
            <button type="button" title={title(s)} onClick={onSelect ? () => onSelect(s.id) : undefined} disabled={!onSelect}
              className={clsx("group flex w-full flex-col items-center rounded-[var(--radius-sm)] pb-1.5 pt-1", onSelect && "cursor-pointer hover:bg-hover", selected === s.id && "bg-brand-soft")}>
              <span className="relative flex w-full items-center justify-center" style={{ height: node }}>
                <span className={clsx("absolute left-0 right-1/2 top-1/2 h-[2px] -translate-y-1/2", left)} />
                <span className={clsx("absolute left-1/2 right-0 top-1/2 h-[2px] -translate-y-1/2", right)} />
                <span className="relative rounded-full bg-surface p-[2px]"><Mark s={s} size={s.type === "gate" ? 14 : node} /></span>
              </span>
              <span className={clsx("mt-1.5 line-clamp-2 px-1 text-center leading-tight", dense ? "text-[11px]" : "text-[12px]",
                selected === s.id ? "font-medium text-ink" : "text-ink-2 group-hover:text-ink", s.status === "skipped" && "text-ink-3")}>
                {s.label}
              </span>
            </button>
          </div>
        );
      })}
    </div>
  );
}

/** Small legend for the line's marks, for screens that show it large. */
export function WorkLineLegend() {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-ink-3">
      <span className="inline-flex items-center gap-1.5"><svg width="10" height="10" viewBox="0 0 14 14"><circle cx="7" cy="7" r="5.6" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>agent step</span>
      <span className="inline-flex items-center gap-1.5"><svg width="10" height="10" viewBox="0 0 14 14"><rect x="2.6" y="2.6" width="8.8" height="8.8" transform="rotate(45 7 7)" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>check</span>
      <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-pass" />passed</span>
      <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-run" />working</span>
      <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-fail" />failed</span>
    </div>
  );
}
