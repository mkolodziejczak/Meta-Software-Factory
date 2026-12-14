// Schedules in words and the schedule picker: common shapes (every day, weekdays, a weekday, a
// day of the month) at a time, anything else as a raw cron expression. Times are the factory's
// timezone, so they are shown in it too.

import { useState } from "react";
import { Field, Input, Select } from "../../ds";

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
export type Mode = "none" | "daily" | "weekdays" | "weekly" | "monthly" | "custom";
interface Parsed { mode: Mode; time: string; day: number; date: number }

export function parseCron(expr: string): Parsed {
  const base = { time: "09:00", day: 1, date: 1 };
  const e = (expr ?? "").trim();
  if (!e) return { mode: "none", ...base };
  const parts = e.split(/\s+/);
  if (parts.length !== 5) return { mode: "custom", ...base };
  const [m, h, dom, mon, dow] = parts;
  if (!/^\d+$/.test(m) || !/^\d+$/.test(h) || mon !== "*") return { mode: "custom", ...base };
  const time = `${h.padStart(2, "0")}:${m.padStart(2, "0")}`;
  if (dom === "*" && dow === "*") return { mode: "daily", ...base, time };
  if (dom === "*" && dow === "1-5") return { mode: "weekdays", ...base, time };
  if (dom === "*" && /^[0-7]$/.test(dow)) return { mode: "weekly", ...base, time, day: Number(dow) % 7 };
  if (/^\d+$/.test(dom) && Number(dom) >= 1 && Number(dom) <= 31 && dow === "*") return { mode: "monthly", ...base, time, date: Number(dom) };
  return { mode: "custom", ...base };
}

export function buildCron(mode: Mode, time: string, day: number, date: number): string {
  const [h, m] = (time || "09:00").split(":").map((x) => String(Number(x) || 0));
  switch (mode) {
    case "daily": return `${m} ${h} * * *`;
    case "weekdays": return `${m} ${h} * * 1-5`;
    case "weekly": return `${m} ${h} * * ${day}`;
    case "monthly": return `${m} ${h} ${date} * *`;
    default: return "";
  }
}

const FIELD = /^(\*|\d+(-\d+)?)(\/\d+)?(,(\*|\d+(-\d+)?)(\/\d+)?)*$/;
/** A light check of a cron expression's shape (the server reads it with croniter). */
export function cronProblem(expr: string): string | null {
  const parts = (expr ?? "").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return null;
  if (parts.length !== 5) return "Five fields: minute, hour, day of month, month, day of week";
  if (!parts.every((p) => FIELD.test(p))) return "Use numbers, *, ranges (1-5), lists (1,3) and steps (*/15)";
  return null;
}

const ordinal = (n: number) => `${n}${n % 10 === 1 && n !== 11 ? "st" : n % 10 === 2 && n !== 12 ? "nd" : n % 10 === 3 && n !== 13 ? "rd" : "th"}`;

/** "07:30" as the person's clock shows it (07:30 or 7:30 AM). */
function clockOf(time: string): string {
  const [h, m] = time.split(":").map(Number);
  return new Date(2000, 0, 3, h || 0, m || 0).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** "Runs every weekday at 07:30"; null when not scheduled. */
export function scheduleWords(expr: string | null | undefined): string | null {
  const parsed = parseCron(expr ?? "");
  const p = { ...parsed, time: clockOf(parsed.time) };
  switch (p.mode) {
    case "none": return null;
    case "daily": return `Runs every day at ${p.time}`;
    case "weekdays": return `Runs every weekday at ${p.time}`;
    case "weekly": return `Runs every ${DAYS[p.day]} at ${p.time}`;
    case "monthly": return `Runs on the ${ordinal(p.date)} of every month at ${p.time}`;
    default: return `Runs on a custom schedule (${(expr ?? "").trim()})`;
  }
}

/** A moment shown in the factory's timezone. */
export function inTz(iso: string | null | undefined, tz: string, opts: Intl.DateTimeFormatOptions): string {
  if (!iso) return "–";
  try {
    return new Date(iso).toLocaleString([], { ...opts, timeZone: tz || undefined });
  } catch {
    return new Date(iso).toLocaleString([], opts);
  }
}

/** The calendar day (YYYY-MM-DD) of a moment in the factory's timezone. */
export function dayInTz(iso: string | Date, tz: string): string {
  const d = typeof iso === "string" ? new Date(iso) : iso;
  try {
    return new Intl.DateTimeFormat("en-CA", { timeZone: tz || undefined, year: "numeric", month: "2-digit", day: "2-digit" }).format(d);
  } catch {
    return d.toISOString().slice(0, 10);
  }
}

export function SchedulePicker({ value, disabled, timezone, onChange }: { value: string; disabled: boolean; timezone: string; onChange: (v: string) => void }) {
  const parsed = parseCron(value);
  const [mode, setMode] = useState<Mode>(parsed.mode);
  const set = (next: Partial<Parsed>) => {
    const v = { ...parsed, mode, ...next };
    if (next.mode) setMode(next.mode);
    if (v.mode === "custom") {
      if (next.mode) onChange(value.trim() || "0 7 * * 1-5");
    } else onChange(buildCron(v.mode, v.time, v.day, v.date));
  };
  const problem = mode === "custom" ? cronProblem(value) : null;
  const words = !disabled && mode !== "none" && !problem ? scheduleWords(value) : null;
  return (
    <Field label="Schedule" htmlFor="sched-mode" error={problem}
      hint={disabled ? "A scheduled task needs a fixed task above: nobody is there to type one when it starts."
        : mode === "custom" ? `Cron: minute, hour, day of month, month, day of week; for example 0 7 * * 1-5. Times are in ${timezone}.`
          : words ? `${words} (${timezone}).` : "Start it yourself when you need it."}>
      <div className="flex flex-wrap items-center gap-2">
        <Select id="sched-mode" style={{ width: "auto" }} value={disabled ? "none" : mode} disabled={disabled} onChange={(e) => set({ mode: e.target.value as Mode })}>
          <option value="none">Not scheduled</option>
          <option value="daily">Every day</option>
          <option value="weekdays">Every weekday</option>
          <option value="weekly">Every week on</option>
          <option value="monthly">Every month on the</option>
          <option value="custom">Custom (cron)</option>
        </Select>
        {!disabled && mode === "weekly" && (
          <Select aria-label="Day of the week" style={{ width: "auto" }} value={parsed.day} onChange={(e) => set({ day: Number(e.target.value) })}>
            {DAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}
          </Select>
        )}
        {!disabled && mode === "monthly" && (
          <Select aria-label="Day of the month" style={{ width: "auto" }} value={parsed.date} onChange={(e) => set({ date: Number(e.target.value) })}>
            {Array.from({ length: 28 }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{ordinal(n)}</option>)}
          </Select>
        )}
        {!disabled && mode !== "none" && mode !== "custom" && (
          <>
            <span className="text-[13px] text-ink-2">at</span>
            <Input type="time" aria-label="Time" style={{ width: 132 }} value={parsed.mode === mode ? parsed.time : "09:00"} onChange={(e) => set({ time: e.target.value })} />
          </>
        )}
        {!disabled && mode === "custom" && (
          <Input mono aria-label="Cron expression" style={{ width: "auto", flex: 1, minWidth: 200 }} value={value} onChange={(e) => onChange(e.target.value)} placeholder="0 7 * * 1-5" />
        )}
      </div>
    </Field>
  );
}
