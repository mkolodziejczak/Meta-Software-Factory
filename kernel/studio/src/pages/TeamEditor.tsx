import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowLeft, Check, Link2, Play, Plus, Save, Trash2 } from "lucide-react";
import { api, type Role, type TeamSpec } from "../lib/api";
import { CopyId, Field, Lines, MultiPick, Problems, Prose, slug, useStudioCodingAgent } from "../components/ui";
import { TeamCanvas, type Selection } from "../components/TeamCanvas";
import { AssistButton, AssistPanel, useAssistOpen } from "../components/AssistPanel";

type Section = "roster" | "how" | "settings";

export default function TeamEditor() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["team", id], queryFn: () => api.team(id) });
  const providers = useQuery({ queryKey: ["providers"], queryFn: api.providers });
  const studioAgent = useStudioCodingAgent();
  const shared = useQuery({ queryKey: ["agents"], queryFn: api.agents });
  const [t, setT] = useState<TeamSpec | null>(null);
  const [dirty, setDirty] = useState(false);
  const [section, setSection] = useState<Section>("roster");
  const [selection, setSelection] = useState<Selection>(null);
  const [assist, setAssist] = useAssistOpen();
  const sel = selection?.kind === "role" ? selection.id : null;
  const setSel = (id: string | null) => setSelection(id ? { kind: "role", id } : null);

  useEffect(() => { if (q.data && !dirty) setT(q.data); }, [q.data, dirty]);
  const update = (patch: Partial<TeamSpec>) => { setT((x) => (x ? { ...x, ...patch } : x)); setDirty(true); };
  const save = useMutation({
    mutationFn: () => api.saveTeam(id, t!),
    onSuccess: (saved) => { setDirty(false); setT(saved); qc.invalidateQueries({ queryKey: ["teams"] }); qc.invalidateQueries({ queryKey: ["team", id] }); },
  });
  const del = useMutation({ mutationFn: () => api.deleteTeam(id), onSuccess: () => { qc.invalidateQueries({ queryKey: ["teams"] }); nav("/"); } });

  if (!t) return <div className="p-6 text-ink-3">{q.isError ? (q.error as Error).message : "Loading…"}</div>;
  const roles = t.roles.filter((r) => r.id !== "lead");
  const lead = t.roles.find((r) => r.id === "lead");
  const setRole = (rid: string, patch: Partial<Role>) => update({ roles: t.roles.map((r) => (r.id === rid ? { ...r, ...patch } : r)) });
  const others = (rid: string) => t.roles.filter((x) => x.id !== rid);
  // Membership follows the reporting line.
  const setReportsTo = (rid: string, to: string | null) => {
    const joins = to ? t.teams.find((st) => st.lead === to) : undefined;
    update({
      roles: t.roles.map((x) => (x.id === rid ? { ...x, reports_to: to } : x)),
      teams: t.teams.map((st) => {
        if (st.lead === rid) return st;
        if (joins && st.id === joins.id) return { ...st, members: Array.from(new Set([...st.members, rid])) };
        if (joins || to === "lead" || to === null) return { ...st, members: st.members.filter((m) => m !== rid) };
        return st;
      }),
    });
  };
  const channelKind = (rid: string): "consult" | "delegate" => (t.channels.some((c) => c.to === rid && c.kind === "delegate") ? "delegate" : "consult");
  const setChannelKind = (rid: string, kind: "consult" | "delegate") => update({ channels: [...t.channels.filter((c) => c.to !== rid), { from: "lead", to: rid, kind }] });
  const addRole = () => {
    let n = roles.length + 1; let rid = `role_${n}`;
    while (t.roles.some((r) => r.id === rid)) rid = `role_${++n}`;
    update({ roles: [...t.roles, { id: rid, label: "", description: "", instructions: "", reports_to: "lead", may_delegate_to: [], may_consult: [] }] });
    setSel(rid);
  };
  const addShared = (aid: string) => {
    if (t.roles.some((r) => r.id === aid)) return;
    update({ roles: [...t.roles, { id: aid, ref: aid, reports_to: null, may_delegate_to: [], may_consult: [] }], channels: [...t.channels, { from: "lead", to: aid, kind: "consult" }] });
    setSel(aid);
  };
  const removeRole = (rid: string) => {
    update({
      roles: t.roles.filter((r) => r.id !== rid).map((r) => ({ ...r, may_consult: (r.may_consult ?? []).filter((x) => x !== rid), may_delegate_to: (r.may_delegate_to ?? []).filter((x) => x !== rid), reports_to: r.reports_to === rid ? "lead" : r.reports_to })),
      channels: t.channels.filter((c) => c.to !== rid && c.from !== rid),
      teams: t.teams.filter((x) => x.lead !== rid).map((x) => ({ ...x, members: x.members.filter((m) => m !== rid) })),
    });
    setSel(null);
  };
  const r = sel ? t.roles.find((x) => x.id === sel) : undefined;
  const problems = t.problems ?? [];

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-11 shrink-0 items-center gap-3 border-b border-line px-3">
        <Link to="/" className="text-ink-3 hover:text-ink"><ArrowLeft size={15} /></Link>
        <input className="w-12 bg-transparent text-[18px] outline-none" value={t.icon ?? ""} placeholder="👥" onChange={(e) => update({ icon: e.target.value || null })} />
        <input className="shrink-0 bg-transparent text-[14px] font-semibold outline-none" size={Math.max(8, t.name.length + 1)} value={t.name} onChange={(e) => update({ name: e.target.value })} />
        <span className="text-[11px] text-ink-3">team · <CopyId id={t.id} className="text-[11px]" /></span>
        <div className="tabs ml-4" role="tablist">
          {([["roster", `Roster · ${roles.length}`], ["how", "How we work"], ["settings", "Settings"]] as [Section, string][]).map(([k, l]) => (
            <div key={k} role="tab" aria-selected={section === k} className={clsx("tab", section === k && "active")} onClick={() => setSection(k)}>{l}</div>
          ))}
        </div>
        <div className="ml-auto flex items-center gap-2">
          {problems.length ? <span className="text-[11.5px] text-warn">{problems.length} problem{problems.length > 1 ? "s" : ""}</span> : <span className="flex items-center gap-1 text-[11.5px] text-ok"><Check size={13} /> ready</span>}
          <AssistButton open={assist} onClick={() => setAssist(!assist)} />
          <button className="btn" onClick={() => save.mutate()} disabled={!dirty || save.isPending}><Save size={13} /> {dirty ? "Save" : "Saved"}</button>
          <button className={clsx("btn btn-primary", (dirty || problems.length) && "opacity-50")} disabled={dirty || problems.length > 0} onClick={() => nav(`/launch?team=${id}`)}><Play size={13} /> Give it a task</button>
          <button className="btn btn-danger" onClick={() => confirm(`Delete team ${t.name}? Runs are kept.`) && del.mutate()}><Trash2 size={13} /></button>
        </div>
      </div>

      <div className="flex min-h-0 flex-1">
      <div className={clsx("min-h-0 min-w-0 flex-1", section === "roster" ? "overflow-hidden" : "overflow-auto p-5")}>
        {section === "roster" && (
          <div className="grid h-full grid-cols-[1fr_380px]">
            <div className="min-h-0 border-r border-line">
              <TeamCanvas team={t} update={update} shared={shared.data ?? []} selection={selection} onSelect={setSelection} />
            </div>
            <div className="min-h-0 overflow-auto p-4">
              {selection?.kind === "team" && (() => {
                const st = t.teams.find((x) => x.id === selection.id);
                if (!st) return null;
                const internal = t.roles.filter((r) => !r.ref && r.id !== "lead");
                const set = (p: Partial<typeof st>) => update({ teams: t.teams.map((x) => (x.id === st.id ? { ...x, ...p } : x)) });
                return (
                  <div>
                    <div className="mb-3 flex items-center justify-between">
                      <div className="text-[15px] font-semibold">Sub-team {st.label || st.id}</div>
                      <button className="btn btn-danger" onClick={() => { update({ teams: t.teams.filter((x) => x.id !== st.id), channels: t.channels.filter((c) => c.from !== st.id && c.to !== st.id), roles: t.roles.map((x) => (x.reports_to === st.lead && st.members.includes(x.id) ? { ...x, reports_to: "lead" } : x)) }); setSelection(null); }}><Trash2 size={12} /> dissolve</button>
                    </div>
                    <div className="grid grid-cols-2 gap-x-3">
                      <Field label="id"><input className="input mono" value={st.id} onChange={(e) => { const nid = slug(e.target.value); update({ teams: t.teams.map((x) => (x.id === st.id ? { ...x, id: nid } : x)), channels: t.channels.map((c) => ({ ...c, from: c.from === st.id ? nid : c.from, to: c.to === st.id ? nid : c.to })) }); setSelection({ kind: "team", id: nid }); }} /></Field>
                      <Field label="label"><input className="input" value={st.label ?? ""} onChange={(e) => set({ label: e.target.value })} /></Field>
                    </div>
                    <Field label="lead of this sub-team" hint="Runs the members as its own session when a process step is assigned to it. Members report to it."><select className="select" value={st.lead} onChange={(e) => { const nl = e.target.value; const members = st.members.filter((m) => m !== nl); update({ teams: t.teams.map((x) => (x.id === st.id ? { ...x, lead: nl, members } : x)), roles: t.roles.map((x) => (members.includes(x.id) || x.id === st.lead ? { ...x, reports_to: x.id === nl ? "lead" : nl } : x)) }); }}>{internal.map((r) => <option key={r.id} value={r.id}>{r.label || r.id}</option>)}</select></Field>
                    <Field label="members" hint="or drag roles into the box on the canvas — members report to the sub-team lead"><MultiPick value={st.members} options={internal.filter((r) => r.id !== st.lead).map((r) => r.id)} onChange={(v) => { const joined = v.filter((m) => !st.members.includes(m)); const left = st.members.filter((m) => !v.includes(m)); update({ teams: t.teams.map((x) => (x.id === st.id ? { ...x, members: v } : x)), roles: t.roles.map((x) => (joined.includes(x.id) ? { ...x, reports_to: st.lead } : left.includes(x.id) ? { ...x, reports_to: "lead" } : x)) }); }} /></Field>
                    <Field label="purpose"><Prose rows={2} value={st.purpose ?? ""} onChange={(v) => set({ purpose: v })} /></Field>
                    <div className="text-[11.5px] text-ink-3">Channels to or from a sub-team go through its lead.</div>
                  </div>
                );
              })()}
              {selection?.kind === "channel" && (() => {
                const c = t.channels[selection.index];
                if (!c) return null;
                const set = (p: Partial<typeof c>) => update({ channels: t.channels.map((x, i) => (i === selection.index ? { ...x, ...p } : x)) });
                return (
                  <div>
                    <div className="mb-3 flex items-center justify-between">
                      <div className="text-[15px] font-semibold">Channel {c.from} → {c.to}</div>
                      <button className="btn btn-danger" onClick={() => { update({ channels: t.channels.filter((_, i) => i !== selection.index) }); setSelection(null); }}><Trash2 size={12} /> remove</button>
                    </div>
                    <Field label="kind">
                      <select className="select" value={c.kind} onChange={(e) => set({ kind: e.target.value as typeof c.kind })}>
                        <option value="consult">consult — questions that get answered</option>
                        <option value="delegate">delegate — hand over tasks</option>
                        <option value="report">report — status upward</option>
                        <option value="broadcast">broadcast — announce</option>
                      </select>
                    </Field>
                    <Field label="why this channel exists (shown to both sides)"><input className="input" value={c.note ?? ""} onChange={(e) => set({ note: e.target.value })} /></Field>
                    {!t.channels.some((x) => x.from === c.to && x.to === c.from) && <button className="btn" onClick={() => update({ channels: [...t.channels, { from: c.to, to: c.from, kind: c.kind, note: c.note }] })}><Plus size={12} /> add the reverse direction</button>}
                  </div>
                );
              })()}
              {r && r.ref ? (
                <div>
                  <div className="mb-3 flex items-center justify-between">
                    <div className="flex items-center gap-2 text-[15px] font-semibold"><Link2 size={15} className="text-wait" /> {r.label || r.id} <span className="text-[11px] font-normal text-ink-3">standing agent · lives in {r.home ?? "its own home"}</span></div>
                    <button className="btn btn-danger" onClick={() => removeRole(r.id)}><Trash2 size={12} /> remove from team</button>
                  </div>
                  <p className="mb-4 text-[12.5px] text-ink-2">{r.description}</p>
                  <div className="panel p-4">
                    <div className="mb-2 text-[12px] font-medium">How this team may reach it</div>
                    <label className="mb-2 flex items-start gap-2 text-[12.5px]"><input type="radio" className="mt-1" checked={channelKind(r.id) === "consult"} onChange={() => setChannelKind(r.id, "consult")} /><span><b>Consult</b> — the lead may ask it questions. It answers from its memory and tools and never acts on this team's behalf.</span></label>
                    <label className="flex items-start gap-2 text-[12.5px]"><input type="radio" className="mt-1" checked={channelKind(r.id) === "delegate"} onChange={() => setChannelKind(r.id, "delegate")} /><span><b>Delegate</b> — the lead may also hand it tasks. It may act — create, send, change — within the remit set on the agent itself.</span></label>
                  </div>
                  <p className="mt-3 text-[11.5px] text-ink-3">The agent's brief, memory and tools are edited on the <Link to={`/agents?id=${r.ref}`} className="text-accent">Agents</Link> page.</p>
                </div>
              ) : r && r.id === "lead" ? (
                <div>
                  <div className="mb-2 text-[15px] font-semibold">🧠 Lead</div>
                  <Field label="led by" hint={lead?.ref ? "Its brief, memory and tools come from the Agents page; the run happens in its home unless you pick a workspace. Its memory is primed because it leads." : "A role the engine briefs as the lead; or pick a standing agent to lead this team with its own memory."}>
                    <select className="select" value={lead?.ref ?? ""} onChange={(e) => { const aid = e.target.value || null; update({ roles: t.roles.filter((x) => x.id !== aid).map((x) => (x.id === "lead" ? { ...x, ref: aid, ...(aid ? { instructions: "" } : {}) } : x)), channels: t.channels.filter((c) => c.to !== aid && c.from !== aid) }); }}>
                      <option value="">the Swarm Lead — a role of this team</option>
                      {shared.data?.map((a) => <option key={a.id} value={a.id}>{a.icon ?? ""} {a.label || a.id} — standing agent</option>)}
                    </select>
                  </Field>
                  <p className="text-[12.5px] text-ink-2">{lead?.ref ? `Runs the team as ${lead.ref}: delegates, verifies, reports — with everything it remembers.` : "Runs the team: delegates, verifies, reports. Every role reports to it unless you say otherwise; it may message anyone and open channels during a run."}</p>
                  <Field label="notes for the lead"><Prose rows={6} value={t.lead_instructions} onChange={(v) => update({ lead_instructions: v })} placeholder="How you want it to run this team." /></Field>
                </div>
              ) : r ? (
                <div>
                  <div className="mb-3 flex items-center justify-between">
                    <input className="bg-transparent text-[15px] font-semibold outline-none" value={r.label ?? ""} placeholder={r.id} onChange={(e) => setRole(r.id, { label: e.target.value })} />
                    <button className="btn btn-danger" onClick={() => removeRole(r.id)}><Trash2 size={12} /> remove</button>
                  </div>
                  <div className="grid grid-cols-2 gap-x-3">
                    <Field label="id"><input className="input mono" value={r.id} onChange={(e) => { const nid = slug(e.target.value); update({ roles: t.roles.map((x) => (x.id === r.id ? { ...x, id: nid } : x)), teams: t.teams.map((st) => ({ ...st, lead: st.lead === r.id ? nid : st.lead, members: st.members.map((m) => (m === r.id ? nid : m)) })), channels: t.channels.map((c) => ({ ...c, from: c.from === r.id ? nid : c.from, to: c.to === r.id ? nid : c.to })) }); setSel(nid); }} /></Field>
                    <Field label="reports to" hint={t.teams.some((st) => st.lead === (r.reports_to ?? "")) ? `member of ${t.teams.find((st) => st.lead === r.reports_to)!.label || t.teams.find((st) => st.lead === r.reports_to)!.id}` : t.teams.length ? "pick a sub-team lead to join that sub-team" : undefined}><select className="select" value={r.reports_to ?? ""} onChange={(e) => setReportsTo(r.id, e.target.value || null)}><option value="">nobody</option>{others(r.id).filter((o) => !o.ref).map((o) => <option key={o.id} value={o.id}>{o.label || o.id}{t.teams.some((st) => st.lead === o.id) ? " (sub-team lead)" : ""}</option>)}</select></Field>
                  </div>
                  <Field label="what this role is for (one line — the lead reads it when deciding whom to bring in)"><input className="input" value={r.description ?? ""} onChange={(e) => setRole(r.id, { description: e.target.value })} /></Field>
                  <Field label="brief"><Prose rows={9} value={r.instructions ?? ""} onChange={(v) => setRole(r.id, { instructions: v })} placeholder="What this role does, how it works, what it returns. Write it as you would brief a person." /></Field>
                  <Field label="may consult (a consult channel each)" hint="draw lines on the canvas for anything more specific"><MultiPick value={r.may_consult ?? []} options={others(r.id).filter((o) => !o.ref).map((o) => o.id)} onChange={(v) => setRole(r.id, { may_consult: v })} empty="no other roles yet" /></Field>
                  <details className="mt-2">
                    <summary className="cursor-pointer text-[12px] text-ink-3">Coding agent, model, tools, colour, delegation</summary>
                    <div className="mt-2 grid grid-cols-2 gap-x-3">
                      <Field label="coding agent"><select className="select" value={r.provider ?? ""} onChange={(e) => setRole(r.id, { provider: e.target.value || null })}><option value="">team default ({t.defaults.provider || studioAgent})</option>{providers.data?.map((p) => <option key={p.id} value={p.id}>{p.label}{p.installed ? "" : " (not installed)"}</option>)}</select></Field>
                      <Field label="model"><input className="input mono" value={r.model ?? ""} placeholder={t.defaults.model || "inherited"} onChange={(e) => setRole(r.id, { model: e.target.value || null })} /></Field>
                      <Field label="tools (empty = team default)"><input className="input mono" value={(r.tools ?? []).join(", ")} placeholder={t.defaults.allowed_tools.join(", ")} onChange={(e) => setRole(r.id, { tools: e.target.value.trim() ? e.target.value.split(",").map((s) => s.trim()).filter(Boolean) : null })} /></Field>
                      <div className="grid grid-cols-2 gap-2"><Field label="colour"><input className="input mono" value={r.color ?? ""} placeholder="#0369a1" onChange={(e) => setRole(r.id, { color: e.target.value || null })} /></Field><Field label="icon"><input className="input" value={r.icon ?? ""} placeholder="🔎" onChange={(e) => setRole(r.id, { icon: e.target.value || null })} /></Field></div>
                    </div>
                    <Field label="may delegate to (when this role owns a step and is not a sub-team lead)"><MultiPick value={r.may_delegate_to ?? []} options={others(r.id).filter((o) => !o.ref).map((o) => o.id)} onChange={(v) => setRole(r.id, { may_delegate_to: v })} empty="no other roles yet" /></Field>
                  </details>
                </div>
              ) : !selection ? (
                <div className="text-ink-3">
                  <Problems problems={problems} />
                  <div className="mb-2 text-ink-2">Click a role, a sub-team box or a line to edit it.</div>
                  <ul className="space-y-1 text-[12px]">
                    <li>• <b>Role</b> adds a person; <b>Sub-team</b> adds a box with its own lead.</li>
                    <li>• Drag a role into a box to make it a member.</li>
                    <li>• Drag from one role's edge to another to open a channel between them, or between two boxes (their leads talk).</li>
                    <li>• Switch to <em>set reports-to</em> and drag to change who a role reports to.</li>
                  </ul>
                </div>
              ) : null}
            </div>
          </div>
        )}

        {section === "how" && (
          <div className="max-w-3xl">
            <div className="panel mb-5 p-4">
              <div className="mb-1 text-[13px] font-medium">How roles talk to each other</div>
              <label className="mb-3 flex items-start gap-2 text-[12.5px]">
                <input type="checkbox" className="mt-1" checked={t.shared_board ?? true} onChange={(e) => update({ shared_board: e.target.checked })} />
                <span><b>Shared notice board.</b> Every role may post and read short notices — what it's changing, a fact others need, a blocker. Ambient; nobody has to answer. Off = only the channels below (and the lead) carry messages.</span>
              </label>
              <div className="mb-1 text-[12px] font-medium text-ink-2">Direct lines between roles</div>
              <p className="mb-3 text-[12px] text-ink-2">A channel lets two roles message each other directly while they work — questions that need an answer. <span className="mono">may consult</span> on a role is a consult channel too. Everything else goes through the lead, which can also open channels during a run.</p>
              {(() => {
                const internal = t.roles.filter((r) => !r.ref);
                const ids = internal.map((r) => r.id);
                return (
                  <>
                    {t.channels.filter((c) => ids.includes(c.from) && ids.includes(c.to)).map((c, i) => (
                      <div key={i} className="mb-1 grid grid-cols-[1fr_20px_1fr_130px_1fr_32px] items-center gap-2 text-[12px]">
                        <select className="select" value={c.from} onChange={(e) => update({ channels: t.channels.map((x) => (x === c ? { ...x, from: e.target.value } : x)) })}>{ids.map((r) => <option key={r} value={r}>{r}</option>)}</select>
                        <span className="text-center text-ink-3">→</span>
                        <select className="select" value={c.to} onChange={(e) => update({ channels: t.channels.map((x) => (x === c ? { ...x, to: e.target.value } : x)) })}>{ids.map((r) => <option key={r} value={r}>{r}</option>)}</select>
                        <select className="select" value={c.kind} onChange={(e) => update({ channels: t.channels.map((x) => (x === c ? { ...x, kind: e.target.value as typeof c.kind } : x)) })}>
                          <option value="consult">consult — questions</option><option value="delegate">delegate — tasks</option><option value="report">report — status</option><option value="broadcast">broadcast</option>
                        </select>
                        <input className="input" placeholder="why (optional)" value={c.note ?? ""} onChange={(e) => update({ channels: t.channels.map((x) => (x === c ? { ...x, note: e.target.value } : x)) })} />
                        <button className="btn btn-danger" onClick={() => update({ channels: t.channels.filter((x) => x !== c) })}><Trash2 size={11} /></button>
                      </div>
                    ))}
                    <button className="btn mt-1" disabled={ids.length < 2} onClick={() => update({ channels: [...t.channels, { from: ids[1] ?? ids[0], to: ids[0], kind: "consult", note: "" }] })}><Plus size={12} /> channel</button>
                    {ids.length < 2 && <span className="ml-2 text-[11px] text-ink-3">add at least one role besides the lead</span>}
                  </>
                );
              })()}
            </div>
            <TeamMemoryPanel team={t} dirty={dirty} onChange={update} />
            <Field label="notes for the lead (added to the built-in lead brief — how you want it to run this team)">
              <Prose rows={6} value={t.lead_instructions} onChange={(v) => update({ lead_instructions: v })} placeholder="How aggressively to delegate, what to verify and how, what to prioritise, what to never do." />
            </Field>
            <Field label="how this team works — rules every member is held to, whatever the process (one per line)">
              <Lines rows={7} value={t.rules} onChange={(v) => update({ rules: v })} placeholder={"Everything a role returns is a claim; verify it before building on it.\nNever hand back partial work without saying what is missing."} />
            </Field>
            <Field label="how the lead proves the work is done when no process says otherwise">
              <Prose rows={3} value={t.verification} onChange={(v) => update({ verification: v })} placeholder="Check the result the way the person who asked would." />
            </Field>
          </div>
        )}

        {section === "settings" && (
          <div className="max-w-2xl">
            <Problems problems={problems} />
            <Field label="description"><Prose rows={3} value={t.description} onChange={(v) => update({ description: v })} /></Field>
            <div className="grid grid-cols-2 gap-x-3">
              <Field label="colour"><input className="input mono" value={t.color ?? ""} onChange={(e) => update({ color: e.target.value || null })} /></Field>
              <Field label="tags"><input className="input mono" value={t.tags.join(", ")} onChange={(e) => update({ tags: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) })} /></Field>
            </div>
            <div className="mb-2 mt-4 text-[11px] uppercase tracking-wider text-ink-3">defaults for every role</div>
            <div className="grid grid-cols-2 gap-x-3">
              <Field label="coding agent"><select className="select" value={t.defaults.provider} onChange={(e) => update({ defaults: { ...t.defaults, provider: e.target.value, model: "" } })}><option value="">{studioAgent}</option>{providers.data?.map((p) => <option key={p.id} value={p.id}>{p.label}{p.installed ? "" : " (not installed)"}</option>)}</select></Field>
              <Field label="model"><input className="input mono" list="team-models" value={t.defaults.model} placeholder={t.defaults.provider ? "its default" : "the studio's"} onChange={(e) => update({ defaults: { ...t.defaults, model: e.target.value } })} /><datalist id="team-models">{providers.data?.find((p) => p.id === t.defaults.provider)?.suggested_models.map((m) => <option key={m} value={m} />)}</datalist></Field>
              <Field label="session timeout (s)"><input className="input mono" type="number" value={t.defaults.timeout_s} onChange={(e) => update({ defaults: { ...t.defaults, timeout_s: Number(e.target.value) } })} /></Field>
              <Field label="on subscription rate limit"><select className="select" value={t.defaults.on_limit} onChange={(e) => update({ defaults: { ...t.defaults, on_limit: e.target.value as "wait" | "exit" } })}><option value="wait">wait for the window, then continue</option><option value="exit">stop, resumable</option></select></Field>
            </div>
            <Field label="tools available to roles"><input className="input mono" value={t.defaults.allowed_tools.join(", ")} onChange={(e) => update({ defaults: { ...t.defaults, allowed_tools: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) } })} /></Field>
            <label className="flex items-center gap-2 text-[12px]"><input type="checkbox" checked={t.billing.subscription_only} onChange={(e) => update({ billing: { ...t.billing, subscription_only: e.target.checked } })} /> subscription only — refuse to start if a provider API key is in the environment</label>
          </div>
        )}
      </div>
      {assist && <AssistPanel kind="team" id={id} current={t} onApply={(d) => update(d as Partial<TeamSpec>)} onClose={() => setAssist(false)} />}
      </div>
    </div>
  );
}

function TeamMemoryPanel({ team, dirty, onChange }: { team: TeamSpec; dirty: boolean; onChange: (patch: Partial<TeamSpec>) => void }) {
  const q = useQuery({ queryKey: ["team-memory", team.id], queryFn: () => api.teamMemory(team.id), enabled: !dirty, refetchInterval: 15000 });
  const ledByAgent = !!team.roles.find((r) => r.id === "lead")?.ref;
  const m = q.data;
  return (
    <div className="panel mb-5 p-4">
      <div className="mb-1 text-[13px] font-medium">Team memory</div>
      {ledByAgent ? (
        <p className="text-[12px] text-ink-2">This team is led by a standing agent, which brings its own memory to every run. Team memory is for teams led by one of their own roles.</p>
      ) : (
        <>
          <label className="mb-2 flex items-start gap-2 text-[12.5px]">
            <input type="checkbox" className="mt-1" checked={team.memory ?? false} onChange={(e) => onChange({ memory: e.target.checked })} />
            <span><b>Remember across runs.</b> The lead starts every run with the team's memory files and a journal of its past runs, and updates the memory before it finishes. Each run is journaled for it, whatever the lead writes. Leave off for a team that works on unrelated things.</span>
          </label>
          {team.memory && (
            <Field label="home" hint="empty = ~/SwarmTeams/<team id>; outside the repository, so the memory never lands in git">
              <input className="input mono" value={team.home ?? ""} placeholder={`~/SwarmTeams/${team.id}`} onChange={(e) => onChange({ home: e.target.value })} />
            </Field>
          )}
          {team.memory && m && (
            <div className="text-[12px] text-ink-2">
              {m.home_exists ? <>Home <span className="mono">{m.home}</span> · {m.memory_files.length} memory file{m.memory_files.length === 1 ? "" : "s"} · {m.entries.length} run{m.entries.length === 1 ? "" : "s"} journaled.</> : <>The home is created on the first run.</>}
              {m.entries.length > 0 && (
                <ul className="mt-2 space-y-1">
                  {m.entries.slice(0, 8).map((e) => (
                    <li key={e.run_id} className="truncate"><Link to={`/runs/${e.run_id}`} className="mono text-accent">{e.run_id}</Link> · {e.status} · {e.task.split("\n")[0]}</li>
                  ))}
                </ul>
              )}
              {m.prime_preview && (
                <details className="mt-2"><summary className="cursor-pointer text-ink-3">what the lead is primed with</summary><pre className="mono mt-1 max-h-72 overflow-auto whitespace-pre-wrap text-[11px]">{m.prime_preview}</pre></details>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
