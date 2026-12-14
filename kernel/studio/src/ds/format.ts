// Formatting shared by every screen: money and other units, durations, times, statuses.

export function money(usd: number | null | undefined, opts: { precise?: boolean } = {}): string {
  if (usd == null || Number.isNaN(usd)) return "–";
  if (usd === 0) return "$0";
  if (!opts.precise && usd >= 100) return `$${Math.round(usd).toLocaleString()}`;
  return `$${usd.toFixed(usd < 1 ? 2 : 2)}`;
}

export function tokens(n: number | null | undefined): string {
  if (n == null) return "–";
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(n >= 10_000 ? 0 : 1)}k`;
  return String(n);
}

/** Spend in the unit a coding agent actually reports. */
export function spendUnit(s: { usd?: number; input_tokens?: number; output_tokens?: number; premium_requests?: number }): string {
  if (s.usd && s.usd > 0) return money(s.usd);
  if (s.premium_requests) return `${s.premium_requests} premium req.`;
  const t = (s.input_tokens ?? 0) + (s.output_tokens ?? 0);
  if (t) return `${tokens(t)} tokens`;
  return money(0);
}

export function duration(seconds: number | null | undefined): string {
  if (seconds == null || Number.isNaN(seconds)) return "–";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${s % 60 ? `${s % 60}s` : ""}`.trim();
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

export function since(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "–";
  const t = new Date(iso).getTime();
  const d = Math.round((now - t) / 1000);
  if (Math.abs(d) < 45) return d >= 0 ? "just now" : "in a moment";
  const fut = d < 0;
  const a = Math.abs(d);
  const unit = a < 3600 ? [Math.round(a / 60), "min"] : a < 86400 ? [Math.round(a / 3600), "h"] : a < 86400 * 14 ? [Math.round(a / 86400), "d"] : null;
  if (!unit) return new Date(iso).toLocaleDateString([], { day: "numeric", month: "short" });
  return fut ? `in ${unit[0]} ${unit[1]}` : `${unit[0]} ${unit[1]} ago`;
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  return new Date(iso).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function clock(iso: string | null | undefined): string {
  if (!iso) return "–";
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** Short money for chart axes: $0, $5, $12, $1.2k. */
export function moneyAxis(usd: number): string {
  if (usd >= 1000) return `$${(usd / 1000).toFixed(usd >= 10000 ? 0 : 1)}k`;
  if (usd >= 10 || Number.isInteger(usd)) return `$${Math.round(usd)}`;
  return `$${usd.toFixed(usd < 1 ? 2 : 1)}`;
}

export function weekday(key: string): string {
  const d = new Date(`${key}T12:00:00`);
  return Number.isNaN(d.getTime()) ? key : d.toLocaleDateString([], { weekday: "short" });
}

export function dayLabel(key: string): string {
  const d = new Date(`${key}T12:00:00`);
  if (Number.isNaN(d.getTime())) return key;
  return d.toLocaleDateString([], { weekday: "short", day: "numeric" });
}

export type Tone = "neutral" | "brand" | "pass" | "warn" | "fail" | "run" | "wait";

export interface StatusMeta {
  label: string;
  tone: Tone;
}

/** Run, step and question statuses in the words people use. */
export function statusMeta(status: string | null | undefined): StatusMeta {
  switch (status) {
    case "running": return { label: "Working", tone: "run" };
    case "pending": return { label: "Queued", tone: "neutral" };
    case "paused": return { label: "Waiting for you", tone: "wait" };
    case "waiting_rate_limit": return { label: "Waiting for limit", tone: "warn" };
    case "completed":
    case "passed": return { label: "Done", tone: "pass" };
    case "failed": return { label: "Failed", tone: "fail" };
    case "cancelled": return { label: "Cancelled", tone: "neutral" };
    case "skipped": return { label: "Skipped", tone: "neutral" };
    default: return { label: status ? status.replace(/_/g, " ") : "–", tone: "neutral" };
  }
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** "software__tdd" / "tdd" / "issue_sdlc" -> "TDD", "Issue SDLC" (when no better name is known). */
export function humanize(id: string | null | undefined): string {
  if (!id) return "–";
  const special: Record<string, string> = { tdd: "TDD", sdlc: "SDLC", ci: "CI", api: "API", ui: "UI", e2e: "E2E" };
  return id.split(/[_\-\s]+/).filter(Boolean).map((w, i) => special[w.toLowerCase()] ?? (i === 0 ? w[0].toUpperCase() + w.slice(1) : w)).join(" ");
}
