// What the coding agents cost, each in the unit it reports (never converted), over time and broken
// down by workflow, role and coding agent; the most expensive runs; and the spending limits.

import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type StudioSettings } from "../lib/api";
import { v, type Keyed, type SpendData } from "../lib/v";
import {
  Button, Callout, Card, ErrorNote, Field, Input, Loading, Meter, Page, PageHeader, RankBars, Section, Segmented, Stat, Status, TimeBars,
  humanize, money, moneyAxis, plural, since, spendUnit, tokens, useToast,
} from "../ds";
import {
  ChartOrTable, DataTable, Explain, PeriodPicker, Refetching, axisDay, periodWords, providerName, useParam, usePeriod, useWorkflowName, weekLabel,
} from "./parts/insight-common";

type By = "day" | "week";

export default function Spend() {
  const [period, setPeriod] = usePeriod("30d");
  const [by, setBy] = useParam<By>("by", "day", ["day", "week"]);
  const q = useQuery({ queryKey: ["spend", period, by], queryFn: () => v.spend(period, by), placeholderData: keepPreviousData, refetchInterval: 30_000 });
  const d = q.data;
  return (
    <Page wide>
      <PageHeader
        title="Spend"
        description="What the coding agents cost, each in the unit it reports: dollars for Claude Code and Pi, tokens for Codex, premium requests for Copilot. Nothing is converted."
        actions={<>
          <Segmented items={[{ id: "day", label: "Per day" }, { id: "week", label: "Per week" }]} value={by} onChange={setBy} />
          <PeriodPicker value={period} onChange={setPeriod} />
        </>}
      />
      {q.isError && !d ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !d ? <Loading rows={4} /> : (
        <Refetching busy={q.isFetching && q.isPlaceholderData}>
          <Totals d={d} period={period} />
          <OverTime d={d} long={period !== "7d"} />
          <Breakdowns d={d} />
          <TopRuns d={d} />
        </Refetching>
      )}
      <Budgets />
    </Page>
  );
}

/** The measure a set of rows is compared in: dollars when any are reported, else tokens. */
function measureOf(rows: Keyed[]): { value: (r: Keyed) => number; format: (n: number) => string; unit: "usd" | "tokens" | "requests" } {
  if (rows.some((r) => r.usd > 0)) return { value: (r) => r.usd, format: (n) => money(n), unit: "usd" };
  if (rows.some((r) => r.input_tokens + r.output_tokens > 0)) return { value: (r) => r.input_tokens + r.output_tokens, format: (n) => `${tokens(n)} tokens`, unit: "tokens" };
  if (rows.some((r) => r.premium_requests > 0)) return { value: (r) => r.premium_requests, format: (n) => plural(n, "premium request"), unit: "requests" };
  return { value: (r) => r.usd, format: (n) => money(n), unit: "usd" };
}

function Totals({ d, period }: { d: SpendData; period: ReturnType<typeof usePeriod>[0] }) {
  const providers = d.by_provider.filter((p) => p.sessions > 0 || p.usd > 0 || p.premium_requests > 0);
  return (
    <Section title={`Total for ${periodWords(period)}`}>
      {!providers.length ? (
        <div className="text-[13px] text-ink-3">No agent session ran in this period, so nothing was spent.</div>
      ) : (
        <div className="flex flex-wrap divide-x divide-rule overflow-hidden rounded-[var(--radius-md)] border border-rule bg-surface">
          {providers.map((p) => (
            <div key={p.key} className="min-w-[240px] px-5 py-4">
              <Stat label={providerName(p.key)} value={spendUnit(p)}
                sub={[plural(p.sessions, "agent session"), p.usd > 0 || p.premium_requests > 0 ? `${tokens(p.input_tokens + p.output_tokens)} tokens` : null].filter(Boolean).join(", ")} />
            </div>
          ))}
        </div>
      )}
    </Section>
  );
}

function OverTime({ d, long }: { d: SpendData; long: boolean }) {
  const m = measureOf(d.series);
  const label = (key: string) => (d.by === "week" ? weekLabel(key) : axisDay(key, long));
  const data = d.series.map((x) => ({
    key: x.key, label: d.by === "week" ? axisDay(x.key, true) : axisDay(x.key, long), value: m.value(x),
    tooltip: `${m.format(m.value(x))}, ${plural(x.sessions, "agent session")}`,
  }));
  const others = d.by_provider.filter((p) => p.usd === 0 && (p.input_tokens + p.output_tokens > 0 || p.premium_requests > 0));
  const unitWords = m.unit === "usd" ? "dollars" : m.unit === "tokens" ? "tokens" : "premium requests";
  return (
    <Section title={d.by === "week" ? "Spend per week" : "Spend per day"} description={`In ${unitWords}${m.unit === "usd" && others.length ? `; ${others.map((p) => providerName(p.key)).join(" and ")} report${others.length === 1 ? "s" : ""} in another unit and ${others.length === 1 ? "is" : "are"} counted in the totals above` : ""}.`}>
      {!d.series.some((x) => m.value(x) > 0) ? <div className="text-[13px] text-ink-3">Nothing was spent in this period.</div> : (
        <ChartOrTable
          label="Spend over time"
          chart={<TimeBars data={data} height={190} format={m.format} axisFormat={m.unit === "usd" ? moneyAxis : m.unit === "tokens" ? tokens : String}
            ariaLabel={`Spend per ${d.by}, ${m.format(d.series.reduce((a, x) => a + m.value(x), 0))} in total`} labelEvery={d.by === "week" ? 1 : undefined} />}
          table={
            <DataTable caption="Spend over time" rows={[...d.series].reverse().filter((x) => x.sessions > 0 || x.usd > 0)} rowKey={(x) => x.key}
              columns={[
                { key: "when", label: d.by === "week" ? "Week" : "Day", render: (x) => label(x.key) },
                { key: "usd", label: "Dollars", align: "right", render: (x) => money(x.usd) },
                { key: "tok", label: "Tokens", align: "right", render: (x) => tokens(x.input_tokens + x.output_tokens) },
                { key: "req", label: "Premium requests", align: "right", render: (x) => x.premium_requests },
                { key: "s", label: "Agent sessions", align: "right", render: (x) => x.sessions },
              ]} />
          }
        />
      )}
    </Section>
  );
}

function Breakdown({ title, description, rows, name, href }: { title: string; description: string; rows: Keyed[]; name: (k: string) => string; href?: (k: string) => string }) {
  const m = measureOf(rows);
  return (
    <Section title={title} description={description}>
      <RankBars
        rows={rows.slice(0, 8).map((r) => ({ key: r.key, label: name(r.key), value: m.value(r), detail: `${plural(r.sessions, "agent session")}${m.unit === "usd" && (r.input_tokens + r.output_tokens) ? `, ${tokens(r.input_tokens + r.output_tokens)} tokens` : ""}`, href: href?.(r.key) }))}
        format={m.format}
        empty="Nothing spent in this period."
      />
    </Section>
  );
}

function Breakdowns({ d }: { d: SpendData }) {
  const wfName = useWorkflowName();
  return (
    <div className="grid grid-cols-1 gap-x-10 lg:grid-cols-3">
      <Breakdown title="By workflow" description="What each kind of work costs." rows={d.by_workflow} name={wfName} />
      <Breakdown title="By role" description="Which agent role spent it." rows={d.by_role} name={(k) => (k === "?" ? "Unknown role" : humanize(k))} />
      <Breakdown title="By coding agent" description="Each in its own unit." rows={d.by_provider} name={providerName} />
    </div>
  );
}

function TopRuns({ d }: { d: SpendData }) {
  const wfName = useWorkflowName();
  return (
    <Section title="Most expensive runs" description="The runs that cost the most in this period.">
      <DataTable
        caption="Most expensive runs"
        rows={d.top_runs.slice(0, 10)}
        rowKey={(r) => r.run_id}
        empty="No run spent anything in this period."
        columns={[
          { key: "title", label: "Run", className: "max-w-[520px]", render: (r) => <Link to={`/work/${r.run_id}`} className="line-clamp-1 font-medium text-ink hover:text-brand-ink hover:underline" title={r.title}>{r.title === r.run_id ? wfName(r.workflow) : r.title}</Link> },
          { key: "wf", label: "Workflow", render: (r) => <span className="text-ink-2">{wfName(r.workflow)}</span> },
          { key: "status", label: "Outcome", render: (r) => <Status status={r.status} /> },
          { key: "when", label: "Started", render: (r) => <span className="text-ink-2">{since(r.created_at)}</span> },
          { key: "s", label: "Sessions", align: "right", render: (r) => r.sessions },
          { key: "spend", label: "Spend", align: "right", render: (r) => <span className="font-medium">{spendUnit(r)}</span> },
        ]}
      />
    </Section>
  );
}

// ---------------------------------------------------------------------------
// Budgets
// ---------------------------------------------------------------------------

type Action = "pause" | "stop" | "alert";
const ACTIONS: { id: Action; label: string; about: string }[] = [
  { id: "pause", label: "Pause and ask", about: "Before its next agent session, the run waits in the Inbox for your approval. Approving allows one more amount the size of the limit; rejecting stops the run." },
  { id: "stop", label: "Stop the run", about: "The run fails with the reason, before its next agent session starts." },
  { id: "alert", label: "Only alert", about: "A warning is noted on the run and it carries on." },
];

const asText = (n: number | undefined) => (n ? String(n) : "");

/** The budget fields of the studio settings (engine server/settings.py). */
type BudgetSettings = StudioSettings & { budget_run_usd: number; budget_day_usd: number; budget_week_usd: number; budget_action: string };

function Budgets() {
  const qc = useQueryClient();
  const toast = useToast();
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => api.settings() as Promise<BudgetSettings> });
  const spend = useQuery({ queryKey: ["spend", "7d", "day"], queryFn: () => v.spend("7d", "day"), refetchInterval: 30_000 });
  const s = settings.data;
  const [form, setForm] = useState({ run: "", day: "", week: "", action: "pause" as Action });
  const [errors, setErrors] = useState<Record<string, string>>({});
  useEffect(() => {
    if (s) setForm({ run: asText(s.budget_run_usd), day: asText(s.budget_day_usd), week: asText(s.budget_week_usd), action: (s.budget_action as Action) || "pause" });
  }, [s]);
  const dirty = useMemo(() => Boolean(s) && (form.run !== asText(s!.budget_run_usd) || form.day !== asText(s!.budget_day_usd) || form.week !== asText(s!.budget_week_usd) || form.action !== (s!.budget_action || "pause")), [form, s]);
  const save = useMutation({
    mutationFn: async () => {
      const fresh = await api.settings(); // preserve every other setting as it is now
      const body: BudgetSettings = { ...(fresh as BudgetSettings), budget_run_usd: Number(form.run || 0), budget_day_usd: Number(form.day || 0), budget_week_usd: Number(form.week || 0), budget_action: form.action };
      return api.saveSettings(body);
    },
    onSuccess: (r) => { qc.setQueryData(["settings"], r); qc.invalidateQueries({ queryKey: ["spend"] }); toast("Limits saved", "pass"); },
    onError: (e) => toast(`Limits not saved: ${(e as Error).message}`, "fail"),
  });
  const submit = () => {
    const errs: Record<string, string> = {};
    for (const k of ["run", "day", "week"] as const) {
      const val = form[k].trim();
      if (val && (!/^\d+(\.\d{1,2})?$/.test(val) || Number(val) < 0)) errs[k] = "A dollar amount, like 25 or 7.50";
    }
    setErrors(errs);
    if (!Object.keys(errs).length) save.mutate();
  };
  const b = spend.data?.budgets;
  if (settings.isError) return <Section title="Budgets"><ErrorNote error={settings.error} retry={() => settings.refetch()} /></Section>;
  if (!s || !b) return <Section title="Budgets"><Loading rows={2} /></Section>;
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });
  const action = ACTIONS.find((a) => a.id === form.action) ?? ACTIONS[0];
  return (
    <Section title="Budgets" description="Limits the factory enforces before every agent session, not just reports.">
      <div className="grid grid-cols-1 gap-x-10 gap-y-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
        <div className="min-w-0">
          <Card>
            <div className="space-y-5">
              <Meter label="Today" value={b.today_usd} limit={b.day_usd || null} format={(n) => money(n)} />
              <Meter label="This week" value={b.this_week_usd} limit={b.week_usd || null} format={(n) => money(n)} />
              <div className="flex items-baseline gap-2 text-[13px]">
                <span className="flex-1 text-ink-2">Each run</span>
                <span className="text-ink">{b.run_usd ? `up to ${money(b.run_usd)}` : "no limit"}</span>
              </div>
            </div>
          </Card>
          <Explain>
            Limits count dollars, so they hold Claude Code and Pi. Codex (tokens) and Copilot (premium requests) are shown on this page but cannot be held
            to a dollar limit. Days and weeks follow the factory's timezone ({s.timezone}); a week runs Monday to Sunday. When a limit is reached,
            the factory does what you choose here: {ACTIONS.map((a) => a.label.toLowerCase()).join(", ")}.
          </Explain>
        </div>
        <Card>
          <form onSubmit={(e) => { e.preventDefault(); submit(); }}>
            <div className="grid grid-cols-1 gap-x-4 sm:grid-cols-3">
              <Field label="Per run" htmlFor="b-run" error={errors.run} hint="Empty for no limit"><DollarInput id="b-run" value={form.run} onChange={set("run")} /></Field>
              <Field label="Per day" htmlFor="b-day" error={errors.day}><DollarInput id="b-day" value={form.day} onChange={set("day")} /></Field>
              <Field label="Per week" htmlFor="b-week" error={errors.week}><DollarInput id="b-week" value={form.week} onChange={set("week")} /></Field>
            </div>
            <Field label="When a limit is reached">
              <div role="radiogroup" aria-label="When a limit is reached" className="space-y-2">
                {ACTIONS.map((a) => (
                  <label key={a.id} className="flex cursor-pointer items-start gap-2.5 text-[13.5px]">
                    <input type="radio" name="budget-action" className="mt-[3px] accent-[var(--color-brand)]" checked={form.action === a.id} onChange={() => setForm({ ...form, action: a.id })} />
                    <span><span className="text-ink">{a.label}</span><span className="block text-[12.5px] text-ink-3">{a.about}</span></span>
                  </label>
                ))}
              </div>
            </Field>
            {form.action !== "alert" && !form.run && !form.day && !form.week && <Callout tone="neutral">No limit is set, so nothing will {action.id === "pause" ? "pause" : "stop"}. Enter an amount above.</Callout>}
            <div className="mt-4 flex items-center gap-2">
              <Button type="submit" variant="primary" busy={save.isPending} disabled={!dirty}>Save limits</Button>
              {dirty && <Button type="button" variant="ghost" onClick={() => { setErrors({}); setForm({ run: asText(s.budget_run_usd), day: asText(s.budget_day_usd), week: asText(s.budget_week_usd), action: (s.budget_action as Action) || "pause" }); }}>Discard changes</Button>}
            </div>
          </form>
        </Card>
      </div>
    </Section>
  );
}

function DollarInput(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <div className="relative">
      <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[13.5px] text-ink-3">$</span>
      <Input inputMode="decimal" autoComplete="off" placeholder="No limit" className="pl-6 tabular-nums" {...props} />
    </div>
  );
}
