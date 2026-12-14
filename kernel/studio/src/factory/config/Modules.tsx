// Modules: what this factory is assembled from. Each module's version, what it does, its
// commands and settings, and the pages its UI adds to the Factory area.

import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { vc, type InstalledModule } from "../../lib/v_config";
import { modules as uiModules } from "../../modules/registry";
import { Badge, Button, Callout, Card, Code, EmptyState, ErrorNote, Loading, Markdown, PageHeader, Section, humanize, plural } from "../../ds";
import { FactoryFrame, IndexRow } from "../parts/config-frame";
import { ModuleSettingsForm } from "../parts/config-module-settings";

export default function Modules() {
  const { id } = useParams();
  return <FactoryFrame>{id ? <ModulePage id={id} /> : <ModuleIndex />}</FactoryFrame>;
}

const ORDER = ["core", "workflow", "gate", "stack", "shape", "situation", "integration", "feature", "autonomy", "ux"];
const CATEGORY: Record<string, string> = { core: "Core", workflow: "Workflows", gate: "Checks", stack: "Stacks", shape: "Project shape", situation: "Situation", integration: "Integrations", feature: "Features", autonomy: "Autonomy", ux: "Look and feel" };

function extras(m: InstalledModule): string {
  const ui = uiModules.find((u) => u.id === m.id);
  return [m.has_settings && "settings", ui?.factorySections?.length && plural(ui.factorySections.length, "page"), m.commands.length && plural(m.commands.length, "command")].filter(Boolean).join(", ");
}

function ModuleIndex() {
  const q = useQuery({ queryKey: ["config-modules"], queryFn: vc.modules });
  const groups = new Map<string, InstalledModule[]>();
  for (const m of q.data ?? []) groups.set(m.category || "other", [...(groups.get(m.category || "other") ?? []), m]);
  const cats = [...groups.keys()].sort((a, b) => (ORDER.indexOf(a) + 1 || 99) - (ORDER.indexOf(b) + 1 || 99));
  return (
    <>
      <PageHeader title="Modules" description="What this factory is assembled from: the kernel plus modules for its workflows, checks, stacks and features. The metafactory adds and removes modules; here you see what each brings and change its settings." />
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !q.data ? <Loading rows={5} /> : q.data.length === 0 ? (
        <EmptyState title="No modules">This factory runs on the kernel alone.</EmptyState>
      ) : cats.map((cat) => (
        <Section key={cat} title={CATEGORY[cat] ?? humanize(cat)}>
          <Card padded={false} className="divide-y divide-rule">
            {groups.get(cat)!.map((m) => {
              const x = extras(m);
              return (
                <IndexRow key={m.id} to={`/factory/modules/${m.id}`} title={m.title} meta={`${m.version}${x ? `, ${x}` : ""}`}
                  aside={m.error ? <Badge tone="fail">Failed to load</Badge> : undefined}>
                  {m.summary && <p className="line-clamp-2 max-w-[76ch]">{m.summary}</p>}
                </IndexRow>
              );
            })}
          </Card>
        </Section>
      ))}
    </>
  );
}

function ModulePage({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["config-modules"], queryFn: vc.modules });
  const settings = useQuery({ queryKey: ["module-settings"], queryFn: api.moduleSettings });
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={4} />;
  const m = q.data.find((x) => x.id === id);
  if (!m) return <EmptyState title="This module is not installed" action={<Link to="/factory/modules"><Button>All modules</Button></Link>}>Modules are added by the metafactory.</EmptyState>;
  const ui = uiModules.find((u) => u.id === id);
  const schema = settings.data?.schemas[id];
  return (
    <>
      <PageHeader back={<Link to="/factory/modules" className="hover:text-ink hover:underline">Modules</Link>} title={m.title} description={m.summary || undefined}
        meta={<><span>Version {m.version}</span>{m.category && <span>{CATEGORY[m.category] ?? humanize(m.category)}</span>}<span><Code>{m.id}</Code></span>{m.kernel_features.length > 0 && <span>Switches on {m.kernel_features.map(humanize).join(", ")}</span>}</>} />
      {m.error && <div className="mb-6"><Callout tone="fail" title="Its engine part failed to load">{m.error} Its commands and settings are missing until this is fixed; upgrading the factory usually does.</Callout></div>}
      {m.has_engine && !m.loaded && !m.error && <div className="mb-6"><Callout tone="warn" title="Its engine part is not loaded">Its commands and settings are not available in this server.</Callout></div>}
      {m.description && (
        <Section title="What it brings">
          <div className="max-w-[76ch] text-[13.5px]"><Markdown text={m.description} /></div>
        </Section>
      )}
      {schema && Object.keys(schema).length > 0 && (
        <Section title="Settings">
          <Card className="max-w-[76ch]">{settings.data ? <ModuleSettingsForm id={id} schema={schema} values={settings.data.values[id] ?? {}} /> : <Loading rows={2} />}</Card>
        </Section>
      )}
      {settings.isError && <ErrorNote error={settings.error} retry={() => settings.refetch()} />}
      {ui?.factorySections?.map((S) => <Section key={S.id} title={S.title ?? humanize(S.id)}><S.component /></Section>)}
      {m.commands.length > 0 && (
        <Section title="Commands" description="You and the agents can run these from the factory folder.">
          <ul className="space-y-1.5">{m.commands.map((c) => <li key={c}><Code>uv run factory {c}</Code></li>)}</ul>
        </Section>
      )}
      {!m.description && !schema && !ui?.factorySections?.length && !m.commands.length && !m.error && (
        <p className="text-[13px] text-ink-3">This module has nothing to set. What it brings is part of the factory's library.</p>
      )}
    </>
  );
}
