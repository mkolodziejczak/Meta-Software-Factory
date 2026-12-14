// One step of a run, as shown under the work line when its station is selected: what it is,
// when it ran, its check verdicts, its hand-off note, and for a check its output.

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { CheckCircle2, ChevronDown, ChevronRight, XCircle } from "lucide-react";
import { v, type GateRun, type RunView, type Step } from "../../lib/v";
import type { AgentSession } from "../../lib/v_work";
import { CodeBlock, Fact, Loading, Markdown, Status, Tag, clock, dateTime, duration, plural, spendUnit } from "../../ds";
import { roleName, splitReasons, stepName } from "./work-bits";

const secs = (a?: string | null, b?: string | null) => (a && b ? (new Date(b).getTime() - new Date(a).getTime()) / 1000 : a ? (Date.now() - new Date(a).getTime()) / 1000 : null);

export function Verdicts({ gates }: { gates: Step["gates"] }) {
  if (!gates.length) return null;
  return (
    <div className="space-y-3">
      {gates.map((g, i) => (
        <div key={i}>
          {gates.length > 1 && <div className="mb-1 text-[12px] text-ink-3">Attempt {i + 1}, {clock(g.ts)}</div>}
          <ul className="space-y-1">
            {splitReasons(g.reason).map((r, k) => (
              <li key={k} className="flex items-start gap-2 text-[13px]">
                {g.passed ? <CheckCircle2 size={15} className="mt-[2px] shrink-0 text-pass" aria-label="Passed" /> : <XCircle size={15} className="mt-[2px] shrink-0 text-fail" aria-label="Failed" />}
                <span>{r.check && <span className="font-medium text-ink">{r.check}: </span>}<span className="text-ink-2">{r.text}</span></span>
              </li>
            ))}
          </ul>
          {!g.passed && g.on_fail && <div className="ml-[23px] mt-1 text-[12.5px] text-ink-3">{onFailWords(g.on_fail)}</div>}
        </div>
      ))}
    </div>
  );
}

function onFailWords(onFail: string): string {
  switch (onFail) {
    case "retry_previous": return "The work went back to the step before, with the reason.";
    case "halt": return "The run stopped here.";
    case "continue": return "The run carried on regardless.";
    case "escalate": return "It was handed to you.";
    default: return `Then: ${onFail.replace(/_/g, " ")}.`;
  }
}

export function CheckOutput({ g }: { g: GateRun }) {
  const [open, setOpen] = useState(!g.passed);
  const detail = g.detail && Object.keys(g.detail).length ? JSON.stringify(g.detail, null, 2) : "";
  const has = detail || g.stdout.trim() || g.stderr.trim();
  if (!has) return <div className="text-[12.5px] text-ink-3">The check printed nothing.</div>;
  return (
    <div>
      <button type="button" className="flex items-center gap-1 text-[12.5px] font-medium text-ink-2 hover:text-ink" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />} What the check printed
      </button>
      {open && (
        <div className="mt-2 space-y-3">
          {detail && <div><div className="mb-1 text-[12px] text-ink-3">Detail</div><CodeBlock text={detail} maxHeight={280} /></div>}
          {g.stderr.trim() && <div><div className="mb-1 text-[12px] text-ink-3">Log</div><CodeBlock text={g.stderr.trim()} maxHeight={320} /></div>}
          {g.stdout.trim() && <div><div className="mb-1 text-[12px] text-ink-3">Output</div><CodeBlock text={g.stdout.trim()} maxHeight={320} /></div>}
        </div>
      )}
    </div>
  );
}

export function StepDetail({ runId, run, step, sessions, checks, onOpenSession }: {
  runId: string; run: RunView; step: Step; sessions: AgentSession[]; checks: GateRun[]; onOpenSession: (index: number) => void;
}) {
  const isCheck = step.type === "gate";
  const children = run.steps.filter((s) => (s.depth ?? 0) > 0 && isChildOf(run.steps, s, step));
  const note = run.notes.find((n) => n.step === step.id);
  const noteQ = useQuery({ queryKey: ["note", runId, note?.id], queryFn: () => v.note(runId, note!.id), enabled: !!note });
  const mine = sessions.filter((s) => s.step === step.id || children.some((c) => c.id === s.step));
  const outputs = checks.filter((c) => c.id === step.id || c.id.startsWith(`${step.id}[`) || c.id.startsWith(`${step.id}#`));
  const took = secs(step.started_at, step.finished_at);
  const spend = mine.reduce((a, s) => ({ usd: a.usd + s.usd, input_tokens: a.input_tokens + s.input_tokens, output_tokens: a.output_tokens + s.output_tokens, premium_requests: a.premium_requests + s.premium_requests }), { usd: 0, input_tokens: 0, output_tokens: 0, premium_requests: 0 });
  const kindWord = isCheck ? "Check" : step.type === "foreach" ? "Repeated for each item" : step.type === "until" ? "Repeated until done" : "Agent step";
  return (
    <div className="rounded-[var(--radius-md)] border border-rule bg-surface p-5">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-[16px] font-[650] text-ink">{stepName(step.label)}</h3>
            <Tag>{kindWord}</Tag>
          </div>
          {isCheck && step.checks?.length ? <p className="mt-1 text-[13px] text-ink-2">Runs {step.checks.map((c) => stepName(c)).join(", ")}: deterministic programs, not agents.</p>
            : step.agent ? <p className="mt-1 text-[13px] text-ink-2">Done by the {roleName(step.agent).toLowerCase()} role.</p> : null}
        </div>
        <Status status={step.status} />
      </div>
      <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Fact label="Started">{step.started_at ? dateTime(step.started_at) : "Not yet"}</Fact>
        <Fact label={step.finished_at ? "Took" : "Running for"}>{took != null ? duration(took) : "–"}</Fact>
        <Fact label="Attempts">{step.attempts ? String(step.attempts) : "–"}</Fact>
        <Fact label={isCheck ? "Cost" : "Spend"}>{isCheck ? "Free" : mine.length ? spendUnit(spend) : "–"}</Fact>
      </div>
      {step.error && <p className="mt-4 whitespace-pre-wrap rounded-[var(--radius-sm)] bg-fail-soft px-3 py-2 text-[13px] text-fail">{step.error}</p>}

      {step.gates.length > 0 && (
        <div className="mt-5">
          <h4 className="mb-2 text-[13px] font-[650] text-ink">Verdict</h4>
          <Verdicts gates={step.gates} />
        </div>
      )}
      {isCheck && outputs.length > 0 && <div className="mt-4 space-y-3">{outputs.map((g) => <CheckOutput key={g.id + g.at} g={g} />)}</div>}

      {mine.length > 0 && (
        <div className="mt-5">
          <h4 className="mb-2 text-[13px] font-[650] text-ink">{plural(mine.length, "agent session")}</h4>
          <ul className="divide-y divide-rule rounded-[var(--radius-sm)] border border-rule">
            {mine.map((s) => (
              <li key={s.index}>
                <button type="button" onClick={() => onOpenSession(s.index)} className="flex w-full items-center gap-3 px-3 py-2 text-left text-[13px] hover:bg-hover">
                  <Status status={s.status} label="" />
                  <span className="min-w-0 flex-1 truncate text-ink">{roleName(s.role)}{s.item ? <span className="text-ink-3"> on {s.item}</span> : null}</span>
                  <span className="text-[12px] text-ink-3">{s.provider_label}{s.duration_s ? `, ${duration(s.duration_s)}` : ""}</span>
                  <span className="w-16 text-right tabular-nums text-ink-2">{spendUnit({ usd: s.usd, input_tokens: s.input_tokens, output_tokens: s.output_tokens, premium_requests: s.premium_requests })}</span>
                  <span className="text-[12.5px] text-brand-ink">Transcript</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {note && (
        <div className="mt-6">
          <h4 className="mb-1 text-[13px] font-[650] text-ink">Hand-off note</h4>
          <p className="mb-3 text-[12.5px] text-ink-3">What this step left for the next one.</p>
          {noteQ.isLoading ? <Loading rows={2} /> : noteQ.isError ? <div className="text-[13px] text-ink-3">The note could not be read.</div>
            : <div className={clsx("max-w-[76ch] border-l-2 border-rule pl-4")}><Markdown text={noteQ.data?.content} /></div>}
        </div>
      )}
      {!isCheck && !note && step.status === "passed" && !mine.length && <p className="mt-5 text-[13px] text-ink-3">This step left no note.</p>}
      {step.status === "pending" && <p className="mt-5 text-[13px] text-ink-3">This step has not started yet.</p>}
    </div>
  );
}

function isChildOf(steps: Step[], child: Step, parent: Step): boolean {
  const i = steps.indexOf(parent);
  const j = steps.indexOf(child);
  if (j <= i) return false;
  for (let k = i + 1; k <= j; k++) if ((steps[k].depth ?? 0) <= (parent.depth ?? 0)) return false;
  return true;
}
