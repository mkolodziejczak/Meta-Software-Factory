// Hotkeys: key sequences that go to a page ("g h" Home, "n" New work) and "?" for the list.
// Remappable on Factory → Modules → Hotkeys, through the API, or `factory hotkeys --set`.

import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, RotateCcw, Trash2 } from "lucide-react";
import { api } from "@kernel/lib/api";
import type { StudioModule } from "@kernel/modules/types";
import { Badge, Button, Callout, Card, Code, Dialog, ErrorNote, IconButton, Input, Kbd, Loading, Select, useToast } from "@kernel/ds";

const MID = "ux-hotkeys";

interface Row { keys: string; target: string; label: string; default?: string | null; changed?: boolean }
interface Keymap { bindings: Row[]; removed_defaults: Row[]; defaults: Record<string, string>; destinations: { target: string; label: string }[] }

function useKeymap() {
  return useQuery({ queryKey: [MID, "keymap"], queryFn: () => api.module<Keymap>(MID, "/keymap"), staleTime: 30000 });
}

function typing(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

/** "g h" -> <Kbd>g</Kbd> then <Kbd>h</Kbd> */
function Keys({ keys }: { keys: string }) {
  const parts = keys.split(" ");
  return (
    <span className="inline-flex items-center gap-1">
      {parts.map((k, i) => <span key={i} className="inline-flex items-center gap-1">{i > 0 && <span className="text-[11px] text-ink-3">then</span>}<Kbd>{k}</Kbd></span>)}
    </span>
  );
}

function Hotkeys() {
  const nav = useNavigate();
  const q = useKeymap();
  const [help, setHelp] = useState(false);
  const seq = useRef<string[]>([]);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => {
    const map = Object.fromEntries((q.data?.bindings ?? []).map((b) => [b.keys, b.target]));
    const onKey = (e: KeyboardEvent) => {
      if (typing(e.target) || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
      if (document.querySelector('[role="dialog"]') && !help) return; // another dialog has the keyboard
      if (e.key === "Shift") return;
      seq.current = [...seq.current, e.key].slice(-3);
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => { seq.current = []; }, 1200);
      for (let n = seq.current.length; n >= 1; n--) {
        const target = map[seq.current.slice(-n).join(" ")];
        if (target) {
          e.preventDefault();
          seq.current = [];
          if (target === "help") setHelp((h) => !h);
          else { setHelp(false); nav(target); }
          return;
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [q.data, nav, help]);
  const rows = q.data?.bindings ?? [];
  const go = rows.filter((r) => r.target !== "help");
  return (
    <Dialog open={help} onClose={() => setHelp(false)} title="Keyboard shortcuts" description="Type the keys one after the other, anywhere outside a text field." width={480}>
      <ul className="divide-y divide-rule">
        {go.map((r) => (
          <li key={r.keys} className="flex items-center gap-3 py-2 text-[13.5px]">
            <span className="min-w-0 flex-1 text-ink">{r.label === r.target ? <Code>{r.target}</Code> : r.label}</span>
            <Keys keys={r.keys} />
          </li>
        ))}
        {rows.filter((r) => r.target === "help").map((r) => (
          <li key={r.keys} className="flex items-center gap-3 py-2 text-[13.5px]"><span className="flex-1 text-ink">Show or hide this list</span><Keys keys={r.keys} /></li>
        ))}
        <li className="flex items-center gap-3 py-2 text-[13.5px]"><span className="flex-1 text-ink">Close a dialog</span><Kbd>Esc</Kbd></li>
      </ul>
      <p className="mt-3 text-[12.5px] text-ink-3">Change them under Factory, Modules, Hotkeys.</p>
    </Dialog>
  );
}

// ---------------------------------------------------------------------------
// The bindings page (Factory → Modules → Hotkeys)
// ---------------------------------------------------------------------------

interface Draft { keys: string; target: string }

function BindingsPage() {
  const q = useKeymap();
  const qc = useQueryClient();
  const toast = useToast();
  const [draft, setDraft] = useState<Draft[] | null>(null);
  useEffect(() => { if (q.data && !draft) setDraft(q.data.bindings.map((b) => ({ keys: b.keys, target: b.target }))); }, [q.data, draft]);
  const save = useMutation({
    mutationFn: (rows: Draft[]) => api.module<Keymap>(MID, "/bindings", { method: "PUT", body: JSON.stringify({ bindings: Object.fromEntries(rows.filter((r) => r.keys.trim() && r.target.trim()).map((r) => [r.keys.trim(), r.target.trim()])) }) }),
    onSuccess: (km) => { qc.setQueryData([MID, "keymap"], km); setDraft(km.bindings.map((b) => ({ keys: b.keys, target: b.target }))); toast("Shortcuts saved", "pass"); },
  });
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data || !draft) return <Loading rows={3} />;
  const km = q.data;
  const known = new Set(km.destinations.map((d) => d.target));
  const saved = JSON.stringify(km.bindings.map((b) => [b.keys, b.target]));
  const dirty = JSON.stringify(draft.filter((r) => r.keys.trim() && r.target.trim()).map((r) => [r.keys.trim(), r.target.trim()])) !== saved;
  const dupes = new Set(draft.map((r) => r.keys.trim()).filter((k, i, a) => k && a.indexOf(k) !== i));
  const set = (i: number, patch: Partial<Draft>) => setDraft(draft.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const reset = () => setDraft(Object.entries(km.defaults).map(([keys, target]) => ({ keys, target })));
  return (
    <div className="max-w-[760px]">
      <p className="mb-4 max-w-[70ch] text-[13px] text-ink-2">
        Press <Kbd>?</Kbd> anywhere to see these. Keys are typed one after the other (“g” then “h”), outside text fields.
        Agents can change them with <Code>factory hotkeys --set "g b" /backlog</Code>.
      </p>
      <Card padded={false}>
        <div className="grid grid-cols-[150px_minmax(0,1fr)_40px] items-center gap-3 border-b border-rule px-4 py-2 text-[12px] text-ink-3">
          <span>Keys</span><span>Goes to</span><span />
        </div>
        <ul className="divide-y divide-rule">
          {draft.map((r, i) => {
            const custom = r.target && !known.has(r.target);
            return (
              <li key={i} className="grid grid-cols-[150px_minmax(0,1fr)_40px] items-center gap-3 px-4 py-2">
                <Input mono value={r.keys} aria-label="Keys" placeholder="g x" onChange={(e) => set(i, { keys: e.target.value })} className={dupes.has(r.keys.trim()) ? "h-8 border-fail" : "h-8"} />
                <div className="flex min-w-0 items-center gap-2">
                  <Select value={custom ? "__custom" : r.target} aria-label="Goes to" className="h-8 min-w-0 flex-1 text-[13px]"
                    onChange={(e) => set(i, { target: e.target.value === "__custom" ? "/" : e.target.value })}>
                    <option value="" disabled>Choose a page</option>
                    {km.destinations.map((d) => <option key={d.target} value={d.target}>{d.label}</option>)}
                    <option value="__custom">Another page (path)</option>
                  </Select>
                  {custom && <Input mono value={r.target} aria-label="Page path" onChange={(e) => set(i, { target: e.target.value })} className="h-8 w-[180px]" />}
                  {km.defaults[r.keys.trim()] && km.defaults[r.keys.trim()] !== r.target && <Badge>changed</Badge>}
                </div>
                <IconButton label={`Remove ${r.keys || "this shortcut"}`} onClick={() => setDraft(draft.filter((_, j) => j !== i))}><Trash2 size={15} /></IconButton>
              </li>
            );
          })}
        </ul>
        <div className="flex flex-wrap items-center gap-2 border-t border-rule px-4 py-3">
          <Button size="sm" variant="ghost" icon={<Plus size={14} />} onClick={() => setDraft([...draft, { keys: "", target: "" }])}>Add a shortcut</Button>
          <Button size="sm" variant="ghost" icon={<RotateCcw size={14} />} onClick={reset}>Back to the defaults</Button>
          <span className="flex-1" />
          {dirty && <Button size="sm" variant="ghost" onClick={() => setDraft(km.bindings.map((b) => ({ keys: b.keys, target: b.target })))}>Discard</Button>}
          <Button size="sm" variant="primary" disabled={!dirty || dupes.size > 0} busy={save.isPending} onClick={() => save.mutate(draft)}>Save shortcuts</Button>
        </div>
      </Card>
      {dupes.size > 0 && <div className="mt-2 text-[12.5px] text-fail">{[...dupes].join(", ")} is used twice; each key sequence can go to one place.</div>}
      {save.isError && <div className="mt-3"><Callout tone="fail" title="Not saved">{(save.error as Error).message}</Callout></div>}
    </div>
  );
}

const mod: StudioModule = {
  id: MID,
  shell: [Hotkeys],
  factorySections: [{ id: "bindings", title: "Keyboard shortcuts", component: BindingsPage }],
};
export default mod;
