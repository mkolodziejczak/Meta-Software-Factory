import { useMemo } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { MessageSquare } from "lucide-react";
import { api } from "../lib/api";
import { useSwarmFeed } from "../lib/live";
import { elapsed, fmtDate, fmtDuration, fmtMoney } from "../lib/format";

export default function RunsPage() {
  const runs = useQuery({ queryKey: ["runs"], queryFn: () => api.runs({ limit: 200 }), refetchInterval: 4000 });
  const summary = useQuery({ queryKey: ["runs-summary"], queryFn: api.runsSummary, refetchInterval: 8000 });
  const feed = useSwarmFeed();
  const live = useMemo(() => feed.events.slice(-80).reverse(), [feed.events]);
  const s = summary.data;
  const listed = runs.data; // thread replies included (tagged); the editors' assistant is not

  return (
    <div className="flex h-full flex-col">
      <div className="grid shrink-0 grid-cols-6 gap-2 border-b border-line px-5 py-3">
        <Tile k="active now" v={s ? `${s.active}${s.queued ? ` +${s.queued} queued` : ""}` : "…"} accent={!!s?.active} />
        <Tile k="completed" v={String(s?.by_status.completed ?? 0)} />
        <Tile k="failed / cancelled" v={`${s?.by_status.failed ?? 0} / ${s?.by_status.cancelled ?? 0}`} />
        <Tile k="waiting on rate limit" v={String(s?.by_status.waiting_rate_limit ?? 0)} />
        <Tile k="total spend" v={fmtMoney(s?.cost_usd)} />
        <Tile k="avg duration" v={s?.avg_duration_s != null ? fmtDuration(s.avg_duration_s * 1000) : "–"} />
      </div>

      <div className="grid min-h-0 flex-1 grid-cols-[1fr_320px]">
        <div className="min-h-0 overflow-auto">
          <table className="w-full text-[12px]">
            <thead className="sticky top-0 bg-panel text-left text-[10.5px] uppercase tracking-wider text-ink-3">
              <tr>
                <th className="px-3 py-2"> </th>
                <th className="py-2">run</th>
                <th className="py-2">who · how</th>
                <th className="py-2 text-right">sessions</th>
                <th className="py-2 text-right">tools</th>
                <th className="py-2 text-right">subagents</th>
                <th className="py-2 text-right">consults</th>
                <th className="py-2 text-right">tasks</th>
                <th className="py-2 text-right">waits</th>
                <th className="py-2 text-right">elapsed</th>
                <th className="py-2 pr-3 text-right">cost</th>
              </tr>
            </thead>
            <tbody>
              {listed?.map((r) => {
                const st = r.stats;
                const who = r.team_id?.startsWith("agent:") ? `◆ ${r.team_id.slice(6)}` : r.team_id ?? r.harness_id;
                return (
                  <tr key={r.run_id} className="border-b border-line hover:bg-panel-2">
                    <td className="px-3 py-2"><span className={clsx("status-dot", `s-${r.status}`)} title={r.status} /></td>
                    <td className="py-2">
                      <Link to={`/runs/${r.run_id}`} className="block max-w-[360px] truncate font-medium hover:text-accent">{r.pinned ? "📌 " : ""}{r.continues ? "↳ " : ""}{r.title || <span className="text-ink-3">(no title)</span>}</Link>
                      {r.thread && <Link to={`/chat?who=${encodeURIComponent(r.thread.who)}&c=${r.thread.conv_id}`} className="chip mt-0.5 hover:border-ink-3 hover:text-ink" title={r.thread.title ?? "open the thread"}><MessageSquare size={10} /> thread reply</Link>}
                      <div className="mono max-w-[360px] truncate text-[10.5px] text-ink-3" title={r.workspace ?? ""}>{r.run_id} · {fmtDate(r.created_at)} · {r.workspace}</div>
                    </td>
                    <td className="py-2 text-ink-2">{who}{r.process_id ? <span className="text-ink-3"> · {r.process_id}</span> : null}</td>
                    <td className="mono py-2 text-right">{st?.agent_sessions ?? "–"}</td>
                    <td className="mono py-2 text-right">{st?.tool_calls ?? "–"}</td>
                    <td className="mono py-2 text-right">{st?.subagents ?? "–"}</td>
                    <td className="mono py-2 text-right">{st?.consults ?? "–"}</td>
                    <td className="mono py-2 text-right">{st && st.tasks_total ? `${st.tasks_done}/${st.tasks_total}` : "–"}</td>
                    <td className={clsx("mono py-2 text-right", st?.rate_limit_waits ? "text-wait" : "")}>{st?.rate_limit_waits ?? "–"}</td>
                    <td className="mono py-2 text-right text-ink-2">{elapsed(r.started_at, r.finished_at)}</td>
                    <td className="mono py-2 pr-3 text-right">{fmtMoney(r.cost_usd)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {listed?.length === 0 && <div className="p-6 text-ink-3">No runs yet. Start a swarm, or give a team a task.</div>}
        </div>
        <div className="flex min-h-0 flex-col border-l border-line">
          <div className="panel-h">
            <span>Live feed · all runs</span>
            <span className={clsx("normal-case tracking-normal", feed.connected ? "text-ok" : "text-ink-3")}>{feed.connected ? "live" : "reconnecting"}</span>
          </div>
          <div className="min-h-0 flex-1 overflow-auto">
            {live.map((e) => (
              <Link key={e.id} to={`/runs/${e.parent_run_id ?? e.run_id}`} className="block border-b border-line px-3 py-1.5 hover:bg-panel-2">
                <div className="flex items-center gap-2 text-[10.5px] text-ink-3"><span className="mono truncate">{e.run_id}</span><span className={clsx("mono shrink-0", `lvl-${e.level}`)}>{e.kind}</span></div>
                <div className="truncate text-[12px]">{e.agent_id ? <span className="text-ink-2">@{e.agent_id} </span> : null}{e.message}</div>
              </Link>
            ))}
            {live.length === 0 && <div className="p-4 text-ink-3">Waiting for events…</div>}
          </div>
        </div>
      </div>
    </div>
  );
}

function Tile({ k, v, accent }: { k: string; v: string; accent?: boolean }) {
  return (
    <div className="panel px-3 py-2">
      <div className="label">{k}</div>
      <div className={clsx("mono text-[16px]", accent && "text-run")}>{v}</div>
    </div>
  );
}
