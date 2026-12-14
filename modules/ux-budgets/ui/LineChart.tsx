// One-axis line chart over time for spend: 2px lines, a 10% wash under the main series, dashed
// reference lines (limits) ending in their name and amount, event marks, a crosshair that snaps to
// the nearest data moment with one tooltip listing every series there.

import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";

export interface Pt { t: number; v: number }
export interface Series { id: string; label: string; color: string; points: Pt[]; step?: boolean; area?: boolean; faded?: boolean; format?: (v: number) => string }
/** A limit: flat at `value`, or stepping up at given moments (an approved extension). */
export interface RefLine { id: string; label: string; value: number; steps?: Pt[] }
export interface EventMark { t: number; color: string; label: string; detail?: string; icon?: ReactNode }

/** An axis top and tick step with 3 to 5 clean intervals (0, 2.5, 5, 7.5, 10, 12.5). */
function niceScale(v: number): { max: number; step: number } {
  if (v <= 0) return { max: 1, step: 0.25 };
  const exp = Math.pow(10, Math.floor(Math.log10(v)) - 1);
  for (const m of [1, 2, 2.5, 5, 10, 20, 25, 50, 100]) {
    const step = m * exp;
    if (Math.ceil(v / step) <= 5) return { max: Math.ceil(v / step) * step, step };
  }
  return { max: v, step: v / 4 };
}

const refAt = (r: RefLine, t: number) => {
  if (!r.steps?.length) return r.value;
  let v = r.steps[0].v;
  for (const p of r.steps) if (p.t <= t) v = p.v;
  return v;
};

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

/** The value of a series at a moment: the last point at or before it (steps), or interpolated (lines). */
export function valueAt(s: Series, t: number): number | null {
  const p = s.points;
  if (!p.length || t < p[0].t || t > p[p.length - 1].t) return null;
  let i = 0;
  while (i + 1 < p.length && p[i + 1].t <= t) i++;
  if (s.step || i + 1 >= p.length) return p[i].v;
  const a = p[i], b = p[i + 1];
  return b.t === a.t ? b.v : a.v + ((b.v - a.v) * (t - a.t)) / (b.t - a.t);
}

export function TimeLineChart({ t0, t1, series, refs = [], marks = [], now, ticks, tickLabel, format, axisFormat, height = 240, ariaLabel, timeLabel }: {
  t0: number; t1: number; series: Series[]; refs?: RefLine[]; marks?: EventMark[]; now?: number; ticks: number[]; tickLabel: (t: number) => string;
  format: (v: number) => string; axisFormat: (v: number) => string; height?: number; ariaLabel: string; timeLabel: (t: number) => string;
}) {
  const [ref, width] = useWidth();
  const [hx, setHx] = useState<number | null>(null);
  const [hm, setHm] = useState<number | null>(null);
  const padL = 52, padR = 150, padT = 14, padB = 26;
  const plotW = Math.max(10, width - padL - padR);
  const plotH = height - padT - padB;
  const scale = niceScale(Math.max(0, ...series.flatMap((s) => s.points.map((p) => p.v)), ...refs.flatMap((r) => [r.value, ...(r.steps ?? []).map((p) => p.v)])) * 1.04);
  const maxV = scale.max;
  const x = (t: number) => padL + ((t - t0) / Math.max(1, t1 - t0)) * plotW;
  const y = (v: number) => padT + plotH * (1 - v / maxV);
  const yTicks = Array.from({ length: Math.round(maxV / scale.step) + 1 }, (_, i) => i * scale.step);
  const moments = useMemo(() => [...new Set(series.flatMap((s) => s.points.map((p) => p.t)))].sort((a, b) => a - b), [series]);
  const path = (s: Series) => {
    if (!s.points.length) return "";
    let d = `M${x(s.points[0].t)},${y(s.points[0].v)}`;
    for (let i = 1; i < s.points.length; i++) {
      const p = s.points[i];
      d += s.step ? `H${x(p.t)}V${y(p.v)}` : `L${x(p.t)},${y(p.v)}`;
    }
    return d;
  };
  const refPath = (r: RefLine) => {
    if (!r.steps?.length) return `M${padL},${y(r.value)}H${padL + plotW}`;
    let d = `M${padL},${y(r.steps[0].v)}`;
    for (const p of r.steps.slice(1)) d += `H${Math.max(padL, Math.min(padL + plotW, x(p.t)))}V${y(p.v)}`;
    return `${d}H${padL + plotW}`;
  };
  const area = (s: Series) => (s.points.length ? `${path(s)}V${y(0)}H${x(s.points[0].t)}Z` : "");
  const onMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();  // the overlay, which starts at the plot's left edge
    const t = t0 + ((e.clientX - r.left) / plotW) * (t1 - t0);
    if (!moments.length) return;
    let best = moments[0];
    for (const m of moments) if (Math.abs(m - t) < Math.abs(best - t)) best = m;
    setHx(best);
  };
  // Labels at the end of reference lines must not collide: nudge them apart.
  const refLabels = useMemo(() => {
    const items = refs.map((r) => ({ ...r, ly: y(r.value) })).sort((a, b) => a.ly - b.ly);
    for (let i = 1; i < items.length; i++) if (items[i].ly - items[i - 1].ly < 14) items[i].ly = items[i - 1].ly + 14;
    return items;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refs, maxV, height]);
  const tipLeft = hx != null ? Math.min(Math.max(x(hx), 110), Math.max(110, width - 110)) : 0;
  return (
    <div ref={ref} className="relative w-full select-none" style={{ height }}>
      {width > 0 && (
        <svg width={width} height={height} role="img" aria-label={ariaLabel} className="block">
          {yTicks.map((v) => (
            <g key={v}>
              <line x1={padL} x2={padL + plotW} y1={y(v) + 0.5} y2={y(v) + 0.5} stroke="var(--color-rule)" />
              <text x={padL - 10} y={y(v) + 4} textAnchor="end" fontSize={11} fill="var(--color-ink-3)">{axisFormat(v)}</text>
            </g>
          ))}
          {ticks.map((t) => (
            <text key={t} x={x(t)} y={height - 7} textAnchor="middle" fontSize={11} fill="var(--color-ink-3)">{tickLabel(t)}</text>
          ))}
          {series.filter((s) => s.area).map((s) => <path key={`a-${s.id}`} d={area(s)} fill={s.color} opacity={0.1} />)}
          {refLabels.map((r) => (
            <g key={r.id}>
              <path d={refPath(r)} fill="none" stroke="var(--color-ink-2)" strokeWidth={1.5} strokeDasharray="6 4" />
              <text x={padL + plotW + 8} y={r.ly + 4} fontSize={11.5} fill="var(--color-ink-2)">{r.label}</text>
            </g>
          ))}
          {now != null && now > t0 && now < t1 && (
            <g>
              <line x1={x(now) + 0.5} x2={x(now) + 0.5} y1={padT} y2={padT + plotH} stroke="var(--color-rule-strong)" />
              <text x={x(now) + 4} y={padT + 10} fontSize={10.5} fill="var(--color-ink-3)">now</text>
            </g>
          )}
          {series.map((s) => (
            <path key={s.id} d={path(s)} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" opacity={s.faded ? 0.5 : 1} />
          ))}
          {series.filter((s) => !s.faded && s.points.length).map((s) => {
            const p = s.points[s.points.length - 1];
            return <circle key={`e-${s.id}`} cx={x(p.t)} cy={y(p.v)} r={4} fill={s.color} stroke="var(--color-surface)" strokeWidth={2} />;
          })}
          {hx != null && (
            <g pointerEvents="none">
              <line x1={x(hx) + 0.5} x2={x(hx) + 0.5} y1={padT} y2={padT + plotH} stroke="var(--color-ink-3)" />
              {series.map((s) => {
                const v = valueAt(s, hx);
                return v == null ? null : <circle key={s.id} cx={x(hx)} cy={y(v)} r={4} fill={s.color} stroke="var(--color-surface)" strokeWidth={2} />;
              })}
            </g>
          )}
        </svg>
      )}
      <div className="absolute" style={{ left: padL, top: padT, width: plotW, height: plotH }} onMouseMove={onMove} onMouseLeave={() => setHx(null)} />
      {marks.map((m, i) => (
        <button key={i} type="button" className="absolute z-[5] flex h-5 w-5 -translate-x-1/2 items-center justify-center rounded-full border-2 border-surface outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand)]"
          style={{ left: x(m.t), top: padT + plotH - 10, background: m.color }} aria-label={`${m.label}${m.detail ? `: ${m.detail}` : ""}`}
          onMouseEnter={() => setHm(i)} onMouseLeave={() => setHm(null)} onFocus={() => setHm(i)} onBlur={() => setHm(null)}>
          <span className="text-on-brand [&>svg]:h-[11px] [&>svg]:w-[11px]">{m.icon}</span>
        </button>
      ))}
      {marks.map((m, i) => (
        <div key={`l-${i}`} className="pointer-events-none absolute w-px" style={{ left: x(m.t), top: padT, height: plotH - 10, background: m.color, opacity: 0.45 }} />
      ))}
      {hm != null && marks[hm] && (
        <div className="pointer-events-none absolute z-10 max-w-[300px] -translate-x-1/2 rounded-[var(--radius-sm)] border border-rule bg-surface px-2.5 py-1.5 text-[12px] shadow-[var(--shadow-lift)]"
          style={{ left: Math.min(Math.max(x(marks[hm].t), 150), width - 150), top: Math.max(0, padT + plotH - 92) }}>
          <div className="font-medium text-ink">{marks[hm].label}</div>
          <div className="text-ink-3">{timeLabel(marks[hm].t)}</div>
          {marks[hm].detail && <div className="mt-0.5 line-clamp-3 text-ink-2">{marks[hm].detail}</div>}
        </div>
      )}
      {hx != null && hm == null && (
        <div className="pointer-events-none absolute z-10 min-w-[170px] -translate-x-1/2 rounded-[var(--radius-sm)] border border-rule bg-surface px-2.5 py-1.5 text-[12px] shadow-[var(--shadow-lift)]" style={{ left: tipLeft, top: 0 }}>
          <div className="mb-1 text-ink-3">{timeLabel(hx)}</div>
          {series.map((s) => {
            const v = valueAt(s, hx);
            return v == null ? null : (
              <div key={s.id} className="flex items-center gap-2">
                <span className="inline-block h-[2px] w-3 rounded" style={{ background: s.color, opacity: s.faded ? 0.5 : 1 }} aria-hidden />
                <span className="font-medium tabular-nums text-ink">{(s.format ?? format)(v)}</span>
                <span className="text-ink-2">{s.label}</span>
              </div>
            );
          })}
          {refs.map((r) => (
            <div key={r.id} className="flex items-center gap-2">
              <span className="inline-block w-3 border-t-[1.5px] border-dashed border-ink-2" aria-hidden />
              <span className="font-medium tabular-nums text-ink">{format(refAt(r, hx))}</span>
              <span className="text-ink-2">{r.label.replace(/ \$.*$/, "")}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Legend keys that mirror line marks: a solid stroke per series, a dashed one per limit. */
export function LineLegend({ series, refs = [], extra }: { series: { label: string; color: string; faded?: boolean }[]; refs?: { label: string }[]; extra?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-ink-2">
      {series.map((s) => (
        <span key={s.label} className="inline-flex items-center gap-1.5"><span className="inline-block h-[2px] w-4 rounded" style={{ background: s.color, opacity: s.faded ? 0.5 : 1 }} aria-hidden />{s.label}</span>
      ))}
      {refs.map((r) => (
        <span key={r.label} className="inline-flex items-center gap-1.5"><span className="inline-block w-4 border-t-[1.5px] border-dashed border-ink-2" aria-hidden />{r.label}</span>
      ))}
      {extra}
    </div>
  );
}
