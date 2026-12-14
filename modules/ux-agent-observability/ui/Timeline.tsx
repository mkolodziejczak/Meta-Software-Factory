// A run's Timeline tab (a lane per role and one for checks, a bar per agent session and check,
// parallel sessions in their own row) and the Live sessions panel beside a running run.

import { useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Diamond } from "lucide-react";
import type { RunView } from "@kernel/lib/v";
import { Card, EmptyState, ErrorNote, Fact, Legend, Loading, Section, Status, StatusIcon, clock, dateTime, duration, plural, since, statusMeta } from "@kernel/ds";
import { ChartOrTable, DataTable, providerName } from "@kernel/factory/parts/insight-common";
import { roleName, stepName } from "@kernel/factory/parts/work-bits";
import { fetchLive, fetchTimeline, modelName, sessionCost, toolName, type Bar, type Mark, type Timeline } from "./data";

const ACTIVE = ["running", "pending", "paused", "waiting_rate_limit"];
const isActive = (s?: string | null) => !!s && ACTIVE.includes(s);

const COLORS: Record<string, string> = {
  passed: "var(--color-pass)", failed: "var(--color-fail)", running: "var(--color-run)", waiting_rate_limit: "var(--color-warn)", cancelled: "var(--color-ink-3)",
};
const color = (status: string) => COLORS[status] ?? "var(--color-ink-3)";
const statusWord = (b: Bar) => (b.kind === "gate" ? (b.status === "passed" ? "Check passed" : "Check failed") : statusMeta(b.status).label);

function useWidth(): [React.RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)));
    ro.observe(el);
    setW(Math.round(el.getBoundingClientRect().width));
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

const STEPS = [10, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800];

function ticks(t0: number, t1: number, plotW: number): number[] {
  const span = (t1 - t0) / 1000;
  const max = Math.max(2, Math.floor(plotW / 92));
  const step = STEPS.find((s) => span / s <= max) ?? STEPS[STEPS.length - 1];
  const out: number[] = [];
  let t = Math.ceil(t0 / 1000 / step) * step * 1000;
  // Steps of an hour or more align to the local clock, not to UTC.
  if (step >= 3600 && step <= 86400) {
    const d = new Date(t0);
    d.setMinutes(0, 0, 0);
    t = d.getTime();
    for (let i = 0; i < 48 && (t < t0 || (new Date(t).getHours() * 3600) % step !== 0); i++) t += 3600_000;
  }
  for (; t <= t1 && out.length < 60; t += step * 1000) out.push(t);
  return out;
}

const tickLabel = (t: number, span: number) => {
  const d = new Date(t);
  if (span > 2 * 86400_000) return d.toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", ...(span < 600_000 ? { second: "2-digit" } : {}) });
};

function BarTip({ b }: { b: Bar }) {
  return (
    <>
      <div className="font-medium text-ink">{b.kind === "gate" ? stepName(b.step_label) : `${roleName(b.lane)}: ${stepName(b.step_label)}`}{b.item ? ` (${b.item})` : ""}</div>
      <div className="mt-0.5 flex items-center gap-1.5 text-ink-2"><StatusIcon status={b.status} size={12} />{statusWord(b)}</div>
      <div className="mt-0.5 text-ink-2">{clock(b.start)} to {b.open ? "now" : clock(b.end)}, {duration(b.duration_s)}</div>
      {b.kind === "session" && <div className="text-ink-2">{sessionCost(b)}, {plural(b.tool_calls ?? 0, "tool call")}{b.tool_errors ? `, ${b.tool_errors} failed` : ""}</div>}
      {b.kind === "gate" && b.reason && <div className="mt-0.5 line-clamp-3 max-w-[300px] text-ink-3">{b.reason}</div>}
    </>
  );
}

function Gantt({ t, selected, onSelect }: { t: Timeline; selected: string | null; onSelect: (id: string | null) => void }) {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState<{ id: string; x: number; y: number } | null>(null);
  const [markHover, setMarkHover] = useState<{ m: Mark; x: number } | null>(null);
  const labelW = 150;
  const axisH = 26;
  const rowH = 22;
  const padY = 6;
  const plotW = Math.max(10, width - labelW - 12);
  const t0raw = new Date(t.start ?? t.now).getTime();
  const t1raw = new Date((t.active ? t.now : t.end) ?? t.now).getTime();
  const pad = Math.max(1000, (t1raw - t0raw) * 0.01);
  const t0 = t0raw - pad;
  const t1 = Math.max(t1raw + pad, t0 + 60_000);
  const x = (iso: string) => labelW + ((new Date(iso).getTime() - t0) / (t1 - t0)) * plotW;
  const lanes = useMemo(() => {
    let y = axisH;
    return t.lanes.map((l) => {
      const h = l.rows * rowH + padY * 2;
      const out = { ...l, y, h };
      y += h;
      return out;
    });
  }, [t.lanes]);
  const height = (lanes.length ? lanes[lanes.length - 1].y + lanes[lanes.length - 1].h : axisH) + 4;
  const laneOf = Object.fromEntries(lanes.map((l) => [l.id, l]));
  const tk = width ? ticks(t0, t1, plotW) : [];
  const hovered = hover ? t.bars.find((b) => b.id === hover.id) : null;
  const key = (b: Bar) => (e: KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(selected === b.id ? null : b.id); } };
  return (
    <div ref={ref} className="relative w-full select-none" style={{ height }}>
      {width > 0 && (
        <svg width={width} height={height} className="block" role="img" aria-label={`Timeline of ${plural(t.bars.length, "agent session and check", "agent sessions and checks")}`}>
          {lanes.map((l, i) => (
            <g key={l.id}>
              {i > 0 && <line x1={0} x2={width} y1={l.y + 0.5} y2={l.y + 0.5} stroke="var(--color-rule)" />}
              <text x={0} y={l.y + padY + rowH / 2 + 4} fontSize={12.5} fill="var(--color-ink)" fontWeight={500}>{l.kind === "checks" ? "Checks" : roleName(l.label).slice(0, 20)}</text>
              {l.rows > 1 && <text x={0} y={l.y + padY + rowH / 2 + 19} fontSize={11} fill="var(--color-ink-3)">{l.rows} at once</text>}
            </g>
          ))}
          {tk.map((v) => {
            const px = labelW + ((v - t0) / (t1 - t0)) * plotW;
            return (
              <g key={v}>
                <line x1={px + 0.5} x2={px + 0.5} y1={axisH - 4} y2={height - 4} stroke="var(--color-rule)" />
                <text x={px} y={12} fontSize={11} textAnchor={px > width - 36 ? "end" : "middle"} fill="var(--color-ink-3)">{tickLabel(v, t1 - t0)}</text>
              </g>
            );
          })}
          {t.active && <g><line x1={x(t.now) + 0.5} x2={x(t.now) + 0.5} y1={axisH - 6} y2={height - 4} stroke="var(--color-ink-2)" strokeWidth={1} /><text x={x(t.now) - 4} y={axisH - 9} fontSize={10.5} textAnchor="end" fill="var(--color-ink-2)">now</text></g>}
          {t.marks.map((m, i) => {
            const px = x(m.ts);
            return (
              <g key={i} onMouseEnter={() => setMarkHover({ m, x: px })} onMouseLeave={() => setMarkHover(null)} tabIndex={0} role="img"
                aria-label={`${m.kind === "budget" ? "Paused at a spending limit" : "Asked you"} at ${clock(m.ts)}: ${m.text}`}
                onFocus={() => setMarkHover({ m, x: px })} onBlur={() => setMarkHover(null)} className="cursor-default outline-none">
                <line x1={px + 0.5} x2={px + 0.5} y1={axisH} y2={height - 4} stroke="var(--color-wait)" strokeOpacity={0.55} />
                <rect x={px - 8} y={axisH - 10} width={16} height={height - axisH + 6} fill="transparent" />
                <path d={`M${px - 5},${axisH - 9} L${px + 5},${axisH - 9} L${px},${axisH - 2} Z`} fill="var(--color-wait)" />
              </g>
            );
          })}
          {t.bars.map((b) => {
            const l = laneOf[b.lane];
            if (!l) return null;
            // A 2px surface gap between back-to-back bars of one row.
            const x1 = x(b.start) + 1;
            const x2 = Math.max(x(b.end) - 1, x1 + 3);
            const gate = b.kind === "gate";
            const bh = gate ? 8 : 16;
            const name = stepName(b.step_label) + (b.item ? ` (${b.item})` : "");
            const room = Math.floor((x2 - x1 - 14) / 6.3);
            const label = gate || room < 6 ? "" : name.length <= room ? name : `${name.slice(0, room - 1).trimEnd()}…`;
            const cy = l.y + padY + b.row * rowH + rowH / 2;
            const sel = selected === b.id;
            const dim = (hover && hover.id !== b.id) || (selected && !sel);
            return (
              <g key={b.id} tabIndex={0} role="button" aria-pressed={sel}
                aria-label={`${b.kind === "gate" ? stepName(b.step_label) : `${roleName(b.lane)}, ${stepName(b.step_label)}`}: ${statusWord(b)}, ${duration(b.duration_s)}`}
                onMouseEnter={() => setHover({ id: b.id, x: (x1 + x2) / 2, y: cy })} onMouseLeave={() => setHover(null)}
                onFocus={() => setHover({ id: b.id, x: (x1 + x2) / 2, y: cy })} onBlur={() => setHover(null)}
                onClick={() => onSelect(sel ? null : b.id)} onKeyDown={key(b)} className="cursor-pointer outline-none [&:focus-visible>rect.hit]:stroke-[var(--color-brand)]"
                opacity={dim ? 0.45 : 1}>
                <rect className="hit" x={x1 - 3} y={cy - 11} width={x2 - x1 + 6} height={22} rx={5} fill="transparent" stroke={sel ? "var(--color-ink-2)" : "transparent"} strokeWidth={1.5} />
                <rect x={x1} y={cy - bh / 2} width={x2 - x1} height={bh} rx={Math.min(4, (x2 - x1) / 2)} fill={color(b.status)} />
                {label && <text x={x1 + 7} y={cy + 4} fontSize={11} fill="var(--color-surface)" fontWeight={500} pointerEvents="none">{label}</text>}
                {gate && <path d={`M${x2},${cy - 6} L${x2 + 6},${cy} L${x2},${cy + 6} L${x2 - 6},${cy} Z`} fill={color(b.status)} stroke="var(--color-surface)" strokeWidth={2} />}
              </g>
            );
          })}
        </svg>
      )}
      {hovered && hover && (
        <div className="pointer-events-none absolute z-10 min-w-[180px] rounded-[var(--radius-sm)] border border-rule bg-surface px-2.5 py-1.5 text-[12px] shadow-[var(--shadow-lift)]"
          style={{ left: Math.min(Math.max(hover.x, 120), width - 130), top: hover.y + 14, transform: "translateX(-50%)" }}>
          <BarTip b={hovered} />
        </div>
      )}
      {markHover && (
        <div className="pointer-events-none absolute z-10 max-w-[320px] rounded-[var(--radius-sm)] border border-rule bg-surface px-2.5 py-1.5 text-[12px] shadow-[var(--shadow-lift)]"
          style={{ left: Math.min(Math.max(markHover.x, 160), width - 170), top: axisH + 4, transform: "translateX(-50%)" }}>
          <div className="font-medium text-ink">{markHover.m.kind === "budget" ? "Paused at a spending limit" : `${roleName(markHover.m.by)} asked you`}, {clock(markHover.m.ts)}</div>
          <div className="mt-0.5 line-clamp-3 text-ink-2">{markHover.m.text}</div>
          <div className="mt-0.5 text-ink-3">{markHover.m.status === "open" ? "Not answered yet" : `${markHover.m.decision ? `${markHover.m.decision}, ` : "Answered "}${markHover.m.answered_at ? clock(markHover.m.answered_at) : ""}`}</div>
        </div>
      )}
    </div>
  );
}

function Detail({ b, onClose }: { b: Bar; onClose: () => void }) {
  return (
    <Card className="mt-4">
      <div className="mb-3 flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="text-[14px] font-[650] text-ink">{b.kind === "gate" ? stepName(b.step_label) : `${roleName(b.lane)}: ${stepName(b.step_label)}`}{b.item ? ` (${b.item})` : ""}</div>
          <div className="mt-0.5"><Status status={b.status} label={statusWord(b)} /></div>
        </div>
        <Link to={b.kind === "gate" ? "?tab=checks" : "?tab=agents"} className="text-[13px] text-brand-ink hover:underline">{b.kind === "gate" ? "Open the check's output" : "Open its transcript"}</Link>
        <button type="button" onClick={onClose} className="text-[13px] text-ink-3 hover:text-ink">Close</button>
      </div>
      <div className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
        <Fact label="Started">{dateTime(b.start)}</Fact>
        <Fact label={b.open ? "Running for" : "Took"}>{duration(b.duration_s)}</Fact>
        {b.kind === "session" && <>
          <Fact label="Coding agent">{providerName(b.provider ?? "")}, {modelName(b.model)}</Fact>
          <Fact label="Cost">{sessionCost(b)}</Fact>
          <Fact label="Tool calls">{b.tool_calls}{b.tool_errors ? `, ${b.tool_errors} failed` : ""}</Fact>
          <Fact label="Retries">{b.retries}{b.rate_limit_waits ? `, ${plural(b.rate_limit_waits, "usage-limit wait")}` : ""}</Fact>
        </>}
      </div>
      {(b.error || b.reason) && <p className={b.status === "failed" ? "mt-3 text-[13px] text-fail" : "mt-3 text-[13px] text-ink-2"}>{b.error || b.reason}</p>}
    </Card>
  );
}

export function TimelineTab({ runId, run }: { runId: string; run: RunView }) {
  const live = isActive(run?.item?.status);
  const q = useQuery({ queryKey: ["agents-timeline", runId], queryFn: () => fetchTimeline(runId), refetchInterval: live ? 4000 : false });
  const [selected, setSelected] = useState<string | null>(null);
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={4} />;
  const t = q.data;
  if (!t.bars.length) {
    return <EmptyState title={live ? "No agent has started yet" : "This run has no agent sessions or checks"}>
      {live ? "Each agent session and check appears here as a bar from its start to its end, one lane per role." : "Nothing ran that the timeline can show."}
    </EmptyState>;
  }
  const present = [...new Set(t.bars.filter((b) => b.kind === "session").map((b) => b.status))];
  const legend: { label: ReactNode; color: string }[] = present.map((s) => ({ label: statusMeta(s).label, color: color(s) }));
  const gates = t.bars.filter((b) => b.kind === "gate");
  const sel = t.bars.find((b) => b.id === selected) ?? null;
  const sessions = t.bars.filter((b) => b.kind === "session");
  const span = t.start && t.end ? (new Date(t.active ? t.now : t.end).getTime() - new Date(t.start).getTime()) / 1000 : null;
  const parallel = t.lanes.some((l) => l.rows > 1);
  return (
    <Section
      title="Timeline"
      description={`${plural(sessions.length, "agent session")}${gates.length ? ` and ${plural(gates.length, "check")}` : ""} over ${duration(span)}${parallel ? "; sessions that ran at the same time sit in rows of their lane" : ""}. Select a bar for its details.`}>
      <ChartOrTable
        label="Timeline of the run"
        legend={
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <Legend items={legend} />
            {gates.length > 0 && <span className="inline-flex items-center gap-1.5 text-[12px] text-ink-2"><Diamond size={11} className="text-ink-3" aria-hidden />Check, in the colour of its outcome</span>}
            {[...new Set(t.marks.map((m) => m.kind))].map((k) => (
              <span key={k} className="inline-flex items-center gap-1.5 text-[12px] text-ink-2"><span className="inline-block h-0 w-0 border-x-[5px] border-t-[7px] border-x-transparent border-t-[var(--color-wait)]" aria-hidden />{k === "budget" ? "Paused at a spending limit" : "Question to you"}</span>
            ))}
          </div>
        }
        chart={<Card className="!px-4 !py-3"><Gantt t={t} selected={selected} onSelect={setSelected} /></Card>}
        table={
          <DataTable caption="Sessions and checks in order" rows={[...t.bars].sort((a, b) => a.start.localeCompare(b.start))} rowKey={(b) => b.id}
            columns={[
              { key: "s", label: "Started", render: (b) => clock(b.start) },
              { key: "w", label: "Who", render: (b) => (b.kind === "gate" ? "Check" : roleName(b.lane)) },
              { key: "st", label: "Step", render: (b) => <>{stepName(b.step_label)}{b.item ? ` (${b.item})` : ""}</> },
              { key: "o", label: "Outcome", render: (b) => <Status status={b.status} label={statusWord(b)} /> },
              { key: "d", label: "Took", align: "right", render: (b) => duration(b.duration_s) },
              { key: "c", label: "Cost", align: "right", render: (b) => (b.kind === "session" ? sessionCost(b) : "") },
              { key: "t", label: "Tool calls", align: "right", render: (b) => (b.kind === "session" ? `${b.tool_calls}${b.tool_errors ? ` (${b.tool_errors} failed)` : ""}` : "") },
            ]} />
        }
      />
      {sel && <Detail b={sel} onClose={() => setSelected(null)} />}
    </Section>
  );
}

/** Beside a running run's overview: the agent sessions working now and their latest tool calls. */
export function LiveSessionsPanel({ runId, run }: { runId: string; run: RunView }) {
  const active = isActive(run?.item?.status);
  const q = useQuery({ queryKey: ["agents-live", runId], queryFn: () => fetchLive(runId), enabled: active, refetchInterval: active ? 3000 : false });
  if (!active || !q.data || !q.data.sessions.length) return null;
  return (
    <Section title="Live sessions" description={`${plural(q.data.sessions.length, "agent")} working now.`}>
      <Card padded={false} className="divide-y divide-rule">
        {q.data.sessions.map((s) => (
          <div key={s.index} className="px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="live-dot h-2 w-2 shrink-0 rounded-full bg-run" aria-hidden />
              <span className="min-w-0 flex-1 truncate text-[13.5px] font-medium text-ink">{roleName(s.role)}</span>
              <span className="shrink-0 text-[12px] tabular-nums text-ink-3">{duration(s.elapsed_s)}</span>
            </div>
            <div className="mt-0.5 truncate text-[12px] text-ink-3">{stepName(s.step_label)}{s.item ? ` (${s.item})` : ""}, {providerName(s.provider)}{s.status === "waiting_rate_limit" ? ", waiting for the usage limit" : ""}</div>
            {s.recent.length > 0 ? (
              <ul className="mt-2 space-y-1">
                {s.recent.map((r, i) => (
                  <li key={i} className="flex gap-2 text-[12.5px] text-ink-2">
                    {r.error ? <AlertTriangle size={12} className="mt-[3px] shrink-0 text-warn" aria-label="failed" /> : <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-ink-3" aria-hidden />}
                    <span className="min-w-0 flex-1 truncate" title={r.text}>{r.tool === "Bash" || r.text.startsWith(`${r.tool}:`) ? r.text.replace(/^[^:]+:\s*/, "") : r.text}</span>
                    <span className="shrink-0 text-[11px] text-ink-3" title={`${toolName(r.tool)}, ${dateTime(r.ts)}`}>{since(r.ts)}</span>
                  </li>
                ))}
              </ul>
            ) : <div className="mt-1.5 text-[12.5px] text-ink-3">Starting; no tool call yet.</div>}
            <div className="mt-1.5 text-[12px] text-ink-3">{plural(s.tool_calls, "tool call")}{s.tool_errors ? `, ${s.tool_errors} failed` : ""}</div>
          </div>
        ))}
      </Card>
    </Section>
  );
}
