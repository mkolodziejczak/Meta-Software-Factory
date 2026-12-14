// Presets: named starting points for new factories (versioned in metafactory/presets/), and the
// profiles people saved on this machine.

import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import { Button, Callout, Card, Dialog, EmptyState, ErrorNote, IconButton, Loading, Page, PageHeader, Section, humanize, plural, since, useToast } from "@kernel/ds";
import { mf, type PresetItem } from "./mf";

export default function Presets() {
  const q = useQuery({ queryKey: ["mf-presets"], queryFn: mf.presets });
  if (q.isError) return <Page><ErrorNote error={q.error} retry={() => q.refetch()} /></Page>;
  const items = q.data;
  const presets = items?.filter((p) => p.source === "preset") ?? [];
  const saved = items?.filter((p) => p.source === "saved") ?? [];
  return (
    <Page wide>
      <PageHeader title="Presets" description="Starting points for a new factory: the ways of working, checks and integrations that suit a kind of project. Pick one, then adjust it to the project." />
      {!items ? <Loading rows={4} /> : (
        <>
          <Section title="Presets" description="Part of the metafactory; each one generates cleanly.">
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 2xl:grid-cols-3">{presets.map((p) => <PresetCard key={p.id} p={p} />)}</div>
          </Section>
          <Section title="Saved profiles" description="Saved from New factory on this machine (in .msf/profiles).">
            {saved.length ? <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 2xl:grid-cols-3">{saved.map((p) => <PresetCard key={p.id} p={p} />)}</div>
              : <EmptyState title="Nothing saved yet">In New factory, “Save as preset” keeps your choices here for the next project.</EmptyState>}
          </Section>
        </>
      )}
    </Page>
  );
}

function PresetCard({ p }: { p: PresetItem }) {
  const nav = useNavigate();
  const [confirm, setConfirm] = useState(false);
  const toast = useToast();
  const qc = useQueryClient();
  const del = useMutation({
    mutationFn: () => mf.deleteProfile(p.id),
    onSuccess: () => { toast("Deleted", "pass"); qc.invalidateQueries({ queryKey: ["mf-presets"] }); setConfirm(false); },
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  const s = p.summary;
  const ws = s.workspaces ?? [];
  return (
    <Card className="flex flex-col">
      <div className="flex items-start gap-2">
        <h3 className="min-w-0 flex-1 text-[15px] font-[650] text-ink">{p.title}</h3>
        {p.source === "saved" && <IconButton label={`Delete ${p.title}`} onClick={() => setConfirm(true)}><Trash2 size={15} /></IconButton>}
      </div>
      {p.description && <p className="mt-1 text-[13px] text-ink-2">{p.description}</p>}
      {!s.ok ? <div className="mt-3"><Callout tone="fail" title="It does not resolve with the current catalog">{s.error}</Callout></div> : (
        <dl className="mt-3 grid grid-cols-[96px_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-[12.5px]">
          <dt className="text-ink-3">Project</dt>
          <dd className="text-ink">{humanize(s.situation)}; {ws.map((w) => [humanize(w.shape || "any"), ...w.stack.map(humanize)].join(" ")).join(" + ") || "no workspace"}</dd>
          <dt className="text-ink-3">Workflows</dt><dd className="text-ink">{s.workflows?.join(", ") || "none"}</dd>
          <dt className="text-ink-3">Checks</dt><dd className="text-ink">{s.checks?.join(", ") || "none"}</dd>
          {(s.integrations?.length ?? 0) > 0 && <><dt className="text-ink-3">Integrations</dt><dd className="text-ink">{s.integrations!.join(", ")}</dd></>}
          {(p.profile.approvals?.length ?? 0) > 0 && <><dt className="text-ink-3">Stops for you</dt><dd className="text-ink">{p.profile.approvals!.map((a) => humanize(a).toLowerCase()).join(", ")}</dd></>}
          {[...(s.features ?? []), ...(s.extras ?? [])].length > 0 && <><dt className="text-ink-3">Also</dt><dd className="text-ink">{[...(s.features ?? []), ...(s.extras ?? [])].join(", ")}</dd></>}
        </dl>
      )}
      <div className="mt-auto flex items-center gap-3 pt-4">
        <Button disabled={!s.ok} onClick={() => nav(`/meta/new?preset=${encodeURIComponent(p.id)}&source=${p.source}`)}>Use this preset</Button>
        <span className="text-[12px] text-ink-3">{s.ok ? plural(s.modules ?? 0, "module") : ""}{p.source === "saved" && p.updated_at ? ` · saved ${since(p.updated_at)}` : ""}</span>
      </div>
      <Dialog open={confirm} onClose={() => setConfirm(false)} title={`Delete ${p.title}?`} description="The saved profile is removed from this machine. Factories generated from it are not affected."
        footer={<><Button variant="ghost" onClick={() => setConfirm(false)}>Cancel</Button><Button variant="danger" busy={del.isPending} onClick={() => del.mutate()}>Delete</Button></>}>
        <span />
      </Dialog>
    </Card>
  );
}
