// The Budgets page: every limit against its spend with what remains and where it is heading, the
// week's forecast against the weekly limit, the editor for the limits (per-workflow ones included)
// and the history of warnings, pauses and stops. Same data as /api/m/ux-budgets/* and
// `factory budgets`.

import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Ban, Hand, Plus, Trash2 } from "lucide-react";
import { v } from "@kernel/lib/v";
import {
  Button, Callout, Card, ErrorNote, Field, IconButton, Input, Loading, Meter, Page, PageHeader, Section, Select, Status, dateTime, money, plural, since, tokens, useToast,
} from "@kernel/ds";
import { ChartOrTable, DataTable, Explain, providerName, useWorkflowName } from "@kernel/factory/parts/insight-common";
import { roleName } from "@kernel/factory/parts/work-bits";
import { LineLegend, TimeLineChart, type Series } from "./LineChart";
import { ACTION_WORDS, fetchHistory, fetchLimits, fetchStatus, pace, saveLimits, type HistoryItem, type LimitsForm, type RunLimit, type Status as BudgetStatus, moneyTick } from "./data";

export default function BudgetsPage() {
  const q = useQuery({ queryKey: ["budgets-status"], queryFn: fetchStatus, refetchInterval: 30_000 });
  const s = q.data;
  return (
    <Page wide>
      <PageHeader
        title="Budgets"
        description="Where spending stands against every limit, where it is heading this week, and what happened at the limits. Limits count dollars: what Claude Code and Pi report."
        actions={<Link to="/spend" className="text-[13px] text-brand-ink hover:underline">Spend in detail</Link>}
      />
      {q.isError && !s ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !s ? <Loading rows={5} /> : (
        <>
          {!s.any_limit && (
            <div className="mb-8">
              <Callout title="No limit is set">The factory spends without a ceiling. Set a daily, weekly, per-run or per-workflow limit below; the forecast and the history work either way.</Callout>
            </div>
          )}
          <Standing s={s} />
          <Forecast s={s} />
          <OtherUnits s={s} />
        </>
      )}
      <Editor />
      <History />
    </Page>
  );
}

// ---------------------------------------------------------------------------
// Where spending stands
// ---------------------------------------------------------------------------

function Standing({ s }: { s: BudgetStatus }) {
  const wfName = useWorkflowName();
  const rate = s.forecast.rate_usd_per_hour;
  return (
    <Section title="Where spending stands" description={`At a limit the factory ${ACTION_WORDS[s.limits.action] ?? s.limits.action}${s.limits.warn_pct ? `; it warns at ${s.limits.warn_pct}% of a limit` : ""}. Days and weeks follow the factory's timezone (${s.limits.timezone}).`}>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {s.periods.map((p) => (
          <Card key={p.scope}>
            <Meter label={p.label} value={p.spent} limit={p.limit || null} format={(n) => money(n, { precise: true })} />
            <div className="mt-2.5 text-[12.5px] text-ink-2">
              {p.limit ? <span className="font-medium text-ink">{p.reached ? "No dollars left" : `${money(p.remaining, { precise: true })} left`}. </span> : null}
              {pace(p, rate)}
            </div>
          </Card>
        ))}
        {s.run && <RunLimitCard r={s.run} title="Each run" />}
        {s.workflows.map((w) => <RunLimitCard key={w.scope} r={w} title={`Each run of ${wfName(w.workflow)}`} />)}
        {!s.run && !s.workflows.length && (
          <Card className="flex items-center text-[13px] text-ink-3">No per-run limit. A run can spend as much as the daily and weekly limits allow.</Card>
        )}
      </div>
    </Section>
  );
}

function RunLimitCard({ r, title }: { r: RunLimit; title: string }) {
  return (
    <Card>
      <div className="flex items-baseline gap-2 text-[13px]">
        <span className="flex-1 text-ink-2">{title}</span>
        <span className="font-medium text-ink">up to {money(r.limit)}</span>
      </div>
      {r.active.length > 0 ? (
        <div className="mt-2.5 space-y-2.5">
          {r.active.slice(0, 3).map((a) => (
            <Link key={a.run_id} to={`/work/${a.run_id}?tab=m:budget`} className="block hover:opacity-90">
              <Meter label={<span className="line-clamp-1">{a.title}</span>} value={a.spent} limit={a.ceiling} format={(n) => money(n, { precise: true })} />
            </Link>
          ))}
        </div>
      ) : <div className="mt-2 text-[12.5px] text-ink-3">None running now.</div>}
      <div className="mt-2.5 text-[12.5px] text-ink-2">
        {r.recent_runs
          ? <>Last 30 days: {plural(r.recent_runs, "run")}, typically {money(r.median_run_usd)}, at most {money(r.max_run_usd)}{r.over ? <span className="text-warn">; {r.over} reached the limit</span> : ""}.</>
          : "No finished run that spent dollars in the last 30 days."}
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// The week's forecast
// ---------------------------------------------------------------------------

function Forecast({ s }: { s: BudgetStatus }) {
  const f = s.forecast;
  const week = s.periods.find((p) => p.scope === "week")!;
  const t0 = new Date(f.week_start).getTime();
  const t1 = new Date(f.week_end).getTime();
  const now = new Date(s.now).getTime();
  const series: Series[] = useMemo(() => [
    { id: "actual", label: "Spent", color: "var(--color-series-1)", points: f.series.map((p) => ({ t: new Date(p.t).getTime(), v: p.usd })), step: true, area: true },
    ...(f.projection.length ? [{ id: "proj", label: "At this pace", color: "var(--color-series-1)", faded: true, points: f.projection.map((p) => ({ t: new Date(p.t).getTime(), v: p.usd })) }] : []),
  ], [f]);
  const refs = s.limits.week_usd ? [{ id: "week", label: `Weekly limit ${money(s.limits.week_usd)}`, value: s.limits.week_usd }] : [];
  const days = Array.from({ length: 7 }, (_, i) => t0 + i * 86400_000 + 43200_000);
  const headline = week.limit ? pace(week, f.rate_usd_per_hour) : f.rate_usd_per_hour > 0 ? `At this pace the week ends near ${money(f.projected_week_usd)}.` : "Nothing was spent in the last days.";
  const daily = Array.from({ length: 7 }, (_, i) => {
    const a = t0 + i * 86400_000, b = a + 86400_000;
    const at = (t: number) => { let v = 0; for (const p of f.series) { if (new Date(p.t).getTime() <= t) v = p.usd; } return v; };
    return { key: String(i), day: new Date(a + 43200_000).toLocaleDateString([], { weekday: "long" }), spent: a <= now ? at(Math.min(b, now)) - at(a) : null, future: a > now };
  });
  return (
    <Section title="This week" description={`${headline} The pace is the average over the last ${Math.round(f.rate_window_h)} hours: ${money(f.rate_usd_per_hour, { precise: true })} an hour.`}>
      <ChartOrTable
        label="Spending this week"
        legend={<LineLegend series={series} refs={refs.map((r) => ({ label: "Weekly limit" }))} />}
        chart={
          <Card className="!px-3 !py-3">
            <TimeLineChart t0={t0} t1={t1} now={now} series={series} refs={refs} ticks={days} height={250}
              tickLabel={(t) => new Date(t).toLocaleDateString([], { weekday: "short" })} timeLabel={(t) => dateTime(new Date(t).toISOString())}
              format={(n) => money(n, { precise: true })} axisFormat={moneyTick}
              ariaLabel={`Dollars spent this week, cumulative: ${money(week.spent)} so far${refs.length ? ` of a ${money(s.limits.week_usd)} limit` : ""}; projected ${money(f.projected_week_usd)}`} />
          </Card>
        }
        table={
          <DataTable caption="Spending this week by day" rows={daily} rowKey={(d) => d.key}
            columns={[
              { key: "d", label: "Day", render: (d) => d.day },
              { key: "s", label: "Spent", align: "right", render: (d) => (d.spent == null ? <span className="text-ink-3">to come</span> : money(d.spent, { precise: true })) },
            ]} />
        }
      />
    </Section>
  );
}

function OtherUnits({ s }: { s: BudgetStatus }) {
  if (!s.other_units.length) return null;
  return (
    <div className="-mt-5 mb-9">
      <Explain>
        Not counted toward the dollar limits this week:{" "}
        {s.other_units.map((o, i) => (
          <span key={o.provider}>{i ? "; " : ""}{providerName(o.provider)} used {[o.tokens ? `${tokens(o.tokens)} tokens` : "", o.premium_requests ? plural(o.premium_requests, "premium request") : ""].filter(Boolean).join(" and ")} in {plural(o.sessions, "session")}</span>
        ))}. Those coding agents report in their own unit, which is never converted into dollars.
      </Explain>
    </div>
  );
}

// ---------------------------------------------------------------------------
// The limits editor
// ---------------------------------------------------------------------------

const ACTIONS = [
  { id: "pause", label: "Pause and ask", about: "Before its next agent session, the run waits in the Inbox for your approval. Approving allows one more amount the size of the limit." },
  { id: "stop", label: "Stop the run", about: "The run fails with the reason, before its next agent session." },
  { id: "alert", label: "Only alert", about: "A warning on the run, and it carries on." },
];
const txt = (n: number | undefined) => (n ? String(n) : "");
const isAmount = (x: string) => !x.trim() || /^\d+(\.\d{1,2})?$/.test(x.trim());

interface FormState { run: string; day: string; week: string; warn: string; action: string; wf: { id: string; amount: string }[] }
const toForm = (l: LimitsForm): FormState => ({
  run: txt(l.run_usd), day: txt(l.day_usd), week: txt(l.week_usd), warn: String(l.warn_pct ?? 80), action: l.action || "pause",
  wf: Object.entries(l.workflows || {}).map(([id, a]) => ({ id, amount: String(a) })),
});

function Editor() {
  const qc = useQueryClient();
  const toast = useToast();
  const limits = useQuery({ queryKey: ["budgets-limits"], queryFn: fetchLimits });
  const workflows = useQuery({ queryKey: ["workflows"], queryFn: v.workflows, staleTime: 60_000 });
  const wfName = useWorkflowName();
  const [form, setForm] = useState<FormState | null>(null);
  const [adding, setAdding] = useState("");
  useEffect(() => { if (limits.data) setForm(toForm(limits.data)); }, [limits.data]);
  const save = useMutation({
    mutationFn: (f: FormState) => saveLimits({
      run_usd: Number(f.run || 0), day_usd: Number(f.day || 0), week_usd: Number(f.week || 0), warn_pct: Number(f.warn || 0), action: f.action,
      workflows: Object.fromEntries(f.wf.filter((w) => Number(w.amount) > 0).map((w) => [w.id, Number(w.amount)])),
    }),
    onSuccess: (r) => {
      qc.setQueryData(["budgets-limits"], r);
      for (const k of ["budgets-status", "settings", "spend", "budgets-burn"]) qc.invalidateQueries({ queryKey: [k] });
      toast("Limits saved", "pass");
    },
    onError: (e) => toast(`Limits not saved: ${(e as Error).message}`, "fail"),
  });
  if (limits.isError) return <Section title="Limits"><ErrorNote error={limits.error} retry={() => limits.refetch()} /></Section>;
  if (!form || !limits.data) return <Section title="Limits"><Loading rows={2} /></Section>;
  const base = toForm(limits.data);
  const dirty = JSON.stringify(form) !== JSON.stringify(base);
  const errors: Record<string, string> = {};
  for (const k of ["run", "day", "week"] as const) if (!isAmount(form[k])) errors[k] = "A dollar amount, like 25 or 7.50";
  if (!/^\d{1,3}$/.test(form.warn.trim()) || Number(form.warn) > 100) errors.warn = "A percentage from 0 to 100";
  form.wf.forEach((w, i) => { if (!isAmount(w.amount) || !w.amount.trim()) errors[`wf${i}`] = "A dollar amount"; });
  const ok = !Object.keys(errors).length;
  const set = (patch: Partial<FormState>) => setForm({ ...form, ...patch });
  const used = new Set(form.wf.map((w) => w.id));
  const choices = (workflows.data ?? []).filter((w) => !used.has(w.id));
  return (
    <Section title="Limits" description="The factory checks them before every agent session. The same settings as on Spend; saving here keeps every other setting as it is.">
      <Card>
        <form onSubmit={(e) => { e.preventDefault(); if (ok) save.mutate(form); }}>
          <div className="grid grid-cols-1 gap-x-4 sm:grid-cols-4">
            <Field label="Per day" htmlFor="bg-day" error={errors.day} hint="Empty for no limit"><Dollar id="bg-day" value={form.day} onChange={(x) => set({ day: x })} /></Field>
            <Field label="Per week" htmlFor="bg-week" error={errors.week}><Dollar id="bg-week" value={form.week} onChange={(x) => set({ week: x })} /></Field>
            <Field label="Per run" htmlFor="bg-run" error={errors.run}><Dollar id="bg-run" value={form.run} onChange={(x) => set({ run: x })} /></Field>
            <Field label="Warn at" htmlFor="bg-warn" error={errors.warn} hint="Share of a limit; 0 never warns">
              <div className="relative"><Input id="bg-warn" inputMode="numeric" className="pr-7 tabular-nums" value={form.warn} onChange={(e) => set({ warn: e.target.value })} /><span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-[13.5px] text-ink-3">%</span></div>
            </Field>
          </div>
          <Field label="Per run of a workflow" hint="A tighter (or looser) limit for each run of one workflow; it applies with the general per-run limit.">
            <div className="space-y-2">
              {form.wf.map((w, i) => (
                <div key={w.id} className="flex items-start gap-2">
                  <div className="flex h-9 min-w-0 flex-1 items-center rounded-[var(--radius-sm)] border border-rule bg-sunk px-3 text-[13.5px] text-ink">{wfName(w.id)}<span className="ml-2 truncate text-[12px] text-ink-3">{w.id}</span></div>
                  <div className="w-[140px]">
                    <Dollar id={`bg-wf-${i}`} aria-label={`Limit per run of ${wfName(w.id)}`} value={w.amount} onChange={(x) => set({ wf: form.wf.map((o, j) => (j === i ? { ...o, amount: x } : o)) })} />
                    {errors[`wf${i}`] && <div className="mt-1 text-[12px] text-fail">{errors[`wf${i}`]}</div>}
                  </div>
                  <IconButton label={`Remove the limit for ${wfName(w.id)}`} onClick={() => set({ wf: form.wf.filter((_, j) => j !== i) })}><Trash2 size={15} /></IconButton>
                </div>
              ))}
              {choices.length > 0 ? (
                <div className="flex items-center gap-2">
                  <Select aria-label="Workflow to limit" value={adding} onChange={(e) => setAdding(e.target.value)} className="max-w-[320px]">
                    <option value="">Choose a workflow…</option>
                    {choices.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                  </Select>
                  <Button type="button" icon={<Plus size={14} />} disabled={!adding} onClick={() => { set({ wf: [...form.wf, { id: adding, amount: "" }] }); setAdding(""); }}>Add a workflow limit</Button>
                </div>
              ) : !form.wf.length && <div className="text-[12.5px] text-ink-3">{workflows.isLoading ? "Loading the workflows…" : "This factory has no workflow to limit."}</div>}
            </div>
          </Field>
          <Field label="When a limit is reached">
            <div role="radiogroup" aria-label="When a limit is reached" className="grid grid-cols-1 gap-2 md:grid-cols-3">
              {ACTIONS.map((a) => (
                <label key={a.id} className="flex cursor-pointer items-start gap-2.5 text-[13.5px]">
                  <input type="radio" name="bg-action" className="mt-[3px] accent-[var(--color-brand)]" checked={form.action === a.id} onChange={() => set({ action: a.id })} />
                  <span><span className="text-ink">{a.label}</span><span className="block text-[12.5px] text-ink-3">{a.about}</span></span>
                </label>
              ))}
            </div>
          </Field>
          <div className="mt-2 flex items-center gap-2">
            <Button type="submit" variant="primary" busy={save.isPending} disabled={!dirty || !ok}>Save limits</Button>
            {dirty && <Button type="button" variant="ghost" onClick={() => setForm(base)}>Discard changes</Button>}
            <span className="ml-auto text-[12px] text-ink-3">Agents can set them too: <code>factory budgets --week 200 --workflow tdd=25</code></span>
          </div>
        </form>
      </Card>
    </Section>
  );
}

function Dollar({ id, value, onChange, ...rest }: { id: string; value: string; onChange: (v: string) => void; "aria-label"?: string }) {
  return (
    <div className="relative">
      <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[13.5px] text-ink-3">$</span>
      <Input id={id} inputMode="decimal" autoComplete="off" placeholder="No limit" className="pl-6 tabular-nums" value={value} onChange={(e) => onChange(e.target.value)} {...rest} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// History
// ---------------------------------------------------------------------------

function What({ h }: { h: HistoryItem }) {
  if (h.kind === "warning") return <span className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-warn"><AlertTriangle size={13} aria-hidden />Warned</span>;
  if (h.kind === "over") return <span className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-warn"><AlertTriangle size={13} aria-hidden />Over the limit</span>;
  if (h.kind === "stop") return <span className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-fail"><Ban size={13} aria-hidden />Stopped</span>;
  const d = h.decision;
  const label = h.status === "open" ? "Paused, waiting for you" : d === "approve" ? "Paused, then approved" : d === "reject" ? "Paused, then stopped" : "Paused";
  return <span className={`inline-flex items-center gap-1.5 text-[12.5px] font-medium ${d === "reject" ? "text-fail" : "text-wait"}`}><Hand size={13} aria-hidden />{label}</span>;
}

function detail(h: HistoryItem): string {
  if (h.kind === "warning") return `Spending ${h.label ?? h.scope} reached ${money(h.spent ?? 0, { precise: true })}, ${h.pct}% of the ${money(h.ceiling ?? 0, { precise: true })} limit.`;
  if (h.kind === "pause") {
    const who = h.answered_by ? ` by ${h.answered_by === "you" ? "you" : roleName(h.answered_by)}` : "";
    const at = h.answered_at ? ` ${since(h.answered_at)}` : "";
    const ans = h.status === "open" ? "Not answered yet." : h.decision === "approve" ? `Approved${who}${at}${h.extra_usd ? `, allowing ${money(h.extra_usd)} more` : ""}.` : h.decision === "reject" ? `Rejected${who}${at}: the run stopped.` : `Answered${who}${at}.`;
    return `${h.text.replace(/^\[budget\]\s*/, "").split(". Continue")[0]}. ${ans}`;
  }
  return h.text;
}

function History() {
  const q = useQuery({ queryKey: ["budgets-history"], queryFn: () => fetchHistory(90), refetchInterval: 60_000 });
  const wfName = useWorkflowName();
  return (
    <Section title="History" description="Warnings, pauses at a limit with your decision, and runs stopped at a limit, in the last 90 days.">
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !q.data ? <Loading rows={2} /> : (
        <DataTable caption="Budget history" rows={q.data.items} rowKey={(h) => `${h.kind}-${h.run_id}-${h.ts}-${h.question_id ?? ""}`}
          empty="Nothing happened at a limit in the last 90 days: no warning, pause or stop."
          columns={[
            { key: "when", label: "When", render: (h) => <span className="whitespace-nowrap text-ink-2" title={dateTime(h.ts)}>{since(h.ts)}</span> },
            { key: "what", label: "What", render: (h) => <What h={h} /> },
            { key: "run", label: "Run", className: "max-w-[320px]", render: (h) => (
              <Link to={`/work/${h.run_id}?tab=m:budget`} className="block hover:underline">
                <span className="line-clamp-1 font-medium text-ink">{h.title}</span>
                <span className="text-[12px] text-ink-3">{wfName(h.workflow)}</span>
              </Link>
            ) },
            { key: "d", label: "Detail", className: "max-w-[520px]", render: (h) => <span className="text-ink-2">{detail(h)}</span> },
            { key: "now", label: "The run now", render: (h) => <Status status={h.run_status} /> },
          ]} />
      )}
    </Section>
  );
}

