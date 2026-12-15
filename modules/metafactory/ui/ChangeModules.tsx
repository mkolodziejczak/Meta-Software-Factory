// Change modules: add or remove modules of a factory that already exists. The same choices as in
// New factory, starting from what the factory has; the plan and preview update as you choose, and
// applying regenerates and merges like an upgrade, so local changes stay.

import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Lock, Minus, Plus } from "lucide-react";
import { Badge, Button, Callout, Card, Checkbox, ErrorNote, Loading, Page, PageHeader, Section, humanize, plural, useToast } from "@kernel/ds";
import { mf, type ChangePlan, type ChangeResult, type ModuleSpec } from "./mf";
import { JobView } from "./common";
import { PICKABLE, PreviewPanel, QuestionField } from "./NewFactory";

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

export default function ChangeModules() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const toast = useToast();
  const qc = useQueryClient();
  const fq = useQuery({ queryKey: ["mf-factory", id], queryFn: () => mf.factory(id) });
  const cq = useQuery({ queryKey: ["mf-catalog"], queryFn: mf.catalog });
  const [add, setAdd] = useState<string[]>([]);
  const [remove, setRemove] = useState<string[]>([]);
  const [answers, setAnswers] = useState<Record<string, Record<string, unknown>>>({});
  const [jobId, setJobId] = useState<string | null>(null);
  const body = useDebounced({ add, remove, answers }, 250);
  const dirty = add.length > 0 || remove.length > 0;
  const plan = useQuery({
    queryKey: ["mf-change-plan", id, body],
    queryFn: () => mf.changePlan(id, body),
    enabled: Boolean(fq.data) && (body.add.length > 0 || body.remove.length > 0),
    placeholderData: keepPreviousData,
  });
  const apply = useMutation({
    mutationFn: (prefer?: "local" | "upstream") => mf.change(id, { add, remove, answers, prefer: prefer ?? null }),
    onSuccess: (j) => setJobId(j.id),
    onError: (e) => toast(String((e as Error).message), "fail"),
  });
  const modules = useMemo(() => {
    const out: Record<string, ModuleSpec> = {};
    for (const c of cq.data?.categories ?? []) for (const m of c.modules) out[m.id] = m;
    return out;
  }, [cq.data]);
  const titles = useMemo(() => Object.fromEntries(Object.values(modules).map((m) => [m.id, m.title])), [modules]);

  if (fq.isError) return <Page><ErrorNote error={fq.error} retry={() => fq.refetch()} /></Page>;
  const f = fq.data;
  if (!f || !cq.data) return <Page wide><Loading rows={6} /></Page>;
  const current = new Set(f.module_list.map((m) => m.id));
  const p = dirty && plan.data?.ok ? plan.data : undefined;
  const after = new Set(p?.after ?? [...current].filter((x) => !remove.includes(x)).concat(add));
  const implied = new Set([...(p?.implied_added ?? []), ...(p?.implied_removed ?? [])]);
  const toggle = (mid: string, on: boolean) => {
    if (current.has(mid)) setRemove((x) => (on ? x.filter((y) => y !== mid) : [...x, mid]));
    else setAdd((x) => (on ? [...x, mid] : x.filter((y) => y !== mid)));
  };
  const answer = (mid: string, qid: string, v: unknown) =>
    setAnswers((a) => {
      const cur = { ...(a[mid] ?? {}) };
      if (v === undefined || v === "") delete cur[qid];
      else cur[qid] = v;
      return { ...a, [mid]: cur };
    });
  const back = <Link to={`/meta/factories/${f.key}?tab=modules`} className="hover:underline">{f.name}</Link>;
  const fromProject = f.module_list.filter((m) => !PICKABLE.includes(m.category));
  const running = Boolean(jobId);

  return (
    <Page wide>
      <PageHeader
        back={back}
        title="Change modules"
        description="Add or remove modules of this factory. It is generated again with the new choices and merged into it, so its local changes stay. Nothing changes until you apply."
      />
      <div className="grid grid-cols-1 gap-8 xl:grid-cols-[minmax(0,1fr)_420px]">
        <div className="min-w-0">
          <Section title="From the project" description="Chosen by the factory's workspaces, stacks and situation. Remove one only if the factory should not have it even so.">
            <div className="flex flex-wrap gap-1.5">
              {fromProject.map((m) => {
                const off = remove.includes(m.id) || (p && !after.has(m.id));
                return (
                  <button key={m.id} type="button" onClick={() => m.category !== "core" && toggle(m.id, Boolean(off))} disabled={m.category === "core" || running}
                    title={m.category === "core" ? "Part of every factory" : off ? "Keep it" : "Remove it"}
                    className={clsx("rounded-full focus-visible:outline-2", m.category === "core" && "cursor-default")}>
                    <Badge tone={off ? "fail" : undefined}>{m.category === "core" ? <Lock size={11} /> : off ? <Minus size={11} /> : null}<span className={clsx(off && "line-through")}>{m.title}</span></Badge>
                  </button>
                );
              })}
            </div>
          </Section>
          {cq.data.categories.filter((c) => PICKABLE.includes(c.id)).map((c) => (
            <Section key={c.id} title={c.label}>
              <div className="divide-y divide-rule rounded-[var(--radius-md)] border border-rule bg-surface">
                {c.modules.map((m) => {
                  const on = after.has(m.id);
                  const was = current.has(m.id);
                  const viaDep = implied.has(m.id);
                  const neededBy = Object.entries(modules).filter(([, x]) => after.has(x.id) && x.requires.includes(m.id)).map(([, x]) => x.title);
                  return (
                    <div key={m.id} className="flex items-start gap-3 px-4 py-3">
                      <div className="pt-0.5">
                        <Checkbox checked={on} disabled={running || (viaDep && on)} label={<span className="sr-only">{m.title}</span>} onChange={(v) => toggle(m.id, v)} />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-[13.5px] font-medium text-ink">{m.icon ? `${m.icon} ` : ""}{m.title}</span>
                          {on && !was && <Badge tone="pass"><Plus size={11} />Will be added{viaDep ? " (needed by another)" : ""}</Badge>}
                          {!on && was && <Badge tone="fail"><Minus size={11} />Will be removed{viaDep ? " (no longer needed)" : ""}</Badge>}
                          {on && was && neededBy.length > 0 && <Badge><Lock size={11} />Needed by {neededBy.join(", ")}</Badge>}
                        </div>
                        <p className="mt-0.5 text-[12.5px] text-ink-2">{m.summary}</p>
                      </div>
                      <Link to={`/meta/catalog/${m.id}`} target="_blank" className="shrink-0 pt-0.5 text-[12.5px] text-ink-3 hover:text-ink hover:underline">Details</Link>
                    </div>
                  );
                })}
              </div>
            </Section>
          ))}
        </div>

        <aside className="min-w-0 xl:sticky xl:top-6 xl:self-start">
          <Section title="The change">
            {!dirty ? (
              <Card className="text-[13px] text-ink-3">Tick a module to add it, untick one to remove it.</Card>
            ) : plan.data && !plan.data.ok ? (
              <Callout tone="fail" title="This change does not work">{plan.data.error}</Callout>
            ) : !p ? (
              <Loading rows={3} />
            ) : (
              <Plan p={p} titles={titles} />
            )}
          </Section>
          {p && p.questions.length > 0 && (
            <Section title="Questions" description="The modules being added need a few answers. Defaults are filled in.">
              {p.questions.map((g) => (
                <Card key={g.module} className="mb-3">
                  <div className="mb-3 text-[13px] font-medium text-ink">{g.title}</div>
                  {g.questions.map((q) => <QuestionField key={q.id} q={q} value={answers[g.module]?.[q.id] ?? g.answers?.[q.id]} onChange={(v) => answer(g.module, q.id, v)} />)}
                </Card>
              ))}
            </Section>
          )}
          {p && !jobId && (
            <div className="mb-8 flex flex-wrap items-center gap-2">
              <Button variant="primary" disabled={p.missing_answers.length > 0 || plan.isFetching} busy={apply.isPending} onClick={() => apply.mutate(undefined)}>Apply the change</Button>
              <Button onClick={() => { setAdd([]); setRemove([]); setAnswers({}); }}>Start over</Button>
            </div>
          )}
          {jobId && (
            <Section title="Applying">
              <JobView<ChangeResult>
                key={jobId}
                id={jobId}
                onDone={(j) => {
                  qc.invalidateQueries({ queryKey: ["mf-factory", id] });
                  qc.invalidateQueries({ queryKey: ["mf-portfolio"] });
                  if (j.result?.status === "changed") toast("Modules changed", "pass");
                }}
              >
                {(r) => <Outcome r={r} onPrefer={(x) => { setJobId(null); apply.mutate(x); }} onDone={() => nav(`/meta/factories/${f.key}?tab=modules`)} onRetry={() => setJobId(null)} />}
              </JobView>
            </Section>
          )}
        </aside>
      </div>
      {p?.preview && (
        <Section title="The factory after the change" description="Workflows, roles and checks with the new modules. What the added modules contribute is marked.">
          <PreviewPanel preview={p.preview} loading={plan.isFetching} titles={titles} picks={p.added} error={null} />
        </Section>
      )}
    </Page>
  );
}

function Plan({ p, titles }: { p: ChangePlan; titles: Record<string, string> }) {
  const name = (x: string) => titles[x] ?? x;
  return (
    <Card className="space-y-3 text-[13px]">
      {p.added.length > 0 && <Line label="Adds" items={p.added.map(name)} />}
      {p.removed.length > 0 && <Line label="Removes" items={p.removed.map(name)} />}
      {p.implied_added.length > 0 && <div className="text-[12.5px] text-ink-3">{p.implied_added.map(name).join(", ")} {p.implied_added.length === 1 ? "comes" : "come"} along because another module needs {p.implied_added.length === 1 ? "it" : "them"}.</div>}
      {p.implied_removed.length > 0 && <div className="text-[12.5px] text-ink-3">{p.implied_removed.map(name).join(", ")} {p.implied_removed.length === 1 ? "goes" : "go"} too: nothing else needs {p.implied_removed.length === 1 ? "it" : "them"}.</div>}
      {p.features_on.length > 0 && <Line label="Switches on" items={p.features_on.map(humanize)} />}
      {p.features_off.length > 0 && <Line label="Switches off" items={p.features_off.map(humanize)} />}
      {p.missing_answers.map((m) => <Callout key={m} tone="warn" title="Needs an answer">{m}</Callout>)}
      {p.behind_catalog && <div className="text-[12.5px] text-ink-3">The factory is also behind the catalog. Applying brings its other modules and the kernel up to date too.</div>}
      <div className="border-t border-rule pt-3 text-[12.5px] text-ink-3">
        Files the factory changed locally are kept. If it changed a file of a module being removed, applying stops and asks which version to keep. The factory's app needs a restart afterwards.
      </div>
    </Card>
  );
}

function Line({ label, items }: { label: string; items: string[] }) {
  return (
    <div className="flex gap-3">
      <span className="w-24 shrink-0 text-ink-3">{label}</span>
      <span className="text-ink">{items.join(", ")}</span>
    </div>
  );
}

function Outcome({ r, onPrefer, onDone, onRetry }: { r: ChangeResult; onPrefer: (p: "local" | "upstream") => void; onDone: () => void; onRetry: () => void }) {
  if (r.status === "error") return <Callout tone="fail" title="The change could not be applied" action={<Button onClick={onRetry}>Back to the change</Button>}>{r.error}</Callout>;
  if (r.status === "needs-answers") return <Callout tone="warn" title="Some questions need an answer" action={<Button onClick={onRetry}>Back to the change</Button>}>{r.missing_answers?.join(" ")}</Callout>;
  if (r.status === "conflicts") {
    return (
      <Callout tone="warn" title={`${plural(r.conflicts?.length ?? 0, "file")} changed on both sides`}>
        <p className="mb-2">Nothing was applied. The factory changed these files, and the change touches them too:</p>
        <ul className="mb-3 list-disc pl-5 font-mono text-[12px]">{r.conflicts?.map((c) => <li key={c}>{c}</li>)}</ul>
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => onPrefer("local")}>Keep the factory's versions</Button>
          <Button onClick={() => onPrefer("upstream")}>Take the catalog's versions</Button>
        </div>
      </Callout>
    );
  }
  if (r.status === "up-to-date") return <Callout tone="pass" title="Nothing to change">The factory already has exactly these modules.</Callout>;
  return (
    <Callout tone="pass" title="Modules changed" action={<Button variant="primary" onClick={onDone}>Back to the factory</Button>}>
      {[r.added?.length ? `Added ${r.added.join(", ")}.` : "", r.removed?.length ? `Removed ${r.removed.join(", ")}.` : ""].filter(Boolean).join(" ")}
      {r.studio_rebuilt === true && " The app was rebuilt."}
      {typeof r.studio_rebuilt === "string" && ` The app did not rebuild: ${r.studio_rebuilt}`}
      {r.restart_needed && " Restart the factory's app (factory serve) to load the change."}
    </Callout>
  );
}
