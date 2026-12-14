import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { BookmarkPlus, Link2, MessageSquare, Play, Sparkles } from "lucide-react";
import { RecipeDialog } from "./Recipes";
import { api, type InputSpec } from "../lib/api";
import { Field, Problems } from "../components/ui";

// The "who" selector value: `team:<id>` or `agent:<id>`.
type Who = { team_id?: string; agent_id?: string };
const parseWho = (v: string): Who => (v.startsWith("agent:") ? { agent_id: v.slice(6) } : { team_id: v.replace(/^team:/, "") });

export default function LaunchPage() {
  const [params] = useSearchParams();
  const nav = useNavigate();
  const quick = params.get("start") === "1";
  const teams = useQuery({ queryKey: ["teams"], queryFn: api.teams });
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.agents });
  const procs = useQuery({ queryKey: ["processes"], queryFn: api.processes });
  const [who, setWho] = useState<string>(params.get("agent") ? `agent:${params.get("agent")}` : params.get("team") ? `team:${params.get("team")}` : quick ? "team:solo" : "");
  const [processId, setProcessId] = useState<string>(params.get("process") ?? "");
  const [task, setTask] = useState("");
  const [docs, setDocs] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [extra, setExtra] = useState<Record<string, unknown>>({});
  const [onLimit, setOnLimit] = useState<"" | "wait" | "exit">("");
  const [saving, setSaving] = useState(false);
  const sysq = useQuery({ queryKey: ["system"], queryFn: api.system });
  const factoryWs = sysq.data?.factory?.default_workspace ?? null;

  useEffect(() => { if (!who && teams.data?.[0]) setWho(`team:${teams.data.find((t) => t.id === "solo")?.id ?? teams.data[0].id}`); }, [teams.data, who]);
  useEffect(() => {
    try {
      const last = JSON.parse(localStorage.getItem(`launch:${who}:${processId}`) || "null");
      if (last) { setWorkspace(last.workspace ?? ""); setDocs(last.docs ?? ""); }
      else if (factoryWs) setWorkspace(factoryWs);
    } catch { /* ignore */ }
  }, [who, processId, factoryWs]);

  const w = who ? parseWho(who) : {};
  const compose = useQuery({ queryKey: ["compose", who, processId], queryFn: () => api.compose(w, processId || null), enabled: !!who });
  const team = teams.data?.find((t) => t.id === w.team_id);
  const agent = agents.data?.find((a) => a.id === w.agent_id);
  const process = procs.data?.find((p) => p.id === processId);
  const spec = compose.data?.spec ?? null;
  const leadHome = compose.data?.lead_home ?? null;
  const extraInputs: InputSpec[] = useMemo(() => (spec?.inputs ?? []).filter((i) => !["task", "docs_path"].includes(i.name)), [spec]);

  const launch = useMutation({
    mutationFn: () => api.launch({ ...w, process_id: processId || null, workspace, inputs: { task, ...(docs ? { docs_path: docs } : {}), ...extra }, on_limit: onLimit || null }),
    onSuccess: (d) => {
      try { localStorage.setItem(`launch:${who}:${processId}`, JSON.stringify({ workspace, docs })); } catch { /* ignore */ }
      nav(`/runs/${d.state.run_id}`);
    },
  });

  const problems = compose.data?.problems ?? [];
  const roles = spec?.playbook?.roles ?? [];
  const internal = roles.filter((r) => r.id !== "lead" && !r.ref);
  const external = roles.filter((r) => r.ref && r.id !== "lead");
  const steps = spec?.playbook?.steps ?? [];
  const assignments = compose.data?.assignments ?? [];
  const whoName = agent ? `${agent.icon ?? "◆"} ${agent.label || agent.id}` : team ? `${team.icon ?? "👥"} ${team.name}` : "";

  return (
    <div className="mx-auto grid max-w-6xl grid-cols-[1fr_380px] gap-6 px-6 py-6">
      <form className="panel p-5" onSubmit={(e) => { e.preventDefault(); launch.mutate(); }}>
        <h1 className="mb-1 flex items-center gap-2 text-[18px] font-semibold">{quick ? <><Sparkles size={16} className="text-accent" /> Start a swarm</> : agent ? "Give a standing agent a task" : "Give a team a task"}</h1>
        {quick && <p className="mb-4 text-[12.5px] text-ink-2">One lead, no fixed team, no fixed process. It restates the goal, staffs the work with subagents as it sees fit, verifies, and reports.</p>}
        <div className="grid grid-cols-2 gap-x-4">
          <Field label="who">
            <select className="select" value={who} onChange={(e) => { setWho(e.target.value); const t = teams.data?.find((x) => `team:${x.id}` === e.target.value); if (t && processId && !t.processes?.includes(processId)) setProcessId(""); }}>
              <optgroup label="Teams">{teams.data?.map((t) => <option key={t.id} value={`team:${t.id}`}>{t.icon ?? ""} {t.name}</option>)}</optgroup>
              {(agents.data?.length ?? 0) > 0 && <optgroup label="Standing agents (lead their own run, in their home)">{agents.data?.map((a) => <option key={a.id} value={`agent:${a.id}`}>{a.icon ?? ""} {a.label || a.id}</option>)}</optgroup>}
            </select>
          </Field>
          <Field label="process" hint={processId ? undefined : "No process: the lead decides how."}>
            <select className="select" value={processId} onChange={(e) => setProcessId(e.target.value)}>
              <option value="">— none, the lead decides —</option>
              {procs.data?.map((p) => <option key={p.id} value={p.id}>{p.icon ?? ""} {p.name}{p.default_team && p.default_team !== w.team_id ? ` (made for ${p.default_team_name})` : ""}</option>)}
            </select>
          </Field>
        </div>
        <Field label="task">
          <textarea className="textarea" rows={7} autoFocus value={task} onChange={(e) => setTask(e.target.value)} required placeholder="What you want done, in your own words. Paste the spec, links, constraints, what 'done' looks like." style={{ fontFamily: "var(--font-sans)" }} />
        </Field>
        <Field label="reference material (optional)" hint="A file or folder to read first."><input className="input mono" value={docs} onChange={(e) => setDocs(e.target.value)} placeholder="C:\project\docs" /></Field>
        <Field label={leadHome ? "workspace (optional)" : "workspace"} hint={leadHome ? `Leave empty to work in the agent's home: ${leadHome}` : "The folder the work happens in. Absolute path."}>
          <input className="input mono" value={workspace} onChange={(e) => setWorkspace(e.target.value)} required={!leadHome} placeholder={leadHome ?? "C:\\path\\to\\project"} />
        </Field>
        {extraInputs.map((inp) => (
          <Field key={inp.name} label={inp.label ?? inp.name} hint={inp.help ?? undefined}>
            <input className="input" value={(extra[inp.name] as string) ?? ""} onChange={(e) => setExtra({ ...extra, [inp.name]: e.target.value })} required={inp.required} />
          </Field>
        ))}
        <details className="mb-3">
          <summary className="cursor-pointer text-[12px] text-ink-3">On subscription rate limit</summary>
          <select className="select mt-2" value={onLimit} onChange={(e) => setOnLimit(e.target.value as "" | "wait" | "exit")}>
            <option value="">Default ({spec?.defaults.on_limit ?? "wait"})</option>
            <option value="wait">wait — sleep until the window resets, then continue</option>
            <option value="exit">exit — stop with a resumable state</option>
          </select>
        </details>
        {launch.isError && <div className="mb-3 whitespace-pre-wrap text-err">{(launch.error as Error).message}</div>}
        <div className="flex items-center gap-2">
          <Link className="btn" to={`/chat?who=${who}`}><MessageSquare size={13} /> Threads instead</Link>
          <button type="button" className="btn" onClick={() => setSaving(true)}><BookmarkPlus size={13} /> Save as recipe</button>
          <span className="flex-1" />
          <button type="button" className="btn" onClick={() => nav(-1)}>Back</button>
          <button type="submit" className="btn btn-primary" disabled={launch.isPending || problems.length > 0 || !who}><Play size={14} /> {launch.isPending ? "Starting…" : "Start"}</button>
        </div>
      </form>
      {saving && (
        <RecipeDialog
          initial={{ id: "", name: "", description: "", icon: "⚡", team_id: w.team_id ?? (w.agent_id ? null : "solo"), agent_id: w.agent_id ?? null, process_id: processId || null, workspace, task, task_prompt: "", docs_path: docs, inputs: extra, pinned: false }}
          onClose={() => setSaving(false)}
          onSaved={() => { setSaving(false); nav("/recipes"); }}
        />
      )}

      <aside>
        <div className="panel p-4">
          <div className="mb-2 text-[11px] uppercase tracking-wider text-ink-3">what will happen</div>
          <Problems problems={problems} />
          {compose.isLoading && <div className="text-ink-3">Composing…</div>}
          {spec && (
            <div className="text-[12.5px]">
              <div className="mb-3">
                <div className="font-medium">{whoName}{process ? <> · {process.icon} {process.name}</> : null}</div>
                <div className="text-ink-3">{steps.length ? `${steps.length} steps, ${spec.playbook?.fresh_context_per_step ? "a fresh session each" : "one conversation"}` : "one session — the lead decides the process"}{spec.playbook?.shared_board === false ? " · no notice board" : " · shared notice board"}</div>
              </div>
              <div className="mb-3">
                <div className="mb-1 text-[10.5px] uppercase tracking-wider text-ink-3">lead</div>
                <div>🧠 {roles.find((r) => r.id === "lead")?.label || "Lead"}{leadHome && <span className="text-ink-3"> · works in {leadHome}</span>}</div>
              </div>
              {internal.length > 0 && (
                <div className="mb-3">
                  <div className="mb-1 text-[10.5px] uppercase tracking-wider text-ink-3">can bring in</div>
                  {internal.map((r) => <div key={r.id} className="truncate">{r.icon ?? "◆"} {r.label || r.id}<span className="text-ink-3"> — {r.description}</span></div>)}
                </div>
              )}
              {internal.length === 0 && <div className="mb-3 text-ink-3">No predefined roles — the lead invents what it needs.</div>}
              {external.length > 0 && (
                <div className="mb-3">
                  <div className="mb-1 text-[10.5px] uppercase tracking-wider text-ink-3">may reach</div>
                  {external.map((r) => {
                    const kind = spec.playbook?.channels.some((c) => c.to === r.id && c.kind === "delegate") ? "may hand it tasks" : "questions only";
                    return <div key={r.id} className="truncate"><Link2 size={11} className="inline text-wait" /> {r.label || r.id}<span className="text-ink-3"> — {kind}</span></div>;
                  })}
                </div>
              )}
              {steps.length > 0 && (
                <div className="mb-3">
                  <div className="mb-1 text-[10.5px] uppercase tracking-wider text-ink-3">steps</div>
                  <ol className="space-y-0.5">{steps.map((s, i) => { const a = assignments[i]; return <li key={s.id} className="truncate"><span className="mono text-ink-3">{i + 1}.</span> {s.title}{a?.assign ? <span className={a.matched ? "text-ink-3" : "text-warn"}> · {a.assign} → {a.matched ?? "lead improvises"}</span> : null}</li>; })}</ol>
                </div>
              )}
              {(spec.playbook?.rules.length ?? 0) > 0 && (
                <div>
                  <div className="mb-1 text-[10.5px] uppercase tracking-wider text-ink-3">rules</div>
                  <ul className="space-y-0.5 text-ink-2">{spec.playbook!.rules.slice(0, 5).map((r) => <li key={r} className="line-clamp-2">• {r}</li>)}{spec.playbook!.rules.length > 5 && <li className="text-ink-3">… {spec.playbook!.rules.length - 5} more</li>}</ul>
                </div>
              )}
              <div className="mt-4 text-[11px] text-ink-3">
                {team && <>Edit <Link to={`/teams/${team.id}`} className="text-accent">the team</Link></>}{agent && <>Edit <Link to={`/agents?id=${agent.id}`} className="text-accent">the agent</Link></>}{process && <> or <Link to={`/processes/${processId}`} className="text-accent">the process</Link></>}.
              </div>
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}
