// Privacy: the factory must never reach the project's repositories, not even as a .gitignore line.
// Per repository: is the factory excluded locally, is anything of it tracked or visible, is the
// pre-commit hook there; and the two fixes.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, CircleDashed, XCircle } from "lucide-react";
import { v, type PrivacyData } from "../../lib/v";
import { Button, Callout, Card, Code, ErrorNote, Loading, PageHeader, Section, plural, useToast } from "../../ds";
import { FactoryFrame } from "../parts/config-frame";

export default function Privacy() {
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ["privacy"], queryFn: v.privacy });
  const fix = useMutation({
    mutationFn: (hook: boolean) => v.fixPrivacy(hook),
    onSuccess: (d, hook) => {
      qc.setQueryData(["privacy"], d);
      const skipped = Object.values((d as PrivacyData & { hooks?: Record<string, string> }).hooks ?? {}).filter((x) => String(x).startsWith("skipped"));
      toast(hook ? (skipped.length ? "Hook not installed where a hook of your own exists" : "Pre-commit hook installed") : "Exclusions fixed", skipped.length ? "neutral" : "pass");
    },
    onError: (e) => toast(`Did not work: ${(e as Error).message}`, "fail"),
  });
  const d = q.data;
  const needHook = d?.repos.some((r) => r.hook !== "factory");
  const needExclude = d?.repos.some((r) => !r.excluded || r.visible.length > 0);
  return (
    <FactoryFrame>
      <PageHeader title="Privacy" description="This factory is yours, not the project's. Nothing of it may reach the project's repositories: not its folder, not the files it renders for your CLI, not even a .gitignore line that hints at it."
        actions={d && needExclude ? <Button variant="primary" busy={fix.isPending && fix.variables === false} onClick={() => fix.mutate(false)}>Fix exclusions</Button> : undefined} />
      <p className="-mt-3 mb-7 max-w-[76ch] text-[13.5px] text-ink-2">
        So the factory lists itself in each repository's <Code>.git/info/exclude</Code>, which stays on this machine and is never committed. A pre-commit hook is the second line: it refuses any commit that contains a factory file.
      </p>
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !d ? <Loading rows={3} /> : (
        <>
          <div className="mb-7">
            {d.repos.length === 0 ? <Callout title="No git repository found">The workspaces are not git repositories yet; there is nothing to protect.</Callout>
              : d.ok ? <Callout tone="pass" title="Private">{d.repos.length === 1 ? "The repository does" : `All ${d.repos.length} repositories do`} not see the factory.</Callout>
                : <Callout tone="fail" title="The factory can be seen">Fix it before the next commit. {needExclude ? "“Fix exclusions” lists the factory where it is missing." : ""}</Callout>}
          </div>
          {d.repos.map((r) => (
            <Section key={r.repo} title={<span className="font-mono text-[13px] font-medium">{r.repo}</span>}>
              <Card padded={false} className="divide-y divide-rule">
                <Row ok={r.excluded} title="Excluded from git" detail={r.excluded ? "Listed in .git/info/exclude." : "Not listed in .git/info/exclude: git status shows the factory."} />
                <Row ok={r.tracked.length === 0} title="Nothing tracked" detail={r.tracked.length ? `${plural(r.tracked.length, "factory file")} committed already: remove ${r.tracked.length === 1 ? "it" : "them"} from the history by hand.` : "No factory file has been committed."} files={r.tracked} />
                <Row ok={r.visible.length === 0} title="Nothing visible" detail={r.visible.length ? `${plural(r.visible.length, "factory file")} would be picked up by git add.` : "git status shows no factory file."} files={r.visible} />
                <Row ok={r.hook === "factory"} warn={r.hook === "other"} optional={r.hook === "none"} title="Pre-commit hook"
                  detail={r.hook === "factory" ? "Installed: commits with a factory file are refused." : r.hook === "other" ? "The repository has a hook of its own. Add the factory's check to it by hand (see factory doctor)." : "Not installed. Optional, but it catches mistakes before they leave this machine."} />
              </Card>
            </Section>
          ))}
          {needHook && (
            <div className="flex items-center gap-3">
              <Button busy={fix.isPending && fix.variables === true} onClick={() => fix.mutate(true)}>Install the pre-commit hook</Button>
              <span className="text-[12.5px] text-ink-3">Also fixes the exclusions. A repository that has its own hook keeps it.</span>
            </div>
          )}
          <p className="mt-6 text-[12.5px] text-ink-3">The same checks from a terminal: <Code>uv run factory doctor</Code>, with <Code>--fix</Code> and <Code>--install-hook</Code>.</p>
        </>
      )}
    </FactoryFrame>
  );
}

function Row({ ok, warn, optional, title, detail, files }: { ok: boolean; warn?: boolean; optional?: boolean; title: string; detail: string; files?: string[] }) {
  return (
    <div className="flex items-start gap-3 px-5 py-3">
      {ok ? <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-pass" aria-label="OK" /> : optional ? <CircleDashed size={16} className="mt-0.5 shrink-0 text-ink-3" aria-label="Not set up" /> : <XCircle size={16} className={warn ? "mt-0.5 shrink-0 text-warn" : "mt-0.5 shrink-0 text-fail"} aria-label="Needs attention" />}
      <div className="min-w-0 flex-1">
        <div className="text-[14px] font-medium text-ink">{title}</div>
        <div className="text-[13px] text-ink-2">{detail}</div>
        {files && files.length > 0 && <ul className="mt-1.5 font-mono text-[12px] text-ink-2">{files.slice(0, 12).map((f) => <li key={f} className="truncate">{f}</li>)}{files.length > 12 && <li>and {files.length - 12} more</li>}</ul>}
      </div>
    </div>
  );
}
