import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, Pin, PinOff, Play, RotateCcw, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useRunEvents } from "../lib/live";
import { v, type RunView } from "../lib/v";
import { vw } from "../lib/v_work";
import { collect } from "../modules/registry";
import {
  Button, Callout, Card, ChangeCount, Checkbox, Code, CopyButton, Dialog, ErrorNote, Fact, IconButton, Loading, Markdown, Page, PageHeader,
  Section, Status, Tabs, Textarea, WorkLine, WorkLineLegend, dateTime, duration, plural, spendUnit, tokens, useToast,
} from "../ds";
import { AnswerForm, useInvalidateWork } from "./parts/work-answer";
import { displayTitle, isActive, roleName, spendOf, stepName, useTeamNames, useWorkflowNames } from "./parts/work-bits";
import { StepDetail } from "./parts/work-step";
import { AgentsTab, ChangesTab, ChecksTab, ConversationTab } from "./parts/work-run-tabs";

const MODULE_TABS = collect("runTabs");
const MODULE_PANELS = collect("runPanels");

export default function RunPage() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") ?? "overview";
  const setTab = (t: string) => { const n = new URLSearchParams(params); if (t === "overview") n.delete("tab"); else n.set("tab", t); setParams(n, { replace: true }); };
  const qc = useQueryClient();

  const run = useQuery({ queryKey: ["run", id], queryFn: () => v.run(id), refetchInterval: (q) => (isActive(q.state.data?.item.status) ? 3000 : false) });
  const detail = useQuery({ queryKey: ["run-detail", id], queryFn: () => api.run(id), refetchInterval: (q) => (q.state.data?.live || q.state.data?.queued ? 4000 : false) });
  const live = isActive(run.data?.item.status);

  // Live: every new event of the run refreshes what it touches (at most once a second).
  const { events } = useRunEvents(live ? id : undefined);
  const last = useRef(0);
  useEffect(() => {
    if (!events.length) return;
    const now = Date.now();
    if (now - last.current < 1000) return;
    last.current = now;
    for (const k of ["run", "run-sessions", "run-conversation", "run-checks", "run-session"]) qc.invalidateQueries({ queryKey: [k, id] });
  }, [events.length, id, qc]);

  const [step, setStep] = useState<string | null>(null);
  const [session, setSession] = useState<number | null>(null);
  const sessions = useQuery({ queryKey: ["run-sessions", id], queryFn: () => vw.sessions(id), refetchInterval: live ? 4000 : false });
  const checks = useQuery({ queryKey: ["run-checks", id], queryFn: () => v.checks(id), refetchInterval: live ? 5000 : false });
  const conversation = useQuery({ queryKey: ["run-conversation", id], queryFn: () => vw.conversation(id), enabled: tab !== "conversation" && !!run.data });

  if (run.isError) return <Page><PageHeader title="Work" back={<Link to="/work" className="hover:underline">Work</Link>} /><ErrorNote error={run.error} retry={() => run.refetch()} /></Page>;
  if (!run.data) return <Page><Loading rows={5} /></Page>;
  const r = run.data;
  const changes = r.item.changes;
  const tabs = [
    { id: "overview", label: "Overview" },
    { id: "changes", label: "Changes", count: changes?.files || undefined },
    { id: "checks", label: "Checks", count: checks.data?.length || undefined },
    { id: "conversation", label: "Conversation", count: conversation.data?.messages.length || undefined },
    { id: "agents", label: "Agents", count: sessions.data?.length || undefined },
    ...MODULE_TABS.filter((m) => !m.when || (r ? m.when(r) : false)).map((m) => ({ id: `m:${m.id}`, label: m.label.charAt(0).toUpperCase() + m.label.slice(1) })),
  ];
  const openSession = (i: number) => { setSession(i); setTab("agents"); };

  return (
    <Page wide>
      <RunHeader r={r} pinned={!!detail.data?.pinned} live={!!detail.data?.live} />
      <RunNotices r={r} continues={detail.data?.continues ?? null} continuedBy={detail.data?.continued_by ?? []} />
      <Tabs className="mb-6" items={tabs} value={tab} onChange={setTab} />
      {tab === "overview" && (
        <Overview r={r} id={id} step={step} setStep={setStep} sessions={sessions.data ?? []} checks={checks.data ?? []} onOpenSession={openSession} />
      )}
      {tab === "changes" && <ChangesTab runId={id} live={live} />}
      {tab === "checks" && <ChecksTab runId={id} run={r} live={live} />}
      {tab === "conversation" && <ConversationTab runId={id} live={live} />}
      {tab === "agents" && <AgentsTab runId={id} live={live} selected={session} onSelect={setSession} />}
      {MODULE_TABS.filter((m) => tab === `m:${m.id}`).map((m) => <m.component key={m.id} runId={id} run={r} />)}
    </Page>
  );
}

// ---------------------------------------------------------------------------
// Header and actions
// ---------------------------------------------------------------------------

function RunHeader({ r, pinned, live }: { r: RunView; pinned: boolean; live: boolean }) {
  const it = r.item;
  const nav = useNavigate();
  const toast = useToast();
  const invalidate = useInvalidateWork();
  const wfName = useWorkflowNames();
  const teamName = useTeamNames();
  const [cont, setCont] = useState(false);
  const [del, setDel] = useState(false);
  const active = isActive(it.status);
  const finished = ["completed", "failed", "cancelled"].includes(it.status);
  const ok = (msg: string) => () => { toast(msg, "pass"); invalidate(it.run_id); };
  const fail = (e: unknown) => toast(String((e as Error).message), "fail");
  const cancel = useMutation({ mutationFn: () => api.cancel(it.run_id), onSuccess: ok("Cancelling"), onError: fail });
  const resume = useMutation({ mutationFn: () => api.resume(it.run_id), onSuccess: ok("Resumed"), onError: fail });
  const pin = useMutation({ mutationFn: () => api.pinRun(it.run_id, !pinned), onSuccess: ok(pinned ? "Unpinned" : "Pinned; it is kept past the clean-up"), onError: fail });
  const canResume = (it.status === "failed" || it.status === "cancelled" || it.status === "waiting_rate_limit") && !live;
  const canContinue = finished && !!it.team_id;
  const team = teamName(it.team_id);
  const s = r.state ?? {};
  return (
    <>
      <PageHeader
        back={<Link to="/work" className="hover:underline">Work</Link>}
        title={displayTitle(it)}
        meta={<>
          <Status status={it.status} label={it.status === "running" && it.current_phase ? `Working on: ${stepName(r.steps.find((x) => x.id === it.current_phase)?.label ?? it.current_phase)}` : undefined} />
          <span>{wfName(it.process_id ?? it.workflow)}{team ? `, ${team}` : ""}</span>
          <span title={dateTime(it.started_at ?? it.created_at)}>Started {dateTime(it.started_at ?? it.created_at)}</span>
          {it.duration_s ? <span>{active ? "Running for" : "Took"} {duration(it.duration_s)}</span> : null}
          <span title={`${tokens(s.total_input_tokens)} tokens in, ${tokens(s.total_output_tokens)} out`}>{spendOf(it)}</span>
          {it.changes && it.changes.files > 0 && <span className="inline-flex items-center gap-1.5">{plural(it.changes.files, "file")} changed <ChangeCount additions={it.changes.additions} deletions={it.changes.deletions} /></span>}
        </>}
        actions={<>
          {active && it.status !== "pending" && <Button variant="danger" icon={<Ban size={14} />} busy={cancel.isPending} onClick={() => cancel.mutate()}>Cancel</Button>}
          {canResume && <Button variant={it.status === "failed" ? "primary" : "secondary"} icon={<RotateCcw size={14} />} busy={resume.isPending} onClick={() => resume.mutate()}>{it.status === "waiting_rate_limit" ? "Resume now" : "Resume"}</Button>}
          {canContinue && <Button variant={canResume && it.status === "failed" ? "secondary" : "primary"} icon={<Play size={14} />} onClick={() => setCont(true)}>Continue</Button>}
          <IconButton label={pinned ? "Unpin" : "Pin: keep past the clean-up"} onClick={() => pin.mutate()} disabled={pin.isPending}>{pinned ? <PinOff size={16} /> : <Pin size={16} />}</IconButton>
          {!live && <IconButton label="Delete" onClick={() => setDel(true)}><Trash2 size={16} /></IconButton>}
        </>}
      />
      <ContinueDialog open={cont} onClose={() => setCont(false)} r={r} onStarted={(nid) => { setCont(false); nav(`/work/${nid}`); }} />
      <DeleteDialog open={del} onClose={() => setDel(false)} r={r} onDeleted={() => { setDel(false); nav("/work"); }} />
    </>
  );
}

function ContinueDialog({ open, onClose, r, onStarted }: { open: boolean; onClose: () => void; r: RunView; onStarted: (id: string) => void }) {
  const [text, setText] = useState("");
  const toast = useToast();
  const qc = useQueryClient();
  const go = useMutation({
    mutationFn: () => api.continueRun(r.item.run_id, text.trim()),
    onSuccess: (d) => { toast("Started the follow-up", "pass"); qc.invalidateQueries({ queryKey: ["work-list"] }); setText(""); onStarted(d.state.run_id); },
  });
  return (
    <Dialog open={open} onClose={onClose} title="Continue this work"
      description="A new run with the same team and workflow, in the same workspace. It is told what this run was asked and what it delivered, and builds on it."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" icon={<Play size={14} />} busy={go.isPending} disabled={!text.trim()} onClick={() => go.mutate()}>Start</Button></>}>
      {r.item.task && <div className="mb-3 rounded-[var(--radius-sm)] bg-sunk px-3 py-2 text-[12.5px] text-ink-2"><span className="text-ink-3">This run was asked: </span><span className="line-clamp-3">{r.item.task}</span></div>}
      <Textarea rows={6} autoFocus value={text} onChange={(e) => setText(e.target.value)} aria-label="The follow-up task"
        placeholder="What next? e.g. Now add pagination to the endpoint you built, and document it."
        onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && text.trim()) go.mutate(); }} />
      {go.isError && <p className="mt-2 text-[13px] text-fail">{(go.error as Error).message}</p>}
    </Dialog>
  );
}

function DeleteDialog({ open, onClose, r, onDeleted }: { open: boolean; onClose: () => void; r: RunView; onDeleted: () => void }) {
  const [files, setFiles] = useState(true);
  const toast = useToast();
  const qc = useQueryClient();
  const go = useMutation({
    mutationFn: () => api.deleteRun(r.item.run_id, files),
    onSuccess: () => { toast("Deleted", "pass"); qc.invalidateQueries({ queryKey: ["work-list"] }); qc.invalidateQueries({ queryKey: ["home"] }); onDeleted(); },
  });
  return (
    <Dialog open={open} onClose={onClose} title="Delete this work?" width={480}
      description="It disappears from Work, Home and the Inbox. Code it changed in your workspace stays as it is."
      footer={<><Button variant="ghost" onClick={onClose}>Keep it</Button><Button variant="danger" icon={<Trash2 size={14} />} busy={go.isPending} onClick={() => go.mutate()}>Delete</Button></>}>
      <div className="text-[13.5px] font-medium text-ink">{r.item.title}</div>
      <div className="mt-3"><Checkbox checked={files} onChange={setFiles} label="Also delete its files: transcripts, notes and check output" /></div>
      {go.isError && <p className="mt-2 text-[13px] text-fail">{(go.error as Error).message}</p>}
    </Dialog>
  );
}

function RunNotices({ r, continues, continuedBy }: { r: RunView; continues: string | null; continuedBy: { run_id: string; title?: string | null; status: string }[] }) {
  const open = r.questions.filter((q) => q.status === "open");
  const s = r.state ?? {};
  const failedStep = r.steps.find((x) => x.status === "failed");
  return (
    <div className="mb-6 space-y-3 empty:hidden">
      {open.map((q) => (
        <div key={q.id} className="rounded-[var(--radius-md)] border border-wait/40 border-l-[3px] border-l-wait bg-surface px-5 py-4">
          <div className="text-[12.5px] font-medium text-wait">Needs you: {q.kind === "approval" ? "an approval" : "a question"}</div>
          <div className="mt-0.5 text-[12.5px] text-ink-3">{roleName(q.asked_by)} asked{q.phase_id ? ` during ${stepName(r.steps.find((x) => x.id === q.phase_id)?.label ?? q.phase_id)}` : ""}. The work waits, costing nothing, until you answer.</div>
          <div className="mt-2 max-w-[76ch] whitespace-pre-wrap text-[14px] text-ink">{q.text}</div>
          {q.kind === "approval" && <div className="mt-1.5 text-[12.5px] text-ink-3">See the <Link to="?tab=changes" className="text-brand-ink underline">changes</Link> and the hand-off notes before you decide.</div>}
          <div className="max-w-[76ch]"><AnswerForm q={{ ...q, run_id: r.item.run_id }} runId={r.item.run_id} /></div>
        </div>
      ))}
      {r.item.status === "failed" && (
        <Callout tone="fail" title={failedStep ? `Failed at: ${stepName(failedStep.label)}` : "This work failed"}>
          <span className="whitespace-pre-wrap">{r.item.error || failedStep?.error || "No reason was recorded."}</span>
          <span className="mt-1 block">Resume picks up from the failed step; nothing done before it is repeated.</span>
        </Callout>
      )}
      {r.item.status === "waiting_rate_limit" && (
        <Callout tone="warn" title="Waiting for the coding agent's usage limit">It carries on by itself{s.rate_limit_wait_until ? ` at ${dateTime(s.rate_limit_wait_until)}` : " when the limit resets"}.</Callout>
      )}
      {r.item.status === "pending" && <Callout title="Queued">It starts as soon as a slot is free.</Callout>}
      {(continues || continuedBy.length > 0) && (
        <div className="text-[13px] text-ink-2">
          {continues && <span>Follows up on <Link className="text-brand-ink hover:underline" to={`/work/${continues}`}>earlier work</Link>. </span>}
          {continuedBy.map((c) => <span key={c.run_id} className="mr-3">Continued in <Link className="text-brand-ink hover:underline" to={`/work/${c.run_id}`}>{c.title || c.run_id}</Link> <Status status={c.status} /></span>)}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Overview: the line, the selected step, the task and the report
// ---------------------------------------------------------------------------

function Overview({ r, id, step, setStep, sessions, checks, onOpenSession }: {
  r: RunView; id: string; step: string | null; setStep: (s: string | null) => void; sessions: Parameters<typeof StepDetail>[0]["sessions"]; checks: Parameters<typeof StepDetail>[0]["checks"]; onOpenSession: (i: number) => void;
}) {
  const top = r.steps.filter((s) => (s.depth ?? 0) === 0);
  const asking = r.questions.find((q) => q.status === "open")?.phase_id;
  const auto = top.find((s) => s.status === "running") ?? top.find((s) => s.id === asking) ?? top.find((s) => s.status === "failed") ?? null;
  const selected = step ?? auto?.id ?? null;
  const sel = r.steps.find((s) => s.id === selected) ?? null;
  const done = top.filter((s) => s.status === "passed" || s.status === "skipped").length;
  const finished = !isActive(r.item.status);
  const roles = Object.entries(r.cost_by_role);
  const stepsLine = useMemo(() => r.steps.map((s) => ({ ...s, label: stepName(s.label) })), [r.steps]);
  return (
    <>
      <Section title="Steps" description={top.length ? `${done} of ${top.length} done. Select a step to see what happened in it.` : undefined} actions={<WorkLineLegend />}>
          {top.length ? (
            <Card className="!px-3 !py-4"><WorkLine steps={stepsLine} size="full" selected={selected} onSelect={(s) => setStep(selected === s ? null : s)} /></Card>
          ) : <div className="text-[13px] text-ink-3">No fixed steps: the lead decides how to do the work. See Agents and Conversation for what happened.</div>}
          {sel && <div className="mt-4"><StepDetail runId={id} run={r} step={sel} sessions={sessions} checks={checks} onOpenSession={onOpenSession} /></div>}
      </Section>
    <div className="grid grid-cols-1 gap-x-10 xl:grid-cols-[minmax(0,1fr)_320px]">
      <div className="min-w-0">
        {r.item.task && (
          <Section title="The task">
            <div className="max-w-[76ch] whitespace-pre-wrap text-[13.5px] leading-relaxed text-ink-2">{r.item.task}</div>
          </Section>
        )}
        {finished && r.report && (
          <Section title={r.item.status === "completed" ? "Report" : "Last hand-off note"}
            description={r.item.status === "completed" ? "What the team says it did, in its own words." : "The work did not finish; this is the last note it left."}>
            <Card className="max-w-none"><div className="max-w-[76ch]"><Markdown text={r.report} /></div></Card>
          </Section>
        )}
        {!finished && !r.report && r.item.status === "running" && <p className="mb-9 text-[13px] text-ink-3">The report appears here when the work is done.</p>}
      </div>
      <aside className="min-w-0">
        {MODULE_PANELS.map((P, i) => <div key={i} className="[&:not(:empty)]:mb-6"><P runId={id} run={r} /></div>)}
        <Section title="Details">
          <Card className="space-y-3">
            <Fact label="Workspace"><span className="font-mono text-[12.5px]" title={r.item.workspace}>{r.item.workspace}</span></Fact>
            <Fact label="Work id"><span className="inline-flex items-center gap-1"><Code>{r.item.run_id}</Code><CopyButton text={r.item.run_id} label="Copy the id" /></span></Fact>
            {r.item.recipe && <Fact label="Started by"><Link className="text-brand-ink hover:underline" to="/schedules">a schedule</Link></Fact>}
            {r.item.finished_at && <Fact label="Finished">{dateTime(r.item.finished_at)}</Fact>}
          </Card>
        </Section>
        {roles.length > 0 && (
          <Section title="Spend by role">
            <Card padded={false} className="divide-y divide-rule">
              {roles.sort((a, b) => b[1].usd - a[1].usd).map(([role, c]) => (
                <div key={role} className="flex items-center gap-3 px-4 py-2.5 text-[13px]">
                  <span className="min-w-0 flex-1 truncate text-ink">{roleName(role)}</span>
                  <span className="text-[12px] text-ink-3">{plural(c.sessions, "session")}</span>
                  <span className="w-16 text-right tabular-nums text-ink-2">{spendUnit({ usd: c.usd, input_tokens: c.tokens })}</span>
                </div>
              ))}
            </Card>
          </Section>
        )}
        {r.children.length > 0 && (
          <Section title="Questions to other agents">
            <Card padded={false} className="divide-y divide-rule">
              {r.children.map((c) => (
                <Link key={c.run_id} to={`/work/${c.run_id}`} className="flex items-center gap-3 px-4 py-2.5 text-[13px] hover:bg-hover">
                  <Status status={c.status} label="" /><span className="min-w-0 flex-1 truncate">{c.title}</span><span className="tabular-nums text-ink-2">{spendOf(c)}</span>
                </Link>
              ))}
            </Card>
          </Section>
        )}
      </aside>
    </div>
    </>
  );
}
