// CI/CD: pipelines of every workspace repository (Project → CI/CD), the CI of a work run's own
// branch once it is pushed (a panel on the run page), a Home card when a default branch is red,
// the deployment history with a Deploy button (Project → Deployments), and Fix CI from any red
// pipeline. Reads /api/m/integration-cicd/…, the same data `factory ci …` prints.

import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ChevronDown, ChevronRight, ExternalLink, GitBranch, Rocket, RefreshCw, Wrench } from "lucide-react";
import { api } from "@kernel/lib/api";
import type { StudioModule } from "@kernel/modules/types";
import type { RunView } from "@kernel/lib/v";
import {
  Button, Callout, Card, Code, CodeBlock, Dialog, EmptyState, ErrorNote, Loading, Segmented, Status, Tag, Toggle,
  dateTime, duration, plural, since, useToast,
} from "@kernel/ds";

const MID = "integration-cicd";

type CiState = "passing" | "failing" | "running" | "cancelled" | "skipped" | "none";
interface CiRun {
  id: string; provider: string; name: string; title: string; branch: string | null; sha: string | null; status: string;
  conclusion: string | null; state: Exclude<CiState, "none">; url: string | null; created_at: string | null; started_at: string | null;
  updated_at: string | null; duration_s: number | null; event: string | null;
}
interface BranchCi { branch: string | null; runs: CiRun[]; latest: CiRun | null; state: CiState; error: string | null; latest_commit?: string; latest_runs?: CiRun[] }
interface RepoCi {
  id: string; path: string; provider: "github" | "gitlab" | null; platform: string | null; provider_why: string; cli: string | null;
  cli_installed: boolean; ci_files: string[]; remote: string | null; branch: string | null; head: string | null; default_branch: string | null;
  current: BranchCi | null; default: BranchCi | null; error: string | null;
}
interface StatusPayload { tools: Record<string, boolean>; workspaces: RepoCi[]; default_red: string[]; checked_at: string }
interface Job { id: string; name: string; stage?: string; status: string; conclusion: string | null; state: string; url: string | null; failed_steps: string[]; duration_s: number | null }
interface WorkRepo { repo: string; path: string; branch: string; pushed: boolean; provider: string | null; platform: string | null; ci: BranchCi | null; error: string | null }
interface WorkCi { run_id: string; isolated: boolean; repos: WorkRepo[] }
interface Deployment {
  id: string; run_id: string; environment: string; at: string; finished_at?: string; commits?: Record<string, string>; branch?: string | null;
  changes?: number; summary?: string; command?: string; result: string; exit_code?: number | null; duration_s?: number | null; output_tail?: string;
  note?: string; smoke?: { status: string; check?: string; output_tail?: string }; rollback?: { status: string; command?: string; output_tail?: string };
}
interface DeployPayload {
  stages: Record<"staging" | "production", { deploy: string; smoke: string }>; rollback: string; configured: boolean;
  deployments: Deployment[]; last_success: Record<string, Deployment | null>;
}

const CLI_SETUP: Record<string, { name: string; url: string }> = {
  github: { name: "GitHub CLI", url: "https://cli.github.com" },
  gitlab: { name: "GitLab CLI", url: "https://gitlab.com/gitlab-org/cli" },
};

const RUN_STATUS: Record<CiState, { status: string; label: string }> = {
  passing: { status: "passed", label: "Passing" },
  failing: { status: "failed", label: "Failing" },
  running: { status: "running", label: "Running" },
  cancelled: { status: "cancelled", label: "Cancelled" },
  skipped: { status: "skipped", label: "Skipped" },
  none: { status: "skipped", label: "No pipeline yet" },
};

const RUN_WORD: Record<string, string> = { passing: "Passed", failing: "Failed", running: "Running", cancelled: "Cancelled", skipped: "Skipped" };

function useCi() {
  return useQuery({
    queryKey: [MID, "status"], queryFn: () => api.module<StatusPayload>(MID, "/status"),
    refetchInterval: (q) => ((q.state.data as StatusPayload | undefined)?.workspaces.some((w) => w.current?.state === "running" || w.default?.state === "running") ? 15000 : 60000),
  });
}

const short = (sha?: string | null) => (sha ? sha.slice(0, 7) : "");

function CiStatus({ state, label }: { state: CiState; label?: string }) {
  const m = RUN_STATUS[state] ?? RUN_STATUS.none;
  return <Status status={m.status} label={label ?? m.label} />;
}

function ExtLink({ href, children }: { href: string | null | undefined; children: ReactNode }) {
  if (!href) return <>{children}</>;
  return <a href={href} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-brand-ink hover:underline">{children}<ExternalLink size={11} aria-hidden /></a>;
}

// ---------------------------------------------------------------------------
// Fix CI: a dialog that starts the ci_fix pipeline on a branch or a work run's branch
// ---------------------------------------------------------------------------

function FixCiDialog({ open, onClose, target, label, workspace }: { open: boolean; onClose: () => void; target: string; label: string; workspace?: string }) {
  const [push, setPush] = useState(false);
  const nav = useNavigate();
  const toast = useToast();
  const qc = useQueryClient();
  const start = useMutation({
    mutationFn: () => api.launch({ harness_id: "ci_fix", workspace: workspace ?? "", inputs: { target, push }, title: `Fix CI on ${label}`, isolation: "none" }),
    onSuccess: (d) => {
      toast("Started", "pass");
      qc.invalidateQueries({ queryKey: ["home"] });
      qc.invalidateQueries({ queryKey: ["work-list"] });
      onClose();
      nav(`/work/${d.state.run_id}`);
    },
  });
  return (
    <Dialog open={open} onClose={onClose} title={`Fix CI on ${label}`}
      description="An agent reads the failing logs, reproduces the failure, fixes the cause on that branch and waits for the new pipeline. Up to three rounds."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" busy={start.isPending} icon={<Wrench size={14} />} onClick={() => start.mutate()}>Start fixing</Button></>}>
      <Toggle checked={push} onChange={setPush} label="Push the fix without asking"
        description={push ? "Each fix is pushed as soon as the build and tests pass locally." : "You are asked to approve each fix before it is pushed."} />
      {start.isError && <div className="mt-3"><ErrorNote error={start.error} /></div>}
    </Dialog>
  );
}

function FixCiButton({ target, label, workspace, size = "sm" }: { target: string; label: string; workspace?: string; size?: "sm" | "md" }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button size={size} icon={<Wrench size={13} />} onClick={() => setOpen(true)}>Fix CI</Button>
      {open && <FixCiDialog open onClose={() => setOpen(false)} target={target} label={label} workspace={workspace} />}
    </>
  );
}

// ---------------------------------------------------------------------------
// Failure details: failed jobs and the log excerpt of one run
// ---------------------------------------------------------------------------

function FailureDetail({ ws, run, branch }: { ws: RepoCi; run: CiRun; branch: string | null }) {
  const [full, setFull] = useState(false);
  const jobs = useQuery({ queryKey: [MID, "jobs", ws.id, run.id], queryFn: () => api.module<{ jobs: Job[] }>(MID, `/jobs?workspace=${encodeURIComponent(ws.id)}&run=${run.id}`) });
  const logs = useQuery({
    queryKey: [MID, "logs", ws.id, run.id, full],
    queryFn: () => api.module<{ text: string; lines: number; empty: boolean }>(MID, `/logs?workspace=${encodeURIComponent(ws.id)}&run=${run.id}&full=${full}`),
  });
  const failed = (jobs.data?.jobs ?? []).filter((j) => j.state === "failing" || j.state === "cancelled");
  return (
    <div className="space-y-3 border-t border-rule bg-sunk/40 px-5 py-4">
      {jobs.isError ? <ErrorNote error={jobs.error} retry={() => jobs.refetch()} /> : !jobs.data ? <Loading rows={1} /> : (
        <div>
          <div className="mb-1.5 text-[12.5px] text-ink-3">{failed.length ? plural(failed.length, "failed job") : "No job is marked as failed"}{jobs.data.jobs.length ? ` of ${jobs.data.jobs.length}` : ""}</div>
          <ul className="space-y-1">
            {failed.map((j) => (
              <li key={j.id} className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[13px]">
                <Status status="failed" label={j.name} />
                {j.failed_steps.length > 0 && <span className="text-ink-2">at {j.failed_steps.join(", ")}</span>}
                {j.duration_s != null && <span className="text-[12px] text-ink-3">{duration(j.duration_s)}</span>}
                {j.url && <ExtLink href={j.url}>Open the job</ExtLink>}
              </li>
            ))}
          </ul>
        </div>
      )}
      {logs.isError ? <ErrorNote error={logs.error} retry={() => logs.refetch()} /> : !logs.data ? <Loading rows={2} /> : logs.data.empty ? (
        <p className="text-[13px] text-ink-3">The CI host returned no log for the failed jobs.</p>
      ) : (
        <div>
          <div className="mb-1.5 flex items-center gap-3 text-[12.5px] text-ink-3">
            <span className="flex-1">{full ? `The failed jobs' whole log, ${plural(logs.data.lines, "line")}` : "The lines that look like errors, then the end of the log"}</span>
            <button type="button" className="text-brand-ink hover:underline" onClick={() => setFull(!full)}>{full ? "Show the excerpt" : "Show the whole log"}</button>
          </div>
          <CodeBlock text={logs.data.text} maxHeight={full ? 560 : 320} />
        </div>
      )}
      {branch && (
        <div className="flex flex-wrap items-center gap-3">
          <FixCiButton target={branch} label={branch} />
          <span className="text-[12.5px] text-ink-3">Or from the command line: <Code>factory ci logs {run.url ?? run.id}</Code></span>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Project → CI/CD
// ---------------------------------------------------------------------------

function RunRow({ ws, run, open, onToggle, branch }: { ws: RepoCi; run: CiRun; open: boolean; onToggle: () => void; branch: string | null }) {
  const red = run.state === "failing" || run.state === "cancelled";
  const head = (
    <>
      <span className="w-[92px] shrink-0"><CiStatus state={run.state} label={run.state === "failing" ? "Failed" : run.state === "passing" ? "Passed" : undefined} /></span>
      <span className="min-w-0 flex-1">
        <span className="text-[13.5px] text-ink">{run.name}</span>
        {run.title && <span className="ml-2 truncate text-[12.5px] text-ink-3">{run.title}</span>}
      </span>
      <span className="hidden shrink-0 font-mono text-[11.5px] text-ink-3 sm:inline">{short(run.sha)}</span>
      <span className="w-[64px] shrink-0 text-right text-[12px] text-ink-3">{run.duration_s != null ? duration(run.duration_s) : ""}</span>
      <span className="w-[88px] shrink-0 text-right text-[12px] text-ink-3" title={dateTime(run.created_at)}>{since(run.created_at)}</span>
    </>
  );
  return (
    <div>
      <div className="flex items-center gap-3 px-5 py-2.5">
        {red ? (
          <button type="button" onClick={onToggle} aria-expanded={open} className="flex min-w-0 flex-1 items-center gap-3 text-left">
            {open ? <ChevronDown size={14} className="shrink-0 text-ink-3" /> : <ChevronRight size={14} className="shrink-0 text-ink-3" />}
            {head}
          </button>
        ) : (
          <div className="flex min-w-0 flex-1 items-center gap-3"><span className="w-[14px] shrink-0" />{head}</div>
        )}
        {run.url ? <a href={run.url} target="_blank" rel="noreferrer" className="shrink-0 text-ink-3 hover:text-brand-ink" aria-label={`Open ${run.name} on the CI host`} title="Open on the CI host"><ExternalLink size={13} /></a> : <span className="w-[13px]" />}
      </div>
      {open && <FailureDetail ws={ws} run={run} branch={branch} />}
    </div>
  );
}

function BranchRuns({ ws, b, max }: { ws: RepoCi; b: BranchCi; max: number }) {
  const firstRed = b.runs.find((r) => r.state === "failing")?.id ?? null;
  const [open, setOpen] = useState<string | null>(b.state === "failing" ? firstRed : null);
  if (b.error) return <div className="px-5 py-4 text-[13px] text-ink-2">{b.error}</div>;
  if (!b.runs.length) return <div className="px-5 py-4 text-[13px] text-ink-3">No pipeline has run on {b.branch} yet.</div>;
  return (
    <div className="divide-y divide-rule">
      {b.runs.slice(0, max).map((r) => <RunRow key={r.id} ws={ws} run={r} branch={b.branch} open={open === r.id} onToggle={() => setOpen(open === r.id ? null : r.id)} />)}
    </div>
  );
}

function RepoCard({ ws, multi }: { ws: RepoCi; multi: boolean }) {
  const nav = useNavigate();
  const two = !!ws.default && !!ws.current && ws.default.branch !== ws.current.branch;
  const [which, setWhich] = useState<"current" | "default">("current");
  const b = (which === "default" && two ? ws.default : ws.current) ?? null;
  const setup = <Button size="sm" onClick={() => nav("/work/new?workflow=ci_setup")}>Set up CI</Button>;

  let body: ReactNode;
  if (ws.error && !ws.provider) body = <div className="px-5 py-4 text-[13px] text-ink-2">{ws.error}</div>;
  else if (!ws.provider) {
    body = (
      <div className="flex flex-wrap items-center gap-3 px-5 py-4">
        <p className="min-w-0 flex-1 text-[13px] text-ink-2">No CI platform here: {ws.provider_why}. The factory works with GitHub Actions and GitLab CI.</p>
        {setup}
      </div>
    );
  } else if (!ws.cli_installed) {
    const c = CLI_SETUP[ws.provider];
    body = (
      <div className="px-5 py-4 text-[13px] text-ink-2">
        Pipelines are read through the {c.name} (<Code>{ws.cli}</Code>), which is not installed on the machine running the factory.
        Install it from <a className="text-brand-ink underline" href={c.url} target="_blank" rel="noreferrer">{c.url.replace("https://", "")}</a>, run <Code>{ws.cli} auth login</Code>, then refresh.
      </div>
    );
  } else if (ws.error) body = <div className="px-5 py-4"><Callout tone="warn" title="The CI host could not be read">{ws.error}</Callout></div>;
  else body = b ? <BranchRuns key={b.branch ?? ""} ws={ws} b={b} max={6} /> : <div className="px-5 py-4 text-[13px] text-ink-3">Not on a branch.</div>;

  return (
    <Card padded={false}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-rule px-5 py-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            {multi && <span className="text-[14px] font-[650] text-ink">{ws.id}</span>}
            {ws.platform && <Tag>{ws.platform}</Tag>}
            {ws.provider && !ws.ci_files.length && <span className="text-[12px] text-ink-3">no CI configuration in the repository yet</span>}
          </div>
          {ws.branch && (
            <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px] text-ink-2">
              <span className="inline-flex items-center gap-1"><GitBranch size={12} className="text-ink-3" />{ws.branch}{ws.current && ws.cli_installed && !ws.error ? <span className="ml-1.5"><CiStatus state={ws.current.state} /></span> : null}</span>
              {two && ws.default && <span className="inline-flex items-center gap-1 text-ink-3">default {ws.default.branch}<span className="ml-1.5"><CiStatus state={ws.default.state} /></span></span>}
            </div>
          )}
        </div>
        {two && <Segmented size="sm" value={which} onChange={setWhich} items={[{ id: "current", label: ws.current!.branch ?? "current" }, { id: "default", label: ws.default!.branch ?? "default" }]} />}
        {ws.provider && ws.cli_installed && !ws.ci_files.length && setup}
      </div>
      {body}
    </Card>
  );
}

function CiSection() {
  const q = useCi();
  const loc = useLocation();
  const ready = !!q.data;
  useEffect(() => {
    if (ready && loc.hash === "#ci-cd") document.getElementById("ci-cd")?.scrollIntoView({ block: "start" });
  }, [ready, loc.hash]);
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const refresh = async () => {
    setBusy(true);
    try {
      const d = await api.module<StatusPayload>(MID, "/status?refresh=true");
      qc.setQueryData([MID, "status"], d);
    } finally { setBusy(false); }
  };
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={3} />;
  const d = q.data;
  if (!d.workspaces.length) return <EmptyState title="This factory has no workspaces">CI is read from each workspace's repository.</EmptyState>;
  return (
    <div id="ci-cd" className="scroll-mt-14">
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <p className="min-w-0 flex-1 text-[13px] text-ink-2">
          The latest pipelines of each repository. Open a failed one to read its failing jobs and log.
        </p>
        <span className="text-[12px] text-ink-3" title={dateTime(d.checked_at)}>checked {since(d.checked_at)}</span>
        <Button size="sm" variant="ghost" icon={<RefreshCw size={13} className={busy || q.isFetching ? "animate-spin" : ""} />} onClick={refresh}>Refresh</Button>
      </div>
      <div className="space-y-4">{d.workspaces.map((w) => <RepoCard key={w.id} ws={w} multi={d.workspaces.length > 1} />)}</div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Project → Deployments
// ---------------------------------------------------------------------------

const RESULT: Record<string, { status: string; label: string }> = {
  success: { status: "passed", label: "Deployed" },
  deployed: { status: "running", label: "Checking" },
  deploying: { status: "running", label: "Deploying" },
  failed: { status: "failed", label: "Deploy failed" },
  smoke_failed: { status: "failed", label: "Smoke check failed" },
  rolled_back: { status: "failed", label: "Failed, rolled back" },
  rollback_failed: { status: "failed", label: "Rollback failed" },
  rejected: { status: "cancelled", label: "Not approved" },
  "not approved": { status: "cancelled", label: "Not approved" },
};

function resultOf(d: Deployment) {
  const r = RESULT[d.result] ?? { status: d.result, label: d.result };
  if (d.result === "success" && d.smoke?.status === "not set") return { status: "passed", label: "Deployed, not checked" };
  if (d.result === "smoke_failed" && d.rollback?.status === "not set") return { status: "failed", label: "Failed, not rolled back" };
  return r;
}

const ENV_LABEL: Record<string, string> = { staging: "Staging", production: "Production" };

function DeploymentRow({ d }: { d: Deployment }) {
  const [open, setOpen] = useState(false);
  const r = resultOf(d);
  const sha = Object.values(d.commits ?? {})[0];
  const hasMore = !!(d.output_tail || d.smoke?.output_tail || d.rollback || d.note);
  return (
    <div>
      <div className="flex items-center gap-3 px-5 py-2.5">
        <button type="button" disabled={!hasMore} onClick={() => setOpen(!open)} aria-expanded={open}
          className={clsx("flex min-w-0 flex-1 items-center gap-3 text-left", !hasMore && "cursor-default")}>
          {hasMore ? (open ? <ChevronDown size={14} className="shrink-0 text-ink-3" /> : <ChevronRight size={14} className="shrink-0 text-ink-3" />) : <span className="w-[14px] shrink-0" />}
          <span className="w-[86px] shrink-0 text-[13px] font-medium text-ink">{ENV_LABEL[d.environment] ?? d.environment}</span>
          <span className="w-[176px] shrink-0"><Status status={r.status} label={r.label} /></span>
          <span className="min-w-0 flex-1 truncate text-[13px] text-ink-2">
            {sha && <span className="mr-2 font-mono text-[11.5px] text-ink-3">{short(sha)}</span>}
            {d.changes ? `${plural(d.changes, "new commit")}` : d.summary ? d.summary.replace(/^\S+\s/, "") : ""}
          </span>
          {d.duration_s != null && <span className="w-[56px] shrink-0 text-right text-[12px] text-ink-3">{duration(d.duration_s)}</span>}
          <span className="w-[88px] shrink-0 text-right text-[12px] text-ink-3" title={dateTime(d.at)}>{since(d.at)}</span>
        </button>
        <Link to={`/work/${d.run_id}`} className="shrink-0 text-[12px] text-brand-ink hover:underline">Open work</Link>
      </div>
      {open && (
        <div className="space-y-3 border-t border-rule bg-sunk/40 px-5 py-4 text-[13px]">
          {d.note && <p className="text-ink-2">Note: {d.note}</p>}
          {d.output_tail && <div><div className="mb-1 text-[12.5px] text-ink-3">Deploy output{d.command ? <> of <Code>{d.command}</Code></> : null}</div><CodeBlock text={d.output_tail} maxHeight={220} /></div>}
          {d.smoke?.output_tail && <div><div className="mb-1 text-[12.5px] text-ink-3">Smoke check {d.smoke.status}{d.smoke.check ? <>: <Code>{d.smoke.check}</Code></> : null}</div><CodeBlock text={d.smoke.output_tail} maxHeight={180} /></div>}
          {d.rollback && <div><div className="mb-1 text-[12.5px] text-ink-3">{d.rollback.status === "not set" ? "Not rolled back: no rollback command is set" : d.rollback.status === "done" ? "Rolled back" : "Rollback failed"}</div>{d.rollback.output_tail && <CodeBlock text={d.rollback.output_tail} maxHeight={180} />}</div>}
        </div>
      )}
    </div>
  );
}

function StageFact({ label, command, check }: { label: string; command: string; check?: string }) {
  return (
    <div className="min-w-0">
      <div className="text-[12px] text-ink-3">{label}</div>
      {command ? (
        <div className="mt-1 space-y-1 text-[12.5px]">
          <div className="truncate" title={command}><Code>{command}</Code></div>
          {check !== undefined && <div className="truncate text-ink-3" title={check}>{check ? <>checked by <Code>{check}</Code></> : "not checked afterwards"}</div>}
        </div>
      ) : <div className="mt-1 text-[13px] text-ink-3">Not set up</div>}
    </div>
  );
}

function DeploymentsSection() {
  const nav = useNavigate();
  const q = useQuery({
    queryKey: [MID, "deployments"], queryFn: () => api.module<DeployPayload>(MID, "/deployments"),
    refetchInterval: (qq) => ((qq.state.data as DeployPayload | undefined)?.deployments.some((d) => d.result === "deploying" || d.result === "deployed") ? 5000 : 30000),
  });
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={2} />;
  const d = q.data;
  const settings = <Link to={`/factory/modules/${MID}`} className="text-[13px] text-brand-ink hover:underline">Change the commands</Link>;
  if (!d.configured) {
    return (
      <EmptyState icon={<Rocket size={20} />} title="Deployments are not set up"
        action={<Button size="sm" onClick={() => nav(`/factory/modules/${MID}`)}>Set the deploy commands</Button>}>
        Give the factory the command that deploys to staging and/or production, a smoke check for each and a rollback command.
        Every deployment then waits for your approval, is checked afterwards and is recorded here.
      </EmptyState>
    );
  }
  const last = (env: "staging" | "production") => {
    const x = d.last_success[env];
    return x ? <>{short(Object.values(x.commits ?? {})[0])} {since(x.at)}</> : "never";
  };
  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <p className="min-w-0 flex-1 text-[13px] text-ink-2">
          Builds and tests, asks for your approval, deploys, checks, and rolls production back when its check fails.
          Last deployed: staging {last("staging")}, production {last("production")}.
        </p>
        <Button size="sm" icon={<Rocket size={13} />} onClick={() => nav("/work/new?workflow=deploy")}>Deploy</Button>
      </div>
      <Card className="mb-4 grid grid-cols-1 gap-4 sm:grid-cols-3">
        <StageFact label="Staging" command={d.stages.staging.deploy} check={d.stages.staging.deploy ? d.stages.staging.smoke : undefined} />
        <StageFact label="Production" command={d.stages.production.deploy} check={d.stages.production.deploy ? d.stages.production.smoke : undefined} />
        <div className="min-w-0">
          <StageFact label="Rollback" command={d.rollback} />
          <div className="mt-2">{settings}</div>
        </div>
      </Card>
      {d.deployments.length === 0 ? (
        <div className="rounded-[var(--radius-md)] border border-dashed border-rule-strong px-4 py-5 text-[13px] text-ink-2">No deployments yet. Deploy runs the stages above and records each one here.</div>
      ) : (
        <Card padded={false} className="divide-y divide-rule">{d.deployments.slice(0, 30).map((x) => <DeploymentRow key={x.id} d={x} />)}</Card>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Home: a card only when a default branch is red
// ---------------------------------------------------------------------------

function RedDefaultCard() {
  const q = useCi();
  const red = (q.data?.workspaces ?? []).filter((w) => w.default?.state === "failing");
  if (!red.length) return null;
  return (
    <div>
      <h2 className="mb-3 text-[15px] font-[650] text-ink">CI is red</h2>
      <div className="space-y-3">
        {red.map((w) => {
          const b = w.default!;
          const failing = (b.latest_runs ?? b.runs).filter((r) => r.state === "failing");
          return (
            <Callout key={w.id} tone="fail" title={`${q.data!.workspaces.length > 1 ? `${w.id}: ` : ""}${b.branch} is failing`}>
              <div className="mt-0.5 space-y-0.5">
                {failing.slice(0, 3).map((r) => (
                  <div key={r.id} className="truncate"><ExtLink href={r.url}>{r.name}</ExtLink> failed {since(r.created_at)} on commit <span className="font-mono text-[12px]">{short(r.sha)}</span></div>
                ))}
              </div>
              <div className="mt-2.5 flex flex-wrap items-center gap-3">
                <FixCiButton target={b.branch ?? ""} label={b.branch ?? "the default branch"} />
                <Link to="/project#ci-cd" className="text-[13px] text-brand-ink hover:underline">See the failures</Link>
              </div>
            </Callout>
          );
        })}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Run page: the CI of the work's own branch, once pushed
// ---------------------------------------------------------------------------

function RunCiPanel({ runId }: { runId: string; run: RunView }) {
  const q = useQuery({
    queryKey: [MID, "work", runId], queryFn: () => api.module<WorkCi>(MID, `/work/${runId}`),
    refetchInterval: (qq) => ((qq.state.data as WorkCi | undefined)?.repos.some((r) => r.ci?.state === "running") ? 15000 : 60000),
    retry: false,
  });
  const repos = (q.data?.repos ?? []).filter((r) => r.pushed);
  if (!q.data?.isolated || !repos.length) return null;
  return (
    <section>
      <h2 className="mb-3 text-[15px] font-[650] text-ink">CI</h2>
      <Card padded={false} className="divide-y divide-rule">
        {repos.map((r) => {
          const ci = r.ci;
          const latest = ci?.latest_runs ?? ci?.runs.slice(0, 1) ?? [];
          return (
            <div key={r.path} className="space-y-1.5 px-4 py-3 text-[13px]">
              <div className="flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate font-mono text-[12px] text-ink-2" title={r.branch}>{repos.length > 1 ? `${r.repo}: ` : ""}{r.branch}</span>
              </div>
              {r.error ? <div className="text-ink-2">{r.error}</div>
                : !ci ? <div className="text-ink-3">Pushed; CI not read yet.</div>
                  : ci.error ? <div className="text-ink-2">{ci.error}</div>
                    : !ci.runs.length ? <div className="text-ink-3">Pushed. No pipeline has run on this branch yet.</div>
                      : (
                        <>
                          <CiStatus state={ci.state} />
                          <div className="space-y-0.5">
                            {[...latest].sort((a, b) => Number(b.state === "failing") - Number(a.state === "failing")).slice(0, 4).map((x) => (
                              <div key={x.id} className="flex items-center gap-2 text-[12.5px]">
                                <span className="min-w-0 flex-1 truncate"><ExtLink href={x.url}>{x.name}</ExtLink></span>
                                <span className={clsx("shrink-0", x.state === "failing" ? "text-fail" : "text-ink-3")}>{RUN_WORD[x.state]}</span>
                              </div>
                            ))}
                          </div>
                          {ci.state === "failing" && <div className="pt-1"><FixCiButton target={runId} label={r.branch} /></div>}
                        </>
                      )}
            </div>
          );
        })}
      </Card>
    </section>
  );
}

const mod: StudioModule = {
  id: MID,
  projectSections: [
    { id: "cicd", title: "CI/CD", component: CiSection },
    { id: "deployments", title: "Deployments", component: DeploymentsSection },
  ],
  homeCards: [{ id: "ci-red", component: RedDefaultCard, span: 1 }],
  runPanels: [RunCiPanel],
};

export default mod;
