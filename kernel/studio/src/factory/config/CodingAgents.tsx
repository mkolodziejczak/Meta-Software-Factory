// Coding agents: which CLIs this machine has, which one the factory uses by default, and
// interactive use: the factory's roles, skills and standards rendered for your own CLI sessions.

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight } from "lucide-react";
import { api, type ProviderInfo, type StudioSettings } from "../../lib/api";
import { v } from "../../lib/v";
import { vc } from "../../lib/v_config";
import { Button, Card, Code, ErrorNote, Field, Input, Loading, PageHeader, Section, Select, Status, Tag, plural, useToast } from "../../ds";
import { FactoryFrame } from "../parts/config-frame";

export default function CodingAgents() {
  const providers = useQuery({ queryKey: ["providers"], queryFn: api.providers });
  return (
    <FactoryFrame>
      <PageHeader title="Coding agents" description="The command-line coding agents that do the work. The factory runs the same roles and workflows on any of them." />
      {providers.isError ? <ErrorNote error={providers.error} retry={() => providers.refetch()} /> : !providers.data ? <Loading rows={4} /> : (
        <>
          <DefaultAgent providers={providers.data} />
          <Installed providers={providers.data} />
          <Interactive providers={providers.data} />
        </>
      )}
    </FactoryFrame>
  );
}

function DefaultAgent({ providers }: { providers: ProviderInfo[] }) {
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ["settings"], queryFn: api.settings });
  const [s, setS] = useState<StudioSettings | null>(null);
  const [dirty, setDirty] = useState(false);
  useEffect(() => { if (q.data && !dirty) setS(q.data); }, [q.data, dirty]);
  const save = useMutation({
    mutationFn: () => api.saveSettings({ ...q.data!, default_provider: s!.default_provider, default_model: s!.default_model }),
    onSuccess: (d) => { setDirty(false); setS(d); qc.setQueryData(["settings"], d); toast("Default coding agent saved", "pass"); },
    onError: (e) => toast(`Not saved: ${(e as Error).message}`, "fail"),
  });
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!s) return <Loading rows={2} />;
  const ca = s.coding_agent;
  const picked = providers.find((p) => p.id === (s.default_provider || ca?.provider));
  const auto = providers.find((p) => p.id === ca?.provider);
  const set = (p: Partial<StudioSettings>) => { setS({ ...s, ...p }); setDirty(true); };
  return (
    <Section title="Default coding agent" description="What every team, role and standing agent uses unless it names its own.">
      <Card>
        <div className="grid grid-cols-1 gap-x-5 md:grid-cols-2">
          <Field label="Coding agent" htmlFor="ca-p" hint={s.default_provider ? (picked && !picked.installed ? "Not installed on this machine: work fails until it is." : undefined) : ca?.installed.length ? `Picked from what is installed: now ${auto?.label ?? ca.provider}.` : "No supported coding agent is installed."}>
            <Select id="ca-p" value={s.default_provider} onChange={(e) => set({ default_provider: e.target.value, default_model: "" })}>
              <option value="">Pick automatically{auto ? ` (now ${auto.label})` : ""}</option>
              {providers.map((p) => <option key={p.id} value={p.id}>{p.label}{p.installed ? "" : " (not installed)"}</option>)}
            </Select>
          </Field>
          <Field label="Model" htmlFor="ca-m" hint={s.default_provider ? "Empty: the coding agent's own default." : "Choose a coding agent to choose its model."}>
            <Input id="ca-m" mono list="ca-models" disabled={!s.default_provider} value={s.default_model} placeholder="its default" onChange={(e) => set({ default_model: e.target.value })} />
            <datalist id="ca-models">{picked?.suggested_models.map((m) => <option key={m} value={m} />)}</datalist>
          </Field>
        </div>
        <div className="flex items-center gap-3">
          <Button variant="primary" disabled={!dirty} busy={save.isPending} onClick={() => save.mutate()}>Save default</Button>
          {dirty && <Button variant="ghost" onClick={() => { setDirty(false); setS(q.data!); }}>Discard</Button>}
          {!dirty && ca && <span className="text-[12.5px] text-ink-3">Work starts on {auto?.label ?? ca.provider}{ca.model ? ` with ${ca.model}` : ""}.</span>}
        </div>
      </Card>
    </Section>
  );
}

function Installed({ providers }: { providers: ProviderInfo[] }) {
  return (
    <Section title="On this machine" description="Install another CLI and restart the factory to use it.">
      <Card padded={false} className="divide-y divide-rule">
        {providers.map((p) => (
          <div key={p.id} className="grid grid-cols-[170px_130px_minmax(0,1fr)] items-center gap-x-4 px-5 py-3">
            <span className="truncate text-[14px] font-medium text-ink" title={p.binary}>{p.label}</span>
            <span>{p.installed ? <Status status="passed" label="Installed" /> : <Status status="skipped" label="Not installed" />}</span>
            <span className="truncate text-[12.5px] text-ink-3" title={p.suggested_models.join(", ")}>{p.suggested_models.length ? `Models such as ${p.suggested_models.slice(0, 3).join(", ")}` : ""}</span>
          </div>
        ))}
      </Card>
    </Section>
  );
}

const WHERE: Record<string, string> = {
  claude: "Roles in .claude/agents, skills in .claude/skills, standards in CLAUDE.local.md",
  codex: "Roles in .codex/agents, skills in .agents/skills, standards in AGENTS.override.md",
  copilot: "Roles in .github/agents, skills in .agents/skills, standards in .github/instructions",
  pi: "Roles as /factory-… prompts in .pi/prompts, skills in .agents/skills",
};

function Interactive({ providers }: { providers: ProviderInfo[] }) {
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ["config-interactive"], queryFn: vc.interactive });
  const [open, setOpen] = useState<string | null>(null);
  const render = useMutation({
    mutationFn: ({ cli, clean }: { cli: string; clean: boolean }) => v.render(cli, clean),
    onSuccess: (r, { cli, clean }) => {
      const n = Object.values(r.done).reduce((a, b) => a + b, 0);
      toast(clean ? `Removed ${plural(n, "file")} for ${label(cli, providers)}` : `Rendered ${plural(n, "file")} for ${label(cli, providers)}`, "pass");
      qc.invalidateQueries({ queryKey: ["config-interactive"] });
      qc.invalidateQueries({ queryKey: ["privacy"] });
    },
    onError: (e) => toast(`Did not work: ${(e as Error).message}`, "fail"),
  });
  const ws = q.data?.workspaces ?? [];
  const files = (cli: string) => ws.flatMap((w) => (w.files[cli] ?? []).map((f) => ({ ws: w.workspace, f })));
  return (
    <Section title="Use it in your own sessions" description="Render the factory's roles, skills and standards into the workspaces, so a plain session in your CLI works the way the factory does: you are the lead.">
      <div className="mb-4 max-w-[76ch] rounded-[var(--radius-md)] bg-sunk px-4 py-3 text-[13px] text-ink-2">
        Everything rendered is a <Code>factory-*</Code> or local-only file, listed in the repository's <Code>.git/info/exclude</Code>, so it never shows up in git status or a commit. Files the project already owns are left alone. Remove it again whenever you like.
      </div>
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !q.data ? <Loading rows={3} /> : ws.length === 0 ? (
        <div className="text-[13px] text-ink-3">No workspace folder exists yet, so there is nowhere to render to.</div>
      ) : (
        <Card padded={false} className="divide-y divide-rule">
          {q.data.clis.map((cli) => {
            const fs = files(cli);
            const p = providers.find((x) => x.id === cli);
            const busy = render.isPending && render.variables?.cli === cli;
            return (
              <div key={cli} className="px-5 py-3.5">
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-3">
                      <span className="text-[14px] font-medium text-ink">{label(cli, providers)}</span>
                      {fs.length ? <Status status="passed" label={`Rendered, ${plural(fs.length, "file")}`} /> : <span className="text-[12.5px] text-ink-3">Not rendered</span>}
                      {p && !p.installed && <Tag>not installed here</Tag>}
                    </div>
                    <div className="mt-0.5 text-[12.5px] text-ink-3">{WHERE[cli] ?? ""}</div>
                  </div>
                  <div className="flex items-center gap-2">
                    {fs.length > 0 && <Button size="sm" variant="ghost" busy={busy && render.variables?.clean} disabled={render.isPending} onClick={() => render.mutate({ cli, clean: true })}>Remove</Button>}
                    <Button size="sm" busy={busy && !render.variables?.clean} disabled={render.isPending} onClick={() => render.mutate({ cli, clean: false })}>{fs.length ? "Render again" : "Render"}</Button>
                  </div>
                </div>
                {fs.length > 0 && (
                  <>
                    <button type="button" className="mt-2 inline-flex items-center gap-1 text-[12.5px] text-ink-2 hover:text-ink" aria-expanded={open === cli} onClick={() => setOpen(open === cli ? null : cli)}>
                      {open === cli ? <ChevronDown size={13} /> : <ChevronRight size={13} />}What was written
                    </button>
                    {open === cli && (
                      <ul className="mt-2 max-h-64 overflow-auto rounded-[var(--radius-sm)] bg-sunk px-3 py-2 font-mono text-[12px] text-ink-2">
                        {fs.map(({ ws: w, f }) => <li key={w + f} className="truncate" title={`${w}/${f}`}>{ws.length > 1 ? `${w.split(/[\\/]/).pop()}/` : ""}{f}</li>)}
                      </ul>
                    )}
                  </>
                )}
              </div>
            );
          })}
        </Card>
      )}
      {ws.length > 0 && <p className="mt-3 text-[12.5px] text-ink-3">Into {ws.map((w) => w.workspace).join(", ")}. From a terminal: <Code>uv run factory interactive claude</Code>, and <Code>--clean</Code> to remove.</p>}
    </Section>
  );
}

function label(cli: string, providers: ProviderInfo[]): string {
  return providers.find((p) => p.id === cli)?.label ?? cli;
}
