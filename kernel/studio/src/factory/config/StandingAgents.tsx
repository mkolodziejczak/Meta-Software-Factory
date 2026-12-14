// Standing agents: agents that exist on their own, with a home folder for their memory and
// journal, their own tools and remit. Teams can consult them; you can ask them directly.

import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { api, type SharedAgent } from "../../lib/api";
import { freeId } from "../../lib/v_config";
import { useFeatures } from "../../modules/registry";
import {
  Button, Card, Code, CodeBlock, Dialog, EmptyState, ErrorNote, Field, IconButton, Input, Loading, PageHeader, Section, Segmented, Select, Status, Tabs, Textarea,
  humanize, money, since, useToast,
} from "../../ds";
import { ConfirmDialog, FactoryFrame, IndexRow, LinesInput, SaveBar } from "../parts/config-frame";
import { AssistButton, AssistDrawer } from "../parts/config-assist";

export default function StandingAgents() {
  const { id } = useParams();
  const has = useFeatures();
  return (
    <FactoryFrame>
      {!has("standing_agents") ? (
        <><PageHeader title="Standing agents" /><EmptyState title="Standing agents are off in this factory">The metafactory switches them on with the standing agents module.</EmptyState></>
      ) : id ? <AgentPage id={id} /> : <AgentIndex />}
    </FactoryFrame>
  );
}

const nameOf = (a: SharedAgent) => a.label || humanize(a.id);

function AgentIndex() {
  const q = useQuery({ queryKey: ["agents"], queryFn: api.agents });
  const [creating, setCreating] = useState(false);
  return (
    <>
      <PageHeader title="Standing agents" description="Agents that exist on their own: a home folder for their memory and journal, their own tools and remit. Teams consult them; you can ask them directly."
        actions={<Button variant="primary" icon={<Plus size={15} />} onClick={() => setCreating(true)}>New standing agent</Button>} />
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !q.data ? <Loading rows={3} /> : q.data.length === 0 ? (
        <EmptyState title="No standing agents yet" action={<Button icon={<Plus size={14} />} onClick={() => setCreating(true)}>New standing agent</Button>}>
          A standing agent keeps knowledge between runs: a release manager who knows every past release, a dependency watcher, a domain expert the teams can ask.
        </EmptyState>
      ) : (
        <Card padded={false} className="divide-y divide-rule">
          {q.data.map((a) => (
            <IndexRow key={a.id} to={`/factory/standing-agents/${a.id}`} title={nameOf(a)} meta={a.used_by?.length ? `reached by ${a.used_by.join(", ")}` : "no team reaches it yet"}>
              {a.description && <p className="line-clamp-2 max-w-[76ch]">{a.description}</p>}
              <p className="mt-1 font-mono text-[12px] text-ink-3">{a.home}</p>
            </IndexRow>
          ))}
        </Card>
      )}
      <NewAgentDialog open={creating} onClose={() => setCreating(false)} taken={(q.data ?? []).map((a) => a.id)} />
    </>
  );
}

function NewAgentDialog({ open, onClose, taken }: { open: boolean; onClose: () => void; taken: string[] }) {
  const nav = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  useEffect(() => { if (open) { setName(""); setDesc(""); } }, [open]);
  const m = useMutation({
    mutationFn: () => {
      const id = freeId(name, taken);
      return api.saveAgent(id, { id, label: name.trim(), description: desc.trim(), home: `~/FactoryAgents/${id}`, instructions: "", rules: [], remit: "", tools: null, provider: null, model: null });
    },
    onSuccess: (a) => { qc.invalidateQueries({ queryKey: ["agents"] }); toast("Standing agent created", "pass"); onClose(); nav(`/factory/standing-agents/${a.id}`); },
    onError: (e) => toast(`Not created: ${(e as Error).message}`, "fail"),
  });
  return (
    <Dialog open={open} onClose={onClose} title="New standing agent" description="Give it a name and say what it knows; you write its brief next."
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={m.isPending} disabled={!name.trim()} onClick={() => m.mutate()}>Create agent</Button></>}>
      <Field label="Name" htmlFor="sa-name"><Input id="sa-name" autoFocus value={name} placeholder="Release manager" onChange={(e) => setName(e.target.value)} /></Field>
      <Field label="What it knows and does" htmlFor="sa-desc" hint="One line; leads read it when deciding whether to ask it."><Input id="sa-desc" value={desc} placeholder="Knows every past release and what broke in it" onChange={(e) => setDesc(e.target.value)} /></Field>
    </Dialog>
  );
}

type Tab = "brief" | "memory" | "setup";

function AgentPage({ id }: { id: string }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const toast = useToast();
  const has = useFeatures();
  const q = useQuery({ queryKey: ["agent", id], queryFn: () => api.agent(id) });
  const providers = useQuery({ queryKey: ["providers"], queryFn: api.providers });
  const [a, setA] = useState<SharedAgent | null>(null);
  const [dirty, setDirty] = useState(false);
  const [tab, setTab] = useState<Tab>("brief");
  const [assist, setAssist] = useState(false);
  const [deleting, setDeleting] = useState(false);
  useEffect(() => { if (q.data && !dirty) setA(q.data); }, [q.data, dirty]);
  const set = (p: Partial<SharedAgent>) => { setA((x) => (x ? { ...x, ...p } : x)); setDirty(true); };
  const save = useMutation({
    mutationFn: () => api.saveAgent(id, a!),
    onSuccess: (s) => { setDirty(false); setA(s); qc.setQueryData(["agent", id], s); qc.invalidateQueries({ queryKey: ["agents"] }); toast("Agent saved", "pass"); },
    onError: (e) => toast(`Not saved: ${(e as Error).message}`, "fail"),
  });
  const del = useMutation({
    mutationFn: () => api.deleteAgent(id),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["agents"] }); toast("Agent deleted", "pass"); nav("/factory/standing-agents"); },
    onError: (e) => toast(`Not deleted: ${(e as Error).message}`, "fail"),
  });
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!a) return <Loading rows={5} />;
  const prov = providers.data?.find((p) => p.id === a.provider);
  return (
    <>
      <PageHeader back={<Link to="/factory/standing-agents" className="hover:text-ink hover:underline">Standing agents</Link>} title={nameOf(a)} description={a.description || undefined}
        meta={<><span>Lives in <Code>{a.home}</Code></span><span>{a.home_exists ? "home exists" : "home is created on its first run"}</span>{has("backlog") && <Link className="text-brand-ink hover:underline" to={`/backlog?owner=${encodeURIComponent(`agent:${a.id}`)}`}>Its backlog</Link>}</>}
        actions={<><AssistButton onClick={() => setAssist(true)} /><IconButton label="Delete this agent" onClick={() => setDeleting(true)}><Trash2 size={15} /></IconButton></>} />
      <Tabs className="mb-6" value={tab} onChange={setTab} items={[{ id: "brief", label: "Brief" }, { id: "memory", label: "Memory and journal" }, { id: "setup", label: "Tools and coding agent" }]} />
      {tab === "brief" && (
        <div className="max-w-[76ch]">
          <div className="grid grid-cols-1 gap-x-4 sm:grid-cols-2">
            <Field label="Name" htmlFor="sa-l"><Input id="sa-l" value={a.label ?? ""} onChange={(e) => set({ label: e.target.value })} /></Field>
            <Field label="Home folder" htmlFor="sa-h" hint="Its memory, journal and backlog. Outside the repository."><Input id="sa-h" mono value={a.home} onChange={(e) => set({ home: e.target.value })} /></Field>
          </div>
          <Field label="What it knows and does" htmlFor="sa-d" hint="One line; leads read it when deciding whether to ask it."><Input id="sa-d" value={a.description} onChange={(e) => set({ description: e.target.value })} /></Field>
          <Field label="Brief" htmlFor="sa-i" hint="What it does and how, including how it keeps its memory."><Textarea id="sa-i" rows={12} value={a.instructions} onChange={(e) => set({ instructions: e.target.value })} /></Field>
          <Field label="Remit" htmlFor="sa-r" hint="What a team may hand it to do. When a team only asks, it never acts."><Textarea id="sa-r" rows={3} value={a.remit} onChange={(e) => set({ remit: e.target.value })} /></Field>
          <Field label="At the start of every session" htmlFor="sa-p" hint="What to check or re-read first, beyond its memory and journal (which it always gets)."><Textarea id="sa-p" rows={2} value={a.prime ?? ""} onChange={(e) => set({ prime: e.target.value })} /></Field>
          <Field label="Rules it always follows" htmlFor="sa-ru" hint="One per line."><LinesInput id="sa-ru" rows={4} value={a.rules} onChange={(rules) => set({ rules })} /></Field>
        </div>
      )}
      {tab === "memory" && <Journal id={id} dirty={dirty} />}
      {tab === "setup" && (
        <div className="max-w-[76ch]">
          <Field label="What it may do">
            <Segmented value={a.permission_mode ?? ""} onChange={(m) => set({ permission_mode: (m || null) as SharedAgent["permission_mode"] })}
              items={[{ id: "", label: "As the run allows" }, { id: "default", label: "Only the listed tools" }, { id: "accept_edits", label: "Edit files" }, { id: "bypass", label: "Anything" }]} />
          </Field>
          <Field label="Tools" htmlFor="sa-t" hint="Comma-separated. Empty: the factory's default tools."><Input id="sa-t" mono value={(a.tools ?? []).join(", ")} placeholder="Read, Write, Edit, Bash, WebSearch" onChange={(e) => set({ tools: e.target.value.trim() ? e.target.value.split(",").map((x) => x.trim()).filter(Boolean) : null })} /></Field>
          <div className="grid grid-cols-1 gap-x-4 sm:grid-cols-2">
            <Field label="Coding agent" htmlFor="sa-pr">
              <Select id="sa-pr" value={a.provider ?? ""} onChange={(e) => set({ provider: e.target.value || null, model: null })}>
                <option value="">The factory default</option>
                {providers.data?.map((p) => <option key={p.id} value={p.id}>{p.label}{p.installed ? "" : " (not installed)"}</option>)}
              </Select>
            </Field>
            <Field label="Model" htmlFor="sa-m"><Input id="sa-m" mono list="sa-models" value={a.model ?? ""} placeholder="its default" onChange={(e) => set({ model: e.target.value || null })} /><datalist id="sa-models">{prov?.suggested_models.map((m) => <option key={m} value={m} />)}</datalist></Field>
          </div>
          <Field label="Connections (MCP config)" htmlFor="sa-mcp" hint="A file in the agent's folder, such as mcp.json."><Input id="sa-mcp" mono value={a.mcp_config ?? ""} onChange={(e) => set({ mcp_config: e.target.value || null })} /></Field>
          <p className="text-[12.5px] text-ink-3">Its id is <Code>{a.id}</Code>; other agents reach it with <Code>swarm ask {a.id}</Code>.</p>
        </div>
      )}
      <SaveBar dirty={dirty} busy={save.isPending} onSave={() => save.mutate()} onDiscard={() => { setDirty(false); setA(q.data ?? null); }} label="Save agent" />
      <AssistDrawer open={assist} onClose={() => setAssist(false)} kind="agent" id={id} name={nameOf(a)} current={a} onApply={(d) => set({ ...(d as Partial<SharedAgent>), id })} />
      <ConfirmDialog open={deleting} onClose={() => setDeleting(false)} title={`Delete ${nameOf(a)}?`} confirm="Delete agent" busy={del.isPending} onConfirm={() => del.mutate()}>
        Its definition goes; its home folder with its memory and journal is kept on disk. Teams that reach it will report it missing.
      </ConfirmDialog>
    </>
  );
}

function Journal({ id, dirty }: { id: string; dirty: boolean }) {
  const q = useQuery({ queryKey: ["agent-journal", id], queryFn: () => api.agentJournal(id), refetchInterval: 15000 });
  const [prime, setPrime] = useState(false);
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  const j = q.data;
  if (!j) return <Loading rows={3} />;
  return (
    <>
      {dirty && <p className="mb-4 text-[12.5px] text-ink-3">Showing what is saved; your unsaved changes are not in it yet.</p>}
      <Section title="Memory" description={j.home_exists ? <>Files in <Code>{j.home}/memory</Code>, read at the start of every session.</> : "Its home does not exist yet; it is created on the first run."}
        actions={j.prime_preview ? <Button size="sm" variant="ghost" onClick={() => setPrime(!prime)}>{prime ? "Hide what it starts with" : "What it starts with"}</Button> : undefined}>
        {prime && j.prime_preview && <div className="mb-4"><CodeBlock text={j.prime_preview} maxHeight={360} /></div>}
        {j.memory_files.length ? <ul className="space-y-1 font-mono text-[12.5px] text-ink-2">{j.memory_files.map((f) => <li key={f}>{f}</li>)}</ul> : <p className="text-[13px] text-ink-3">No memory files yet.</p>}
      </Section>
      <Section title="Journal" description="A line for every session, written for it whatever it writes itself.">
        {j.entries.length ? (
          <Card padded={false} className="divide-y divide-rule">
            {j.entries.map((e) => (
              <Link key={e.run_id} to={`/work/${e.run_id}`} className="block px-5 py-3 hover:bg-hover">
                <div className="flex items-center gap-3 text-[12.5px] text-ink-3"><Status status={e.status} /><span>{humanize(e.kind)}</span><span>{since(e.ts)}</span>{e.cost_usd != null && <span>{money(e.cost_usd)}</span>}</div>
                <div className="mt-0.5 truncate text-[13.5px] text-ink">{e.task.split("\n")[0]}</div>
                {e.summary && <div className="line-clamp-2 text-[13px] text-ink-2">{e.summary}</div>}
              </Link>
            ))}
          </Card>
        ) : <p className="text-[13px] text-ink-3">No sessions yet.</p>}
      </Section>
    </>
  );
}
