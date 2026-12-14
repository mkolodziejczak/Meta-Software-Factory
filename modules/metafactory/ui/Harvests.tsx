// Harvest branches: improvements brought back from factories, each on its own catalog branch in
// its own folder (.msf/harvest). Review, test, then merge or discard.

import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GitBranch } from "lucide-react";
import {
  Badge, Button, Callout, Card, ChangeCount, DiffView, Dialog, EmptyState, ErrorNote, Loading, Page, PageHeader, Section,
  plural, since, useToast,
} from "@kernel/ds";
import { mf, type HarvestBranch } from "./mf";
import { JobView, Path } from "./common";

export default function Harvests() {
  const q = useQuery({ queryKey: ["mf-harvests"], queryFn: mf.harvests, refetchInterval: 15000 });
  if (q.isError) return <Page><ErrorNote error={q.error} retry={() => q.refetch()} /></Page>;
  const d = q.data;
  return (
    <Page wide>
      <PageHeader title="Harvest" description={`Improvements brought back from factories, each on its own branch in its own folder under .msf/harvest. Your checkout${d ? ` (${d.base})` : ""} is untouched until you merge one.`} />
      {!d ? <Loading rows={3} /> : d.harvests.length ? (
        <div className="max-w-[1080px] space-y-6">{d.harvests.map((h) => <BranchCard key={h.branch} h={h} base={d.base} />)}</div>
      ) : (
        <EmptyState icon={<GitBranch size={20} />} title="No harvest branches" action={<Link to="/meta/factories"><Button>Open factories</Button></Link>}>
          When a factory changes its workflows, rules, checks or code, open it, choose Harvest, and apply the changes to a catalog branch. The branch shows up here to test and merge.
        </EmptyState>
      )}
    </Page>
  );
}

function testsLine(h: HarvestBranch) {
  const t = h.tests;
  if (!t) return <Badge>Not tested</Badge>;
  if (!t.current) return <Badge tone="warn" title={t.summary}>Tested an older commit</Badge>;
  return t.passed ? <Badge tone="pass" title={t.summary}>Tests passed {since(t.at)}</Badge> : <Badge tone="fail" title={t.summary}>Tests failed {since(t.at)}</Badge>;
}

function BranchCard({ h, base }: { h: HarvestBranch; base: string }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [showDiff, setShowDiff] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<"merge" | "discard" | null>(null);
  const diff = useQuery({ queryKey: ["mf-harvest-diff", h.branch, h.head], queryFn: () => mf.harvestDiff(h.branch), enabled: showDiff });
  const refresh = () => qc.invalidateQueries({ queryKey: ["mf-harvests"] });
  const test = useMutation({ mutationFn: () => mf.harvestTest(h.branch), onSuccess: (j) => setJobId(j.id), onError: (e) => toast(String((e as Error).message), "fail") });
  const merge = useMutation({
    mutationFn: () => mf.harvestMerge(h.branch),
    onSuccess: (r) => { toast(`Merged into ${r.into}`, "pass"); setConfirm(null); refresh(); },
    onError: (e) => { toast(String((e as Error).message), "fail"); setConfirm(null); },
  });
  const discard = useMutation({
    mutationFn: () => mf.harvestDiscard(h.branch),
    onSuccess: () => { toast("Discarded", "pass"); setConfirm(null); refresh(); },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  const adds = h.files.reduce((n, f) => n + f.additions, 0);
  const dels = h.files.reduce((n, f) => n + f.deletions, 0);
  const first = h.commits[h.commits.length - 1];
  return (
    <Card padded={false}>
      <div className="px-5 py-4">
        <div className="flex flex-wrap items-center gap-3">
          <GitBranch size={16} className="text-ink-3" />
          <span className="font-mono text-[13.5px] font-medium text-ink">{h.branch}</span>
          {testsLine(h)}
          <span className="flex-1" />
          <span className="text-[12.5px] text-ink-3">{plural(h.files.length, "file")}</span>
          <ChangeCount additions={adds} deletions={dels} />
        </div>
        <div className="mt-1.5 text-[12.5px] text-ink-2">
          {h.source ? <>From <Path>{h.source}</Path></> : "From a factory"}{first ? `, ${since(first.at)}` : ""}. Folder <Path>{h.path}</Path>{!h.exists && <span className="ml-1 text-fail">(missing)</span>}
        </div>
        {h.commits.length > 0 && (
          <ul className="mt-3 space-y-1">
            {h.commits.map((c) => (
              <li key={c.sha} className="text-[12.5px]">
                <span className="font-mono text-ink-3">{c.sha}</span> <span className="text-ink">{c.subject}</span>
              </li>
            ))}
          </ul>
        )}
        {!h.commits.length && <div className="mt-3 text-[12.5px] text-ink-3">No commits beyond {base}: it is already merged or empty. Discard it.</div>}
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <Button size="sm" busy={test.isPending} onClick={() => test.mutate()}>Run catalog tests</Button>
          <Button size="sm" variant="primary" disabled={!h.mergeable || !h.commits.length} onClick={() => setConfirm("merge")} title={h.mergeable ? undefined : "Run the catalog tests first; merging is possible once they pass on the latest commit"}>Merge into {base}</Button>
          <Button size="sm" variant="ghost" onClick={() => setShowDiff(!showDiff)}>{showDiff ? "Hide changes" : "Show changes"}</Button>
          <span className="flex-1" />
          <Button size="sm" variant="danger" onClick={() => setConfirm("discard")}>Discard</Button>
        </div>
      </div>
      {jobId && (
        <div className="border-t border-rule px-5 py-4">
          <JobView<{ passed: boolean; summary: string }> key={jobId} id={jobId} onDone={(j) => { refresh(); toast(j.result?.passed ? "Catalog tests passed" : "Catalog tests failed", j.result?.passed ? "pass" : "fail"); }}>
            {(r) => <Callout tone={r.passed ? "pass" : "fail"} title={r.passed ? "The catalog tests pass on this branch" : "The catalog tests fail on this branch"}>{r.summary}</Callout>}
          </JobView>
        </div>
      )}
      {showDiff && (
        <div className="border-t border-rule px-5 py-4">
          {diff.isError ? <ErrorNote error={diff.error} /> : !diff.data ? <Loading rows={2} /> : <DiffView files={h.files} diff={diff.data.diff} defaultOpen={4} />}
        </div>
      )}
      <Dialog open={confirm === "merge"} onClose={() => setConfirm(null)} title={`Merge ${h.branch} into ${base}?`}
        description="The change becomes part of the catalog: factories see it as an upgrade. Your checkout must have no uncommitted changes."
        footer={<><Button variant="ghost" onClick={() => setConfirm(null)}>Cancel</Button><Button variant="primary" busy={merge.isPending} onClick={() => merge.mutate()}>Merge</Button></>}>
        <p className="text-[13px] text-ink-2">{plural(h.files.length, "file")} change: {h.files.map((f) => f.path).join(", ")}.</p>
      </Dialog>
      <Dialog open={confirm === "discard"} onClose={() => setConfirm(null)} title={`Discard ${h.branch}?`}
        description="Removes its folder and deletes the branch. This cannot be undone; the factory keeps its own copy of the change."
        footer={<><Button variant="ghost" onClick={() => setConfirm(null)}>Cancel</Button><Button variant="danger" busy={discard.isPending} onClick={() => discard.mutate()}>Discard branch</Button></>}>
        <p className="text-[13px] text-ink-2">Folder <Path>{h.path}</Path></p>
      </Dialog>
    </Card>
  );
}
