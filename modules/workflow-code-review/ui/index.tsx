// Code review: a Findings tab on reviews (grouped by severity, filters, copy as Markdown), a verdict
// panel on a review's overview, and a Review section on Project to start one.

import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ClipboardCopy, FileCode2, GitPullRequest, Search, SearchCode } from "lucide-react";
import { api } from "@kernel/lib/api";
import type { RunView } from "@kernel/lib/v";
import type { StudioModule } from "@kernel/modules/types";
import {
  Badge, Button, Callout, Card, CopyButton, EmptyState, ErrorNote, Field, Input, Loading, Markdown, Section, Segmented, Select, Status,
  Tag, humanize, plural, since, useToast,
} from "@kernel/ds";
import type { Tone } from "@kernel/ds/format";

const MID = "workflow-code-review";
const PROCESS = "code_review";

type Severity = "blocker" | "major" | "minor" | "nit";
type Verdict = "approve" | "request_changes" | "comment";
const SEVERITIES: Severity[] = ["blocker", "major", "minor", "nit"];
const SEV_TONE: Record<Severity, Tone> = { blocker: "fail", major: "warn", minor: "neutral", nit: "neutral" };
const SEV_LABEL: Record<Severity, string> = { blocker: "Blocker", major: "Major", minor: "Minor", nit: "Nit" };
const SEV_HELP: Record<Severity, string> = {
  blocker: "Must change before merging",
  major: "Should change before merging",
  minor: "Worth changing",
  nit: "Optional polish",
};
const VERDICT: Record<Verdict, { label: string; tone: Tone; status: string }> = {
  approve: { label: "Approve", tone: "pass", status: "passed" },
  request_changes: { label: "Request changes", tone: "fail", status: "failed" },
  comment: { label: "Comment", tone: "warn", status: "paused" },
};

interface Finding { id: string; severity: Severity; lens: string; file: string; line: number | null; title: string; explanation: string; suggestion: string }
interface Findings {
  run_id: string; process_id: string | null; status: string | null; is_review: boolean; exists: boolean; error?: string;
  target?: string; verdict?: Verdict | null; summary?: string; findings: Finding[]; counts: Record<Severity, number>; lenses?: string[];
}
interface Review { run_id: string; title: string; status: string; created_at: string | null; finished_at: string | null; verdict: Verdict | null; counts: Record<Severity, number> | null; target?: string }
interface Pull { number: number; title: string; headRefName: string; baseRefName: string; author?: { login?: string }; updatedAt: string; url: string; isDraft?: boolean }
interface Refs { repos: { workspace: string; repo: string; current: string; branches: string[] }[] }
interface Pulls { gh: boolean; workspaces: { id: string; path: string; pulls: Pull[]; error?: string }[] }

const live = (s: string | null | undefined) => s === "running" || s === "pending" || s === "paused" || s === "waiting_rate_limit";
const where = (f: Finding) => (f.file ? `${f.file}${f.line ? `:${f.line}` : ""}` : "");

function useFindings(runId: string, status: string | null | undefined) {
  return useQuery({
    queryKey: [MID, "findings", runId],
    queryFn: () => api.module<Findings>(MID, `/runs/${encodeURIComponent(runId)}/findings`),
    refetchInterval: live(status) ? 5000 : false,
  });
}

function newReviewLink(task: string): string {
  // The team is named too: New work picks a workflow's team only once both lists have loaded.
  const p = new URLSearchParams({ workflow: PROCESS, team: "review_team" });
  if (task) p.set("task", task);
  return `/work/new?${p}`;
}

// ---------------------------------------------------------------------------
// Findings tab
// ---------------------------------------------------------------------------

function CopyMarkdown({ runId }: { runId: string }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const copy = async () => {
    setBusy(true);
    try {
      const r = await api.module<{ markdown: string }>(MID, `/runs/${encodeURIComponent(runId)}/findings?format=markdown`);
      await navigator.clipboard.writeText(r.markdown);
      toast("Copied the review as Markdown", "pass");
    } catch (e) {
      toast(`Could not copy: ${(e as Error).message}`, "fail");
    } finally {
      setBusy(false);
    }
  };
  return <Button icon={<ClipboardCopy size={14} />} busy={busy} onClick={copy}>Copy as Markdown</Button>;
}

function FindingsTab({ runId, run }: { runId: string; run: RunView }) {
  const q = useFindings(runId, run.item.status);
  const [sev, setSev] = useState<"all" | Severity>("all");
  const [lens, setLens] = useState("");
  const [text, setText] = useState("");
  const d = q.data;
  const shown = useMemo(() => {
    const t = text.trim().toLowerCase();
    return (d?.findings ?? []).filter((f) => (sev === "all" || f.severity === sev) && (!lens || f.lens === lens)
      && (!t || `${f.title} ${f.file} ${f.explanation} ${f.suggestion}`.toLowerCase().includes(t)));
  }, [d, sev, lens, text]);

  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!d) return <Loading rows={4} />;
  if (!d.exists) {
    if (!d.is_review) {
      return (
        <EmptyState icon={<SearchCode size={20} />} title="Findings come from code reviews"
          action={<Link to={newReviewLink("")}><Button>Start a code review</Button></Link>}>
          This work is not a code review. A review of a pull request, a branch or your uncommitted changes lists what it found here, by severity.
        </EmptyState>
      );
    }
    return live(run.item.status)
      ? <EmptyState title="The review is still going">The findings appear here once the lead has proven and ranked them.</EmptyState>
      : <EmptyState title="This review wrote no findings">It ended before the findings were written. See the report and the steps for what happened; Resume picks up from where it stopped.</EmptyState>;
  }
  if (d.error) return <Callout tone="fail" title="The findings could not be read">{d.error}</Callout>;

  const total = d.findings.length;
  const lenses = d.lenses ?? [];
  return (
    <div className="max-w-[1100px]">
      <div className="mb-6 flex flex-wrap items-start gap-x-10 gap-y-4">
        <div className="min-w-0 flex-1">
          {d.verdict && (
            <div className="mb-2 flex items-center gap-2">
              <Status status={VERDICT[d.verdict].status} label={`Verdict: ${VERDICT[d.verdict].label}`} />
              {d.target && <span className="text-[12.5px] text-ink-3">{d.target}</span>}
            </div>
          )}
          {d.summary && <div className="max-w-[76ch] text-[13.5px] text-ink-2"><Markdown text={d.summary} /></div>}
        </div>
        <CopyMarkdown runId={runId} />
      </div>

      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {SEVERITIES.map((s) => (
          <button key={s} onClick={() => setSev(sev === s ? "all" : s)} aria-pressed={sev === s}
            className={`rounded-[var(--radius-md)] border bg-surface px-4 py-3 text-left transition-colors hover:border-rule-strong ${sev === s ? "border-brand" : "border-rule"}`}>
            <div className="text-[12px] text-ink-3">{SEV_LABEL[s]}</div>
            <div className={`mt-0.5 text-[22px] font-[650] tabular-nums ${d.counts[s] && (s === "blocker" || s === "major") ? (s === "blocker" ? "text-fail" : "text-warn") : "text-ink"}`}>{d.counts[s]}</div>
            <div className="text-[12px] text-ink-3">{SEV_HELP[s]}</div>
          </button>
        ))}
      </div>

      {total === 0 ? (
        <EmptyState title="No findings">The reviewers found nothing to change. The report says what they checked.</EmptyState>
      ) : (
        <>
          <div className="mb-5 flex flex-wrap items-center gap-3">
            <Segmented size="sm" value={sev} onChange={setSev}
              items={[{ id: "all", label: `All (${total})` }, ...SEVERITIES.filter((s) => d.counts[s]).map((s) => ({ id: s, label: `${SEV_LABEL[s]} (${d.counts[s]})` }))]} />
            {lenses.length > 1 && (
              <Select aria-label="Lens" className="!h-8 !w-auto text-[12.5px]" value={lens} onChange={(e) => setLens(e.target.value)}>
                <option value="">Every lens</option>
                {lenses.map((l) => <option key={l} value={l}>{humanize(l)}</option>)}
              </Select>
            )}
            <div className="relative">
              <Search size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" />
              <Input aria-label="Search the findings" className="!h-8 w-60 pl-8 text-[12.5px]" placeholder="Search title, file or text" value={text} onChange={(e) => setText(e.target.value)} />
            </div>
            {(sev !== "all" || lens || text) && <span className="text-[12.5px] text-ink-3">{plural(shown.length, "finding")} shown</span>}
          </div>
          {SEVERITIES.map((s) => {
            const group = shown.filter((f) => f.severity === s);
            if (!group.length) return null;
            return (
              <Section key={s} title={`${SEV_LABEL[s]} (${group.length})`} description={SEV_HELP[s]}>
                <div className="space-y-3">{group.map((f) => <FindingCard key={f.id} f={f} />)}</div>
              </Section>
            );
          })}
          {!shown.length && <p className="text-[13px] text-ink-3">No finding matches these filters.</p>}
        </>
      )}
    </div>
  );
}

function FindingCard({ f }: { f: Finding }) {
  const loc = where(f);
  return (
    <Card padded={false} className={f.severity === "blocker" ? "border-l-[3px] border-l-fail" : f.severity === "major" ? "border-l-[3px] border-l-warn" : undefined}>
      <div className="px-5 py-4">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={SEV_TONE[f.severity]}>{SEV_LABEL[f.severity]}</Badge>
          <Tag>{humanize(f.lens)}</Tag>
          <span className="text-[12px] text-ink-3">{f.id}</span>
        </div>
        <h3 className="mt-2 text-[14.5px] font-[650] text-ink">{f.title}</h3>
        {loc && (
          <div className="mt-1 flex items-center gap-1 text-[12.5px] text-ink-2">
            <FileCode2 size={13} className="shrink-0 text-ink-3" />
            <span className="min-w-0 break-all font-mono">{loc}</span>
            <CopyButton text={loc} label="Copy file and line" />
          </div>
        )}
        {f.explanation && <div className="mt-2 max-w-[76ch] text-[13.5px] text-ink-2"><Markdown text={f.explanation} /></div>}
        {f.suggestion && (
          <div className="mt-3 max-w-[76ch] rounded-[var(--radius-sm)] bg-sunk px-3.5 py-2.5">
            <div className="text-[12px] font-medium text-ink-3">Suggestion</div>
            <div className="mt-0.5 text-[13px] text-ink"><Markdown text={f.suggestion} /></div>
          </div>
        )}
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// The verdict beside a review's overview
// ---------------------------------------------------------------------------

function VerdictPanel({ runId, run }: { runId: string; run: RunView }) {
  const isReview = run.item.process_id === PROCESS;
  const q = useQuery({
    queryKey: [MID, "findings", runId],
    queryFn: () => api.module<Findings>(MID, `/runs/${encodeURIComponent(runId)}/findings`),
    enabled: isReview,
    refetchInterval: live(run.item.status) ? 5000 : false,
  });
  if (!isReview || !q.data?.exists || q.data.error) return null;
  const d = q.data;
  return (
    <Section title="Review" actions={<Link to="?tab=m:findings" className="text-[13px] text-brand-ink hover:underline">See the findings</Link>}>
      <Card className="space-y-3">
        {d.verdict ? <Status status={VERDICT[d.verdict].status} label={VERDICT[d.verdict].label} /> : <span className="text-[13px] text-ink-3">No verdict yet</span>}
        <div className="grid grid-cols-4 gap-2">
          {SEVERITIES.map((s) => (
            <div key={s}>
              <div className="text-[11.5px] text-ink-3">{SEV_LABEL[s]}</div>
              <div className={`text-[17px] font-[650] tabular-nums ${s === "blocker" && d.counts[s] ? "text-fail" : s === "major" && d.counts[s] ? "text-warn" : "text-ink"}`}>{d.counts[s]}</div>
            </div>
          ))}
        </div>
        {d.target && <div className="text-[12.5px] text-ink-3">{d.target}</div>}
      </Card>
    </Section>
  );
}

// ---------------------------------------------------------------------------
// Project: start a review
// ---------------------------------------------------------------------------

type Kind = "pr" | "branch" | "tree";

/** The task New work is opened with; the review's setup step reads the target from it. */
function taskFor(kind: Kind, value: string): string {
  const v = value.trim();
  if (kind === "tree") return "Review my uncommitted changes (the working tree).";
  if (kind === "pr") {
    const n = v.match(/^#?(\d+)$/)?.[1];
    return `Review pull request ${n ? `#${n}` : v}.`;
  }
  return `Review the branch ${v} against its base branch.`;
}

function ReviewSection() {
  const nav = useNavigate();
  const [kind, setKind] = useState<Kind>("pr");
  const [value, setValue] = useState("");
  const [tried, setTried] = useState(false);
  const reviews = useQuery({ queryKey: [MID, "reviews"], queryFn: () => api.module<{ items: Review[] }>(MID, "/reviews?limit=5"), refetchInterval: 15000 });
  const pulls = useQuery({ queryKey: [MID, "pulls"], queryFn: () => api.module<Pulls>(MID, "/pulls"), staleTime: 60000, retry: false });
  const refs = useQuery({ queryKey: [MID, "refs"], queryFn: () => api.module<Refs>(MID, "/refs"), staleTime: 30000, enabled: kind === "branch" });
  const branchNames = [...new Set((refs.data?.repos ?? []).flatMap((r) => r.branches.filter((b) => b !== r.current)))];
  const needsValue = kind !== "tree";
  const start = (k: Kind = kind, v: string = value) => {
    setTried(true);
    if (k !== "tree" && !v.trim()) { document.getElementById("cr-target")?.focus(); return; }
    nav(newReviewLink(taskFor(k, v)));
  };
  const open = (pulls.data?.workspaces ?? []).flatMap((w) => w.pulls.map((p) => ({ ...p, ws: w.id })));
  const many = (pulls.data?.workspaces.length ?? 0) > 1;
  return (
    <div className="space-y-6">
      <Card className="max-w-[76ch]">
        <p className="mb-4 text-[13px] text-ink-2">Five reviewers look at the diff through their own lens; the lead proves and ranks what they find. Nothing in your repositories is changed and nothing is posted to GitHub.</p>
        <form onSubmit={(e) => { e.preventDefault(); start(); }}>
          <div className="mb-4">
            <Segmented value={kind} onChange={(k) => { setKind(k); setTried(false); }}
              items={[{ id: "pr", label: "A pull request" }, { id: "branch", label: "A branch" }, { id: "tree", label: "My uncommitted changes" }]} />
          </div>
          {needsValue && (
            <Field label={kind === "pr" ? "Pull request" : "Branch"} htmlFor="cr-target"
              hint={kind === "pr" ? "Its number (42) or its URL." : "Compared with its base branch (usually the default branch)."}
              error={tried && !value.trim() ? (kind === "pr" ? "Say which pull request." : "Say which branch.") : undefined}>
              <Input id="cr-target" mono value={value} onChange={(e) => setValue(e.target.value)} placeholder={kind === "pr" ? "42" : branchNames[0] ?? "feature/new-checkout"}
                list={kind === "branch" ? "cr-branches" : undefined} autoComplete="off" />
              {kind === "branch" && <datalist id="cr-branches">{branchNames.map((n) => <option key={n} value={n} />)}</datalist>}
            </Field>
          )}
          <Button type="submit" icon={<SearchCode size={14} />}>Start a review</Button>
        </form>
      </Card>

      {pulls.data?.gh && (open.length > 0 || pulls.data.workspaces.some((w) => w.error)) && (
        <div>
          <h3 className="mb-2 text-[13.5px] font-medium text-ink">Open pull requests</h3>
          <Card padded={false} className="max-w-[76ch] divide-y divide-rule">
            {open.slice(0, 8).map((p) => (
              <div key={`${p.ws}-${p.number}`} className="flex items-center gap-3 px-4 py-2.5">
                <GitPullRequest size={15} className="shrink-0 text-ink-3" />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[13.5px] text-ink">
                    <a href={p.url} target="_blank" rel="noreferrer" className="hover:underline">#{p.number} {p.title}</a>
                    {p.isDraft && <span className="ml-2 text-[12px] text-ink-3">draft</span>}
                  </div>
                  <div className="truncate text-[12px] text-ink-3">{p.headRefName} into {p.baseRefName}{p.author?.login ? `, by ${p.author.login}` : ""}, updated {since(p.updatedAt)}{many ? `, ${p.ws}` : ""}</div>
                </div>
                <Button size="sm" onClick={() => start("pr", p.url)}>Review</Button>
              </div>
            ))}
            {pulls.data.workspaces.filter((w) => w.error).map((w) => (
              <div key={w.id} className="px-4 py-2.5 text-[12.5px] text-ink-3">{many ? `${w.id}: ` : ""}Pull requests could not be listed: {w.error}</div>
            ))}
          </Card>
        </div>
      )}

      {pulls.data && !pulls.data.gh && (
        <p className="-mt-3 max-w-[76ch] text-[12.5px] text-ink-3">Install the GitHub CLI (<code className="font-mono">gh</code>) and sign in with <code className="font-mono">gh auth login</code> to see open pull requests here and to review them by number.</p>
      )}

      {reviews.data && reviews.data.items.length > 0 && (
        <div>
          <h3 className="mb-2 text-[13.5px] font-medium text-ink">Recent reviews</h3>
          <Card padded={false} className="max-w-[76ch] divide-y divide-rule">
            {reviews.data.items.map((r) => (
              <Link key={r.run_id} to={`/work/${r.run_id}${r.counts ? "?tab=m:findings" : ""}`} className="flex items-center gap-3 px-4 py-2.5 hover:bg-hover">
                {r.verdict ? <Status status={VERDICT[r.verdict].status} label="" /> : <Status status={r.status} label="" />}
                <span className="min-w-0 flex-1 truncate text-[13.5px] text-ink">{r.title}</span>
                <span className="shrink-0 text-[12px] text-ink-3">
                  {r.verdict ? VERDICT[r.verdict].label : live(r.status) ? "In progress" : humanize(r.status)}
                  {r.counts ? `, ${plural(r.counts.blocker, "blocker")}, ${plural(r.counts.major, "major")}` : ""}
                </span>
                <span className="w-20 shrink-0 text-right text-[12px] text-ink-3">{since(r.finished_at ?? r.created_at)}</span>
              </Link>
            ))}
          </Card>
        </div>
      )}
      {reviews.isError && <ErrorNote error={reviews.error} retry={() => reviews.refetch()} />}
    </div>
  );
}

const mod: StudioModule = {
  id: MID,
  runTabs: [{ id: "findings", label: "Findings", component: FindingsTab, when: (run) => run.item.process_id === "code_review" || run.item.workflow === "code_review" }],
  runPanels: [VerdictPanel],
  projectSections: [{ id: "code-review", title: "Review", component: ReviewSection }],
};

export default mod;
