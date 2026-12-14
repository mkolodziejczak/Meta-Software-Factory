// The kernel every factory runs on: its version and content hash, where it came from, what
// changed lately, which factories run which version, and its tests.

import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Badge, Button, Callout, Card, ErrorNote, Loading, Markdown, Page, PageHeader, Section, Stat, plural, since, useToast } from "@kernel/ds";
import { mf } from "./mf";
import { JobView, Path, ShortHash } from "./common";

export default function Kernel() {
  const q = useQuery({ queryKey: ["mf-kernel"], queryFn: mf.kernel });
  const toast = useToast();
  const [jobId, setJobId] = useState<string | null>(null);
  const jobs = useQuery({ queryKey: ["mf-jobs", "kernel"], queryFn: () => mf.jobs("kernel") });
  const shown = jobId ?? jobs.data?.[0]?.id ?? null;
  const test = useMutation({ mutationFn: mf.kernelTest, onSuccess: (j) => setJobId(j.id), onError: (e) => toast(String((e as Error).message), "fail") });
  if (q.isError) return <Page><ErrorNote error={q.error} retry={() => q.refetch()} /></Page>;
  const k = q.data;
  const current = k?.by_version.find((g) => g.current);
  const older = (k?.by_version ?? []).filter((g) => !g.current).reduce((n, g) => n + g.factories.length, 0);
  return (
    <Page wide>
      <PageHeader title="Kernel" description="The engine and app every factory and this metafactory run on. A kernel change reaches a factory when it is upgraded."
        actions={<Button variant="primary" busy={test.isPending} onClick={() => test.mutate()}>Run kernel tests</Button>} />
      {!k ? <Loading rows={4} /> : (
        <div className="grid grid-cols-1 gap-x-10 xl:grid-cols-[minmax(0,1fr)_380px]">
          <div className="min-w-0">
            <Card className="mb-9 grid grid-cols-2 gap-6 md:grid-cols-4">
              <Stat label="Version" value={k.version} />
              <Stat label="Content hash" value={<span className="font-mono text-[20px]">{k.hash.slice(0, 8)}</span>} sub="of every kernel file" />
              <Stat label="On this kernel" value={current?.factories.length ?? 0} sub="factories" />
              <Stat label="On an older kernel" value={older} sub={older ? "can be upgraded" : "none"} />
            </Card>
            {k.uncommitted.length > 0 && (
              <div className="mb-7"><Callout tone="warn" title={`${plural(k.uncommitted.length, "kernel file")} changed but not committed`}>
                {k.uncommitted.slice(0, 8).join(", ")}{k.uncommitted.length > 8 ? " …" : ""}. Factories generated or upgraded now get these changes.
              </Callout></div>
            )}
            {shown && (
              <Section title="Kernel tests">
                <JobView<{ passed: boolean; summary: string }> key={shown} id={shown} onDone={(j) => { if (jobId) toast(j.result?.passed ? "Kernel tests passed" : "Kernel tests failed", j.result?.passed ? "pass" : "fail"); }}>
                  {(r) => <Callout tone={r.passed ? "pass" : "fail"} title={r.passed ? "The kernel tests pass" : "Some kernel tests fail"}>{r.summary}</Callout>}
                </JobView>
              </Section>
            )}
            <Section title="Recent kernel changes" description="Commits touching kernel/ in this repository.">
              {k.changes.length ? (
                <Card padded={false} className="divide-y divide-rule">
                  {k.changes.map((c) => (
                    <div key={c.sha} className="flex items-baseline gap-3 px-4 py-2.5 text-[13px]">
                      <span className="shrink-0 font-mono text-[12px] text-ink-3">{c.sha}</span>
                      <span className="min-w-0 flex-1 text-ink">{c.subject}</span>
                      <span className="shrink-0 text-[12px] text-ink-3">{since(c.at)}</span>
                    </div>
                  ))}
                </Card>
              ) : <div className="text-[13px] text-ink-3">No commits touch the kernel yet.</div>}
            </Section>
            {k.upstream && (
              <Section title="Where it came from">
                <Card><Markdown text={k.upstream} className="max-w-[76ch] text-[13.5px]" /></Card>
              </Section>
            )}
          </div>
          <div className="min-w-0">
            <Section title="Factories by kernel">
              <div className="space-y-4">
                {k.by_version.map((g) => (
                  <Card key={g.hash} padded={false}>
                    <div className="flex items-center gap-2 border-b border-rule px-4 py-2.5">
                      <span className="text-[13.5px] font-medium text-ink">{g.version}</span>
                      <ShortHash hash={g.hash} />
                      <span className="flex-1" />
                      {g.current ? <Badge tone="pass">Current</Badge> : <Badge tone="warn">Older</Badge>}
                    </div>
                    <div className="divide-y divide-rule">
                      {g.factories.map((f) => (
                        <Link key={f.key} to={`/meta/factories/${f.key}`} className="block px-4 py-2 text-[13px] text-ink hover:bg-hover">{f.name}{f.kind === "metafactory" && <span className="ml-2 text-[12px] text-ink-3">this app</span>}</Link>
                      ))}
                    </div>
                  </Card>
                ))}
                {!k.by_version.length && <div className="text-[13px] text-ink-3">No factories yet.</div>}
              </div>
            </Section>
            <Section title="Location"><Path>{k.path}</Path></Section>
          </div>
        </div>
      )}
    </Page>
  );
}
