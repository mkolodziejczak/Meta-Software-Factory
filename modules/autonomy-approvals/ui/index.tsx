// Approvals: where the factory stops for the person. A Home card shows the points in force and
// spend alerts; the Approvals page (Factory → Modules → Approvals) changes them. Same data as
// GET /api/m/autonomy-approvals/status and `factory approvals`.

import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Hand } from "lucide-react";
import { api } from "@kernel/lib/api";
import type { StudioModule } from "@kernel/modules/types";
import { Button, Callout, Card, Checkbox, Code, ErrorNote, Field, Input, Loading, Meter, money, since, useToast } from "@kernel/ds";

const MID = "autonomy-approvals";

interface Point { id: string; label: string; help: string; on: boolean }
interface Alert { run_id: string; title: string; status: string | null; cost_usd: number; alerted_at_usd: number; at: string | null }
interface Running { run_id: string; title: string; cost_usd: number; over: boolean }
interface StatusData {
  points: string[]; spend_alert: boolean; spend_limit_usd: number; points_from: "settings" | "profile";
  known_points: Point[]; alerts: Alert[]; running: Running[];
}

function useStatus(interval = 10000) {
  return useQuery({ queryKey: [MID, "status"], queryFn: () => api.module<StatusData>(MID, "/status"), refetchInterval: interval });
}

// ---------------------------------------------------------------------------
// Home card
// ---------------------------------------------------------------------------

function ApprovalsCard() {
  const q = useStatus(8000);
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={1} />;
  const d = q.data;
  const on = d.known_points.filter((p) => p.on);
  const recent = d.alerts.slice(0, 3);
  return (
    <Card>
      <div className="text-[12.5px] text-ink-3">The factory stops for you</div>
      {on.length ? (
        <ul className="mt-2 space-y-1.5">
          {on.map((p) => (
            <li key={p.id} className="flex items-start gap-2 text-[13px] text-ink">
              <Hand size={14} className="mt-[3px] shrink-0 text-wait" aria-hidden />
              <span>{p.id === "spend-over" ? `When a run spends over ${money(d.spend_limit_usd)}` : p.label}</span>
            </li>
          ))}
        </ul>
      ) : <div className="mt-1.5 text-[13px] text-ink-2">Nowhere: it works on its own and asks only real questions.</div>}

      {d.spend_alert && d.running.length > 0 && (
        <div className="mt-4 space-y-2.5">
          {d.running.slice(0, 3).map((r) => (
            <Link key={r.run_id} to={`/work/${r.run_id}`} className="block hover:opacity-90">
              <Meter label={<span className="truncate">{r.title}</span>} value={r.cost_usd} limit={d.spend_limit_usd} format={(x) => money(x)} />
            </Link>
          ))}
        </div>
      )}

      {recent.length > 0 && (
        <div className="mt-4 border-t border-rule pt-3">
          <div className="mb-1.5 text-[12.5px] text-ink-3">Spend alerts</div>
          <ul className="space-y-1.5">
            {recent.map((a) => (
              <li key={a.run_id} className="flex items-start gap-2 text-[13px]">
                <AlertTriangle size={14} className="mt-[3px] shrink-0 text-warn" aria-label="Over the limit" />
                <Link to={`/work/${a.run_id}`} className="min-w-0 flex-1 truncate text-ink hover:underline">{a.title}</Link>
                <span className="shrink-0 tabular-nums text-ink-2">{money(a.cost_usd)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <Link to="/factory/modules/autonomy-approvals" className="mt-3 inline-block text-[12.5px] text-brand-ink hover:underline">Change where it stops</Link>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// The Approvals page
// ---------------------------------------------------------------------------

function ApprovalsPage() {
  const q = useStatus(15000);
  const qc = useQueryClient();
  const toast = useToast();
  const [points, setPoints] = useState<string[] | null>(null);
  const [limit, setLimit] = useState("");
  useEffect(() => {
    if (q.data && points === null) {
      setPoints(q.data.points);
      setLimit(String(q.data.spend_limit_usd));
    }
  }, [q.data, points]);
  const save = useMutation({
    mutationFn: () => api.module<StatusData>(MID, "/settings", { method: "PUT", body: JSON.stringify({ points, spend_alert: (points ?? []).includes("spend-over"), spend_limit_usd: Number(limit) }) }),
    onSuccess: (d) => {
      qc.setQueryData([MID, "status"], d);
      qc.invalidateQueries({ queryKey: ["module-settings"] });
      setPoints(d.points); setLimit(String(d.spend_limit_usd));
      toast("Approval points saved", "pass");
    },
  });
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data || points === null) return <Loading rows={3} />;
  const d = q.data;
  const limitNum = Number(limit);
  const limitOk = limit.trim() !== "" && Number.isFinite(limitNum) && limitNum >= 0;
  const dirty = JSON.stringify([...points].sort()) !== JSON.stringify([...d.points].sort()) || (limitOk && limitNum !== d.spend_limit_usd);
  const toggle = (id: string, v: boolean) => {
    const next = v ? [...points, id] : points.filter((p) => p !== id);
    setPoints(d.known_points.map((p) => p.id).filter((p) => next.includes(p)));
  };
  return (
    <div className="max-w-[720px]">
      <p className="mb-4 max-w-[70ch] text-[13px] text-ink-2">
        Between these points the factory works on its own. At each one the lead stops, shows what it wants to do and waits for
        your approve, revise or reject in the Inbox. Saving rewrites <Code>rules/approvals.md</Code>, which every agent reads.
      </p>
      <Card padded={false} className="divide-y divide-rule">
        {d.known_points.map((p) => (
          <div key={p.id} className="px-4 py-3">
            <Checkbox checked={points.includes(p.id)} onChange={(v) => toggle(p.id, v)} label={<span className="font-medium text-ink">{p.label}</span>} />
            <div className="ml-6 mt-0.5 text-[12.5px] text-ink-2">{p.help}</div>
          </div>
        ))}
      </Card>

      <div className="mt-5">
        <Field label="Spend limit per run (USD)" htmlFor="ap-limit" error={!limitOk ? "Enter an amount of zero or more." : undefined}
          hint={!points.includes("spend-over") ? "Used when “When a run spends over the limit” is on." : d.alerts.length ? `A run's cost includes the runs it started. ${d.alerts.length} run${d.alerts.length === 1 ? "" : "s"} went over; the latest ${since(d.alerts[0].at)}.` : "A run's cost includes the runs it started. The alert comes once per run; the run keeps going."}>
          <Input id="ap-limit" type="number" min={0} step={1} value={limit} onChange={(e) => setLimit(e.target.value)} className="w-[140px]!" />
        </Field>
      </div>

      {save.isError && <div className="mb-3"><Callout tone="fail" title="Not saved">{(save.error as Error).message}</Callout></div>}
      <div className="flex items-center gap-2">
        <Button variant="primary" disabled={!dirty || !limitOk} busy={save.isPending} onClick={() => save.mutate()}>Save approval points</Button>
        {dirty && <Button variant="ghost" onClick={() => { setPoints(d.points); setLimit(String(d.spend_limit_usd)); }}>Discard</Button>}
        <span className="ml-auto text-[12px] text-ink-3">{d.points_from === "profile" ? "Currently as chosen when the factory was generated." : "Changed here since the factory was generated."}</span>
      </div>
    </div>
  );
}

const mod: StudioModule = {
  id: MID,
  homeCards: [{ id: "approvals", title: "Approvals", component: ApprovalsCard }],
  factorySections: [{ id: "approvals", title: "Approvals", component: ApprovalsPage }],
};
export default mod;
