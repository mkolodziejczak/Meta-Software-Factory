import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowLeft, Ban, Pin, PlayCircle, RotateCcw } from "lucide-react";
import { Prose } from "../components/ui";
import { api, type BoardTask, type SwarmEvent } from "../lib/api";
import { useRunEvents } from "../lib/live";
import { PhaseGraph } from "../components/PhaseGraph";
import { Board } from "../components/Board";
import { Communication } from "../components/Communication";
import { collect } from "../modules/registry";
import { elapsed, fmtDuration, fmtMoney, fmtSpend, fmtTime, fmtTokens } from "../lib/format";

type Tab = string;
const MODULE_TABS = collect("runTabs");
const MODULE_PANELS = collect("runPanels");

export default function RunMonitor() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const detail = useQuery({ queryKey: ["run", id], queryFn: () => api.run(id), refetchInterval: (q) => (q.state.data?.live || q.state.data?.queued ? 3000 : false) });
  const { events, connected } = useRunEvents(id, { includeDebug: true });
  const [tab, setTab] = useState<Tab>("overview");
  const [selected, setSelected] = useState<string | null>(null);
  const [, tick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, []);

  // Board: latest snapshot from events, falling back to the REST snapshot.
  const boardQ = useQuery({ queryKey: ["board", id], queryFn: () => api.board(id) });
  const tasks: BoardTask[] = useMemo(() => {
    for (let i = events.length - 1; i >= 0; i--) if (events[i].kind === "board.updated") return events[i].data.tasks as BoardTask[];
    return boardQ.data?.tasks ?? [];
  }, [events, boardQ.data]);

  const liveAgents = useMemo(() => {
    const open = new Set<string>();
    for (const e of events) {
      if (!e.phase_id) continue;
      if (e.kind === "agent.started") open.add(e.phase_id);
      if (e.kind === "agent.finished" || e.kind === "agent.failed") open.delete(e.phase_id);
    }
    return open;
  }, [events]);

  const cancel = useMutation({ mutationFn: () => api.cancel(id), onSuccess: () => qc.invalidateQueries({ queryKey: ["run", id] }) });
  const pin = useMutation({ mutationFn: (p: boolean) => api.pinRun(id, p), onSuccess: () => { qc.invalidateQueries({ queryKey: ["run", id] }); qc.invalidateQueries({ queryKey: ["runs"] }); } });
  const [continuing, setContinuing] = useState(false);
  const [nextTask, setNextTask] = useState("");
  const cont = useMutation({ mutationFn: () => api.continueRun(id, nextTask), onSuccess: (d) => { setContinuing(false); setNextTask(""); nav(`/runs/${d.state.run_id}`); } });
  const resume = useMutation({ mutationFn: () => api.resume(id), onSuccess: () => qc.invalidateQueries({ queryKey: ["run", id] }) });

  const visible = useMemo(() => events.filter((e) => e.level !== "debug" || e.kind === "agent.heartbeat"), [events]);
  const cost = useMemo(() => summarizeCost(events), [events]);

  if (!detail.data) return <div className="p-6 text-ink-3">{detail.isError ? (detail.error as Error).message : "Loading…"}</div>;
  const st = detail.data.state;
  const spec = detail.data.spec;
  const finished = ["completed", "failed", "cancelled"].includes(st.status);
  const lastHb = [...events].reverse().find((e) => e.kind === "agent.heartbeat");
  const hasGates = events.some((e) => e.kind === "gate.verdict");
  const stepOwners: Record<string, string> = Object.fromEntries((spec?.playbook?.steps ?? []).map((s) => [s.id, s.owner ?? "lead"]));
  const counts = {
    sessions: events.filter((e) => e.kind === "agent.started").length,
    tools: events.filter((e) => e.kind === "agent.tool_use").length,
    subagents: events.filter((e) => e.kind === "agent.tool_use" && ["Agent", "Task"].includes(e.data.tool)).length,
    waits: events.filter((e) => e.kind === "ratelimit.wait").length,
    done: tasks.filter((t) => t.status === "done").length,
  };
  const who = st.team_id?.startsWith("agent:") ? `◆ ${st.team_id.slice(6)}` : st.team_id ?? null;

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-11 shrink-0 items-center gap-3 border-b border-line px-3">
        <Link to="/runs" className="text-ink-3 hover:text-ink"><ArrowLeft size={15} /></Link>
        <span className={clsx("status-dot", `s-${st.status}`)} />
        <span className="mono text-[13px] font-semibold">{st.run_id}</span>
        <span className="text-ink-3">{spec?.icon} {who ?? spec?.name ?? st.harness_id}{st.process_id ? ` · ${st.process_id}` : ""}</span>
        {st.title && <span className="max-w-[320px] truncate text-[12px] text-ink-2" title={st.title}>— {st.title}</span>}
        <span className="chip">{st.status.replace("_", " ")}</span>
        {st.current_phase && !finished && <span className="chip"><span className="status-dot s-running" /> {st.current_phase}</span>}
        {st.rate_limit_wait_until && <span className="chip border-wait text-wait">rate limit · resumes {fmtTime(st.rate_limit_wait_until)}</span>}
        <span className="mono text-[12px] text-ink-2">{elapsed(st.started_at, st.finished_at)}</span>
        <span className="mono text-[12px] text-ink-2">{fmtSpend(st.total_cost_usd, st.total_premium_requests)}</span>
        <span className="mono text-[11px] text-ink-3">{fmtTokens(st.total_input_tokens)} in · {fmtTokens(st.total_output_tokens)} out · {st.agent_invocations} agent runs</span>
        <span className={clsx("ml-auto text-[11px]", connected ? "text-ok" : "text-ink-3")}>{connected ? "live" : "reconnecting…"}</span>
        <button className={clsx("btn", detail.data.pinned && "border-accent text-accent")} title={detail.data.pinned ? "Pinned — kept forever" : "Pin — keep beyond retention"} onClick={() => pin.mutate(!detail.data!.pinned)}><Pin size={12} /></button>
        {finished && st.team_id && <button className="btn btn-primary" onClick={() => setContinuing(true)}><PlayCircle size={12} /> Continue with a new task</button>}
        {!finished && detail.data.live && <button className="btn btn-danger" onClick={() => cancel.mutate()}><Ban size={12} /> Cancel</button>}
        {finished && st.status !== "completed" && <button className="btn" onClick={() => resume.mutate()}><RotateCcw size={12} /> Resume</button>}
        {st.status === "waiting_rate_limit" && !detail.data.live && <button className="btn" onClick={() => resume.mutate()}><RotateCcw size={12} /> Resume now</button>}
      </div>
      {(detail.data.continues || (detail.data.continued_by?.length ?? 0) > 0) && (
        <div className="flex flex-wrap items-center gap-3 border-b border-line bg-panel px-3 py-1 text-[11.5px] text-ink-3">
          {detail.data.continues && <span>continues <Link className="mono text-accent" to={`/runs/${detail.data.continues}`}>{detail.data.continues}</Link></span>}
          {detail.data.continued_by?.map((c) => <span key={c.run_id}>continued by <Link className="mono text-accent" to={`/runs/${c.run_id}`}>{c.run_id}</Link>{c.title ? ` — ${c.title}` : ""} <span className={clsx("status-dot", `s-${c.status}`)} /></span>)}
        </div>
      )}
      {st.status === "paused" && (
        <div className="flex items-center gap-2 border-b border-line bg-panel px-3 py-1.5 text-[12px] text-wait">
          Paused — an agent is waiting for your answer{st.paused_on ? ` (${st.paused_on})` : ""}. It costs nothing while it waits.
          <Link className="btn" to="/inbox">Answer in the Inbox</Link>
        </div>
      )}
      {st.error && <div className="border-b border-line bg-panel px-3 py-1.5 text-[12px] text-err">{st.error}</div>}
      {continuing && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-6" onClick={() => setContinuing(false)}>
          <form className="panel w-[620px] max-w-full p-5" onClick={(e) => e.stopPropagation()} onSubmit={(e) => { e.preventDefault(); if (nextTask.trim()) cont.mutate(); }}>
            <div className="mb-1 text-[15px] font-semibold">Continue this run</div>
            <div className="mb-3 text-[12px] text-ink-3">A new run of {who ?? st.harness_id}{st.process_id ? ` · ${st.process_id}` : ""} in <span className="mono">{st.workspace}</span>, told what this run was asked and what it delivered, and asked to build on it rather than redo it.</div>
            <div className="mb-3 rounded border border-line bg-panel-2 p-2 text-[12px]"><span className="text-ink-3">previous task:</span> <span className="line-clamp-2">{String(st.inputs.task ?? "")}</span></div>
            <Prose rows={6} value={nextTask} onChange={setNextTask} placeholder="What next? e.g. Now add pagination to the endpoint you built, and document it." />
            {cont.isError && <div className="mt-2 text-err">{(cont.error as Error).message}</div>}
            <div className="mt-3 flex justify-end gap-2"><button type="button" className="btn" onClick={() => setContinuing(false)}>Cancel</button><button type="submit" className="btn btn-primary" disabled={!nextTask.trim() || cont.isPending}><PlayCircle size={13} /> {cont.isPending ? "Starting…" : "Start"}</button></div>
          </form>
        </div>
      )}
      {lastHb && !finished && <div className="border-b border-line bg-panel px-3 py-1 text-[11.5px] text-ink-3">@{lastHb.agent_id} · {lastHb.message} <span className="mono">({fmtDuration((lastHb.data.elapsed_s ?? 0) * 1000)} elapsed, idle {fmtDuration((lastHb.data.idle_s ?? 0) * 1000)})</span></div>}

      <div className="flex min-h-0 flex-1 flex-col">
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex shrink-0 border-b border-line px-2">
            {(["overview", "board", "communication", "agents", "events", "cost", "artifacts", ...(hasGates ? (["gates"] as Tab[]) : []), ...(detail.data.children.length ? (["children"] as Tab[]) : []), ...MODULE_TABS.map((m) => m.id)] as Tab[]).map((t) => (
              <div key={t} className={clsx("tab", tab === t && "active")} onClick={() => setTab(t)}>
                {MODULE_TABS.find((m) => m.id === t)?.label ?? t}{t === "board" && tasks.length ? ` ${counts.done}/${tasks.length}` : ""}{t === "children" ? ` ${detail.data.children.length}` : ""}
              </div>
            ))}
          </div>
          <div className="min-h-0 flex-1 overflow-hidden p-2">
            {tab === "overview" && (
              <div className="grid h-full grid-cols-[minmax(320px,40%)_1fr] gap-2">
                <div className="panel relative min-h-0">
                  <div className="panel-h"><span>sessions</span><span className="normal-case tracking-normal">{spec?.playbook?.steps.length ? `${spec.playbook.steps.length} steps` : "one session"}</span></div>
                  <div className="absolute inset-0 top-8">
                    {spec ? <PhaseGraph spec={spec} records={st.phases} selected={selected} onSelect={setSelected} liveAgents={liveAgents} minimap={false} /> : <div className="p-4 text-ink-3">no spec snapshot</div>}
                    {selected && <PhasePopover phaseId={selected} events={events} st={st} onClose={() => setSelected(null)} />}
                  </div>
                </div>
                <div className="flex min-h-0 flex-col gap-2 overflow-auto">
                  <div className="grid grid-cols-4 gap-2">
                    <Stat k="status" v={st.status.replace("_", " ")} />
                    <Stat k="elapsed" v={elapsed(st.started_at, st.finished_at)} />
                    <Stat k="cost" v={fmtSpend(st.total_cost_usd, st.total_premium_requests)} />
                    <Stat k="tokens in / out" v={`${fmtTokens(st.total_input_tokens)} / ${fmtTokens(st.total_output_tokens)}`} />
                    <Stat k="agent sessions" v={String(counts.sessions)} />
                    <Stat k="tool calls" v={String(counts.tools)} />
                    <Stat k="subagents spawned" v={String(counts.subagents)} />
                    <Stat k="tasks done" v={tasks.length ? `${counts.done} / ${tasks.length}` : "–"} />
                  </div>
                  <div className="panel p-3 text-[12px]">
                    <div className="label">task</div>
                    <div className="whitespace-pre-wrap text-ink-2">{String(st.inputs.task ?? "").slice(0, 1200) || "—"}</div>
                    <div className="mt-2 grid grid-cols-2 gap-2 text-[11.5px] text-ink-3">
                      <div>workspace <span className="mono text-ink-2">{st.workspace}</span></div>
                      <div>started <span className="mono text-ink-2">{fmtTime(st.started_at)}</span>{st.finished_at ? <> · finished <span className="mono text-ink-2">{fmtTime(st.finished_at)}</span></> : null}</div>
                      {counts.waits > 0 && <div className="text-wait">{counts.waits} rate-limit wait{counts.waits > 1 ? "s" : ""}</div>}
                    </div>
                  </div>
                  {MODULE_PANELS.map((P, i) => <P key={i} runId={id} run={detail.data} events={events} />)}
                  <div className="panel min-h-0 flex-1 overflow-auto">
                    <div className="panel-h"><span>latest</span></div>
                    {visible.slice(-14).reverse().map((e) => (
                      <div key={e.id} className={clsx("event-row", `lvl-${e.level}`)}>
                        <span className="mono text-[10.5px] text-ink-3">{fmtTime(e.ts)}</span>
                        <span className="mono truncate text-[11px]">{e.kind}</span>
                        <span className="truncate">{e.agent_id ? <span className="text-ink-3">@{e.agent_id} </span> : null}{e.message}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}
            {tab === "board" && <Board tasks={tasks} />}
            {MODULE_TABS.filter((m) => m.id === tab).map((m) => <m.component key={m.id} runId={id} run={detail.data} events={events} />)}
            {tab === "communication" && <Communication events={events} children={detail.data.children} runId={id} stepOwners={stepOwners} />}
            {tab === "agents" && <AgentsPanel events={events} runId={id} />}
            {tab === "events" && <EventsPanel events={visible} />}
            {tab === "gates" && <GatesPanel events={events} />}
            {tab === "artifacts" && <ArtifactsPanel runId={id} artifacts={st.artifacts} />}
            {tab === "cost" && <CostPanel cost={cost} st={st} />}
            {tab === "children" && (
              <div className="overflow-auto">
                {detail.data.children.map((c) => (
                  <Link key={c.run_id} to={`/runs/${c.run_id}`} className="flex items-center gap-3 border-b border-line px-2 py-2 hover:bg-panel-2">
                    <span className={clsx("status-dot", `s-${c.status}`)} /><span className="mono text-[12px]">{c.run_id}</span><span className="chip">{c.kind ?? "child"}</span><span className="truncate text-ink-2">{c.question || c.harness_id}</span><span className="mono ml-auto text-[11.5px]">{fmtMoney(c.cost_usd)}</span>
                  </Link>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------

function PhasePopover({ phaseId, events, st, onClose }: { phaseId: string; events: SwarmEvent[]; st: { phases: Record<string, { status: string; started_at?: string | null; finished_at?: string | null; attempts: number; error?: string | null }> }; onClose: () => void }) {
  const recs = Object.entries(st.phases).filter(([k]) => k === phaseId || k.startsWith(phaseId + "[") || k.startsWith(phaseId + "#"));
  const mine = events.filter((e) => e.phase_id === phaseId && e.level !== "debug").slice(-12).reverse();
  return (
    <div className="panel absolute bottom-3 left-3 right-3 max-h-[45%] overflow-auto p-3 text-[12px]">
      <div className="mb-2 flex items-center justify-between"><span className="font-semibold">{phaseId}</span><button className="btn" onClick={onClose}>×</button></div>
      {recs.map(([k, r]) => (
        <div key={k} className="flex items-center gap-2 border-t border-line py-1">
          <span className={clsx("status-dot", `s-${r.status}`)} /><span className="mono">{k}</span>
          <span className="text-ink-3">{r.attempts > 1 ? `${r.attempts} attempts · ` : ""}{elapsed(r.started_at, r.finished_at)}</span>
          {r.error && <span className="truncate text-err" title={r.error}>{r.error}</span>}
        </div>
      ))}
      <div className="mt-2 text-[10.5px] uppercase tracking-wider text-ink-3">recent</div>
      {mine.map((e) => <div key={e.id} className="truncate text-ink-2"><span className="mono text-ink-3">{fmtTime(e.ts)} {e.kind}</span> {e.message}</div>)}
    </div>
  );
}

function AgentsPanel({ events, runId }: { events: SwarmEvent[]; runId: string }) {
  const sessions = useMemo(() => {
    const m = new Map<string, { key: string; agent: string; phase: string; item?: string | null; round?: number | null; started: string; finished?: string; status: string; cost?: number; provider?: string; model?: string; transcript?: string }>();
    for (const e of events) {
      if (!e.agent_id || !e.phase_id) continue;
      const key = `${e.phase_id}|${e.item ?? ""}|${e.round ?? ""}|${e.agent_id}`;
      if (e.kind === "agent.started") m.set(key, { key, agent: e.agent_id, phase: e.phase_id, item: e.item, round: e.round, started: e.ts, status: "running", provider: e.data.provider, model: e.data.model, transcript: e.data.transcript });
      const s = m.get(key);
      if (!s) continue;
      if (e.kind === "agent.finished") { s.finished = e.ts; s.status = "passed"; s.cost = e.data.cost_usd; }
      if (e.kind === "agent.failed") { s.finished = e.ts; s.status = "failed"; }
      if (e.kind === "ratelimit.wait") s.status = "waiting_rate_limit";
      if (e.kind === "ratelimit.resumed") s.status = "running";
    }
    return Array.from(m.values()).reverse();
  }, [events]);
  const [sel, setSel] = useState<string | null>(null);
  useEffect(() => { if (!sel && sessions[0]) setSel(sessions[0].key); }, [sessions, sel]);
  const cur = sessions.find((s) => s.key === sel);
  const stream = useMemo(() => {
    if (!cur) return [];
    return events.filter((e) => e.agent_id === cur.agent && e.phase_id === cur.phase && (e.item ?? "") === (cur.item ?? "") && (e.round ?? "") === (cur.round ?? "") && ["agent.message", "agent.tool_use", "agent.tool_result", "agent.retry", "ratelimit.wait", "ratelimit.resumed", "agent.finished", "agent.failed", "cost.sample"].includes(e.kind));
  }, [events, cur]);
  const [showPrompt, setShowPrompt] = useState(false);
  const promptQ = useQuery({ queryKey: ["prompt", runId, cur?.transcript], queryFn: () => api.artifact(runId, cur!.transcript!.replace(/\.jsonl$/, ".prompt.md")), enabled: showPrompt && !!cur?.transcript });
  return (
    <div className="grid h-full grid-cols-[280px_1fr] gap-2">
      <div className="panel min-h-0 overflow-auto">
        {sessions.map((s) => (
          <button key={s.key} className={clsx("flex w-full items-center gap-2 border-b border-line px-2 py-1.5 text-left hover:bg-panel-2", sel === s.key && "bg-panel-2")} onClick={() => setSel(s.key)}>
            <span className={clsx("status-dot", `s-${s.status}`)} />
            <span className="min-w-0 flex-1"><div className="truncate text-[12px]">@{s.agent} <span className="text-ink-3">· {s.phase}{s.item ? `[${s.item}]` : ""}{s.round != null ? `#${s.round}` : ""}</span></div><div className="truncate text-[10.5px] text-ink-3">{s.provider} · {s.model} · {elapsed(s.started, s.finished)}{s.cost != null ? ` · ${fmtMoney(s.cost)}` : ""}</div></span>
          </button>
        ))}
        {sessions.length === 0 && <div className="p-3 text-ink-3">No agent sessions yet.</div>}
      </div>
      <div className="panel flex min-h-0 flex-col">
        {cur && (
          <div className="panel-h"><span>@{cur.agent} · {cur.phase}</span><span className="flex gap-2 normal-case tracking-normal"><button className="btn" style={{ padding: "1px 7px" }} onClick={() => setShowPrompt(!showPrompt)}>{showPrompt ? "stream" : "prompt"}</button></span></div>
        )}
        <div className="min-h-0 flex-1 overflow-auto">
          {showPrompt ? <pre className="code m-2" style={{ maxHeight: "none" }}>{promptQ.data ?? "…"}</pre> : stream.map((e) => <StreamRow key={e.id} e={e} />)}
        </div>
      </div>
    </div>
  );
}

function StreamRow({ e }: { e: SwarmEvent }) {
  const [open, setOpen] = useState(false);
  const isTool = e.kind === "agent.tool_use";
  const isRes = e.kind === "agent.tool_result";
  const body = isTool ? JSON.stringify(e.data.input, null, 2) : isRes ? e.data.output : e.data.text ?? e.data.output ?? "";
  return (
    <div className={clsx("border-b border-line px-3 py-1.5 text-[12px]", isRes && "bg-panel-2/40")}>
      <div className="flex cursor-pointer items-baseline gap-2" onClick={() => setOpen(!open)}>
        <span className="mono shrink-0 text-[10.5px] text-ink-3">{fmtTime(e.ts)}</span>
        <span className={clsx("mono shrink-0 text-[11px]", isTool ? "text-accent" : isRes ? (e.data.is_error ? "text-err" : "text-ink-3") : e.kind.startsWith("ratelimit") ? "text-wait" : e.kind === "agent.failed" ? "text-err" : e.kind === "cost.sample" ? "text-ok" : "text-run")}>
          {isTool ? `▸ ${e.data.tool}` : isRes ? "◂ result" : e.kind.replace("agent.", "")}
        </span>
        <span className={clsx("min-w-0 flex-1", !open && "truncate", e.data.thinking && "italic text-ink-3")}>{e.message}</span>
      </div>
      {open && body && <pre className="code mt-1">{typeof body === "string" ? body : JSON.stringify(body, null, 2)}</pre>}
    </div>
  );
}

function EventsPanel({ events }: { events: SwarmEvent[] }) {
  const [filter, setFilter] = useState("");
  const rows = useMemo(() => {
    const f = filter.toLowerCase();
    const list = f ? events.filter((e) => e.kind.includes(f) || e.message.toLowerCase().includes(f) || (e.agent_id ?? "").includes(f) || (e.phase_id ?? "").includes(f)) : events;
    return list.slice(-1500).reverse();
  }, [events, filter]);
  return (
    <div className="flex h-full flex-col">
      <input className="input mb-2" placeholder="filter kind / message / agent / phase" value={filter} onChange={(e) => setFilter(e.target.value)} />
      <div className="panel min-h-0 flex-1 overflow-auto">
        {rows.map((e) => (
          <div key={e.id} className={clsx("event-row", `lvl-${e.level}`)}>
            <span className="mono text-[10.5px] text-ink-3">{fmtTime(e.ts)}</span>
            <span className="mono truncate text-[11px]">{e.kind}</span>
            <span className="truncate"><span className="text-ink-3">{[...e.phase_path, e.phase_id].filter(Boolean).join("/")}{e.item ? `[${e.item}]` : ""}{e.round != null ? `#${e.round}` : ""}{e.agent_id ? ` @${e.agent_id}` : ""} </span>{e.message}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function GatesPanel({ events }: { events: SwarmEvent[] }) {
  const verdicts = events.filter((e) => e.kind === "gate.verdict").reverse();
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="panel h-full overflow-auto">
      {verdicts.length === 0 && <div className="p-3 text-ink-3">No gate verdicts yet.</div>}
      {verdicts.map((e) => (
        <div key={e.id} className="border-b border-line px-3 py-2 text-[12px]">
          <div className="flex cursor-pointer items-center gap-2" onClick={() => setOpen(open === e.id ? null : e.id)}>
            <span className={clsx("status-dot", e.data.passed ? "s-passed" : "s-failed")} />
            <span className="mono">{e.phase_id}{e.item ? `[${e.item}]` : ""}{e.round != null ? `#${e.round}` : ""}</span>
            <span className={e.data.passed ? "text-ok" : "text-warn"}>{e.data.passed ? "PASS" : `FAIL → ${e.data.on_fail}`}</span>
            <span className="truncate text-ink-2">{e.data.reason}</span>
            <span className="mono ml-auto text-[10.5px] text-ink-3">{fmtTime(e.ts)}</span>
          </div>
          {open === e.id && Object.keys(e.data.detail ?? {}).length > 0 && <pre className="code mt-2">{JSON.stringify(e.data.detail, null, 2)}</pre>}
        </div>
      ))}
    </div>
  );
}

function ArtifactsPanel({ runId, artifacts }: { runId: string; artifacts: Record<string, string> }) {
  const [sel, setSel] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["artifact", runId, sel], queryFn: () => api.artifact(runId, artifacts[sel!]), enabled: !!sel });
  const keys = Object.keys(artifacts).sort();
  return (
    <div className="grid h-full grid-cols-[260px_1fr] gap-2">
      <div className="panel min-h-0 overflow-auto">
        {keys.map((k) => (
          <button key={k} className={clsx("block w-full border-b border-line px-2 py-1.5 text-left hover:bg-panel-2", sel === k && "bg-panel-2")} onClick={() => setSel(k)}>
            <div className="mono text-[12px]">{k}</div><div className="truncate text-[10.5px] text-ink-3" title={artifacts[k]}>{artifacts[k].split(/[\\/]/).slice(-2).join("/")}</div>
          </button>
        ))}
        {keys.length === 0 && <div className="p-3 text-ink-3">No artifacts yet.</div>}
      </div>
      <div className="panel min-h-0 overflow-auto">
        {sel ? <pre className="code m-0 border-0" style={{ maxHeight: "none" }}>{q.data ?? "…"}</pre> : <div className="p-3 text-ink-3">Select an artifact.</div>}
      </div>
    </div>
  );
}

interface CostSummary { byAgent: Record<string, { cost: number; input: number; output: number; runs: number; waits: number }>; total: number; waits: number; retries: number }
function summarizeCost(events: SwarmEvent[]): CostSummary {
  const byAgent: CostSummary["byAgent"] = {};
  let total = 0, waits = 0, retries = 0;
  for (const e of events) {
    const a = e.agent_id ?? "?";
    if (e.kind === "cost.sample") {
      const s = (byAgent[a] ??= { cost: 0, input: 0, output: 0, runs: 0, waits: 0 });
      s.cost += e.data.cost_usd ?? 0; s.input += (e.data.input_tokens ?? 0) + (e.data.cache_read_tokens ?? 0) + (e.data.cache_creation_tokens ?? 0); s.output += e.data.output_tokens ?? 0; total += e.data.cost_usd ?? 0;
    }
    if (e.kind === "agent.started") (byAgent[a] ??= { cost: 0, input: 0, output: 0, runs: 0, waits: 0 }).runs++;
    if (e.kind === "ratelimit.wait") { waits++; (byAgent[a] ??= { cost: 0, input: 0, output: 0, runs: 0, waits: 0 }).waits++; }
    if (e.kind === "agent.retry") retries++;
  }
  return { byAgent, total, waits, retries };
}

function CostPanel({ cost, st }: { cost: CostSummary; st: { total_cost_usd: number; rate_limit_events: number } }) {
  const rows = Object.entries(cost.byAgent).sort((a, b) => b[1].cost - a[1].cost);
  const max = Math.max(...rows.map(([, r]) => r.cost), 0.01);
  return (
    <div className="panel h-full overflow-auto p-3 text-[12px]">
      <div className="mb-3 grid grid-cols-4 gap-2">
        <Stat k="total" v={fmtMoney(st.total_cost_usd || cost.total)} />
        <Stat k="rate-limit waits" v={String(st.rate_limit_events || cost.waits)} />
        <Stat k="transport retries" v={String(cost.retries)} />
        <Stat k="agent roles" v={String(rows.length)} />
      </div>
      {rows.map(([a, r]) => (
        <div key={a} className="mb-2">
          <div className="flex items-baseline gap-2"><span className="mono">@{a}</span><span className="text-ink-3">{r.runs} run{r.runs === 1 ? "" : "s"} · {fmtTokens(r.input)} in · {fmtTokens(r.output)} out{r.waits ? ` · ${r.waits} waits` : ""}</span><span className="mono ml-auto">{fmtMoney(r.cost)}</span></div>
          <div className="mt-1 h-1.5 rounded bg-panel-2"><div className="h-full rounded bg-accent" style={{ width: `${(r.cost / max) * 100}%` }} /></div>
        </div>
      ))}
      {rows.length === 0 && <div className="text-ink-3">No cost samples yet. Copilot sessions report no token usage.</div>}
    </div>
  );
}
function Stat({ k, v }: { k: string; v: string }) {
  return <div className="panel p-2"><div className="label">{k}</div><div className="mono text-[15px]">{v}</div></div>;
}
