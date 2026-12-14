import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { AlertTriangle, Link2, Play, Plus, Users } from "lucide-react";
import { api } from "../lib/api";
import { CopyId, NewItemDialog } from "../components/ui";
import { AgentsPanel } from "./Agents";

import { useFeatures } from "../modules/registry";

export default function TeamsPage({ tab: initial }: { tab?: "teams" | "agents" } = {}) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const [params] = useSearchParams();
  const has = useFeatures();
  const [tab, setTab] = useState<"teams" | "agents">(initial ?? (params.get("tab") === "agents" ? "agents" : "teams"));
  const teams = useQuery({ queryKey: ["teams"], queryFn: api.teams });
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.agents });
  const [creating, setCreating] = useState(false);

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-12 shrink-0 items-center gap-1 border-b border-line px-5">
        <div className="tabs" role="tablist">
          <div role="tab" aria-selected={tab === "teams"} className={clsx("tab", tab === "teams" && "active")} onClick={() => setTab("teams")}>Teams · {teams.data?.length ?? "…"}</div>
          {has("standing_agents") && <div role="tab" aria-selected={tab === "agents"} className={clsx("tab", tab === "agents" && "active")} onClick={() => setTab("agents")}>Standing agents · {agents.data?.length ?? "…"}</div>}
        </div>
        <div className="ml-auto">
          {tab === "teams" && <button className="btn btn-primary" onClick={() => setCreating(true)}><Plus size={14} /> New team</button>}
        </div>
      </div>

      {tab === "agents" ? (
        <AgentsPanel />
      ) : (
        <div className="min-h-0 flex-1 overflow-auto px-6 py-5">
          <p className="mb-4 max-w-3xl text-ink-2">Who does the work: a lead and the roles it can bring in, described in prose. Give a team a task on its own, or pair it with a process.</p>
          {teams.isError && <div className="text-err">Cannot reach the server — is `swarm serve` running on :8710?</div>}
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
            {teams.data?.map((t) => {
              const members = t.roles.filter((r) => r.id !== "lead");
              const internal = members.filter((r) => !r.ref);
              const external = members.filter((r) => r.ref);
              return (
                <div key={t.id} className="panel flex flex-col p-4" style={{ borderTop: `3px solid ${t.color ?? "var(--color-line-2)"}` }}>
                  <div className="flex items-start gap-3">
                    <div className="text-[22px] leading-none">{t.icon ?? "👥"}</div>
                    <div className="min-w-0 flex-1">
                      <Link to={`/teams/${t.id}`} className="block truncate text-[15px] font-semibold hover:text-accent">{t.name}</Link>
                      <CopyId id={t.id} />
                      <p className="mt-1 line-clamp-3 text-[12px] text-ink-2">{t.description || "—"}</p>
                    </div>
                  </div>
                  <div className="mt-3 flex flex-wrap gap-1 text-[11px]">
                    <span className="chip">🧠 lead{t.lead_ref ? ` = ${t.lead_ref}` : ""}</span>
                    {internal.map((r) => <span key={r.id} className="chip">{r.icon ? `${r.icon} ` : ""}{r.label || r.id}</span>)}
                    {external.map((r) => <span key={r.id} className="chip border-wait/60 text-wait"><Link2 size={10} /> {r.label || r.id}</span>)}
                    {members.length === 0 && <span className="text-ink-3">lead only — invents roles as needed</span>}
                  </div>
                  <div className="mt-3 flex items-center gap-3 text-[11.5px] text-ink-3">
                    <span>{t.processes?.length ? `processes: ${t.processes.join(", ")}` : "no default process"}</span>
                    <span>{t.runs ?? 0} runs</span>
                    {(t.problems?.length ?? 0) > 0 && <span className="flex items-center gap-1 text-warn" title={t.problems!.join("\n")}><AlertTriangle size={12} /> {t.problems!.length}</span>}
                  </div>
                  <div className="mt-3 flex gap-2">
                    <button className="btn btn-primary" disabled={(t.problems?.length ?? 0) > 0} onClick={() => nav(`/launch?team=${t.id}`)}><Play size={13} /> Give it a task</button>
                    <Link className="btn" to={`/teams/${t.id}`}><Users size={13} /> Edit</Link>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {creating && (
        <NewItemDialog
          kind="team"
          templates={(teams.data ?? []).map((t) => ({ id: t.id, name: t.name }))}
          leads={(agents.data ?? []).map((a) => ({ id: a.id, label: `${a.icon ?? ""} ${a.label || a.id}`.trim() }))}
          onCreate={async (b) => { const t = await api.createTeam(b); qc.invalidateQueries({ queryKey: ["teams"] }); nav(`/teams/${t.id}`); }}
          onClose={() => setCreating(false)}
        />
      )}
    </div>
  );
}
