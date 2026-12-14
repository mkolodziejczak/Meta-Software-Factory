// Rules: the standards every agent of this factory follows, whatever the team or workflow.
// Each is a Markdown file in rules/; modules bring some, you can change them and add your own.

import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { v } from "../../lib/v";
import { originLabel, slug, vc } from "../../lib/v_config";
import { Badge, Button, Card, Code, Dialog, EmptyState, ErrorNote, Field, IconButton, Input, Loading, PageHeader, plural, useToast } from "../../ds";
import { ConfirmDialog, FactoryFrame, IndexRow } from "../parts/config-frame";
import { MarkdownDoc } from "../parts/config-doc";

export default function Rules() {
  const { name } = useParams();
  return <FactoryFrame>{name ? <RulePage name={name} /> : <RuleIndex />}</FactoryFrame>;
}

function useFactory() {
  return useQuery({ queryKey: ["factory-overview"], queryFn: v.factory });
}

/** Module titles by id, for "from which module". */
function useTitles(): Record<string, string> {
  const q = useQuery({ queryKey: ["config-modules"], queryFn: vc.modules });
  return Object.fromEntries((q.data ?? []).map((m) => [m.id, m.title]));
}

function RuleIndex() {
  const q = useFactory();
  const [creating, setCreating] = useState(false);
  const titles = useTitles();
  const rules = q.data?.rules ?? [];
  return (
    <>
      <PageHeader title="Rules" description="The standards every agent here follows, whatever the team or the workflow. Each session is pointed at them; change them when the factory does something you do not want."
        actions={<Button variant="primary" icon={<Plus size={15} />} onClick={() => setCreating(true)}>New rule</Button>} />
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !q.data ? <Loading rows={4} /> : rules.length === 0 ? (
        <EmptyState title="No rules yet" action={<Button icon={<Plus size={14} />} onClick={() => setCreating(true)}>New rule</Button>}>Write down what every agent must do here: how code is structured, what never goes into a commit, how tests are named.</EmptyState>
      ) : (
        <>
          <p className="mb-3 text-[13px] text-ink-3">{plural(rules.length, "rule")}, {plural(rules.filter((r) => r.origin === "local").length, "added", "added")} here.</p>
          <Card padded={false} className="divide-y divide-rule">
            {rules.map((r) => (
              <IndexRow key={r.name} to={`/factory/rules/${encodeURIComponent(r.name)}`} title={r.title} meta={r.name}
                aside={<Badge tone={r.origin === "local" ? "brand" : "neutral"}>{originLabel(r.origin, titles)}</Badge>} />
            ))}
          </Card>
        </>
      )}
      <NewRuleDialog open={creating} onClose={() => setCreating(false)} taken={rules.map((r) => r.name)} />
    </>
  );
}

function NewRuleDialog({ open, onClose, taken }: { open: boolean; onClose: () => void; taken: string[] }) {
  const nav = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const [title, setTitle] = useState("");
  const file = `${slug(title).replace(/_/g, "-")}.md`;
  const clash = taken.includes(file);
  const m = useMutation({
    mutationFn: () => v.saveRule(file, `# ${title.trim()}\n\n`),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["factory-overview"] }); toast("Rule created", "pass"); onClose(); setTitle(""); nav(`/factory/rules/${encodeURIComponent(file)}?edit=1`); },
    onError: (e) => toast(`Not created: ${(e as Error).message}`, "fail"),
  });
  return (
    <Dialog open={open} onClose={onClose} title="New rule" description="Give it a title; you write the rule itself next."
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={m.isPending} disabled={!title.trim() || clash} onClick={() => m.mutate()}>Create rule</Button></>}>
      <Field label="Title" htmlFor="rule-title" error={clash ? "A rule with this file name exists already." : undefined} hint={title.trim() ? <>Saved as <Code>rules/{file}</Code></> : undefined}>
        <Input id="rule-title" autoFocus value={title} placeholder="Database migrations" onChange={(e) => setTitle(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && title.trim() && !clash) m.mutate(); }} />
      </Field>
    </Dialog>
  );
}

function RulePage({ name }: { name: string }) {
  const q = useFactory();
  const nav = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const [params] = useSearchParams();
  const [deleting, setDeleting] = useState(false);
  const titles = useTitles();
  const meta = q.data?.rules.find((r) => r.name === name);
  const del = useMutation({
    mutationFn: () => v.deleteRule(name),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["factory-overview"] }); toast("Rule deleted", "pass"); nav("/factory/rules"); },
    onError: (e) => toast(`Not deleted: ${(e as Error).message}`, "fail"),
  });
  if (q.data && !meta) return <EmptyState title="This rule does not exist" action={<Link to="/factory/rules"><Button>All rules</Button></Link>}>It may have been deleted.</EmptyState>;
  const fromModule = meta && meta.origin !== "local";
  return (
    <>
      <PageHeader back={<Link to="/factory/rules" className="hover:text-ink hover:underline">Rules</Link>} title={meta?.title ?? name}
        meta={meta && <><span>{originLabel(meta.origin, titles)}</span><span><Code>rules/{name}</Code></span></>}
        actions={<IconButton label="Delete this rule" onClick={() => setDeleting(true)}><Trash2 size={15} /></IconButton>} />
      {fromModule && <p className="mb-4 max-w-[76ch] text-[13px] text-ink-3">This rule came with a module. Your changes stay in this factory; an upgrade merges them with the module's newer version.</p>}
      <div className="max-w-[86ch]">
        <MarkdownDoc queryKey={["rule", name]} load={() => v.rule(name)} save={(c) => v.saveRule(name, c)} saveLabel="Save rule" savedToast="Rule saved"
          invalidate={[["factory-overview"]]} startEditing={params.get("edit") === "1"} />
      </div>
      <ConfirmDialog open={deleting} onClose={() => setDeleting(false)} title={`Delete ${meta?.title ?? name}?`} confirm="Delete rule" busy={del.isPending} onConfirm={() => del.mutate()}>
        Agents stop following it from their next session.{fromModule ? " It came with a module; an upgrade may bring it back." : ""}
      </ConfirmDialog>
    </>
  );
}
