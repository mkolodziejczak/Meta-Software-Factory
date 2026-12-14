// Roles: the factory's teams and the roles in them, as readable cards. Edit what a role is for,
// its instructions and whom it may hand work to or ask; add and remove roles; the team's rules.

import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Crown, Link2, Pencil, Plus, Trash2 } from "lucide-react";
import { api, type ProviderInfo, type Role, type TeamSpec } from "../../lib/api";
import { freeId } from "../../lib/v_config";
import { useFeatures } from "../../modules/registry";
import {
  Badge, Button, Callout, Card, Checkbox, Code, Dialog, Drawer, EmptyState, ErrorNote, Field, IconButton, Input, Loading, Markdown, PageHeader, Section, Select, Tabs, Textarea, Toggle,
  humanize, plural, useToast,
} from "../../ds";
import { ConfirmDialog, FactoryFrame, IndexRow, LinesInput, SaveBar } from "../parts/config-frame";
import { AssistButton, AssistDrawer } from "../parts/config-assist";

export default function Roles() {
  const { id } = useParams();
  return <FactoryFrame>{id ? <TeamPage id={id} /> : <TeamIndex />}</FactoryFrame>;
}

const roleName = (r: Role) => r.label || humanize(r.id);

function TeamIndex() {
  const q = useQuery({ queryKey: ["teams"], queryFn: api.teams });
  const [creating, setCreating] = useState(false);
  return (
    <>
      <PageHeader title="Roles" description="Who does the work. Each team has a lead who runs it and roles the lead brings in; a workflow's steps are matched to these roles when work starts."
        actions={<Button variant="primary" icon={<Plus size={15} />} onClick={() => setCreating(true)}>New team</Button>} />
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !q.data ? <Loading rows={3} /> : q.data.length === 0 ? (
        <EmptyState title="No teams yet" action={<Button icon={<Plus size={14} />} onClick={() => setCreating(true)}>New team</Button>}>A team is a lead and the roles it can bring in: an architect, a test designer, a reviewer.</EmptyState>
      ) : (
        <Card padded={false} className="divide-y divide-rule">
          {q.data.map((t) => {
            const roles = t.roles.filter((r) => r.id !== "lead");
            return (
              <IndexRow key={t.id} to={`/factory/roles/${t.id}`} title={t.name} meta={roles.length ? `a lead and ${plural(roles.length, "role")}` : "a lead working alone"}
                aside={t.problems?.length ? <Badge tone="warn">{plural(t.problems.length, "problem")}</Badge> : undefined}>
                {t.description && <p className="line-clamp-2 max-w-[76ch]">{t.description}</p>}
                {roles.length > 0 && <p className="mt-1.5 text-[12.5px] text-ink-3">{roles.map(roleName).join(", ")}</p>}
              </IndexRow>
            );
          })}
        </Card>
      )}
      <NewTeamDialog open={creating} onClose={() => setCreating(false)} teams={q.data ?? []} />
    </>
  );
}

function NewTeamDialog({ open, onClose, teams, from }: { open: boolean; onClose: () => void; teams: TeamSpec[]; from?: TeamSpec }) {
  const nav = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const [template, setTemplate] = useState("");
  useEffect(() => { if (open) { setName(from ? `${from.name} (copy)` : ""); setTemplate(from?.id ?? ""); } }, [open, from]);
  const m = useMutation({
    mutationFn: () => api.createTeam({ id: freeId(name, teams.map((t) => t.id)), name: name.trim(), template: template || null }),
    onSuccess: (t) => { qc.invalidateQueries({ queryKey: ["teams"] }); toast(template ? "Copied" : "Created", "pass"); onClose(); nav(`/factory/roles/${t.id}`); },
    onError: (e) => toast(`Not created: ${(e as Error).message}`, "fail"),
  });
  return (
    <Dialog open={open} onClose={onClose} title={from ? `Copy ${from.name}` : "New team"} description="Start with a lead; add the roles it should be able to bring in."
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={m.isPending} disabled={!name.trim()} onClick={() => m.mutate()}>{from ? "Make a copy" : "Create team"}</Button></>}>
      <Field label="Name" htmlFor="team-name"><Input id="team-name" autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="Frontend team" onKeyDown={(e) => { if (e.key === "Enter" && name.trim()) m.mutate(); }} /></Field>
      {!from && (
        <Field label="Start from" htmlFor="team-from">
          <Select id="team-from" value={template} onChange={(e) => setTemplate(e.target.value)}>
            <option value="">Nothing, just a lead</option>
            {teams.map((t) => <option key={t.id} value={t.id}>A copy of {t.name}</option>)}
          </Select>
        </Field>
      )}
    </Dialog>
  );
}

type Tab = "roles" | "rules" | "about";

function TeamPage({ id }: { id: string }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const toast = useToast();
  const q = useQuery({ queryKey: ["team", id], queryFn: () => api.team(id) });
  const all = useQuery({ queryKey: ["teams"], queryFn: api.teams });
  const providers = useQuery({ queryKey: ["providers"], queryFn: api.providers });
  const [t, setT] = useState<TeamSpec | null>(null);
  const [dirty, setDirty] = useState(false);
  const [tab, setTab] = useState<Tab>("roles");
  const [editing, setEditing] = useState<string | null>(null);
  const [assist, setAssist] = useState(false);
  const [copying, setCopying] = useState(false);
  const [deleting, setDeleting] = useState(false);
  useEffect(() => { if (q.data && !dirty) setT(q.data); }, [q.data, dirty]);
  const update = (patch: Partial<TeamSpec>) => { setT((x) => (x ? { ...x, ...patch } : x)); setDirty(true); };
  const save = useMutation({
    mutationFn: () => api.saveTeam(id, t!),
    onSuccess: (s) => { setDirty(false); setT(s); qc.setQueryData(["team", id], s); qc.invalidateQueries({ queryKey: ["teams"] }); toast("Team saved", "pass"); },
    onError: (e) => toast(`Not saved: ${(e as Error).message}`, "fail"),
  });
  const del = useMutation({
    mutationFn: () => api.deleteTeam(id),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["teams"] }); toast("Team deleted", "pass"); nav("/factory/roles"); },
    onError: (e) => toast(`Not deleted: ${(e as Error).message}`, "fail"),
  });
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!t) return <Loading rows={5} />;
  const roles = t.roles.filter((r) => r.id !== "lead");
  const lead = t.roles.find((r) => r.id === "lead");
  const setRole = (rid: string, patch: Partial<Role>) => update({ roles: t.roles.map((r) => (r.id === rid ? { ...r, ...patch } : r)) });
  const addRole = () => {
    const rid = freeId("new role", t.roles.map((r) => r.id));
    update({ roles: [...t.roles, { id: rid, label: "", description: "", instructions: "", reports_to: "lead", may_delegate_to: [], may_consult: [] }] });
    setEditing(rid);
  };
  const removeRole = (rid: string) => {
    update({
      roles: t.roles.filter((r) => r.id !== rid).map((r) => ({ ...r, may_consult: (r.may_consult ?? []).filter((x) => x !== rid), may_delegate_to: (r.may_delegate_to ?? []).filter((x) => x !== rid), reports_to: r.reports_to === rid ? "lead" : r.reports_to })),
      channels: t.channels.filter((c) => c.to !== rid && c.from !== rid),
      teams: t.teams.filter((x) => x.lead !== rid).map((x) => ({ ...x, members: x.members.filter((m) => m !== rid) })),
    });
    setEditing(null);
  };
  const problems = t.problems ?? [];
  const names = Object.fromEntries(t.roles.map((r) => [r.id, r.id === "lead" ? "the lead" : roleName(r)]));
  const editRole = editing ? t.roles.find((r) => r.id === editing) : undefined;

  return (
    <>
      <PageHeader back={<Link to="/factory/roles" className="hover:text-ink hover:underline">Roles</Link>} title={t.name} description={t.description || undefined}
        meta={<><span>{roles.length ? `A lead and ${plural(roles.length, "role")}` : "A lead working alone"}</span>{!!t.processes?.length && <span>Usual team for {plural(t.processes.length, "workflow")}</span>}{t.runs ? <span>{plural(t.runs, "run")}</span> : null}</>}
        actions={<>
          <AssistButton onClick={() => setAssist(true)} />
          <IconButton label="Make a copy" onClick={() => setCopying(true)}><Copy size={15} /></IconButton>
          <IconButton label="Delete this team" onClick={() => setDeleting(true)}><Trash2 size={15} /></IconButton>
        </>} />
      {problems.length > 0 && !dirty && <div className="mb-6"><Callout tone="warn" title="This team has problems">{problems.join("; ")}</Callout></div>}
      <Tabs className="mb-6" value={tab} onChange={setTab} items={[{ id: "roles", label: "Roles", count: roles.length + 1 }, { id: "rules", label: "Team rules", count: t.rules.length || undefined }, { id: "about", label: "About" }]} />

      {tab === "roles" && (
        <>
          <Card className="mb-4">
            <div className="flex items-start gap-3">
              <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand-soft text-brand-ink"><Crown size={14} /></span>
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline gap-3"><span className="text-[15px] font-[650] text-ink">The lead</span><span className="text-[12.5px] text-ink-3">{lead?.ref ? `the standing agent ${lead.ref}` : "runs the team"}</span></div>
                <p className="mt-1 max-w-[76ch] text-[13px] text-ink-2">Reads the work, brings in the roles below, checks what they return and writes the report. Every role reports to the lead unless it says otherwise.</p>
                {t.lead_instructions ? <div className="mt-3 max-w-[76ch] text-[13px]"><div className="mb-1 text-[12px] text-ink-3">Your notes for the lead</div><div className="line-clamp-6"><Markdown text={t.lead_instructions} /></div></div> : null}
              </div>
              <Button size="sm" icon={<Pencil size={13} />} onClick={() => setEditing("lead")}>Edit</Button>
            </div>
          </Card>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {roles.map((r) => <RoleCard key={r.id} r={r} names={names} onEdit={() => setEditing(r.id)} />)}
            <button type="button" onClick={addRole} className="flex min-h-[120px] flex-col items-center justify-center gap-1.5 rounded-[var(--radius-md)] border border-dashed border-rule-strong text-[13.5px] text-ink-2 transition-colors hover:border-brand hover:bg-surface hover:text-ink">
              <Plus size={16} />Add a role
            </button>
          </div>
        </>
      )}

      {tab === "rules" && (
        <div className="max-w-[76ch]">
          <Field label="How this team works" htmlFor="team-rules" hint="One per line. Every role follows them whatever the workflow.">
            <LinesInput id="team-rules" rows={8} value={t.rules} onChange={(rules) => update({ rules })} placeholder="Everything a role returns is a claim; verify it before building on it." />
          </Field>
          <Field label="How the lead proves the work is done" htmlFor="team-verif" hint="Used when the workflow does not say.">
            <Textarea id="team-verif" rows={3} value={t.verification} onChange={(e) => update({ verification: e.target.value })} placeholder="Check the result the way the person who asked would." />
          </Field>
          <div className="mb-5"><Toggle checked={t.shared_board ?? true} onChange={(shared_board) => update({ shared_board })} label="Shared notice board" description="Every role may post short notices for the others: what it is changing, a fact they need, a blocker. Off: only direct lines and the lead carry messages." /></div>
          {t.channels.length > 0 && (
            <Section title="Direct lines" description="Who may message whom while working. Set by “may consult” and “may hand work to” on each role.">
              <ul className="space-y-1 text-[13px] text-ink-2">
                {t.channels.map((c, i) => <li key={i}><span className="text-ink">{names[c.from] ?? c.from}</span> {c.kind === "delegate" ? "may hand work to" : c.kind === "consult" ? "may ask" : c.kind === "report" ? "reports to" : "announces to"} <span className="text-ink">{names[c.to] ?? c.to}</span>{c.note ? `: ${c.note}` : ""}</li>)}
              </ul>
            </Section>
          )}
        </div>
      )}

      {tab === "about" && <TeamAbout t={t} update={update} providers={providers.data ?? []} />}

      <SaveBar dirty={dirty} busy={save.isPending} onSave={() => save.mutate()} onDiscard={() => { setDirty(false); setT(q.data ?? null); setEditing(null); }} label="Save team" />
      <Drawer open={!!editRole} onClose={() => setEditing(null)} width={600} title={editRole?.id === "lead" ? "The lead" : editRole ? (roleName(editRole) || "New role") : ""}>
        {editRole && (editRole.id === "lead"
          ? <LeadEditor t={t} update={update} onDone={() => setEditing(null)} />
          : <RoleEditor r={editRole} t={t} providers={providers.data ?? []} onChange={(patch) => setRole(editRole.id, patch)} onRemove={() => removeRole(editRole.id)} onDone={() => setEditing(null)} />)}
      </Drawer>
      <AssistDrawer open={assist} onClose={() => setAssist(false)} kind="team" id={id} name={t.name} current={t} onApply={(d) => update({ ...(d as Partial<TeamSpec>), id })} />
      <NewTeamDialog open={copying} onClose={() => setCopying(false)} teams={all.data ?? []} from={t} />
      <ConfirmDialog open={deleting} onClose={() => setDeleting(false)} title={`Delete ${t.name}?`} confirm="Delete team" busy={del.isPending} onConfirm={() => del.mutate()}>
        Its roles go with it. Work already done by this team keeps its history.
      </ConfirmDialog>
    </>
  );
}

function RoleCard({ r, names, onEdit }: { r: Role; names: Record<string, string>; onEdit: () => void }) {
  const list = (ids?: string[]) => (ids ?? []).map((x) => names[x] ?? x).join(", ");
  return (
    <Card className="flex flex-col">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            {r.ref && <Link2 size={14} className="text-wait" aria-label="Standing agent" />}
            <span className="text-[15px] font-[650] text-ink">{roleName(r) || <span className="text-ink-3">Unnamed role</span>}</span>
          </div>
          <p className="mt-1 text-[13px] text-ink-2">{r.description || (r.ref ? "A standing agent this team can reach." : <span className="text-ink-3">Not described yet: the lead reads this to decide whom to bring in.</span>)}</p>
        </div>
        <Button size="sm" icon={<Pencil size={13} />} onClick={onEdit} aria-label={`Edit ${roleName(r)}`}>Edit</Button>
      </div>
      {r.instructions ? <div className="mt-3 line-clamp-4 border-l-2 border-rule pl-3 text-[12.5px] text-ink-2">{r.instructions}</div> : null}
      <div className="mt-auto space-y-0.5 pt-3 text-[12.5px] text-ink-3">
        {r.reports_to && r.reports_to !== "lead" && <div>Reports to {names[r.reports_to] ?? r.reports_to}</div>}
        {!!r.may_delegate_to?.length && <div>May hand work to {list(r.may_delegate_to)}</div>}
        {!!r.may_consult?.length && <div>May ask {list(r.may_consult)}</div>}
        {(r.provider || r.model) && <div>Works on {humanize(r.provider ?? "")} {r.model ?? ""}</div>}
      </div>
    </Card>
  );
}

function LeadEditor({ t, update, onDone }: { t: TeamSpec; update: (p: Partial<TeamSpec>) => void; onDone: () => void }) {
  return (
    <div>
      <p className="mb-4 text-[13px] text-ink-2">The factory briefs the lead on how to run a team. Add how you want this team run: how much to delegate, what to verify and how, what never to do.</p>
      <Field label="Notes for the lead" htmlFor="lead-notes"><Textarea id="lead-notes" rows={14} value={t.lead_instructions} onChange={(e) => update({ lead_instructions: e.target.value })} /></Field>
      <div className="flex justify-end"><Button variant="primary" onClick={onDone}>Done</Button></div>
      <p className="mt-3 text-[12.5px] text-ink-3">Changes are kept in the page; save the team to keep them.</p>
    </div>
  );
}

function RoleEditor({ r, t, providers, onChange, onRemove, onDone }: { r: Role; t: TeamSpec; providers: ProviderInfo[]; onChange: (p: Partial<Role>) => void; onRemove: () => void; onDone: () => void }) {
  const has = useFeatures();
  const others = t.roles.filter((x) => x.id !== r.id && x.id !== "lead" && !x.ref);
  const [confirm, setConfirm] = useState(false);
  const fid = `role-${r.id}`;
  if (r.ref) {
    return (
      <div>
        <p className="text-[13px] text-ink-2">{r.description || "A standing agent this team can reach."}</p>
        <p className="mt-3 text-[13px] text-ink-2">Its brief, memory and tools belong to the agent itself{has("standing_agents") ? <>: change them on <Link className="text-brand-ink hover:underline" to={`/factory/standing-agents/${r.ref}`}>Standing agents</Link>.</> : "."}</p>
        <div className="mt-6 flex justify-between"><Button variant="danger" icon={<Trash2 size={14} />} onClick={() => setConfirm(true)}>Remove from the team</Button><Button variant="primary" onClick={onDone}>Done</Button></div>
        <ConfirmDialog open={confirm} onClose={() => setConfirm(false)} title="Remove this agent from the team?" confirm="Remove" onConfirm={() => { setConfirm(false); onRemove(); }}>The agent itself stays; this team just cannot reach it any more.</ConfirmDialog>
      </div>
    );
  }
  const pick = (key: "may_consult" | "may_delegate_to", id: string, on: boolean) => onChange({ [key]: on ? [...(r[key] ?? []), id] : (r[key] ?? []).filter((x) => x !== id) });
  const prov = providers.find((p) => p.id === r.provider);
  return (
    <div>
      <div className="grid grid-cols-1 gap-x-4 sm:grid-cols-2">
        <Field label="Name" htmlFor={`${fid}-l`}><Input id={`${fid}-l`} value={r.label ?? ""} placeholder="Test designer" autoFocus={!r.label} onChange={(e) => onChange({ label: e.target.value })} /></Field>
        <Field label="Reports to" htmlFor={`${fid}-rt`}>
          <Select id={`${fid}-rt`} value={r.reports_to ?? ""} onChange={(e) => onChange({ reports_to: e.target.value || null })}>
            <option value="lead">The lead</option>
            {others.map((o) => <option key={o.id} value={o.id}>{roleName(o)}</option>)}
            <option value="">Nobody</option>
          </Select>
        </Field>
      </div>
      <Field label="What it is for" htmlFor={`${fid}-d`} hint="One line. The lead reads it when deciding whom to bring in, and workflow steps are matched to it.">
        <Input id={`${fid}-d`} value={r.description ?? ""} placeholder="Writes behavioural tests from the spec before any code exists" onChange={(e) => onChange({ description: e.target.value })} />
      </Field>
      <Field label="Instructions" htmlFor={`${fid}-i`} hint="What this role does, how it works and what it returns. Write it as you would brief a person.">
        <Textarea id={`${fid}-i`} rows={12} value={r.instructions ?? ""} onChange={(e) => onChange({ instructions: e.target.value })} />
      </Field>
      {others.length > 0 && (
        <div className="grid grid-cols-1 gap-x-4 sm:grid-cols-2">
          <Field label="May ask" hint="Roles it can put questions to while working.">
            <div className="space-y-1.5">{others.map((o) => <div key={o.id}><Checkbox checked={(r.may_consult ?? []).includes(o.id)} onChange={(on) => pick("may_consult", o.id, on)} label={roleName(o)} /></div>)}</div>
          </Field>
          <Field label="May hand work to" hint="When it does a step itself.">
            <div className="space-y-1.5">{others.map((o) => <div key={o.id}><Checkbox checked={(r.may_delegate_to ?? []).includes(o.id)} onChange={(on) => pick("may_delegate_to", o.id, on)} label={roleName(o)} /></div>)}</div>
          </Field>
        </div>
      )}
      <details className="mb-4">
        <summary className="cursor-pointer text-[13px] text-ink-2 hover:text-ink">Coding agent and model for this role</summary>
        <div className="mt-3 grid grid-cols-1 gap-x-4 sm:grid-cols-2">
          <Field label="Coding agent" htmlFor={`${fid}-p`}>
            <Select id={`${fid}-p`} value={r.provider ?? ""} onChange={(e) => onChange({ provider: e.target.value || null, model: null })}>
              <option value="">The team's ({t.defaults.provider ? humanize(t.defaults.provider) : "the factory default"})</option>
              {providers.map((p) => <option key={p.id} value={p.id}>{p.label}{p.installed ? "" : " (not installed)"}</option>)}
            </Select>
          </Field>
          <Field label="Model" htmlFor={`${fid}-m`} hint={r.provider ? "Empty: that coding agent's default." : undefined}>
            <Input id={`${fid}-m`} list={`${fid}-models`} value={r.model ?? ""} placeholder={t.defaults.model || "inherited"} onChange={(e) => onChange({ model: e.target.value || null })} />
            <datalist id={`${fid}-models`}>{prov?.suggested_models.map((m) => <option key={m} value={m} />)}</datalist>
          </Field>
        </div>
      </details>
      <p className="mb-5 text-[12.5px] text-ink-3">Its id is <Code>{r.id}</Code>.</p>
      <div className="flex items-center justify-between">
        <Button variant="danger" icon={<Trash2 size={14} />} onClick={() => setConfirm(true)}>Remove role</Button>
        <Button variant="primary" onClick={onDone}>Done</Button>
      </div>
      <p className="mt-3 text-right text-[12.5px] text-ink-3">Save the team to keep your changes.</p>
      <ConfirmDialog open={confirm} onClose={() => setConfirm(false)} title={`Remove ${roleName(r) || "this role"}?`} confirm="Remove role" onConfirm={() => { setConfirm(false); onRemove(); }}>
        Steps meant for it go to the lead or the closest other role. Nothing is saved until you save the team.
      </ConfirmDialog>
    </div>
  );
}

function TeamAbout({ t, update, providers }: { t: TeamSpec; update: (p: Partial<TeamSpec>) => void; providers: ProviderInfo[] }) {
  const has = useFeatures();
  const ledByAgent = !!t.roles.find((r) => r.id === "lead")?.ref;
  const prov = providers.find((p) => p.id === t.defaults.provider);
  return (
    <div className="max-w-[76ch]">
      <Field label="Name" htmlFor="team-n"><Input id="team-n" value={t.name} onChange={(e) => update({ name: e.target.value })} /></Field>
      <Field label="What it is for" htmlFor="team-d"><Textarea id="team-d" rows={3} value={t.description} onChange={(e) => update({ description: e.target.value })} /></Field>
      <div className="grid grid-cols-1 gap-x-4 sm:grid-cols-2">
        <Field label="Coding agent for every role" htmlFor="team-p" hint="A role can still pick its own.">
          <Select id="team-p" value={t.defaults.provider} onChange={(e) => update({ defaults: { ...t.defaults, provider: e.target.value, model: "" } })}>
            <option value="">The factory default</option>
            {providers.map((p) => <option key={p.id} value={p.id}>{p.label}{p.installed ? "" : " (not installed)"}</option>)}
          </Select>
        </Field>
        <Field label="Model" htmlFor="team-m">
          <Input id="team-m" list="team-models" value={t.defaults.model} placeholder={t.defaults.provider ? "its default" : "the factory's"} onChange={(e) => update({ defaults: { ...t.defaults, model: e.target.value } })} />
          <datalist id="team-models">{prov?.suggested_models.map((m) => <option key={m} value={m} />)}</datalist>
        </Field>
      </div>
      {!ledByAgent && (
        <div className="mb-4">
          <Toggle checked={t.memory ?? false} onChange={(memory) => update({ memory })} label="Remember across runs"
            description={`The lead starts every run with the team's memory and a journal of its past runs.${has("backlog") ? " The team also gets a backlog." : ""} Leave off for a team that works on unrelated things.`} />
          {t.memory && <Field className="ml-12 mt-3" label="Where the memory lives" htmlFor="team-home" hint="Outside the repository, so it never lands in git."><Input id="team-home" mono value={t.home ?? ""} placeholder={`~/SwarmTeams/${t.id}`} onChange={(e) => update({ home: e.target.value })} /></Field>}
        </div>
      )}
      <p className="text-[12.5px] text-ink-3">Its id is <Code>{t.id}</Code>; agents and the command line use it.</p>
    </div>
  );
}
