// A run's Budget tab (its cumulative cost over time against its run and workflow limits, with the
// moments it warned, paused or stopped) and the compact budget card on Home.

import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Ban, Hand } from "lucide-react";
import type { RunView } from "@kernel/lib/v";
import { Card, EmptyState, ErrorNote, Loading, Meter, Section, clock, dateTime, money, plural, tokens } from "@kernel/ds";
import { ChartOrTable, DataTable, Explain, useWorkflowName } from "@kernel/factory/parts/insight-common";
import { roleName } from "@kernel/factory/parts/work-bits";
import { LineLegend, TimeLineChart, type EventMark, type Series } from "./LineChart";
import { ACTION_WORDS, fetchBurn, fetchStatus, pace, type Burn, moneyTick } from "./data";

const ACTIVE = ["running", "pending", "paused", "waiting_rate_limit"];

const MARK = {
  warning: { color: "var(--color-warn)", label: "Warned", icon: <AlertTriangle /> },
  over: { color: "var(--color-warn)", label: "Over the limit", icon: <AlertTriangle /> },
  pause: { color: "var(--color-wait)", label: "Paused at the limit", icon: <Hand /> },
  stop: { color: "var(--color-fail)", label: "Stopped at the limit", icon: <Ban /> },
};

const sentence = (t: string) => (t ? t[0].toUpperCase() + t.slice(1) : t);

function markDetail(m: Burn["marks"][number]): string {
  if (m.kind !== "pause") return sentence(m.text);
  const ans = m.status === "open" ? "Waiting for your answer." : m.decision === "approve" ? `Approved${m.answered_by ? ` by ${m.answered_by === "you" ? "you" : roleName(m.answered_by)}` : ""}${m.answered_at ? ` at ${clock(m.answered_at)}` : ""}.`
    : m.decision === "reject" ? `Rejected${m.answered_by ? ` by ${m.answered_by}` : ""}: the run stopped.` : "Answered.";
  return `${m.text.replace(/^\[budget\]\s*/, "").split(". Continue")[0]}. ${ans}`;
}

export function BudgetTab({ runId, run }: { runId: string; run: RunView }) {
  const live = ACTIVE.includes(run?.item?.status ?? "");
  const wfName = useWorkflowName();
  const q = useQuery({ queryKey: ["budgets-burn", runId], queryFn: () => fetchBurn(runId), refetchInterval: live ? 5000 : false });
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={3} />;
  const b = q.data;
  const unitWord = b.unit === "usd" ? "dollars" : b.unit === "tokens" ? "tokens" : "premium requests";
  const val = (p: Burn["points"][number]) => (b.unit === "usd" ? p.usd : b.unit === "tokens" ? p.tokens : p.premium_requests);
  const fmt = (n: number) => (b.unit === "usd" ? money(n, { precise: true }) : b.unit === "tokens" ? `${tokens(n)} tokens` : plural(Math.round(n), "premium request"));
  const limits = b.unit === "usd" ? b.limits : [];
  const header = (
    <p className="mb-4 max-w-[76ch] text-[13px] text-ink-2">
      {b.unit === "usd"
        ? limits.length
          ? <>This run spent <span className="font-medium text-ink">{money(b.total_usd, { precise: true })}</span>{limits.map((l) => `; ${l.scope === "run" ? "the per-run limit" : `the limit for ${wfName(b.workflow)}`} is ${money(l.ceiling)}${l.ceiling > l.limit ? ` (${money(l.limit)} plus ${money(l.ceiling - l.limit)} you approved)` : ""}`).join("")}. At a limit the factory {ACTION_WORDS[b.action] ?? b.action}.</>
          : <>This run spent <span className="font-medium text-ink">{money(b.total_usd, { precise: true })}</span>. No per-run limit applies to it; the daily and weekly limits are on <Link to="/budgets" className="text-brand-ink hover:underline">Budgets</Link>.</>
        : <>This run's coding agent reports {unitWord}, not dollars: {fmt(b.unit === "tokens" ? b.total_tokens : b.total_premium_requests)} so far. Dollar limits do not hold it.</>}
    </p>
  );
  if (!b.points.length) {
    return <Section title="Budget">{header}<EmptyState title={live ? "Nothing spent yet" : "This run spent nothing"}>Each agent session's cost is added here as it reports it.</EmptyState></Section>;
  }
  const start = new Date(b.start ?? b.points[0].t).getTime();
  const endIso = b.end ?? (live ? b.now : b.points[b.points.length - 1].t);
  const end = Math.max(new Date(endIso).getTime(), start + 60_000);
  const pad = (end - start) * 0.02;
  const pts = [{ t: start, v: 0 }, ...b.points.map((p) => ({ t: new Date(p.t).getTime(), v: val(p) }))];
  if (end > pts[pts.length - 1].t) pts.push({ t: end, v: pts[pts.length - 1].v });
  const series: Series[] = [{ id: "spent", label: "Spent so far", color: "var(--color-series-1)", points: pts, step: true, area: true }];
  const refs = limits.map((l) => ({ id: l.scope, label: `${l.scope === "run" ? "Run limit" : "Workflow limit"} ${money(l.ceiling)}`, value: l.ceiling,
    steps: (l.steps ?? []).map((p) => ({ t: p.t ? new Date(p.t).getTime() : start, v: p.usd })) }));
  const marks: EventMark[] = b.marks.map((m) => ({ t: new Date(m.ts).getTime(), color: MARK[m.kind].color, label: MARK[m.kind].label, detail: markDetail(m), icon: MARK[m.kind].icon }));
  const span = end - start;
  const step = [60_000, 300_000, 600_000, 900_000, 1_800_000, 3_600_000, 7_200_000, 21_600_000, 86_400_000].find((s) => span / s <= 8) ?? 86_400_000;
  const ticks: number[] = [];
  for (let t = Math.ceil(start / step) * step; t <= end && ticks.length < 12; t += step) ticks.push(t);
  const kinds = [...new Set(b.marks.map((m) => m.kind))];
  return (
    <Section title="Budget" description={`Cumulative ${unitWord} of this run over time, as each agent session reported them.`}>
      {header}
      <ChartOrTable
        label="This run's spending over time"
        legend={<LineLegend series={series} refs={refs.map((r) => ({ label: r.label.replace(/ \$.*$/, "") }))}
          extra={kinds.map((k) => <span key={k} className="inline-flex items-center gap-1.5"><span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: MARK[k].color }} aria-hidden />{MARK[k].label}</span>)} />}
        chart={
          <Card className="!px-3 !py-3">
            <TimeLineChart t0={start - pad} t1={end + pad} series={series} refs={refs} marks={marks} now={live ? new Date(b.now).getTime() : undefined} ticks={ticks} height={260}
              tickLabel={(t) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} timeLabel={(t) => dateTime(new Date(t).toISOString())}
              format={fmt} axisFormat={b.unit === "usd" ? moneyTick : b.unit === "tokens" ? tokens : String}
              ariaLabel={`Cumulative ${unitWord} of this run: ${fmt(val(b.points[b.points.length - 1]))}`} />
          </Card>
        }
        table={
          <DataTable caption="Cost reports and budget moments" rowKey={(r) => r.key}
            rows={[
              ...b.points.map((p, i) => ({ key: `p${i}`, t: p.t, what: `Agent session reported (${p.provider})`, total: fmt(val(p)) })),
              ...b.marks.map((m, i) => ({ key: `m${i}`, t: m.ts, what: `${MARK[m.kind].label}: ${markDetail(m)}`, total: "" })),
            ].sort((x, y) => x.t.localeCompare(y.t))}
            columns={[
              { key: "t", label: "When", render: (r) => clock(r.t) },
              { key: "w", label: "What", render: (r) => <span className="text-ink-2">{r.what}</span> },
              { key: "s", label: "Total so far", align: "right", render: (r) => r.total },
            ]} />
        }
      />
      {b.marks.length > 0 && (
        <ul className="mt-4 space-y-2">
          {b.marks.map((m, i) => (
            <li key={i} className="flex items-start gap-2 text-[13px]">
              <span className="mt-[3px] inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-on-brand [&>svg]:h-[10px] [&>svg]:w-[10px]" style={{ background: MARK[m.kind].color }} aria-hidden>{MARK[m.kind].icon}</span>
              <span><span className="font-medium text-ink">{MARK[m.kind].label}</span><span className="text-ink-3"> at {clock(m.ts)}. </span><span className="text-ink-2">{markDetail(m)}</span></span>
            </li>
          ))}
        </ul>
      )}
      <Explain>Only coding agents that report dollars (Claude Code, Pi) count toward dollar limits. Change the limits on <Link to="/budgets" className="text-brand-ink hover:underline">Budgets</Link>.</Explain>
    </Section>
  );
}

/** On Home, only when a limit is set: today and this week against their limits, with the pace. */
export function BudgetHomeCard() {
  const q = useQuery({ queryKey: ["budgets-status"], queryFn: fetchStatus, refetchInterval: 30_000 });
  const s = q.data;
  if (!s || !s.any_limit) return null;
  const periods = s.periods.filter((p) => p.limit);
  const week = s.periods.find((p) => p.scope === "week");
  const runs = [...(s.run?.active ?? []), ...s.workflows.flatMap((w) => w.active)];
  return (
    <div>
      <div className="mb-3 flex items-end gap-3">
        <h2 className="min-w-0 flex-1 text-[15px] font-[650] text-ink">Budget</h2>
        <Link to="/budgets" className="text-[13px] text-brand-ink hover:underline">Open budgets</Link>
      </div>
      <Card className="space-y-4">
        {periods.map((p) => <Meter key={p.scope} label={p.label} value={p.spent} limit={p.limit} format={(n) => money(n)} />)}
        {runs.slice(0, 2).map((r) => (
          <Link key={r.run_id} to={`/work/${r.run_id}?tab=m:budget`} className="block hover:opacity-90">
            <Meter label={<span className="line-clamp-1">{r.title}</span>} value={r.spent} limit={r.ceiling} format={(n) => money(n)} />
          </Link>
        ))}
        {!periods.length && !runs.length && <div className="text-[13px] text-ink-2">Per-run limits are set; no run is going now.</div>}
        {week && week.limit > 0 && <div className="text-[12.5px] text-ink-2">{pace(week, s.forecast.rate_usd_per_hour)}</div>}
      </Card>
    </div>
  );
}
