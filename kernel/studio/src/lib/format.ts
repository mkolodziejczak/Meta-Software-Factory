export function fmtDuration(ms: number): string {
  if (!isFinite(ms) || ms < 0) return "–";
  const s = Math.floor(ms / 1000);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${s % 60}s`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

/** Dollars, or Copilot CLI's premium requests when that is all a run reports. */
export function fmtSpend(usd: number | null | undefined, premiumRequests?: number | null): string {
  if (!usd && premiumRequests) return `${premiumRequests} premium request${premiumRequests === 1 ? "" : "s"}`;
  return fmtMoney(usd);
}

export function fmtMoney(usd: number | null | undefined): string {
  if (usd == null || !isFinite(usd)) return "–";
  return `$${usd.toFixed(usd < 10 ? 2 : 1)}`;
}

export function fmtTokens(n: number | null | undefined): string {
  if (n == null) return "–";
  if (n < 1000) return String(n);
  if (n < 1_000_000) return `${(n / 1000).toFixed(1)}k`;
  return `${(n / 1_000_000).toFixed(2)}M`;
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso);
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso);
  return d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function elapsed(start?: string | null, end?: string | null): string {
  if (!start) return "–";
  const a = new Date(start).getTime();
  const b = end ? new Date(end).getTime() : Date.now();
  return fmtDuration(b - a);
}

export function shortId(id: string): string {
  return id.length > 22 ? id.slice(0, 20) + "…" : id;
}
