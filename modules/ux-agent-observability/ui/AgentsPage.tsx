// The Agents page: what the agents do and how well, per role, coding agent and model, for a period.
// Same data as GET /api/m/ux-agent-observability/stats and `factory agents-stats`.

import { useState } from "react";
import { Link } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import {
  Drawer, EmptyState, ErrorNote, Legend, Loading, Page, PageHeader, PassBar, RankBars, Section, Segmented, Sparkline, Stat, Status, TimeBars,
  dateTime, duration, money, plural, since,
} from "@kernel/ds";
import {
  ChartOrTable, DataTable, Explain, PeriodPicker, Refetching, StatCell, StatRow, axisDay, percent, periodWords, providerName, useParam, usePeriod, useWorkflowName,
  type Column, type Period,
} from "@kernel/factory/parts/insight-common";
import { roleName, stepName } from "@kernel/factory/parts/work-bits";
import { fetchRole, fetchStats, modelName, perSession, perSessionTitle, sessionCost, toolName, type Row, type SessionRow, type Stats, type ToolError } from "./data";

const count = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(1));

export default function AgentsPage() {
  const [period, setPeriod] = usePeriod("30d");
  const [role, setRole] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["agents-stats", period], queryFn: () => fetchStats(period), placeholderData: keepPreviousData, refetchInterval: 30_000 });
  const d = q.data;
  return (
    <Page wide>
      <PageHeader
        title="Agents"
        description="What the agents do and how well: every agent session per role, coding agent and model, with its tools, errors and cost in the unit its coding agent reports."
        actions={<PeriodPicker value={period} onChange={setPeriod} />}
      />
      {q.isError && !d ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !d ? <Loading rows={5} /> : (
        <Refetching busy={q.isFetching && q.isPlaceholderData}>
          {d.total.sessions === 0 ? (
            <EmptyState title={`No agent worked in ${periodWords(period)}`} action={<Link to="/work/new" className="text-[13px] text-brand-ink hover:underline">Give the factory work</Link>}>
              Every agent session of every run is counted here: who worked, how long, with which tools, and how it ended.
            </EmptyState>
          ) : (
            <>
              <Headline d={d} period={period} />
              <PerDay d={d} long={period !== "7d"} />
              <Roles d={d} onOpen={setRole} />
              <CodingAgents d={d} />
              <div className="grid grid-cols-1 gap-x-10 xl:grid-cols-2">
                <ToolMix d={d} />
                <ToolErrors errors={d.tool_errors} />
              </div>
              <div className="grid grid-cols-1 gap-x-10 xl:grid-cols-2">
                <Sessions title="Slowest sessions" description="The agent sessions that took longest." rows={d.slowest} measure="duration" />
                <Sessions title="Most expensive sessions" description="Each in its coding agent's unit; dollars first." rows={d.most_expensive} measure="cost" />
              </div>
            </>
          )}
        </Refetching>
      )}
      <RoleDrawer role={role} period={period} onClose={() => setRole(null)} />
    </Page>
  );
}

function Headline({ d, period }: { d: Stats; period: Period }) {
  const t = d.total;
  const trend = d.daily.map((x) => x.sessions);
  return (
    <Section title={`In ${periodWords(period)}`}>
      <StatRow>
        <StatCell>
          <Stat label="Agent sessions" value={t.sessions.toLocaleString()} sub={`in ${plural(d.runs, "run")}${t.running ? `, ${t.running} working now` : ""}`}
            trend={trend.length > 1 ? <Sparkline values={trend} width={84} height={26} title={`Sessions per day: ${trend.join(", ")}`} /> : undefined} />
        </StatCell>
        <StatCell>
          <Stat label="Succeeded" value={percent(t.success_rate)} sub={t.failed ? `${plural(t.failed, "session")} failed${t.retries ? `, ${plural(t.retries, "retry", "retries")}` : ""}` : t.retries ? `none failed, ${plural(t.retries, "retry", "retries")}` : "none failed"} />
        </StatCell>
        <StatCell>
          <Stat label="Typical session" value={duration(t.median_s)} sub={t.p90_s != null ? `the slowest tenth take over ${duration(t.p90_s)}` : undefined} />
        </StatCell>
        <StatCell>
          <Stat label="Tool calls" value={t.tool_calls.toLocaleString()}
            sub={`${t.tool_calls_per_session != null ? `${t.tool_calls_per_session.toFixed(1)} per session, ` : ""}${plural(t.tool_errors, "failed call")}${t.rate_limit_waits ? `, ${plural(t.rate_limit_waits, "usage-limit wait")}` : ""}`} />
        </StatCell>
      </StatRow>
    </Section>
  );
}

function PerDay({ d, long }: { d: Stats; long: boolean }) {
  const data = d.daily.map((x) => ({
    key: x.day, label: axisDay(x.day, long), value: x.sessions - x.failed, value2: x.failed,
    tooltip: x.sessions ? `${plural(x.sessions, "session")}${x.failed ? `, ${x.failed} failed` : ""}; ${plural(x.tool_calls, "tool call")}${x.tool_errors ? `, ${x.tool_errors} failed` : ""}` : "No sessions",
  }));
  return (
    <Section title="Sessions per day" description="Agent sessions by the day they started, failed ones on top.">
      <ChartOrTable
        label="Sessions per day"
        legend={<Legend items={[{ label: "Ended well", color: "var(--color-series-1)" }, { label: "Failed", color: "var(--color-fail)" }]} />}
        chart={<TimeBars data={data} height={170} color="var(--color-series-1)" color2="var(--color-fail)" format={count} ariaLabel={`Agent sessions per day, ${d.total.sessions} in all`} />}
        table={
          <DataTable caption="Sessions per day" rows={[...d.daily].reverse().filter((x) => x.sessions)} rowKey={(x) => x.day}
            columns={[
              { key: "day", label: "Day", render: (x) => axisDay(x.day, true) },
              { key: "s", label: "Sessions", align: "right", render: (x) => x.sessions },
              { key: "f", label: "Failed", align: "right", render: (x) => x.failed },
              { key: "t", label: "Tool calls", align: "right", render: (x) => x.tool_calls },
              { key: "e", label: "Failed calls", align: "right", render: (x) => x.tool_errors },
              { key: "u", label: "Dollars", align: "right", render: (x) => money(x.usd) },
            ]} />
        }
      />
    </Section>
  );
}

function rowColumns(name: (r: Row) => React.ReactNode, opts: { questions?: boolean } = {}): Column<Row>[] {
  const cols: Column<Row>[] = [
    { key: "name", label: "", className: "min-w-[180px]", render: name },
    { key: "s", label: "Sessions", align: "right", render: (r) => <span title={r.running ? `${r.running} working now` : undefined}>{r.sessions}</span> },
    { key: "ok", label: "Succeeded", render: (r) => <PassBar passed={r.passed} failed={r.failed} /> },
    { key: "med", label: "Typical", align: "right", className: "whitespace-nowrap", render: (r) => <span title={r.p90_s != null ? `slowest tenth: over ${duration(r.p90_s)}` : undefined}>{duration(r.median_s)}</span> },
    { key: "p90", label: "Slowest tenth", align: "right", className: "whitespace-nowrap", render: (r) => <span className="text-ink-2">{duration(r.p90_s)}</span> },
    { key: "cost", label: "Per session", align: "right", render: (r) => <span title={perSessionTitle(r)}>{perSession(r)}</span> },
    { key: "tools", label: "Tool calls per session", align: "right", render: (r) => (r.tool_calls_per_session != null ? r.tool_calls_per_session.toFixed(1) : "–") },
    { key: "err", label: "Failed calls", align: "right", render: (r) => r.tool_errors ? <span className="inline-flex items-center gap-1 text-warn"><AlertTriangle size={12} aria-hidden />{r.tool_errors}</span> : <span className="text-ink-3">0</span> },
    { key: "ret", label: "Retries", align: "right", render: (r) => <span className={r.retries ? "text-ink" : "text-ink-3"} title={r.rate_limit_waits ? `${plural(r.rate_limit_waits, "usage-limit wait")}` : undefined}>{r.retries}{r.rate_limit_waits ? ` + ${r.rate_limit_waits} wait${r.rate_limit_waits === 1 ? "" : "s"}` : ""}</span> },
  ];
  if (opts.questions) cols.push({ key: "q", label: "Questions to you", align: "right", render: (r) => <span className={r.questions ? "text-ink" : "text-ink-3"}>{r.questions}</span> });
  return cols;
}

function Roles({ d, onOpen }: { d: Stats; onOpen: (role: string) => void }) {
  return (
    <Section title="By role" description="Select a role for its trend and its recent sessions. Typical is the median session; failed calls are tool calls that returned an error.">
      <DataTable caption="Agent sessions by role" rows={d.by_role} rowKey={(r) => r.key}
        columns={rowColumns((r) => (
          <button type="button" onClick={() => onOpen(r.key)} className="text-left font-medium text-ink hover:text-brand-ink hover:underline focus-visible:underline">
            {roleName(r.key)}
            <span className="block text-[12px] font-normal text-ink-3">{r.providers.map(providerName).join(", ")}</span>
          </button>
        ), { questions: true })} />
    </Section>
  );
}

function CodingAgents({ d }: { d: Stats }) {
  const [by, setBy] = useParam<"agent" | "model">("by", "agent", ["agent", "model"]);
  const rows = by === "agent" ? d.by_provider : d.by_model;
  return (
    <Section title={by === "agent" ? "By coding agent" : "By model"} description="The same work compared across coding agents and models. Cost per session stays in each one's unit."
      actions={<Segmented size="sm" items={[{ id: "agent", label: "Coding agent" }, { id: "model", label: "Model" }]} value={by} onChange={setBy} />}>
      <DataTable caption={by === "agent" ? "Agent sessions by coding agent" : "Agent sessions by model"} rows={rows} rowKey={(r) => r.key}
        columns={rowColumns((r) => by === "agent"
          ? <span className="font-medium text-ink">{providerName(r.key)}</span>
          : <span><span className="font-medium text-ink">{modelName(r.model)}</span><span className="block text-[12px] text-ink-3">{providerName(r.provider ?? "")}</span></span>)} />
    </Section>
  );
}

function ToolMix({ d }: { d: Stats }) {
  return (
    <Section title="Tool mix" description="What the agents spent their tool calls on.">
      <RankBars
        rows={d.tools.slice(0, 10).map((t) => ({
          key: t.tool, label: <>{toolName(t.tool)}{toolName(t.tool) !== t.tool && <span className="ml-1.5 text-ink-3">{t.tool}</span>}</>, value: t.calls,
          detail: t.errors ? `${plural(t.errors, "call")} failed (${percent(t.errors / t.calls)})` : undefined,
        }))}
        format={(n) => n.toLocaleString()}
        empty="No tool calls in this period."
      />
    </Section>
  );
}

function ToolErrors({ errors }: { errors: ToolError[] }) {
  return (
    <Section title="Latest tool errors" description="Tool calls that came back with an error, newest first.">
      {!errors.length ? <div className="text-[13px] text-ink-3">No tool call failed in this period.</div> : (
        <ul className="divide-y divide-rule overflow-hidden rounded-[var(--radius-md)] border border-rule bg-surface">
          {errors.slice(0, 8).map((e, i) => (
            <li key={`${e.run_id}-${e.ts}-${i}`} className="px-4 py-2.5">
              <div className="flex items-baseline gap-2 text-[13px]">
                <AlertTriangle size={13} className="shrink-0 translate-y-[2px] text-warn" aria-hidden />
                <span className="font-medium text-ink">{toolName(e.tool)}</span>
                <span className="text-ink-3">by {roleName(e.role)}</span>
                <span className="ml-auto shrink-0 text-[12px] text-ink-3" title={dateTime(e.ts)}>{since(e.ts)}</span>
              </div>
              <div className="mt-0.5 line-clamp-2 font-mono text-[12px] text-ink-2">{e.text || "No output"}</div>
              <Link to={`/work/${e.run_id}?tab=agents`} className="mt-0.5 block truncate text-[12px] text-brand-ink hover:underline">{e.run_title === e.run_id ? `Run ${e.run_id}` : e.run_title}</Link>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

/** A run as a person names it: its title, else its workflow. */
function useRunName() {
  const wfName = useWorkflowName();
  return (s: SessionRow) => (s.run_title && s.run_title !== s.run_id ? s.run_title : `${wfName(s.workflow)}, ${s.run_id}`);
}

function Sessions({ title, description, rows, measure }: { title: string; description: string; rows: SessionRow[]; measure: "duration" | "cost" }) {
  const runName = useRunName();
  return (
    <Section title={title} description={description}>
      <DataTable caption={title} rows={rows.slice(0, 8)} rowKey={(s) => `${s.run_id}-${s.index}`} empty="No finished session in this period."
        columns={[
          { key: "who", label: "Session", className: "max-w-[250px]", render: (s) => (
            <Link to={`/work/${s.run_id}?tab=agents`} className="block hover:underline">
              <span className="font-medium text-ink">{roleName(s.role)}</span><span className="text-ink-2">, {stepName(s.step_label)}{s.item ? ` (${s.item})` : ""}</span>
              <span className="block truncate text-[12px] text-ink-3">{runName(s)}</span>
            </Link>
          ) },
          { key: "st", label: "Outcome", render: (s) => <Status status={s.status} /> },
          { key: "m", label: measure === "duration" ? "Took" : "Cost", align: "right", className: "whitespace-nowrap", render: (s) => <span className="font-medium">{measure === "duration" ? duration(s.duration_s) : sessionCost(s)}</span> },
          { key: "o", label: measure === "duration" ? "Cost" : "Took", align: "right", className: "whitespace-nowrap", render: (s) => <span className="text-ink-2">{measure === "duration" ? sessionCost(s) : duration(s.duration_s)}</span> },
        ]} />
    </Section>
  );
}

function RoleDrawer({ role, period, onClose }: { role: string | null; period: Period; onClose: () => void }) {
  const q = useQuery({ queryKey: ["agents-role", role, period], queryFn: () => fetchRole(role!, period), enabled: !!role });
  const runName = useRunName();
  const d = q.data;
  return (
    <Drawer open={!!role} onClose={onClose} title={role ? roleName(role) : ""} width={720}>
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !d ? <Loading rows={4} /> : (
        <div>
          <p className="mb-5 text-[13px] text-ink-2">{plural(d.stats.sessions, "session")} in {periodWords(period)}, on {d.stats.providers.map(providerName).join(" and ") || "no coding agent"}.</p>
          <div className="mb-6 grid grid-cols-2 gap-5 sm:grid-cols-4">
            <Stat label="Succeeded" value={percent(d.stats.success_rate)} sub={`${d.stats.failed} failed`} />
            <Stat label="Typical session" value={duration(d.stats.median_s)} sub={d.stats.p90_s != null ? `slowest tenth ${duration(d.stats.p90_s)}+` : undefined} />
            <Stat label="Per session" value={perSession(d.stats)} />
            <Stat label="Tool calls" value={d.stats.tool_calls_per_session != null ? d.stats.tool_calls_per_session.toFixed(1) : "–"} sub={`per session, ${d.stats.tool_errors} failed`} />
          </div>
          <Section title="Sessions per day">
            <div className="mb-2"><Legend items={[{ label: "Ended well", color: "var(--color-series-1)" }, { label: "Failed", color: "var(--color-fail)" }]} /></div>
            <TimeBars height={140} color="var(--color-series-1)" color2="var(--color-fail)" format={count}
              data={d.daily.map((x) => ({ key: x.day, label: axisDay(x.day, period !== "7d"), value: x.passed, value2: x.failed,
                tooltip: x.sessions ? `${plural(x.sessions, "session")}${x.failed ? `, ${x.failed} failed` : ""}${x.median_s != null ? `; typical ${duration(x.median_s)}` : ""}` : "No sessions" }))}
              ariaLabel={`${roleName(d.role)}: sessions per day`} />
          </Section>
          {d.tools.length > 0 && (
            <Section title="Tools">
              <RankBars rows={d.tools.slice(0, 6).map((t) => ({ key: t.tool, label: toolName(t.tool), value: t.calls }))} format={(n) => n.toLocaleString()} />
            </Section>
          )}
          <Section title="Recent sessions">
            <DataTable caption="Recent sessions" rows={d.sessions} rowKey={(s) => `${s.run_id}-${s.index}`}
              columns={[
                { key: "when", label: "Started", className: "whitespace-nowrap", render: (s) => <span className="text-ink-2" title={dateTime(s.started_at)}>{since(s.started_at)}</span> },
                { key: "what", label: "Step", className: "max-w-[260px]", render: (s) => (
                  <Link to={`/work/${s.run_id}?tab=agents`} className="block hover:underline">
                    <span className="text-ink">{stepName(s.step_label)}{s.item ? ` (${s.item})` : ""}</span>
                    <span className="block truncate text-[12px] text-ink-3">{runName(s)}</span>
                  </Link>
                ) },
                { key: "st", label: "Outcome", render: (s) => <Status status={s.status} /> },
                { key: "d", label: "Took", align: "right", className: "whitespace-nowrap", render: (s) => duration(s.duration_s) },
                { key: "c", label: "Cost", align: "right", className: "whitespace-nowrap", render: (s) => sessionCost(s) },
                { key: "t", label: "Tools", align: "right", className: "whitespace-nowrap", render: (s) => <span>{s.tool_calls}{s.tool_errors ? <span className="text-warn"> ({s.tool_errors} failed)</span> : null}</span> },
              ]} />
          </Section>
          {d.tool_errors.length > 0 && <ToolErrors errors={d.tool_errors} />}
          <Explain>The same numbers: <code>factory agents-stats --role {d.role} --period {period}</code>.</Explain>
        </div>
      )}
    </Drawer>
  );
}
