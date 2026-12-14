// Are the factory's checks passing? Headline numbers for a period, checks per day, each check with
// its pass rate and latest failures, the steps agents needed another go at, and what people decided.

import { useState } from "react";
import { Link } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { CheckCircle2, XCircle } from "lucide-react";
import { vi, type CheckStat, type QualityView } from "../lib/v_insight";
import {
  Button, ErrorNote, Legend, Loading, Page, PageHeader, PassBar, RankBars, Section, Stat, TimeBars, Tag,
  duration, plural, since,
} from "../ds";
import {
  ChartOrTable, DataTable, Explain, PeriodPicker, Refetching, StatCell, StatRow, axisDay, percent, periodWords, usePeriod, useWorkflowName,
} from "./parts/insight-common";

export default function Quality() {
  const [period, setPeriod] = usePeriod("30d");
  const q = useQuery({ queryKey: ["quality", period], queryFn: () => vi.quality(period), placeholderData: keepPreviousData, refetchInterval: 30_000 });
  const d = q.data;
  return (
    <Page wide>
      <PageHeader
        title="Quality"
        description="Are the factory's checks passing? Checks are tests the factory runs itself between agent steps; when one fails, the work goes back to the agent that did it."
        actions={<PeriodPicker value={period} onChange={setPeriod} />}
      />
      {q.isError && !d ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !d ? <Loading rows={4} /> : (
        <Refetching busy={q.isFetching && q.isPlaceholderData}>
          <Headline d={d} period={period} />
          <PerDay d={d} long={period !== "7d"} />
          <Checks d={d} />
          <div className="grid grid-cols-1 gap-x-10 xl:grid-cols-2">
            <Retries d={d} />
            <People d={d} />
          </div>
        </Refetching>
      )}
    </Page>
  );
}

function Headline({ d, period }: { d: QualityView; period: ReturnType<typeof usePeriod>[0] }) {
  const done = (d.outcomes.completed ?? 0) + (d.outcomes.failed ?? 0) + (d.outcomes.cancelled ?? 0);
  const total = d.checks.passed + d.checks.failed;
  const live = d.runs - done;
  return (
    <Section>
      <StatRow>
        <StatCell><Stat label="Runs" value={d.runs} sub={live > 0 ? `started in ${periodWords(period)}, ${live} still going` : `started in ${periodWords(period)}`} /></StatCell>
        <StatCell><Stat label="Success rate" value={percent(d.success_rate)} sub={done ? `${d.outcomes.completed ?? 0} of ${plural(done, "finished run")} completed` : "No run has finished yet"} /></StatCell>
        <StatCell><Stat label="Checks run" value={total} sub={total ? `about ${(total / Math.max(1, d.runs)).toFixed(total / Math.max(1, d.runs) >= 10 ? 0 : 1)} per run` : "No check has run yet"} /></StatCell>
        <StatCell><Stat label="Check pass rate" value={percent(total ? d.checks.passed / total : null)} sub={total ? `${d.checks.passed} passed, ${d.checks.failed} failed` : "No check has run yet"} /></StatCell>
      </StatRow>
      <Explain>
        The success rate counts finished runs that completed (not failed or cancelled). The check pass rate counts every time a check ran:
        a run that fails a check and then fixes the problem shows one failure and one pass.
      </Explain>
    </Section>
  );
}

function PerDay({ d, long }: { d: QualityView; long: boolean }) {
  const data = d.daily.map((x) => ({
    key: x.day, label: axisDay(x.day, long), value: x.passed, value2: x.failed,
    tooltip: `${x.passed} passed, ${x.failed} failed`,
  }));
  const any = d.daily.some((x) => x.passed + x.failed > 0);
  return (
    <Section title="Checks per day" description="How many checks passed and failed each day.">
      {!any ? <div className="text-[13px] text-ink-3">No check ran in this period.</div> : (
        <ChartOrTable
          label="Checks per day"
          legend={<Legend items={[{ label: "Passed", color: "var(--color-pass)" }, { label: "Failed", color: "var(--color-fail)" }]} />}
          chart={<TimeBars data={data} height={180} color="var(--color-pass)" color2="var(--color-fail)" ariaLabel={`Checks passed and failed per day: ${d.checks.passed} passed, ${d.checks.failed} failed in total`} />}
          table={
            <DataTable caption="Checks per day" rows={[...d.daily].reverse().filter((x) => x.passed + x.failed > 0)} rowKey={(x) => x.day}
              columns={[
                { key: "day", label: "Day", render: (x) => axisDay(x.day, true) },
                { key: "passed", label: "Passed", align: "right", render: (x) => x.passed },
                { key: "failed", label: "Failed", align: "right", render: (x) => x.failed },
                { key: "rate", label: "Pass rate", align: "right", render: (x) => percent(x.passed / Math.max(1, x.passed + x.failed)) },
              ]} />
          }
        />
      )}
    </Section>
  );
}

function Checks({ d }: { d: QualityView }) {
  const wfName = useWorkflowName();
  return (
    <Section title="Each check" description="Worst first. A check either runs after an agent's step (the step's checks) or is a step of its own in a workflow.">
      <DataTable
        caption="Each check with its pass rate and latest failures"
        rows={d.gates}
        rowKey={(g) => `${g.gate}:${g.label}`}
        empty="No check ran in this period."
        columns={[
          {
            key: "name", label: "Check", className: "w-[34%]",
            render: (g) => (
              <div className="min-w-0">
                <div className="font-medium text-ink">{g.label}</div>
                {g.about && <div className="mt-0.5 text-[12px] text-ink-2">{g.about}</div>}
                <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[12px] text-ink-3">
                  <Tag>{g.kind === "step" ? "Workflow step" : "After a step"}</Tag>
                  <span>{g.workflows.map(wfName).join(", ")}</span>
                </div>
              </div>
            ),
          },
          { key: "runs", label: "Runs", align: "right", render: (g) => <span title={`ran ${g.passed + g.failed} times in ${plural(g.runs, "run")}`}>{g.runs}</span> },
          { key: "rate", label: "Passed", render: (g) => <div><PassBar passed={g.passed} failed={g.failed} /><div className="mt-1 text-[12px] text-ink-3">{g.passed} passed, {g.failed} failed</div></div> },
          { key: "fail", label: "Latest failures", className: "w-[40%]", render: (g) => <Failures g={g} /> },
        ]}
      />
    </Section>
  );
}

function Failures({ g }: { g: CheckStat }) {
  const [all, setAll] = useState(false);
  if (!g.last_failures.length) return <span className="inline-flex items-center gap-1.5 text-[12.5px] text-ink-3"><CheckCircle2 size={13} className="text-pass" />No failures{g.last_at ? `, last ran ${since(g.last_at)}` : ""}</span>;
  const shown = all ? g.last_failures : g.last_failures.slice(0, 2);
  return (
    <div className="space-y-2">
      {shown.map((f, i) => (
        <div key={`${f.run_id}-${i}`} className="text-[12.5px]">
          <div className="flex items-start gap-1.5">
            <XCircle size={13} className="mt-[3px] shrink-0 text-fail" aria-label="Failed" />
            <span className="line-clamp-2 text-ink" title={f.reason}>{f.reason || "No reason given"}</span>
          </div>
          <div className="ml-[19px] mt-0.5 text-[12px] text-ink-3">
            <Link to={`/work/${f.run_id}`} className="text-brand-ink hover:underline">{f.title}</Link> · {since(f.ts)}
          </div>
        </div>
      ))}
      {g.last_failures.length > 2 && <Button size="sm" variant="ghost" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show ${g.last_failures.length - 2} more`}</Button>}
    </div>
  );
}

function Retries({ d }: { d: QualityView }) {
  const wfName = useWorkflowName();
  return (
    <Section title="Steps that needed another go" description="Each time a step ran again: a check sent the work back, or the agent's session broke off.">
      {d.retries_by_step.length ? (
        <RankBars rows={d.retries_by_step.slice(0, 10).map((r) => ({
          key: r.step, label: r.label, value: r.retries,
          detail: `${plural(r.runs, "run")}, ${r.workflows.map(wfName).join(", ")}`,
        }))} format={(n) => plural(n, "retry", "retries")} />
      ) : <div className="text-[13px] text-ink-3">Every step got it right on the first attempt in this period.</div>}
      <Explain>Steps that often need another go are where agents struggle: a clearer rule, a better check or a smaller step usually helps.</Explain>
    </Section>
  );
}

function People({ d }: { d: QualityView }) {
  const p = d.people;
  return (
    <Section title="People" description="When agents needed a decision only a person can make.">
      <div className="grid grid-cols-2 gap-x-6 gap-y-5 sm:grid-cols-3">
        <Stat label="Questions asked" value={p.asked} sub={p.unanswered ? `${p.unanswered} still open` : "none open"} />
        <Stat label="Approvals asked" value={p.approvals} sub="a run asked to go on" />
        <Stat label="Median wait" value={p.median_wait_s == null ? "–" : duration(p.median_wait_s)} sub="from question to answer" />
        <Stat label="Rejected" value={p.rejected} sub="the run was stopped" />
        <Stat label="Sent back" value={p.revised} sub="asked for changes" />
      </div>
      <Explain>A run that asks waits for you in the Inbox. Long waits hold the run; frequent questions on the same point usually mean a rule is missing.</Explain>
    </Section>
  );
}
