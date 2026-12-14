import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Save, Trash2 } from "lucide-react";
import { api, type StudioSettings } from "../lib/api";
import { Field } from "../components/ui";
import { ModuleSettings } from "../components/ModuleSettings";

export default function SettingsPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["settings"], queryFn: api.settings });
  const [s, setS] = useState<StudioSettings | null>(null);
  const [dirty, setDirty] = useState(false);
  useEffect(() => { if (q.data && !dirty) setS(q.data); }, [q.data, dirty]);
  const save = useMutation({ mutationFn: () => api.saveSettings(s!), onSuccess: (d) => { setS(d); setDirty(false); qc.invalidateQueries({ queryKey: ["settings"] }); } });
  const cleanup = useMutation({ mutationFn: api.cleanupNow, onSuccess: () => qc.invalidateQueries({ queryKey: ["runs"] }) });
  const testSlack = useMutation({ mutationFn: api.testSlack });
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.agents });
  const providers = useQuery({ queryKey: ["providers"], queryFn: api.providers });
  if (!s) return <div className="p-6 text-ink-3">Loading…</div>;
  const set = (p: Partial<StudioSettings>) => { setS({ ...s, ...p }); setDirty(true); };
  return (
    <div className="mx-auto max-w-2xl px-6 py-6">
      <div className="mb-4 flex items-end justify-between">
        <div><h1 className="text-[20px] font-semibold tracking-tight">Settings</h1><p className="text-ink-2">Stored in <span className="mono">{s.path}</span>.</p></div>
        <button className="btn btn-primary" disabled={!dirty || save.isPending} onClick={() => save.mutate()}><Save size={13} /> {dirty ? "Save" : "Saved"}</button>
      </div>
      <ModuleSettings />
      <div className="panel mb-4 p-5">
        <div className="mb-1 text-[13px] font-medium">Coding agent</div>
        <p className="mb-3 text-[12px] text-ink-2">The CLI every team, role and standing agent uses unless it names its own. A team, role or agent can still pick another one in its editor.</p>
        {(() => {
          const ca = s.coding_agent;
          const picked = providers.data?.find((p) => p.id === (s.default_provider || ca?.provider));
          const auto = providers.data?.find((p) => p.id === ca?.provider);
          return (
            <div className="grid grid-cols-2 gap-x-4">
              <Field label="coding agent" hint={s.default_provider ? (picked && !picked.installed ? "Not installed on this machine: runs will fail until it is." : "") : ca?.installed.length ? `Picked from what is installed (${ca.installed.join(", ")}).` : "No supported coding agent is installed; install one and restart the server."}>
                <select className="select" value={s.default_provider} onChange={(e) => set({ default_provider: e.target.value, default_model: "" })}>
                  <option value="">pick automatically{auto ? ` (now: ${auto.label})` : ""}</option>
                  {providers.data?.map((p) => <option key={p.id} value={p.id}>{p.label}{p.installed ? "" : " (not installed)"}</option>)}
                </select>
              </Field>
              <Field label="model" hint={s.default_provider ? "Empty = that coding agent's own default model." : "Pick a coding agent to choose its model."}>
                <input className="input mono" list="studio-models" disabled={!s.default_provider} value={s.default_model} placeholder="its default" onChange={(e) => set({ default_model: e.target.value })} />
                <datalist id="studio-models">{picked?.suggested_models.map((m) => <option key={m} value={m} />)}</datalist>
              </Field>
            </div>
          );
        })()}
      </div>
      <div className="panel p-5">
        <div className="mb-3 text-[13px] font-medium">Run history</div>
        <div className="grid grid-cols-2 gap-x-4">
          <Field label="keep runs for (days)" hint="Everything about a run — transcripts, notes, board, messages — is kept this long, then removed. Pinned runs are kept forever."><input className="input mono" type="number" min={1} max={3650} value={s.retention_days} onChange={(e) => set({ retention_days: Number(e.target.value) })} /></Field>
          <Field label="failed / cancelled runs (days, optional)" hint="A shorter retention for runs that did not complete. Empty = same as above."><input className="input mono" type="number" min={1} max={3650} value={s.keep_failed_days ?? ""} onChange={(e) => set({ keep_failed_days: e.target.value ? Number(e.target.value) : null })} /></Field>
        </div>
        <label className="mb-3 flex items-center gap-2 text-[12.5px]"><input type="checkbox" checked={s.cleanup_enabled} onChange={(e) => set({ cleanup_enabled: e.target.checked })} /> remove expired runs automatically (at startup and hourly)</label>
        <div className="flex items-center gap-3 text-[12px] text-ink-3">
          <button className="btn" disabled={dirty || cleanup.isPending} onClick={() => confirm("Remove every run past retention now?") && cleanup.mutate()}><Trash2 size={12} /> clean up now</button>
          {cleanup.data && <span>removed {cleanup.data.removed}</span>}
        </div>
      </div>
      <div className="panel mt-4 p-5">
        <div className="mb-3 text-[13px] font-medium">Capacity</div>
        <Field label="runs at once" hint={`Applies after the server restarts. Currently ${s.effective_max_concurrent}. Consult sessions started from inside a run count too.`}><input className="input mono w-32" type="number" min={1} max={64} value={s.max_concurrent_runs} onChange={(e) => set({ max_concurrent_runs: Number(e.target.value) })} /></Field>
      </div>
      <div className="panel mt-4 p-5">
        <div className="mb-1 text-[13px] font-medium">Notifications and schedules</div>
        <p className="mb-3 text-[12px] text-ink-2">Agents reach you through <span className="mono">swarm notify</span>, which posts to this Slack webhook (or as the bot, when two-way Slack is set up in engine/.env); a recipe can also deliver its final note here. Recipes with a cron schedule fire in the timezone below.</p>
        <Field label="Slack incoming webhook URL" hint={s.slack_from_env ? "Currently taken from SWARM_SLACK_WEBHOOK in engine/.env — filling this overrides it." : "Slack → your app → Incoming Webhooks → copy the URL for the channel you want the briefings in. Or set SWARM_SLACK_WEBHOOK in engine/.env."}><input className="input mono" value={s.slack_webhook_url} onChange={(e) => set({ slack_webhook_url: e.target.value })} placeholder={s.slack_from_env ? "(set in engine/.env)" : "https://hooks.slack.com/services/…"} /></Field>
        <div className="mb-3 flex items-center gap-3 text-[12px] text-ink-3">
          <button className="btn" disabled={dirty || testSlack.isPending || !(s.slack_webhook_url || s.slack_from_env)} onClick={() => testSlack.mutate()}>send a test message</button>
          {testSlack.isSuccess && <span className="text-ok">sent</span>}
          {testSlack.isError && <span className="text-err">{(testSlack.error as Error).message}</span>}
          {dirty && s.slack_webhook_url && <span>save first</span>}
        </div>
        <div className="mb-3 rounded border border-line p-3 text-[12px]">
          <div className="mb-1 font-medium">Slack, both ways</div>
          {s.slack?.inbound ? (
            <p className="text-ink-2">{s.slack.connected ? <span className="text-ok">Connected.</span> : <span className="text-warn">Not connected{s.slack.last_error ? `: ${s.slack.last_error}` : " yet"}.</span>} Reply in a question's thread to answer it, reply under a delivered note to continue with that agent, or DM the bot to start a thread with an agent or a team.</p>
          ) : (
            <p className="text-ink-2">Off. To answer questions and reply to briefings from Slack, set {s.slack?.missing.map((m, i) => <span key={m}>{i ? ", " : ""}<span className="mono">{m}</span></span>)} in <span className="mono">engine/.env</span> (steps in <span className="mono">.env.example</span>) and restart the server.</p>
          )}
          {!!s.id_clashes?.length && (
            <p className="mb-2 text-warn">Both a standing agent and a team are called {s.id_clashes.map((id, i) => <span key={id}>{i ? ", " : ""}<span className="mono">{id}</span></span>)}: a Slack DM naming it cannot tell which you mean. Rename one of them.</p>
          )}
          <Field label="default agent for a Slack DM that names none" hint="Otherwise start the message with the agent's or team's id, e.g. assistant: …">
            <select className="select" value={s.default_chat_agent ?? ""} onChange={(e) => set({ default_chat_agent: e.target.value })}>
              <option value="">none — ask which agent</option>
              {agents.data?.map((a) => <option key={a.id} value={a.id}>{a.icon ?? ""} {a.label || a.id}</option>)}
            </select>
          </Field>
        </div>
        <div className="grid grid-cols-2 gap-x-4">
          <Field label="timezone (IANA)" hint="Schedules like 0 7 * * 1-5 are read in this zone."><input className="input mono" value={s.timezone} onChange={(e) => set({ timezone: e.target.value })} /></Field>
          <label className="mt-6 flex items-center gap-2 text-[12.5px]"><input type="checkbox" checked={s.schedules_enabled} onChange={(e) => set({ schedules_enabled: e.target.checked })} /> run scheduled recipes</label>
        </div>
      </div>
      <div className="panel mt-4 p-5">
        <div className="mb-1 text-[13px] font-medium">Connectors</div>
        <p className="mb-3 text-[12px] text-ink-2">Credentials for the standing agents' connectors live in one file: <span className="mono">{s.env_file}</span>{s.env_file_exists ? "" : " (missing — copy engine/.env.example)"}. An agent picks a variable up from its <span className="mono">mcp.json</span> as <span className="mono">{"${NAME}"}</span>. Fill the file, restart the server, then sign an agent's connectors in once with <span className="mono">uv run swarm login &lt;agent&gt;</span>.</p>
        <table className="w-full text-[12px]">
          <tbody>
            {s.connectors?.map((c) => (
              <tr key={c.name} className="border-t border-line">
                <td className="py-1.5 pr-3"><span className={c.set ? "text-ok" : "text-ink-3"}>{c.set ? "●" : "○"}</span></td>
                <td className="mono py-1.5 pr-3">{c.name}</td>
                <td className="py-1.5 pr-3 text-ink-2">{c.about}</td>
                <td className="py-1.5 text-ink-3">{c.agents.length ? c.agents.join(", ") : c.optional ? "optional" : "no agent uses it"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {save.isError && <div className="mt-3 text-err">{(save.error as Error).message}</div>}
    </div>
  );
}
