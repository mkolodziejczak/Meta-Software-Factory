// Branch per work: every run works on its own branch; the person merges it, opens a pull request
// or discards it. A Branch panel on the run page, "Branches waiting for you" on Home, and a
// Branches page (also under Factory > Modules) with every work branch and Clean up.

import { useState } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, GitBranch, GitMerge, GitPullRequest, Sparkles, Trash2 } from "lucide-react";
import { api } from "@kernel/lib/api";
import type { RunView } from "@kernel/lib/v";
import type { StudioModule } from "@kernel/modules/types";
import {
  Badge, Button, Callout, Card, ChangeCount, Code, CopyButton, Dialog, EmptyState, ErrorNote, Loading, Page, PageHeader, Section,
  Segmented, Status, plural, since, useToast,
} from "@kernel/ds";
import type { Tone } from "@kernel/ds/format";

const MID = "feature-branch-per-work";
const I = 17;

// ---------------------------------------------------------------------------
// Data
// ---------------------------------------------------------------------------

type State = "waiting" | "running" | "pr_open" | "empty" | "merged" | "discarded";

interface Commit { sha: string; subject: string; author: string; at: string }
interface Repo {
  repo: string; name: string; worktree: string; branch: string; base: string; base_branch: string; current_branch: string;
  branch_exists: boolean; worktree_exists: boolean; commits: number; commit_list: Commit[]; files: string[];
  additions: number; deletions: number; merged: boolean; uncommitted: boolean; original_dirty: boolean; original_was_dirty: boolean;
  has_origin: boolean; has_remote: boolean;
}
interface Branch {
  run_id: string; title: string; status: string; process_id: string | null; created_at: string | null; finished_at: string | null;
  workspace: string; original: string; state: State; state_label: string; waiting: boolean; error?: string;
  decision: { action?: string; urls?: string[]; at?: string; cleaned?: boolean } | null; repos: Repo[];
  totals: { commits: number; files: number; additions: number; deletions: number; uncommitted: boolean; worktrees: number };
  can_merge: boolean; can_pr: boolean; can_discard: boolean; gh: boolean;
}
interface Result { repo: string; result: string; detail?: string | null; url?: string | null }
interface ActionResponse { results: Result[]; ok: boolean; urls?: string[]; branch: Branch | null }

const post = (body?: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body ?? {}) });
const b = {
  list: () => api.module<{ items: Branch[]; counts: Partial<Record<State, number>> }>(MID, "/branches"),
  run: (id: string) => api.module<{ isolated: boolean; branch: Branch | null }>(MID, `/runs/${encodeURIComponent(id)}`),
  merge: (id: string) => api.module<ActionResponse>(MID, `/runs/${encodeURIComponent(id)}/merge`, post()),
  pr: (id: string) => api.module<ActionResponse>(MID, `/runs/${encodeURIComponent(id)}/pr`, post()),
  discard: (id: string) => api.module<ActionResponse>(MID, `/runs/${encodeURIComponent(id)}/discard`, post()),
  cleanup: () => api.module<{ removed: { run_id: string; title: string; state: State }[] }>(MID, "/cleanup", post()),
};

const TONE: Record<State, Tone> = { waiting: "wait", running: "run", pr_open: "brand", empty: "neutral", merged: "pass", discarded: "neutral" };
const SHORT: Record<State, string> = {
  waiting: "Waiting for you", running: "In progress", pr_open: "Pull request opened", empty: "No changes", merged: "Merged", discarded: "Discarded",
};

function useRefresh() {
  const qc = useQueryClient();
  return (runId?: string, branch?: Branch | null) => {
    // The action's answer already holds the branch as it is now: show it at once, then refetch the rest.
    if (runId && branch) qc.setQueryData([MID, "run", runId], { isolated: true, branch });
    qc.invalidateQueries({ queryKey: [MID] });
    if (runId) {
      for (const k of ["run", "run-detail"]) qc.invalidateQueries({ queryKey: [k, runId] });
      qc.invalidateQueries({ queryKey: ["run-changes", runId] });
    }
    qc.invalidateQueries({ queryKey: ["home"] });
  };
}

const short = (sha: string) => sha.slice(0, 8);
const where = (r: Repo, many: boolean) => (many ? `${r.name} (${r.repo})` : r.repo);

function StateBadge({ state }: { state: State }) {
  return <Badge tone={TONE[state]}>{SHORT[state]}</Badge>;
}

// ---------------------------------------------------------------------------
// Confirm dialogs: say exactly what will happen, then report what did
// ---------------------------------------------------------------------------

type Action = "merge" | "pr" | "discard";

function ConfirmAction({ action, br, onClose }: { action: Action | null; br: Branch; onClose: () => void }) {
  const toast = useToast();
  const refresh = useRefresh();
  const [outcome, setOutcome] = useState<ActionResponse | null>(null);
  const close = () => { setOutcome(null); onClose(); };
  const go = useMutation({
    mutationFn: () => (action === "merge" ? b.merge(br.run_id) : action === "pr" ? b.pr(br.run_id) : b.discard(br.run_id)),
    onSuccess: (res) => {
      refresh(br.run_id, res.branch);
      if (res.ok) {
        const into = br.repos.find((r) => r.commits)?.current_branch;
        toast(action === "merge" ? `Merged into ${into || "your branch"}` : action === "pr" ? (res.urls?.length ? "Pull request opened" : "Branch pushed") : "Discarded", "pass");
        close();
      } else {
        setOutcome(res);
        toast(action === "merge" ? "Not merged" : action === "pr" ? "No pull request opened" : "Not discarded", "fail");
      }
    },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  if (!action) return null;
  const many = br.repos.length > 1;
  const changed = br.repos.filter((r) => r.branch_exists && (r.commits || r.uncommitted));
  const show = changed.length ? changed : br.repos;
  const commits = br.totals.commits;

  const title = action === "merge" ? "Merge this work?" : action === "pr" ? "Open a pull request?" : "Discard this work?";
  const verb = action === "merge" ? "Merge" : action === "pr" ? "Push and open pull request" : "Discard";
  const icon = action === "merge" ? <GitMerge size={14} /> : action === "pr" ? <GitPullRequest size={14} /> : <Trash2 size={14} />;
  return (
    <Dialog open onClose={close} title={title} width={560}
      footer={<>
        <Button variant="ghost" onClick={close}>{outcome ? "Close" : "Cancel"}</Button>
        {!outcome && <Button variant={action === "discard" ? "danger" : "primary"} icon={icon} busy={go.isPending} onClick={() => go.mutate()}>{verb}</Button>}
      </>}>
      <div className="text-[13.5px] font-medium text-ink">{br.title}</div>
      <div className="mt-3 space-y-3 text-[13px] text-ink-2">
        {show.map((r) => (
          <div key={r.repo} className="rounded-[var(--radius-sm)] bg-sunk px-3 py-2.5">
            {action === "merge" && (
              <>
                <p>Merges <Code>{r.branch}</Code> into <Code>{r.current_branch || r.base_branch}</Code> of <span className="break-all font-mono text-[12px] text-ink">{where(r, many)}</span>, with a merge commit.</p>
                {r.current_branch && r.current_branch !== r.base_branch && (
                  <p className="mt-1.5 text-warn">The work started from <Code>{r.base_branch}</Code>, but your checkout is now on <Code>{r.current_branch}</Code>: it is merged there. Switch back first if that is not what you want.</p>
                )}
                {r.original_dirty && <p className="mt-1.5 text-fail">Your checkout has uncommitted changes, so the merge will be refused. Commit or stash them first.</p>}
              </>
            )}
            {action === "pr" && (
              <>
                <p>Pushes <Code>{r.branch}</Code> to <Code>origin</Code> of <span className="break-all font-mono text-[12px] text-ink">{where(r, many)}</span> and opens a pull request into <Code>{r.base_branch}</Code>{br.gh ? " with the GitHub CLI" : ""}. Its description is the work's report.</p>
                {!r.has_origin && <p className="mt-1.5 text-fail">This repository has no remote named origin, so there is nowhere to push.</p>}
                {r.has_origin && !br.gh && <p className="mt-1.5">The GitHub CLI (<Code>gh</Code>) is not installed: the branch is pushed and you open the pull request on your git host.</p>}
              </>
            )}
            {action === "discard" && (
              <p>Deletes the branch <Code>{r.branch}</Code>{r.commits ? ` (${plural(r.commits, "commit")})` : ""}{r.uncommitted ? ", the changes in it that were never committed," : ""} and its worktree <span className="break-all font-mono text-[12px] text-ink">{r.worktree}</span>.</p>
            )}
          </div>
        ))}
        {action !== "discard" && br.totals.uncommitted && <p>Changes the agents left uncommitted are committed on the branch first.</p>}
        {action === "merge" && <p>Nothing is pushed. Your own uncommitted files are never touched; on a conflict the merge is undone and you merge by hand.</p>}
        {action === "discard" && <p className="font-medium text-fail">This cannot be undone{commits ? `: ${commits === 1 ? "the commit on this branch is" : `the ${commits} commits on this branch are`} lost` : ""}.</p>}
      </div>
      {outcome && (
        <div className="mt-4">
          <Callout tone="fail" title="It did not go through">
            <ul className="mt-1 space-y-1.5">
              {outcome.results.map((r) => (
                <li key={r.repo}>
                  <span className="font-mono text-[12px]">{r.repo}</span>: {r.result}
                  {r.url && <> <a className="text-brand-ink underline" href={r.url} target="_blank" rel="noreferrer">open</a></>}
                  {r.detail && <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap font-mono text-[11.5px] text-ink-2">{r.detail.trim()}</pre>}
                </li>
              ))}
            </ul>
          </Callout>
        </div>
      )}
    </Dialog>
  );
}

function Actions({ br, size = "md", compact }: { br: Branch; size?: "sm" | "md"; compact?: boolean }) {
  const [action, setAction] = useState<Action | null>(null);
  const prBlocked = br.state === "waiting" && !br.can_pr;
  const anyDirty = br.repos.some((r) => r.original_dirty && (r.commits || r.uncommitted));
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        {(br.state === "waiting" || br.state === "pr_open") && (
          <Button size={size} icon={<GitMerge size={14} />} disabled={anyDirty}
            title={anyDirty ? "Your checkout has uncommitted changes: commit or stash them first" : undefined} onClick={() => setAction("merge")}>Merge</Button>
        )}
        {br.state === "waiting" && !compact && (
          <Button size={size} icon={<GitPullRequest size={14} />} disabled={prBlocked}
            title={prBlocked ? "No remote named origin to push to" : undefined} onClick={() => setAction("pr")}>Open pull request</Button>
        )}
        {br.can_discard && br.state !== "merged" && (
          <Button size={size} variant={compact ? "ghost" : "danger"} icon={<Trash2 size={14} />} onClick={() => setAction("discard")}>Discard</Button>
        )}
      </div>
      <ConfirmAction action={action} br={br} onClose={() => setAction(null)} />
    </>
  );
}

// ---------------------------------------------------------------------------
// The run page: a Branch panel beside the overview
// ---------------------------------------------------------------------------

function BranchPanel({ runId, run }: { runId: string; run: RunView }) {
  const live = ["running", "pending", "paused", "waiting_rate_limit"].includes(run.item.status);
  const q = useQuery({ queryKey: [MID, "run", runId], queryFn: () => b.run(runId), refetchInterval: live ? 6000 : false });
  if (q.isError) return <Section title="Branch"><ErrorNote error={q.error} retry={() => q.refetch()} /></Section>;
  if (!q.data) return null;
  const br = q.data.branch;
  if (!q.data.isolated || !br) return null;
  return (
    <Section title="Branch" actions={<StateBadge state={br.state} />}>
      <Card className="space-y-4">
        {br.repos.map((r) => <RepoFacts key={r.repo} r={r} many={br.repos.length > 1} />)}
        {br.state !== "running" && br.state !== "discarded" && <Actions br={br} size="sm" />}
        <Guidance br={br} />
      </Card>
    </Section>
  );
}

function Guidance({ br }: { br: Branch }) {
  const notes: ReactNode[] = [];
  if (br.state === "running") notes.push("The work is still going. Merge, open a pull request or discard it when it has finished.");
  if (br.state === "waiting" && !br.can_pr) notes.push("Open pull request needs a remote named origin to push to; this repository has none.");
  if (br.state === "waiting" && !notes.length && !br.totals.uncommitted) notes.push("Nothing is merged or pushed until you decide.");
  if (br.state === "empty") notes.push("The work made no changes on its branch. Clean up removes its worktree and branch.");
  if (br.state === "discarded") notes.push("The branch and its worktree were deleted.");
  if (br.state === "merged") notes.push(br.totals.worktrees ? "Merged. Clean up on the Branches page removes its worktree." : "Merged.");
  if (br.state === "pr_open") notes.push("A pull request was opened. Merge here only if you are not merging it on your git host.");
  const urls = br.decision?.urls ?? [];
  const dirty = br.repos.some((r) => r.original_dirty && (r.commits || r.uncommitted)) && (br.state === "waiting" || br.state === "pr_open");
  return (
    <div className="space-y-2 text-[12.5px] text-ink-3">
      {dirty && <Callout tone="warn" title="Your checkout has uncommitted changes">Commit or stash them before merging.</Callout>}
      {br.totals.uncommitted && br.state !== "running" && <p>Some changes are not committed yet; they are committed on the branch before a merge or pull request.</p>}
      {notes.map((n, i) => <p key={i}>{n}</p>)}
      {urls.map((u) => <a key={u} href={u} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-brand-ink hover:underline">Open the pull request <ExternalLink size={12} /></a>)}
      <p><Link className="text-brand-ink hover:underline" to="/branches">All branches</Link></p>
    </div>
  );
}

function RepoFacts({ r, many }: { r: Repo; many: boolean }) {
  const [allFiles, setAllFiles] = useState(false);
  const files = allFiles ? r.files : r.files.slice(0, 6);
  return (
    <div className="min-w-0 space-y-3">
      {many && <div className="text-[12.5px] font-medium text-ink">{r.name}</div>}
      <div className="min-w-0">
        <div className="flex items-start gap-1.5">
          <GitBranch size={14} className="mt-[3px] shrink-0 text-ink-3" />
          <span className="min-w-0 flex-1 break-all font-mono text-[12.5px] leading-[1.5] text-ink">{r.branch}</span>
          <span className="-my-1.5 shrink-0"><CopyButton text={r.branch} label="Copy the branch name" /></span>
        </div>
        <div className="mt-0.5 text-[12.5px] text-ink-3">from <span className="text-ink-2">{r.base_branch}</span> at <span className="font-mono">{short(r.base)}</span></div>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px] text-ink-2">
        <span>{plural(r.commits, "commit")}</span>
        <span className="inline-flex items-center gap-1.5">{plural(r.files.length, "file")} <ChangeCount additions={r.additions} deletions={r.deletions} /></span>
        {r.merged && <Status status="passed" label={`Merged into ${r.current_branch}`} />}
        {!r.worktree_exists && r.branch_exists && <span className="text-ink-3">worktree removed</span>}
      </div>
      {r.commit_list.length > 0 && (
        <ul className="space-y-1">
          {r.commit_list.slice(0, 5).map((c) => (
            <li key={c.sha} className="flex gap-2 text-[12.5px]">
              <span className="shrink-0 font-mono text-ink-3">{c.sha.slice(0, 7)}</span>
              <span className="min-w-0 text-ink" title={`${c.author}, ${since(c.at)}`}>{c.subject}</span>
            </li>
          ))}
          {r.commit_list.length > 5 && <li className="text-[12px] text-ink-3">and {plural(r.commit_list.length - 5, "more commit")}</li>}
        </ul>
      )}
      {r.files.length > 0 && (
        <div>
          <ul className="space-y-0.5">
            {files.map((f) => <li key={f} className="truncate font-mono text-[12px] text-ink-2" title={f}>{f}</li>)}
          </ul>
          {r.files.length > 6 && (
            <button className="mt-1 text-[12px] text-brand-ink hover:underline" onClick={() => setAllFiles(!allFiles)}>
              {allFiles ? "Show fewer" : `Show all ${r.files.length} files`}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Home: finished work whose branch waits for a decision
// ---------------------------------------------------------------------------

function useBranches() {
  return useQuery({ queryKey: [MID, "list"], queryFn: b.list, refetchInterval: 8000 });
}

function WaitingCard() {
  const q = useBranches();
  const waiting = (q.data?.items ?? []).filter((x) => x.waiting);
  if (q.isError) return <Section title="Branches waiting for you"><ErrorNote error={q.error} retry={() => q.refetch()} /></Section>;
  if (!waiting.length) return null;
  return (
    <Section className="!mb-0" title="Branches waiting for you" description="Finished work, not merged yet."
      actions={<Link to="/branches" className="text-[13px] text-brand-ink hover:underline">All branches</Link>}>
      <Card padded={false} className="divide-y divide-rule">
        {waiting.slice(0, 5).map((br) => <BranchRow key={br.run_id} br={br} compact />)}
      </Card>
      {waiting.length > 5 && <p className="mt-2 text-[12.5px] text-ink-3"><Link className="text-brand-ink hover:underline" to="/branches">{plural(waiting.length - 5, "more branch", "more branches")}</Link></p>}
    </Section>
  );
}

// ---------------------------------------------------------------------------
// The Branches page
// ---------------------------------------------------------------------------

function BranchRow({ br, compact }: { br: Branch; compact?: boolean }) {
  const first = br.repos[0];
  const many = br.repos.length > 1;
  const dirty = br.repos.some((r) => r.original_dirty && (r.commits || r.uncommitted)) && (br.state === "waiting" || br.state === "pr_open");
  if (compact) {
    return (
      <div className="px-4 py-3">
        <Link to={`/work/${br.run_id}`} className="line-clamp-2 text-[13.5px] font-medium text-ink hover:underline">{br.title}</Link>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-2.5 text-[12px] text-ink-3">
          <span>{plural(br.totals.commits, "commit")}</span>
          <span className="inline-flex items-center gap-1.5">{plural(br.totals.files, "file")} <ChangeCount additions={br.totals.additions} deletions={br.totals.deletions} /></span>
          <span>{since(br.finished_at ?? br.created_at)}</span>
        </div>
        {dirty && <div className="mt-1 text-[12px] text-warn">Your checkout has uncommitted changes.</div>}
        <div className="mt-2.5"><Actions br={br} size="sm" compact /></div>
      </div>
    );
  }
  return (
    <div className="flex flex-wrap items-start gap-x-6 gap-y-3 px-4 py-3.5">
      <div className="min-w-[260px] flex-1">
        <div className="flex items-center gap-2">
          <StateBadge state={br.state} />
          <Link to={`/work/${br.run_id}`} className="min-w-0 truncate text-[14px] font-medium text-ink hover:underline">{br.title}</Link>
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[12.5px] text-ink-3">
          {first && <span className="inline-flex min-w-0 items-center gap-1"><GitBranch size={12} /><span className="truncate font-mono text-[12px]" title={first.branch}>{first.branch}</span></span>}
          {first && <span>from {first.base_branch}{many ? `, ${br.repos.length} repositories` : ` in ${first.name}`}</span>}
          {br.error ? <span className="text-fail">{br.error}</span> : !(br.totals.commits || br.totals.files) ? null : (
            <>
              <span>{plural(br.totals.commits, "commit")}</span>
              <span className="inline-flex items-center gap-1.5">{plural(br.totals.files, "file")} <ChangeCount additions={br.totals.additions} deletions={br.totals.deletions} /></span>
            </>
          )}
          <span>{br.status === "completed" ? "finished" : br.status} {since(br.finished_at ?? br.created_at)}</span>
          {(br.state === "waiting" || br.state === "pr_open") && br.totals.worktrees === 0 && <span>worktree removed</span>}
          {br.state === "waiting" && !br.can_pr && <span title="Open pull request pushes to the remote named origin">no remote to push to</span>}
        </div>
        {dirty && <div className="mt-1.5 text-[12.5px] text-warn">Your checkout has uncommitted changes: commit or stash them before merging.</div>}
        {br.decision?.urls?.map((u) => (
          <a key={u} href={u} target="_blank" rel="noreferrer" className="mt-1 inline-flex items-center gap-1 text-[12.5px] text-brand-ink hover:underline">Open the pull request <ExternalLink size={12} /></a>
        ))}
      </div>
      {br.state !== "running" && br.state !== "discarded" && !br.error && <div className="shrink-0"><Actions br={br} size="sm" /></div>}
    </div>
  );
}

function CleanUp({ items }: { items: Branch[] }) {
  const [open, setOpen] = useState(false);
  const toast = useToast();
  const refresh = useRefresh();
  const targets = items.filter((x) => (x.state === "merged" || x.state === "discarded" || x.state === "empty") && (x.totals.worktrees > 0 || (x.state === "empty" && x.repos.some((r) => r.branch_exists))));
  const go = useMutation({
    mutationFn: b.cleanup,
    onSuccess: (r) => { refresh(); setOpen(false); toast(r.removed.length ? `Cleaned up ${plural(r.removed.length, "worktree")}` : "Nothing to clean up", "pass"); },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  return (
    <>
      <Button icon={<Sparkles size={14} />} disabled={!targets.length} title={targets.length ? undefined : "No worktrees of merged, discarded or empty work"} onClick={() => setOpen(true)}>Clean up</Button>
      <Dialog open={open} onClose={() => setOpen(false)} title="Clean up worktrees?" width={520}
        description="Removes the worktree folders of work that was merged, discarded or made no changes. Merged branches stay in git; empty branches are deleted. Work waiting for your decision is not touched."
        footer={<><Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button><Button variant="primary" icon={<Sparkles size={14} />} busy={go.isPending} onClick={() => go.mutate()}>Clean up</Button></>}>
        <ul className="space-y-1.5 text-[13px]">
          {targets.map((x) => <li key={x.run_id} className="flex items-center gap-2"><StateBadge state={x.state} /><span className="min-w-0 truncate text-ink">{x.title}</span></li>)}
        </ul>
      </Dialog>
    </>
  );
}

type Filter = "open" | "all";

function BranchesList({ header }: { header?: (actions: ReactNode) => ReactNode }) {
  const q = useBranches();
  const [filter, setFilter] = useState<Filter>("open");
  const items = q.data?.items ?? [];
  const open = items.filter((x) => x.state === "waiting" || x.state === "running" || x.state === "pr_open");
  const shown = filter === "open" ? open : items;
  const counts = q.data?.counts ?? {};
  const actions = <>
    <Segmented size="sm" value={filter} onChange={setFilter} items={[{ id: "open", label: `Open (${open.length})` }, { id: "all", label: `All (${items.length})` }]} />
    <CleanUp items={items} />
  </>;
  return (
    <>
      {header ? header(actions) : <div className="mb-4 flex flex-wrap items-center justify-end gap-2">{actions}</div>}
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !q.data ? <Loading rows={3} /> : !items.length ? (
        <EmptyState icon={<GitBranch size={20} />} title="No work has run on its own branch yet"
          action={<Link to="/work/new"><Button>New work</Button></Link>}>
          Every new piece of work gets a branch and a worktree of its own; it shows up here with what it changed.
        </EmptyState>
      ) : (
        <>
          {counts.waiting ? <p className="mb-3 text-[13px] text-ink-2">{plural(counts.waiting, "branch", "branches")} {counts.waiting === 1 ? "waits" : "wait"} for your decision.</p> : null}
          {shown.length ? (
            <Card padded={false} className="divide-y divide-rule">{shown.map((br) => <BranchRow key={br.run_id} br={br} />)}</Card>
          ) : (
            <EmptyState title="Nothing open">Every work branch was merged, discarded or had no changes. <button className="text-brand-ink hover:underline" onClick={() => setFilter("all")}>Show all</button></EmptyState>
          )}
        </>
      )}
    </>
  );
}

function BranchesPage() {
  return (
    <Page>
      <BranchesList header={(actions) => (
        <PageHeader title="Branches" description="Every piece of work runs on its own branch in its own worktree; your checkout is never touched. Merge it, open a pull request or discard it." actions={actions} />
      )} />
    </Page>
  );
}

function BranchesSection() {
  return <BranchesList />;
}

const mod: StudioModule = {
  id: MID,
  routes: [{ path: "/branches", component: BranchesPage }],
  nav: [{ to: "/branches", label: "Branches", icon: <GitBranch size={I} />, group: "work", order: 6, badge: async () => (await b.list()).counts.waiting ?? 0 }],
  runPanels: [BranchPanel],
  homeCards: [{ id: "branches-waiting", component: WaitingCard, span: 1 }],
  factorySections: [{ id: "branches", title: "Branches", component: BranchesSection }],
};

export default mod;
