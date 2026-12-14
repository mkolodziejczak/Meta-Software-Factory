// Settings: how long the factory keeps runs, how much it does at once, its clock, how long it
// waits for answers, where it posts to Slack, and whether schedules fire. Fields not shown here
// (budgets, the default coding agent) are kept as they are.

import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type StudioSettings } from "../../lib/api";
import { useFeatures } from "../../modules/registry";
import { Button, Card, Code, ErrorNote, Field, Input, Loading, PageHeader, Section, Toggle, plural, useToast } from "../../ds";
import { ConfirmDialog, FactoryFrame, SaveBar } from "../parts/config-frame";

type S = StudioSettings & { question_timeout_h?: number };

export default function Settings() {
  const qc = useQueryClient();
  const toast = useToast();
  const has = useFeatures();
  const q = useQuery({ queryKey: ["settings"], queryFn: api.settings });
  const [s, setS] = useState<S | null>(null);
  const [dirty, setDirty] = useState(false);
  const [cleaning, setCleaning] = useState(false);
  useEffect(() => { if (q.data && !dirty) setS(q.data as S); }, [q.data, dirty]);
  const save = useMutation({
    mutationFn: () => api.saveSettings({ ...(q.data as S), ...pick(s!) }),
    onSuccess: (d) => { setDirty(false); setS(d as S); qc.setQueryData(["settings"], d); toast("Settings saved", "pass"); },
    onError: (e) => toast(`Not saved: ${(e as Error).message}`, "fail"),
  });
  const cleanup = useMutation({
    mutationFn: api.cleanupNow,
    onSuccess: (r) => { setCleaning(false); toast(r.removed ? `Removed ${plural(r.removed, "old run")}` : "Nothing was old enough to remove", "pass"); qc.invalidateQueries({ queryKey: ["work"] }); },
    onError: (e) => toast(`Did not work: ${(e as Error).message}`, "fail"),
  });
  const slack = useMutation({
    mutationFn: api.testSlack,
    onSuccess: (r) => toast(r.ok ? "Test message sent to Slack" : `Slack said: ${r.detail}`, r.ok ? "pass" : "fail"),
    onError: (e) => toast(`Not sent: ${(e as Error).message}`, "fail"),
  });
  const set = (p: Partial<S>) => { setS((x) => (x ? { ...x, ...p } : x)); setDirty(true); };
  const num = (v: string, min: number, max: number) => Math.max(min, Math.min(max, Math.round(Number(v) || min)));

  return (
    <FactoryFrame>
      <PageHeader title="Settings" description="How this factory keeps its history, how much it does at once and how it reaches you." meta={s?.path ? <span>Stored in <Code>{s.path}</Code></span> : undefined} />
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !s ? <Loading rows={5} /> : (
        <div className="max-w-[76ch]">
          <Section title="History" description="Everything about a run (transcripts, notes, checks, messages) is kept this long, then removed. Pinned runs stay.">
            <Card>
              <div className="grid grid-cols-1 gap-x-5 sm:grid-cols-2">
                <Field label="Keep runs for" htmlFor="st-ret" hint="Days.">
                  <Input id="st-ret" type="number" min={1} max={3650} value={s.retention_days} onChange={(e) => set({ retention_days: num(e.target.value, 1, 3650) })} />
                </Field>
                <Field label="Keep failed and cancelled runs for" htmlFor="st-fail" hint="Days. Empty: as long as the others.">
                  <Input id="st-fail" type="number" min={1} max={3650} value={s.keep_failed_days ?? ""} placeholder={String(s.retention_days)} onChange={(e) => set({ keep_failed_days: e.target.value ? num(e.target.value, 1, 3650) : null })} />
                </Field>
              </div>
              <Toggle checked={s.cleanup_enabled} onChange={(cleanup_enabled) => set({ cleanup_enabled })} label="Remove old runs automatically" description="At start and every hour." />
              <div className="mt-4"><Button size="sm" disabled={dirty} onClick={() => setCleaning(true)}>Remove old runs now</Button>{dirty && <span className="ml-3 text-[12.5px] text-ink-3">Save first.</span>}</div>
            </Card>
          </Section>

          <Section title="Capacity and waiting">
            <Card>
              <div className="grid grid-cols-1 gap-x-5 sm:grid-cols-2">
                <Field label="Runs at once" htmlFor="st-conc" hint={`Applies after a restart; now ${s.effective_max_concurrent ?? s.max_concurrent_runs}. More waits in a queue.`}>
                  <Input id="st-conc" type="number" min={1} max={64} value={s.max_concurrent_runs} onChange={(e) => set({ max_concurrent_runs: num(e.target.value, 1, 64) })} />
                </Field>
                <Field label="Wait for an answer" htmlFor="st-q" hint="Hours a run waits on an unanswered question before it fails. 0: forever.">
                  <Input id="st-q" type="number" min={0} max={720} value={s.question_timeout_h ?? 24} onChange={(e) => set({ question_timeout_h: Math.max(0, Math.min(720, Math.round(Number(e.target.value) || 0))) })} />
                </Field>
              </div>
            </Card>
          </Section>

          <Section title="Time and schedules">
            <Card>
              <Field label="Timezone" htmlFor="st-tz" hint="An IANA name like Europe/Berlin. Schedules, days and weeks are read in it.">
                <Input id="st-tz" mono value={s.timezone} onChange={(e) => set({ timezone: e.target.value })} />
              </Field>
              {has("schedules") && <Toggle checked={s.schedules_enabled} onChange={(schedules_enabled) => set({ schedules_enabled })} label="Run schedules" description={<>Scheduled work fires at its time. Off: nothing starts by itself. See <Link className="text-brand-ink hover:underline" to="/schedules">Schedules</Link>.</>} />}
            </Card>
          </Section>

          <Section title="Slack" description="Agents reach you here when they notify you; scheduled work can deliver its report here.">
            <Card>
              <Field label="Incoming webhook" htmlFor="st-slack" hint={s.slack_from_env ? "Now taken from SWARM_SLACK_WEBHOOK in the engine's .env; a value here replaces it." : "In Slack: your app, Incoming Webhooks, copy the URL of the channel."}>
                <Input id="st-slack" mono value={s.slack_webhook_url} placeholder={s.slack_from_env ? "(set in .env)" : "https://hooks.slack.com/services/…"} onChange={(e) => set({ slack_webhook_url: e.target.value })} />
              </Field>
              <div className="flex items-center gap-3">
                <Button size="sm" busy={slack.isPending} disabled={dirty || !(s.slack_webhook_url || s.slack_from_env)} onClick={() => slack.mutate()}>Send a test message</Button>
                {dirty && (s.slack_webhook_url || s.slack_from_env) ? <span className="text-[12.5px] text-ink-3">Save first.</span> : null}
              </div>
              {s.slack?.inbound && <p className="mt-3 text-[12.5px] text-ink-3">Two-way Slack is set up: {s.slack.connected ? "connected" : `not connected${s.slack.last_error ? ` (${s.slack.last_error})` : " yet"}`}.</p>}
            </Card>
          </Section>

          <Section title="Spending limits">
            <p className="text-[13px] text-ink-2">Limits per run, day and week are set on <Link to="/spend" className="text-brand-ink hover:underline">Spend</Link>, next to what the factory spent. The default coding agent is on <Link to="/factory/agents" className="text-brand-ink hover:underline">Coding agents</Link>.</p>
          </Section>

          <SaveBar dirty={dirty} busy={save.isPending} onSave={() => save.mutate()} onDiscard={() => { setDirty(false); setS(q.data as S); }} label="Save settings" />
        </div>
      )}
      <ConfirmDialog open={cleaning} onClose={() => setCleaning(false)} title="Remove old runs now?" confirm="Remove old runs" busy={cleanup.isPending} onConfirm={() => cleanup.mutate()}>
        Every run older than the time set above goes, with its transcripts and notes. Pinned runs stay.
      </ConfirmDialog>
    </FactoryFrame>
  );
}

/** Only the fields this page owns; everything else is sent back as the server gave it. */
function pick(s: S): Partial<S> {
  const { retention_days, keep_failed_days, cleanup_enabled, max_concurrent_runs, question_timeout_h, timezone, schedules_enabled, slack_webhook_url } = s;
  return { retention_days, keep_failed_days, cleanup_enabled, max_concurrent_runs, question_timeout_h, timezone, schedules_enabled, slack_webhook_url };
}

