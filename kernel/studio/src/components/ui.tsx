// Small shared pieces for the Team / Process / Agent editors.

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../lib/api";
import { Check, Copy, Plus } from "lucide-react";

/** The studio's coding agent, as a label: what an unset "coding agent" picker means. */
export function useStudioCodingAgent(): string {
  const settings = useQuery({ queryKey: ["settings"], queryFn: api.settings });
  const providers = useQuery({ queryKey: ["providers"], queryFn: api.providers });
  const ca = settings.data?.coding_agent;
  if (!ca) return "studio default";
  const label = providers.data?.find((p) => p.id === ca.provider)?.label ?? ca.provider;
  return `studio default: ${label}${ca.model ? ` · ${ca.model}` : ""}`;
}

/** An agent's or team's id, with a copy button: what you start a Slack message with. */
export function CopyId({ id, className }: { id: string; className?: string }) {
  const [copied, setCopied] = useState(false);
  const copy = (e: React.SyntheticEvent) => {
    e.preventDefault();
    e.stopPropagation(); // inside a clickable row or a link
    navigator.clipboard?.writeText(id).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1200); }).catch(() => {});
  };
  return (
    <span className={clsx("mono inline-flex items-center gap-1 text-[10.5px] text-ink-3", className)} title={`Its id. In Slack, start a message with "${id}: …"`}>
      {id}
      <span role="button" tabIndex={0} aria-label={`Copy ${id}`} className="cursor-pointer hover:text-ink" onClick={copy} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && copy(e)}>
        {copied ? <Check size={11} /> : <Copy size={11} />}
      </span>
    </span>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="mb-3">
      <label className="label">{label}</label>
      {children}
      {hint && <div className="mt-0.5 text-[10.5px] text-ink-3">{hint}</div>}
    </div>
  );
}

export function Prose({ value, onChange, rows = 4, placeholder }: { value: string; onChange: (v: string) => void; rows?: number; placeholder?: string }) {
  return <textarea className="textarea" rows={rows} value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} style={{ fontFamily: "var(--font-sans)" }} />;
}

export function Lines({ value, onChange, rows = 6, placeholder }: { value: string[]; onChange: (v: string[]) => void; rows?: number; placeholder?: string }) {
  return (
    <textarea
      className="textarea"
      rows={rows}
      value={value.join("\n")}
      placeholder={placeholder}
      onChange={(e) => onChange(e.target.value.split("\n").map((s) => s.replace(/^\s*[-•]\s*/, "")).filter((s) => s.trim()))}
      style={{ fontFamily: "var(--font-sans)" }}
    />
  );
}

export function MultiPick({ value, options, onChange, empty = "nothing to pick yet" }: { value: string[]; options: string[]; onChange: (v: string[]) => void; empty?: string }) {
  return (
    <div className="flex flex-wrap gap-1">
      {options.map((o) => {
        const on = value.includes(o);
        return (
          <button key={o} type="button" className={clsx("chip", on && "border-accent text-ink")} onClick={() => onChange(on ? value.filter((v) => v !== o) : [...value, o])}>
            {o}
          </button>
        );
      })}
      {options.length === 0 && <span className="text-[11px] text-ink-3">{empty}</span>}
    </div>
  );
}

export function slug(s: string): string {
  const out = s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);
  return (/^[a-z]/.test(out) ? out : `x_${out}`) || "item";
}

export function NewItemDialog({
  kind, templates, defaultTemplate, leads, onCreate, onClose,
}: {
  kind: "team" | "process";
  templates: { id: string; name: string }[];
  defaultTemplate?: string | null;
  leads?: { id: string; label: string }[]; // teams: standing agents that can lead
  onCreate: (body: { id: string; name: string; description: string; template: string | null; lead_ref?: string | null }) => Promise<unknown>;
  onClose: () => void;
}) {
  const [form, setForm] = useState({ id: "", name: "", description: "", template: defaultTemplate ?? "", lead_ref: "" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-6" onClick={onClose}>
      <form
        className="panel w-[460px] max-w-full p-5"
        onClick={(e) => e.stopPropagation()}
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setErr(null);
          try {
            await onCreate({ ...form, template: form.template || null, lead_ref: form.lead_ref || null });
          } catch (x) {
            setErr((x as Error).message);
            setBusy(false);
          }
        }}
      >
        <div className="mb-3 text-[15px] font-semibold">New {kind}</div>
        <Field label="name">
          <input className="input" autoFocus value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value, id: form.id && form.id !== slug(form.name) ? form.id : slug(e.target.value) })} required />
        </Field>
        <Field label="id"><input className="input mono" value={form.id} onChange={(e) => setForm({ ...form, id: slug(e.target.value) })} required /></Field>
        <Field label="description"><Prose rows={2} value={form.description} onChange={(v) => setForm({ ...form, description: v })} /></Field>
        <Field label="start from">
          <select className="select" value={form.template} onChange={(e) => setForm({ ...form, template: e.target.value })}>
            <option value="">{kind === "team" ? "Blank — a lead, nobody else yet" : "Blank — no steps yet"}</option>
            {templates.map((t) => <option key={t.id} value={t.id}>Copy of {t.name}</option>)}
          </select>
        </Field>
        {kind === "team" && !form.template && (leads?.length ?? 0) > 0 && (
          <Field label="led by" hint="A standing agent leads with its own memory and tools; you can change this later on the Lead card.">
            <select className="select" value={form.lead_ref} onChange={(e) => setForm({ ...form, lead_ref: e.target.value })}>
              <option value="">the Swarm Lead — a role of this team</option>
              {leads!.map((a) => <option key={a.id} value={a.id}>{a.label} — standing agent</option>)}
            </select>
          </Field>
        )}
        {err && <div className="mb-2 text-err">{err}</div>}
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={busy}><Plus size={13} /> Create</button>
        </div>
      </form>
    </div>
  );
}

export function Problems({ problems }: { problems: string[] }) {
  if (!problems.length) return null;
  return (
    <div className="mb-3 rounded border border-warn/40 bg-panel px-3 py-2 text-[12px] text-warn">
      {problems.map((p) => <div key={p}>• {p}</div>)}
    </div>
  );
}
