// Charts for spend, quality and activity. Hand-built SVG/HTML (no chart library): thin marks,
// 4px rounded data ends on the baseline, 2px gaps, a recessive grid, a hover tooltip on every
// mark, direct labels only where they help, text in text inks (never the series colour).

import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import clsx from "clsx";

export interface BarDatum {
  key: string;
  label: string; // axis label
  value: number;
  /** Optional second value, drawn stacked on top (e.g. failed on top of passed). */
  value2?: number;
  tooltip?: ReactNode;
}

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const exp = Math.pow(10, Math.floor(Math.log10(v)));
  const n = v / exp;
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10;
  return step * exp;
}

function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null);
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

/**
 * Bars over time. One measure (`value`), optionally a second stacked one (`value2`) with its own
 * colour token; `format` renders values on the axis and in tooltips. Drawn in real pixels so the
 * rounded data ends stay round.
 */
export function TimeBars({ data, height = 168, format = (v: number) => String(v), axisFormat, color = "var(--color-series-1)", color2, ariaLabel, labelEvery }: {
  data: BarDatum[]; height?: number; format?: (v: number) => string; axisFormat?: (v: number) => string; color?: string; color2?: string; ariaLabel: string; labelEvery?: number;
}) {
  const fmtAxis = axisFormat ?? format;
  const [hover, setHover] = useState<number | null>(null);
  const [ref, width] = useWidth<HTMLDivElement>();
  const max = niceMax(Math.max(0, ...data.map((d) => d.value + (d.value2 ?? 0))));
  const ticks = [0, max / 2, max];
  const padL = 52;
  const padB = 24;
  const padT = 10;
  const n = Math.max(1, data.length);
  const plotW = Math.max(0, width - padL);
  const plotH = height - padB - padT;
  const slot = plotW / n;
  const barW = Math.max(2, Math.min(24, slot - 4));
  const every = labelEvery ?? Math.max(1, Math.ceil(n / Math.max(1, Math.floor(plotW / 64))));
  const r = Math.min(4, barW / 2);
  const roundTop = (x: number, y: number, w: number, h: number) =>
    h <= r ? `M${x},${y + h}V${y}H${x + w}V${y + h}Z` : `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
  return (
    <div ref={ref} className="relative w-full select-none" style={{ height }}>
      {width > 0 && (
        <svg role="img" aria-label={ariaLabel} width={width} height={height} className="block">
          {ticks.map((t) => {
            const y = padT + plotH * (1 - t / max);
            return (
              <g key={t}>
                <line x1={padL} x2={width} y1={y + 0.5} y2={y + 0.5} stroke="var(--color-rule)" strokeWidth={1} />
                <text x={padL - 10} y={y + 4} textAnchor="end" fontSize={11} fill="var(--color-ink-3)">{fmtAxis(t)}</text>
              </g>
            );
          })}
          {data.map((d, i) => {
            const h1 = (d.value / max) * plotH;
            const h2 = ((d.value2 ?? 0) / max) * plotH;
            const x = padL + i * slot + (slot - barW) / 2;
            const base = padT + plotH;
            const dim = hover !== null && hover !== i;
            return (
              <g key={d.key} opacity={dim ? 0.4 : 1}>
                {h1 > 0 && <path d={h2 > 0 ? `M${x},${base}V${base - h1}H${x + barW}V${base}Z` : roundTop(x, base - h1, barW, h1)} fill={color} />}
                {h2 > 0 && <path d={roundTop(x, base - h1 - h2 - (h1 > 0 ? 2 : 0), barW, h2)} fill={color2 ?? color} />}
              </g>
            );
          })}
          {data.map((d, i) => (i % every === 0 ? (
            <text key={d.key} x={padL + (i + 0.5) * slot} y={height - 6} textAnchor="middle" fontSize={11} fill="var(--color-ink-3)">{d.label}</text>
          ) : null))}
        </svg>
      )}
      <div className="absolute flex" style={{ left: padL, right: 0, top: padT, height: plotH }}>
        {data.map((d, i) => (
          <div key={d.key} className="h-full flex-1" onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} />
        ))}
      </div>
      {hover !== null && data[hover] && (
        <div className="pointer-events-none absolute z-10 min-w-[130px] -translate-x-1/2 rounded-[var(--radius-sm)] border border-rule bg-surface px-2.5 py-1.5 text-[12px] shadow-[var(--shadow-lift)]"
          style={{ left: Math.min(Math.max(padL + (hover + 0.5) * slot, 70), Math.max(70, width - 70)), top: 0 }}>
          <div className="font-medium text-ink">{data[hover].label}</div>
          <div className="text-ink-2">{data[hover].tooltip ?? format(data[hover].value)}</div>
        </div>
      )}
    </div>
  );
}

/** Ranked magnitudes as labelled horizontal bars (the label and value are always text). */
export function RankBars({ rows, format = (v: number) => String(v), color = "var(--color-series-1)", empty = "Nothing yet." }: {
  rows: { key: string; label: ReactNode; value: number; detail?: ReactNode; href?: string }[]; format?: (v: number) => string; color?: string; empty?: string;
}) {
  const max = Math.max(0, ...rows.map((r) => r.value)) || 1;
  if (!rows.length) return <div className="text-[13px] text-ink-3">{empty}</div>;
  return (
    <div className="space-y-2.5">
      {rows.map((r) => (
        <div key={r.key} title={typeof r.label === "string" ? `${r.label}: ${format(r.value)}` : undefined}>
          <div className="flex items-baseline gap-3 text-[13px]">
            <span className="min-w-0 flex-1 truncate text-ink">{r.label}</span>
            <span className="tabular-nums text-ink-2">{format(r.value)}</span>
          </div>
          <div className="mt-1 h-1.5 w-full rounded-full bg-sunk">
            <div className="h-1.5 rounded-full" style={{ width: `${Math.max(1.5, (r.value / max) * 100)}%`, background: color }} />
          </div>
          {r.detail && <div className="mt-0.5 text-[12px] text-ink-3">{r.detail}</div>}
        </div>
      ))}
    </div>
  );
}

/** Progress against a limit: the limit is a tick, the fill turns warn/fail near and over it. */
export function Meter({ value, limit, format = (v: number) => String(v), label }: { value: number; limit?: number | null; format?: (v: number) => string; label: ReactNode }) {
  const has = Boolean(limit && limit > 0);
  const ratio = has ? value / (limit as number) : 0;
  const tone = !has ? "brand" : ratio >= 1 ? "fail" : ratio >= 0.8 ? "warn" : "pass";
  const fill = { brand: "var(--color-brand)", pass: "var(--color-pass)", warn: "var(--color-warn)", fail: "var(--color-fail)" }[tone];
  return (
    <div>
      <div className="flex items-baseline gap-2 text-[13px]">
        <span className="flex-1 text-ink-2">{label}</span>
        <span className="font-medium tabular-nums text-ink">{format(value)}</span>
        <span className="text-ink-3">{has ? `of ${format(limit as number)}` : "no limit"}</span>
      </div>
      <div className="relative mt-1.5 h-2 w-full rounded-full bg-sunk" title={has ? `${Math.round(ratio * 100)}% of the limit` : "no limit set"}>
        <div className="h-2 rounded-full" style={{ width: `${has ? Math.min(100, ratio * 100) : 0}%`, background: fill }} />
      </div>
    </div>
  );
}

/** A tiny trend line for a stat tile (no axes); the hover title carries the numbers. */
export function Sparkline({ values, width = 120, height = 30, color = "var(--color-series-1)", title }: { values: number[]; width?: number; height?: number; color?: string; title?: string }) {
  const pts = useMemo(() => {
    const max = Math.max(0, ...values) || 1;
    const n = Math.max(1, values.length - 1);
    return values.map((v, i) => `${(i / n) * (width - 4) + 2},${height - 2 - (v / max) * (height - 6)}`).join(" ");
  }, [values, width, height]);
  if (!values.length) return null;
  return (
    <svg width={width} height={height} role="img" aria-label={title} className="block">
      <title>{title}</title>
      <polyline points={pts} fill="none" stroke={color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

/** Share of passes, as a split bar with the numbers spelled out. */
export function PassBar({ passed, failed, className }: { passed: number; failed: number; className?: string }) {
  const total = passed + failed;
  const p = total ? (passed / total) * 100 : 0;
  return (
    <div className={clsx("flex items-center gap-2", className)} title={`${passed} passed, ${failed} failed`}>
      <div className="flex h-1.5 w-24 overflow-hidden rounded-full bg-sunk">
        {passed > 0 && <div className="h-full bg-pass" style={{ width: `${p}%` }} />}
        {failed > 0 && <div className="h-full bg-fail" style={{ width: `${100 - p}%`, marginLeft: passed > 0 ? 2 : 0 }} />}
      </div>
      <span className="text-[12px] tabular-nums text-ink-2">{total ? `${Math.round(p)}%` : "–"}</span>
    </div>
  );
}

/** A headline number with a label and an optional trend (the stat tile). */
export function Stat({ label, value, sub, trend }: { label: ReactNode; value: ReactNode; sub?: ReactNode; trend?: ReactNode }) {
  return (
    <div className="min-w-0">
      <div className="text-[12.5px] text-ink-2">{label}</div>
      <div className="mt-1 flex items-end gap-3">
        <div className="text-[26px] font-[650] leading-none tracking-[-0.02em] text-ink tabular-nums">{value}</div>
        {trend}
      </div>
      {sub && <div className="mt-1.5 text-[12.5px] text-ink-3">{sub}</div>}
    </div>
  );
}

/** Legend entries: a mark swatch beside a text label (identity is never colour alone). */
export function Legend({ items }: { items: { label: ReactNode; color: string }[] }) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-ink-2">
      {items.map((i, k) => (
        <span key={k} className="inline-flex items-center gap-1.5"><span className="inline-block h-2.5 w-2.5 rounded-[3px]" style={{ background: i.color }} />{i.label}</span>
      ))}
    </div>
  );
}
