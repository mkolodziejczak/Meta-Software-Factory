import { useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ChevronDown, ChevronRight, Play } from "lucide-react";
import { api, type TeamSpec } from "../lib/api";
import { v, type Workflow } from "../lib/v";
import { useSystem, useFeatures } from "../modules/registry";
import { Button, Callout, Card, ErrorNote, Field, Input, Loading, Page, PageHeader, Section, Segmented, Select, Skeleton, Textarea, Toggle, useToast } from "../ds";
import { roleName, stepName } from "./parts/work-bits";

const NONE = "__none__";
type Input_ = Workflow["inputs"][number];

export default function NewWork() {
  const [params] = useSearchParams();
  const nav = useNavigate();
  const toast = useToast();
  const qc = useQueryClient();
  const workflows = useQuery({ queryKey: ["workflows"], queryFn: v.workflows });
  const teams = useQuery({ queryKey: ["teams"], queryFn: api.teams });
  const sys = useSystem();
  const factory = sys.data?.factory;

  const [task, setTask] = useState(params.get("task") ?? "");
  const [docs, setDocs] = useState(params.get("docs") ?? "");
  const [choice, setChoice] = useState<string>(params.get("workflow") ?? "");
  const [teamId, setTeamId] = useState<string>(params.get("team") ?? "");
  const [workspace, setWorkspace] = useState<string | null>(null);
  const [values, setValues] = useState<Record<string, unknown>>({});
  const [title, setTitle] = useState("");
  const [onLimit, setOnLimit] = useState<"" | "wait" | "exit">("");
  const [advanced, setAdvanced] = useState(false);
  const has = useFeatures();
  const [ownBranch, setOwnBranch] = useState(true);
  const [tried, setTried] = useState(false);

  const list = workflows.data ?? [];
  const wf = list.find((w) => w.id === choice) ?? null;
  // The first workflow is the default choice once they load (unless the link named one).
  useEffect(() => {
    if (!choice && list.length) setChoice(list.find((w) => w.kind === "process")?.id ?? NONE);
    else if (choice && choice !== NONE && workflows.data && !wf) setChoice(NONE);
  }, [list.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const kind: "process" | "pipeline" | "none" = choice === NONE || !wf ? "none" : wf.kind;
  const needsTeam = kind !== "pipeline";

  // The team follows the workflow: its default team, else one that lists it, else the solo lead.
  useEffect(() => {
    if (!teams.data?.length || !choice || !workflows.data) return; // both lists, or a linked workflow falls back to the solo lead
    const ids = teams.data.map((t) => t.id);
    if (params.get("team") && ids.includes(params.get("team")!) && teamId === params.get("team")) return;
    const pick = kind === "process"
      ? (wf?.default_team && ids.includes(wf.default_team) ? wf.default_team : teams.data.find((t) => t.processes?.includes(choice))?.id ?? ids[0])
      : ids.includes("solo") ? "solo" : ids[0];
    setTeamId(pick);
  }, [choice, teams.data, workflows.data]); // eslint-disable-line react-hooks/exhaustive-deps

  // Inputs: defaults from the workflow, reset when it changes.
  const inputs: Input_[] = useMemo(() => (wf?.inputs ?? []).filter((i) => i.name !== "docs_path" || kind !== "pipeline"), [wf, kind]);
  const pipelineTakesTask = kind === "pipeline" && inputs.some((i) => i.name === "task");
  const pipelineTakesDocs = kind === "pipeline" && (wf?.inputs ?? []).some((i) => i.name === "docs_path");
  const extraInputs = inputs.filter((i) => i.name !== "task");
  useEffect(() => {
    setValues(Object.fromEntries((wf?.inputs ?? []).filter((i) => i.default != null).map((i) => [i.name, i.default])));
  }, [wf?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const compose = useQuery({
    queryKey: ["compose", teamId, kind === "process" ? choice : null],
    queryFn: () => api.compose({ team_id: teamId }, kind === "process" ? choice : null),
    enabled: needsTeam && !!teamId,
  });
  const leadHome = needsTeam ? compose.data?.lead_home ?? null : null;
  const ws = workspace ?? factory?.default_workspace ?? "";
  const problems = needsTeam ? compose.data?.problems ?? [] : wf?.problems ?? [];

  const wantsTask = kind !== "pipeline" || pipelineTakesTask;
  const missing: string[] = [];
  if (wantsTask && !task.trim() && (kind !== "pipeline" || inputs.find((i) => i.name === "task")?.required)) missing.push("task");
  for (const i of extraInputs) if (i.required && (values[i.name] == null || values[i.name] === "")) missing.push(i.name);
  if (!ws.trim() && !leadHome) missing.push("workspace");
  if (needsTeam && !teamId) missing.push("team");

  const launch = useMutation({
    mutationFn: () => {
      const inp: Record<string, unknown> = { ...values };
      if (wantsTask && task.trim()) inp.task = task.trim();
      if (docs.trim() && (kind !== "pipeline" || pipelineTakesDocs)) inp.docs_path = docs.trim();
      for (const i of inputs) if (i.kind === "path_list" && typeof inp[i.name] === "string") inp[i.name] = String(inp[i.name]).split("\n").map((s) => s.trim()).filter(Boolean);
      return api.launch({
        team_id: needsTeam ? teamId : null, process_id: kind === "process" ? choice : null, harness_id: kind === "pipeline" ? choice : undefined,
        workspace: ws.trim(), inputs: inp, on_limit: onLimit || null, title: title.trim() || (kind === "pipeline" && !task.trim() ? wf?.name : null) || null,
        isolation: has("branches") && !leadHome ? (ownBranch ? "branch" : "none") : null,
      });
    },
    onSuccess: (d) => {
      toast("Started", "pass");
      qc.invalidateQueries({ queryKey: ["work-list"] });
      qc.invalidateQueries({ queryKey: ["home"] });
      nav(`/work/${d.state.run_id}`);
    },
  });
  const start = () => {
    setTried(true);
    if (missing.length) { document.getElementById(missing[0] === "task" ? "nw-task" : missing[0] === "workspace" ? "nw-ws" : `nw-in-${missing[0]}`)?.focus(); return; }
    if (!problems.length) launch.mutate();
  };
  const err = (name: string, text: string) => (tried && missing.includes(name) ? text : undefined);

  if (workflows.isError) return <Page><ErrorNote error={workflows.error} retry={() => workflows.refetch()} /></Page>;
  const team = teams.data?.find((t) => t.id === teamId);

  return (
    <Page>
      <PageHeader title="New work" description="Say what you want done and how the factory should work on it."
        back={<Link to="/work" className="hover:underline">Work</Link>} />
      <form className="grid grid-cols-1 gap-x-10 lg:grid-cols-[minmax(0,1fr)_320px]" onSubmit={(e) => { e.preventDefault(); start(); }}>
        <div className="min-w-0">
          <Section title="What">
            {wantsTask ? (
              <Field label="Task" htmlFor="nw-task" error={err("task", "Say what you want done.")}
                hint="In your own words: the goal, constraints, links, and what done looks like.">
                <Textarea id="nw-task" rows={8} autoFocus value={task} onChange={(e) => setTask(e.target.value)} className="text-[14px]"
                  placeholder="e.g. Add tag search to the notes API. Tags compare case-insensitively; results are ordered by id. Do not change the storage format." />
              </Field>
            ) : (
              <p className="mb-4 max-w-[72ch] text-[13.5px] text-ink-2">{wf?.name} needs no task: it works from the project itself and the choices below.</p>
            )}
            {(kind !== "pipeline" || pipelineTakesDocs) && (
              <Field label="Reference material" htmlFor="nw-docs" hint="Optional. A file or folder the team reads first, such as a spec or design notes.">
                <Input id="nw-docs" mono value={docs} onChange={(e) => setDocs(e.target.value)} placeholder="docs/spec.md" />
              </Field>
            )}
          </Section>

          <Section title="How" description="The workflow decides the steps and the checks between them.">
            {!workflows.data ? <Loading rows={3} /> : (
              <Card padded={false} className="divide-y divide-rule" role="radiogroup" aria-label="Workflow">
                {list.map((w) => <WorkflowChoice key={w.id} w={w} selected={choice === w.id} onSelect={() => setChoice(w.id)} />)}
                <ChoiceRow selected={choice === NONE} onSelect={() => setChoice(NONE)} name="No fixed workflow: the lead decides"
                  description="One lead plans the work, brings in helpers as it sees fit, checks the result and reports." tag="With a team" />
              </Card>
            )}
          </Section>

          {needsTeam && (
            <Section title="Team" description={kind === "process" ? "Who does the work. The workflow assigns its steps to the team's roles." : "Who leads the work."}>
              <Field label="Team" htmlFor="nw-team" error={err("team", "Pick a team.")} hint={team?.description || undefined}>
                <Select id="nw-team" value={teamId} onChange={(e) => setTeamId(e.target.value)}>
                  {teams.data?.map((t) => <option key={t.id} value={t.id}>{t.name}{kind === "process" && wf?.default_team === t.id ? " (made for this workflow)" : ""}</option>)}
                </Select>
              </Field>
              {problems.length > 0 && (
                <Callout tone="fail" title="This team cannot run this workflow yet">
                  <ul className="mt-1 list-disc pl-4">{problems.map((p) => <li key={p}>{p}</li>)}</ul>
                  <div className="mt-1.5">Pick another team, or change the team under <Link className="text-brand-ink underline" to={`/factory/roles`}>Roles</Link>.</div>
                </Callout>
              )}
            </Section>
          )}
          {kind === "pipeline" && problems.length > 0 && (
            <div className="mb-6"><Callout tone="fail" title="This workflow cannot start">{problems.join("; ")}</Callout></div>
          )}

          {extraInputs.length > 0 && (
            <Section title="Options" description={`What ${wf?.name ?? "this workflow"} asks for.`}>
              {extraInputs.map((i) => (
                <InputField key={i.name} input={i} value={values[i.name]} onChange={(val) => setValues({ ...values, [i.name]: val })}
                  error={err(i.name, `${i.label ?? i.name} is needed.`)} />
              ))}
            </Section>
          )}

          <Section title="Where">
            <WorkspaceField value={ws} onChange={setWorkspace} workspaces={factory?.workspaces ?? []} leadHome={leadHome} error={err("workspace", "Say which folder to work in.")} />
            {has("branches") && !leadHome && (
              <div className="mt-1">
                <Toggle checked={ownBranch} onChange={setOwnBranch} label="Work on its own branch"
                  description={ownBranch ? "A separate worktree and branch; your checkout is untouched. Merge it or open a pull request when it is done." : "Directly in the workspace, on whatever is checked out there."} />
              </div>
            )}
          </Section>

          <div className="mb-8">
            <button type="button" className="flex items-center gap-1.5 text-[13px] font-medium text-ink-2 hover:text-ink" aria-expanded={advanced} onClick={() => setAdvanced(!advanced)}>
              {advanced ? <ChevronDown size={15} /> : <ChevronRight size={15} />} Advanced
            </button>
            {advanced && (
              <div className="mt-4 border-l-2 border-rule pl-5">
                <Field label="Title" htmlFor="nw-title" hint="How this work is listed. By default, the first line of the task.">
                  <Input id="nw-title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder={task.trim().split("\n")[0]?.slice(0, 90) || wf?.name || ""} />
                </Field>
                <Field label="When the coding agent reaches its usage limit">
                  <Segmented value={onLimit} onChange={setOnLimit} items={[
                    { id: "", label: "Team default" }, { id: "wait", label: "Wait, then carry on" }, { id: "exit", label: "Stop; I resume it later" },
                  ]} />
                </Field>
                <p className="text-[12.5px] text-ink-3">The coding agent and model come from the team and its roles; change them under <Link className="text-brand-ink underline" to="/factory/agents">Coding agents</Link>.</p>
              </div>
            )}
          </div>

          {launch.isError && <div className="mb-4"><Callout tone="fail" title="The work did not start">{launchError(launch.error)}</Callout></div>}
          {tried && missing.length > 0 && <div className="mb-3 text-[13px] text-fail">Fill in what is marked above to start.</div>}
          <div className="flex items-center gap-2">
            <Button type="submit" variant="primary" icon={<Play size={14} />} busy={launch.isPending} disabled={problems.length > 0}>Start</Button>
            <Button type="button" variant="ghost" onClick={() => nav(-1)}>Cancel</Button>
          </div>
        </div>

        <aside className="min-w-0">
          <div className="lg:sticky lg:top-6">
            <Summary kind={kind} wf={wf} team={team} assignments={compose.data?.assignments ?? []} composing={needsTeam && compose.isLoading} />
          </div>
        </aside>
      </form>
    </Page>
  );
}

function launchError(e: unknown): ReactNode {
  const msg = String((e as Error)?.message ?? e);
  try {
    const d = JSON.parse(msg);
    if (Array.isArray(d?.problems)) return <ul className="list-disc pl-4">{d.problems.map((p: string) => <li key={p}>{p}</li>)}</ul>;
  } catch { /* plain text */ }
  return msg;
}

// ---------------------------------------------------------------------------

function ChoiceRow({ selected, onSelect, name, description, tag, children }: { selected: boolean; onSelect: () => void; name: ReactNode; description?: string; tag: string; children?: ReactNode }) {
  return (
    <button type="button" role="radio" aria-checked={selected} onClick={onSelect}
      className={clsx("flex w-full gap-3 px-4 py-3.5 text-left transition-colors first:rounded-t-[var(--radius-md)] last:rounded-b-[var(--radius-md)]",
        selected ? "bg-brand-soft" : "hover:bg-hover")}>
      <span className={clsx("mt-[3px] flex h-4 w-4 shrink-0 items-center justify-center rounded-full border", selected ? "border-brand" : "border-rule-strong bg-surface")}>
        {selected && <span className="h-2 w-2 rounded-full bg-brand" />}
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-2">
          <span className="text-[14px] font-medium text-ink">{name}</span>
          <span className="text-[12px] text-ink-3">{tag}</span>
        </span>
        {description && <span className="mt-0.5 line-clamp-2 text-[13px] text-ink-2">{description}</span>}
        {children}
      </span>
    </button>
  );
}

function Diamond() {
  return <svg width="9" height="9" viewBox="0 0 14 14" aria-hidden className="shrink-0"><rect x="2.6" y="2.6" width="8.8" height="8.8" transform="rotate(45 7 7)" fill="none" stroke="currentColor" strokeWidth="1.8" /></svg>;
}
function Dot() {
  return <svg width="9" height="9" viewBox="0 0 14 14" aria-hidden className="shrink-0"><circle cx="7" cy="7" r="5.4" fill="none" stroke="currentColor" strokeWidth="1.8" /></svg>;
}

const checkName = (c: string) => stepName(c.replace(/\.py$/, ""));

/** A workflow's steps as one compact sequence; checks (diamonds) sit between the steps they guard. */
export function StepSequence({ w }: { w: Workflow }) {
  const items: { label: string; check: boolean }[] = [];
  for (const s of w.steps) {
    if ((s.depth ?? 0) > 0) continue;
    if (w.kind === "process") {
      items.push({ label: s.title ?? s.id, check: false });
      if (s.checks?.length) items.push({ label: s.checks.map(checkName).join(", "), check: true });
    } else {
      items.push({ label: stepName(s.label ?? s.id), check: s.type === "gate" });
    }
  }
  return (
    <span className="mt-2 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[12px]" aria-label="Steps and checks">
      {items.map((it, i) => (
        <span key={i} className="inline-flex items-center gap-1.5">
          {i > 0 && <span className="h-px w-2.5 bg-rule-strong" aria-hidden />}
          <span className={clsx("inline-flex items-center gap-1", it.check ? "text-ink-3" : "text-ink-2")}>
            {it.check ? <Diamond /> : <Dot />}{it.check ? `Check: ${it.label}` : it.label}
          </span>
        </span>
      ))}
    </span>
  );
}

function WorkflowChoice({ w, selected, onSelect }: { w: Workflow; selected: boolean; onSelect: () => void }) {
  return (
    <ChoiceRow selected={selected} onSelect={onSelect} name={w.name} description={w.description} tag={w.kind === "process" ? "With a team" : "Runs on its own"}>
      <StepSequence w={w} />
    </ChoiceRow>
  );
}

function InputField({ input: i, value, onChange, error }: { input: Input_; value: unknown; onChange: (v: unknown) => void; error?: string }) {
  const id = `nw-in-${i.name}`;
  const label = i.label ?? stepName(i.name);
  const hint = i.help ? i.help.charAt(0).toUpperCase() + i.help.slice(1) : i.required ? undefined : "Optional.";
  if (i.kind === "bool") {
    return <div className="mb-4"><Toggle checked={Boolean(value)} onChange={onChange} label={label} description={i.help ?? undefined} /></div>;
  }
  if (i.kind === "choice") {
    const choices = i.choices ?? [];
    return (
      <Field label={label} hint={hint} error={error} htmlFor={id}>
        {choices.length <= 4 ? (
          <Segmented value={String(value ?? "")} onChange={onChange} items={choices.map((c) => ({ id: c, label: stepName(c) }))} />
        ) : (
          <Select id={id} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}>
            {!i.required && <option value="">None</option>}
            {choices.map((c) => <option key={c} value={c}>{stepName(c)}</option>)}
          </Select>
        )}
      </Field>
    );
  }
  if (i.kind === "int") {
    return (
      <Field label={label} hint={hint} error={error} htmlFor={id}>
        <Input id={id} type="number" className="max-w-[160px]" value={value == null ? "" : String(value)} onChange={(e) => onChange(e.target.value === "" ? "" : Number(e.target.value))} />
      </Field>
    );
  }
  if (i.kind === "text" || i.kind === "path_list") {
    return (
      <Field label={label} hint={i.kind === "path_list" ? `${hint ?? ""} One path per line.`.trim() : hint} error={error} htmlFor={id}>
        <Textarea id={id} rows={3} mono={i.kind === "path_list"} value={Array.isArray(value) ? value.join("\n") : String(value ?? "")} onChange={(e) => onChange(e.target.value)} />
      </Field>
    );
  }
  return (
    <Field label={label} hint={hint} error={error} htmlFor={id}>
      <Input id={id} mono={i.kind === "path"} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} />
    </Field>
  );
}

function WorkspaceField({ value, onChange, workspaces, leadHome, error }: {
  value: string; onChange: (v: string) => void; workspaces: { id: string; abs_path: string; description?: string; exists: boolean }[]; leadHome: string | null; error?: string;
}) {
  const known = workspaces.find((w) => w.abs_path === value);
  const [other, setOther] = useState(false);
  const hint = leadHome ? `Leave empty to work in the lead's own folder: ${leadHome}` : "The folder the work happens in.";
  if (workspaces.length > 1) {
    const sel = other || (!known && value) ? "__other" : known?.abs_path ?? "";
    return (
      <>
        <Field label="Workspace" htmlFor="nw-ws" hint={sel !== "__other" ? (known?.description || hint) : undefined} error={sel === "__other" ? undefined : error}>
          <Select id="nw-ws" value={sel} onChange={(e) => { if (e.target.value === "__other") { setOther(true); } else { setOther(false); onChange(e.target.value); } }}>
            {workspaces.map((w) => <option key={w.id} value={w.abs_path}>{w.id}{w.exists ? "" : " (missing)"}</option>)}
            <option value="__other">Another folder</option>
          </Select>
        </Field>
        {sel === "__other" && (
          <Field label="Folder" htmlFor="nw-ws-path" hint={hint} error={error}>
            <Input id="nw-ws-path" mono value={value} onChange={(e) => onChange(e.target.value)} placeholder="C:\\path\\to\\project" />
          </Field>
        )}
      </>
    );
  }
  return (
    <Field label="Workspace" htmlFor="nw-ws" hint={hint} error={error}>
      <Input id="nw-ws" mono value={value} onChange={(e) => onChange(e.target.value)} placeholder={leadHome ?? "C:\\path\\to\\project"} />
    </Field>
  );
}

function Summary({ kind, wf, team, assignments, composing }: {
  kind: "process" | "pipeline" | "none"; wf: Workflow | null; team: TeamSpec | undefined; assignments: { step: string; title: string; matched: string | null; owner: string }[]; composing: boolean;
}) {
  const roles = (team?.roles ?? []).filter((r) => r.id !== "lead");
  return (
    <Card>
      <h2 className="text-[14px] font-[650] text-ink">What will happen</h2>
      {kind === "pipeline" && wf ? (
        <>
          <p className="mt-1 text-[13px] text-ink-2">{wf.name} runs its own agents through these steps:</p>
          <ol className="mt-3 space-y-1.5 text-[13px]">
            {wf.steps.filter((s) => (s.depth ?? 0) === 0).map((s, i) => (
              <li key={s.id} className="flex items-start gap-2">
                <span className="mt-[3px] text-ink-3">{s.type === "gate" ? <Diamond /> : <Dot />}</span>
                <span className={s.type === "gate" ? "text-ink-2" : "text-ink"}>{s.type === "gate" ? "Check: " : `${i + 1}. `}{stepName(s.label ?? s.id)}</span>
              </li>
            ))}
          </ol>
        </>
      ) : kind === "process" && wf ? (
        <>
          <p className="mt-1 text-[13px] text-ink-2">{team?.name ?? "The team"} works through {wf.steps.length} steps. The checks run between them; a failed check sends the work back.</p>
          {composing ? <Skeleton className="mt-3 h-24 w-full" /> : (
            <ol className="mt-3 space-y-2 text-[13px]">
              {wf.steps.map((s, i) => {
                const a = assignments.find((x) => x.step === s.id);
                return (
                  <li key={s.id}>
                    <div className="flex items-start gap-2"><span className="mt-[3px] text-ink-3"><Dot /></span>
                      <span><span className="text-ink">{i + 1}. {s.title ?? s.id}</span>{a ? <span className="text-ink-3"> by {roleName(a.matched ?? a.owner)}</span> : null}</span></div>
                    {s.checks?.length ? <div className="ml-[17px] mt-0.5 flex items-center gap-1.5 text-[12px] text-ink-3"><Diamond />Check: {s.checks.map(checkName).join(", ")}</div> : null}
                  </li>
                );
              })}
            </ol>
          )}
        </>
      ) : (
        <>
          <p className="mt-1 text-[13px] text-ink-2">{team?.name ?? "The team"}: its lead restates the goal, plans, does the work with helpers as it sees fit, verifies it and reports.</p>
          {roles.length > 0 && <p className="mt-2 text-[13px] text-ink-2">It can bring in: {roles.map((r) => r.label || roleName(r.id)).join(", ")}.</p>}
        </>
      )}
      <p className="mt-4 border-t border-rule pt-3 text-[12.5px] text-ink-3">You can follow every step live, and the work stops to ask you when a decision is yours.</p>
    </Card>
  );
}
