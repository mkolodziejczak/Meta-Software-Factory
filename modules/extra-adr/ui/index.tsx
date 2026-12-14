// Architecture decision records: Project → Decisions (every record with its status, filter, read,
// write a new one, accept / reject / supersede / deprecate) and a Home card while records wait for
// acceptance. Same data and actions as /api/m/extra-adr/… and `factory adr …`.

import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FilePlus2, Scale } from "lucide-react";
import { api } from "@kernel/lib/api";
import type { StudioModule } from "@kernel/modules/types";
import { MarkdownDoc } from "@kernel/factory/parts/config-doc";
import {
  Badge, Button, Callout, Card, Code, Dialog, Drawer, EmptyState, ErrorNote, Field, Input, Loading, Segmented, Select,
  plural, useToast, type Tone,
} from "@kernel/ds";

const MID = "extra-adr";
type Status = "Proposed" | "Accepted" | "Rejected" | "Deprecated" | "Superseded";
interface Adr { number: number; title: string; status: Status | null; status_raw: string; date: string | null; supersedes: number[]; superseded_by: number[]; file: string; path: string; template: string }
interface AdrFull extends Adr { content: string; unfilled?: string[] }
interface Listing { folder: string; where: string; exists: boolean; location: "project" | "factory"; template: string; adrs: Adr[]; problems: string[] }

const STATUS_TONE: Record<Status, Tone> = { Proposed: "wait", Accepted: "pass", Rejected: "neutral", Deprecated: "neutral", Superseded: "neutral" };
const num = (n: number) => String(n).padStart(4, "0");
const KEY = [MID, "adrs"];
/** "2026-12-14" -> "14 Dec" (a record's date is a day, not a moment). */
function shortDate(d: string): string {
  const t = new Date(`${d}T12:00:00`);
  return Number.isNaN(t.getTime()) ? d : t.toLocaleDateString([], { day: "numeric", month: "short", year: t.getFullYear() === new Date().getFullYear() ? undefined : "numeric" });
}

function useAdrs(interval = 15000) {
  return useQuery({ queryKey: KEY, queryFn: () => api.module<Listing>(MID, "/adrs"), refetchInterval: interval });
}

function StatusBadge({ a }: { a: Adr }) {
  if (!a.status) return <Badge tone="warn" title={a.status_raw || "no status"}>{a.status_raw ? `Unknown: ${a.status_raw}` : "No status"}</Badge>;
  return <Badge tone={STATUS_TONE[a.status]}>{a.status}{a.status === "Superseded" && a.superseded_by.length ? ` by ${a.superseded_by.map(num).join(", ")}` : ""}</Badge>;
}

// ---------------------------------------------------------------------------
// Project → Decisions
// ---------------------------------------------------------------------------

const FILTERS = ["all", "Proposed", "Accepted", "Superseded", "Rejected", "Deprecated"] as const;
type Filter = (typeof FILTERS)[number];

function DecisionsSection() {
  const q = useAdrs();
  const [params, setParams] = useSearchParams();
  const open = Number(params.get("adr") || 0) || null;
  const setOpen = (n: number | null) => { const p = new URLSearchParams(params); if (n) p.set("adr", String(n)); else p.delete("adr"); setParams(p, { replace: true }); };
  const [filter, setFilter] = useState<Filter>("all");
  const [creating, setCreating] = useState(false);
  const here = useRef<HTMLDivElement>(null);
  const loc = useLocation();
  const loaded = !!q.data;
  useEffect(() => {
    if (!loaded || loc.hash !== "#decisions") return;
    // Sections above load at their own pace; scroll again once they have settled.
    const go = () => here.current?.scrollIntoView({ block: "start" });
    go();
    const t = window.setTimeout(go, 600);
    return () => window.clearTimeout(t);
  }, [loaded, loc.hash]);
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={3} />;
  const d = q.data;
  const where = d.location === "factory" ? "in the factory, private to it" : "in the project's repository, with its code";
  const count = (f: Filter) => (f === "all" ? d.adrs.length : d.adrs.filter((a) => a.status === f).length);
  const shown = [...(filter === "all" ? d.adrs : d.adrs.filter((a) => a.status === filter))].sort((a, b) => b.number - a.number);
  const newButton = <Button size="sm" icon={<FilePlus2 size={13} />} onClick={() => setCreating(true)}>New decision record</Button>;
  return (
    <div ref={here} className="scroll-mt-16">
      <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2">
        <p className="min-w-0 flex-1 text-[13px] text-ink-2">
          Significant decisions, one record each, in <span title={d.folder}><Code>{d.where}</Code></span> {where}. Accepted records are never rewritten; a changed decision supersedes them.
        </p>
        {d.adrs.length > 0 && newButton}
      </div>
      {d.problems.length > 0 && (
        <div className="mb-4">
          <Callout tone="warn" title={`${plural(d.problems.length, "problem")} with the records`}>
            <ul className="mt-1 space-y-0.5">{d.problems.slice(0, 6).map((p, i) => <li key={i}>{p}</li>)}</ul>
            {d.problems.length > 6 && <div className="mt-1">and {d.problems.length - 6} more; <Code>factory adr list</Code> shows them all.</div>}
          </Callout>
        </div>
      )}
      {d.adrs.length === 0 ? (
        <EmptyState icon={<Scale size={20} />} title="No decision records yet" action={newButton}>
          The team records every significant decision of a plan as it goes. You can write one too: it starts as Proposed from the {d.template === "madr" ? "MADR" : "Nygard"} template.
        </EmptyState>
      ) : (
        <>
          <div className="mb-3">
            <Segmented size="sm" value={filter} onChange={setFilter}
              items={FILTERS.filter((f) => f === "all" || count(f) > 0 || f === "Proposed" || f === "Accepted").map((f) => ({ id: f, label: `${f === "all" ? "All" : f} ${count(f)}` }))} />
          </div>
          {shown.length === 0 ? <p className="text-[13px] text-ink-3">No {filter.toLowerCase()} records.</p> : (
            <Card padded={false}>
              <table className="w-full text-[13px]">
                <thead>
                  <tr className="border-b border-rule text-left text-[12px] text-ink-3">
                    <th className="w-[72px] px-5 py-2.5 font-normal">Number</th>
                    <th className="px-3 py-2.5 font-normal">Decision</th>
                    <th className="px-3 py-2.5 font-normal">Status</th>
                    <th className="w-[130px] px-5 py-2.5 font-normal">Date</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-rule">
                  {shown.map((a) => (
                    <tr key={a.file} className="cursor-pointer transition-colors hover:bg-hover" onClick={() => setOpen(a.number)}>
                      <td className="px-5 py-2.5 font-mono text-[12.5px] text-ink-2">{num(a.number)}</td>
                      <td className="px-3 py-2.5">
                        <button type="button" className="text-left text-[14px] text-ink hover:underline focus-visible:underline" onClick={(e) => { e.stopPropagation(); setOpen(a.number); }}>{a.title || a.file}</button>
                      </td>
                      <td className="px-3 py-2.5"><StatusBadge a={a} /></td>
                      <td className="whitespace-nowrap px-5 py-2.5 tabular-nums text-ink-2">{a.date ?? "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}
        </>
      )}
      {open && <AdrDrawer n={open} all={d.adrs} onClose={() => setOpen(null)} />}
      {creating && <NewAdrDialog onClose={() => setCreating(false)} onCreated={(n) => { setCreating(false); setOpen(n); }} />}
    </div>
  );
}

function NewAdrDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (n: number) => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [title, setTitle] = useState("");
  const m = useMutation({
    mutationFn: () => api.module<AdrFull>(MID, "/adrs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title }) }),
    onSuccess: (a) => { qc.invalidateQueries({ queryKey: KEY }); toast(`Decision record ${num(a.number)} created`, "pass"); onCreated(a.number); },
  });
  return (
    <Dialog open onClose={onClose} title="New decision record" description="It gets the next number and today's date, and starts as Proposed. Fill in its sections next."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={!title.trim()} busy={m.isPending} onClick={() => m.mutate()}>Create record</Button></>}>
      <Field label="The decision, as a short phrase" htmlFor="adr-title" hint="For example: Use PostgreSQL for order data." error={m.isError ? (m.error as Error).message : undefined}>
        <Input id="adr-title" autoFocus value={title} onChange={(e) => setTitle(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && title.trim()) m.mutate(); }} />
      </Field>
    </Dialog>
  );
}

type Action = { status: Status; label: string; done: string; explain: string; danger?: boolean };
const ACTIONS: Record<string, Action> = {
  accept: { status: "Accepted", label: "Accept", done: "accepted", explain: "Its status becomes Accepted. From then on its text is frozen: only its status and links may change, and a changed decision is a new record that supersedes it." },
  reject: { status: "Rejected", label: "Reject", done: "rejected", explain: "Its status becomes Rejected. It stays as a record of what was considered and why it was turned down." },
  deprecate: { status: "Deprecated", label: "Deprecate", done: "deprecated", explain: "Its status becomes Deprecated: the decision no longer applies and nothing replaces it. Its text stays as it is." },
  supersede: { status: "Superseded", label: "Supersede", done: "superseded", explain: "Its status becomes Superseded with a link to the record that replaces it, and that record gets a link back. Neither text changes otherwise." },
};

function AdrDrawer({ n, all, onClose }: { n: number; all: Adr[]; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [confirm, setConfirm] = useState<string | null>(null);
  const [by, setBy] = useState<string>("");
  const q = useQuery({ queryKey: [MID, "adr", n], queryFn: () => api.module<AdrFull>(MID, `/adrs/${n}`) });
  const m = useMutation({
    mutationFn: (act: Action) => api.module<AdrFull>(MID, `/adrs/${n}/status`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status: act.status, by: act.status === "Superseded" ? Number(by) : undefined }) }),
    onSuccess: (_a, act) => {
      qc.invalidateQueries({ queryKey: KEY });
      qc.invalidateQueries({ queryKey: [MID, "adr"] });
      toast(`Decision ${num(n)} ${act.done}`, "pass");
      setConfirm(null);
    },
    onError: (e) => toast(`Not changed: ${(e as Error).message}`, "fail"),
  });
  const a = q.data;
  const act = confirm ? ACTIONS[confirm] : null;
  // A decision is replaced by a newer record (written first), never by an older one.
  const candidates = all.filter((x) => x.number > n && x.status !== "Superseded" && x.status !== "Rejected").sort((x, y) => y.number - x.number);
  return (
    <Drawer open onClose={onClose} title={a ? `${num(a.number)}. ${a.title}` : `Decision ${num(n)}`} width={760}>
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !a ? <Loading rows={4} /> : (
        <div>
          <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-[12.5px] text-ink-2">
            <StatusBadge a={a} />
            {a.date && <span>Dated {a.date}</span>}
            {a.supersedes.length > 0 && <span>Supersedes {a.supersedes.map((x) => <AdrLink key={x} n={x} />)}</span>}
            {a.superseded_by.length > 0 && <span>Superseded by {a.superseded_by.map((x) => <AdrLink key={x} n={x} />)}</span>}
            <span className="min-w-0 truncate font-mono text-[11.5px] text-ink-3" title={a.path}>{a.file}</span>
          </div>
          {a.status === "Proposed" && (a.unfilled?.length ?? 0) > 0 && (
            <div className="mb-4"><Callout tone="warn" title="Still the template's text in places">Edit the record and write its own context, decision, consequences and alternatives before it can be accepted.</Callout></div>
          )}
          <div className="mb-4 flex flex-wrap gap-2">
            {a.status === "Proposed" && <><Button variant="primary" size="sm" disabled={(a.unfilled?.length ?? 0) > 0} onClick={() => setConfirm("accept")}>Accept</Button><Button size="sm" onClick={() => setConfirm("reject")}>Reject</Button></>}
            {a.status === "Accepted" && <><Button size="sm" onClick={() => { setBy(candidates[0] ? String(candidates[0].number) : ""); setConfirm("supersede"); }}>Supersede</Button><Button size="sm" variant="ghost" onClick={() => setConfirm("deprecate")}>Deprecate</Button></>}
          </div>
          <MarkdownDoc queryKey={[MID, "adr", n, "text"]} load={async () => ({ content: (await api.module<AdrFull>(MID, `/adrs/${n}`)).content })}
            save={a.status === "Proposed" ? (content) => api.module(MID, `/adrs/${n}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ content }) }) : undefined}
            readOnly={a.status !== "Proposed"} saveLabel="Save record" savedToast="Decision record saved" invalidate={[KEY, [MID, "adr", n]]} />
          {a.status !== "Proposed" && <p className="mt-3 text-[12.5px] text-ink-3">{a.status === "Accepted" ? "Accepted records are not edited. To change the decision, write a new record and supersede this one." : "This record is history and is not edited."}</p>}
        </div>
      )}
      {act && a && (
        <Dialog open onClose={() => setConfirm(null)} title={`${act.label} ${num(a.number)}?`} description={a.title}
          footer={<><Button variant="ghost" onClick={() => setConfirm(null)}>Cancel</Button>
            <Button variant={act.status === "Accepted" ? "primary" : "secondary"} busy={m.isPending} disabled={act.status === "Superseded" && !by} onClick={() => m.mutate(act)}>{`${act.label} decision`}</Button></>}>
          <p className="text-[13px] text-ink-2">{act.explain}</p>
          {act.status === "Superseded" && (
            <div className="mt-4">
              {candidates.length === 0 ? <Callout tone="warn" title="Write the new record first">Create the record that replaces this decision, then supersede this one with it.</Callout> : (
                <Field label="Replaced by" htmlFor="adr-by">
                  <Select id="adr-by" value={by} onChange={(e) => setBy(e.target.value)}>
                    {candidates.map((c) => <option key={c.number} value={c.number}>{num(c.number)}. {c.title} ({c.status ?? "no status"})</option>)}
                  </Select>
                </Field>
              )}
            </div>
          )}
        </Dialog>
      )}
    </Drawer>
  );
}

function AdrLink({ n }: { n: number }) {
  const [params, setParams] = useSearchParams();
  return <button type="button" className="ml-1 font-mono text-brand-ink hover:underline" onClick={() => { const p = new URLSearchParams(params); p.set("adr", String(n)); setParams(p, { replace: true }); }}>{num(n)}</button>;
}

// ---------------------------------------------------------------------------
// Home: decisions waiting for acceptance (nothing when none wait)
// ---------------------------------------------------------------------------

function ProposedCard() {
  const q = useAdrs(30000);
  const proposed = (q.data?.adrs ?? []).filter((a) => a.status === "Proposed").sort((a, b) => b.number - a.number);
  if (!proposed.length) return null;
  return (
    <>
      <h2 className="mb-3 text-[15px] font-[650] text-ink">Decisions to accept</h2>
      <Card>
        <div className="text-[12.5px] text-ink-3">{plural(proposed.length, "decision record")} {proposed.length === 1 ? "is" : "are"} Proposed</div>
        <ul className="mt-2 space-y-2">
          {proposed.slice(0, 5).map((a) => (
            <li key={a.file} className="flex items-baseline gap-2 text-[13px]">
              <span className="shrink-0 font-mono text-[12px] text-ink-3">{num(a.number)}</span>
              <Link to={`/project?adr=${a.number}`} className="min-w-0 flex-1 truncate text-ink hover:underline">{a.title}</Link>
              {a.date && <span className="shrink-0 text-[12px] text-ink-3" title={a.date}>{shortDate(a.date)}</span>}
            </li>
          ))}
        </ul>
        {proposed.length > 5 && <div className="mt-2 text-[12.5px] text-ink-3">and {proposed.length - 5} more</div>}
        <Link to="/project#decisions" className="mt-3 inline-block text-[12.5px] text-brand-ink hover:underline">Review decisions</Link>
      </Card>
    </>
  );
}

const mod: StudioModule = {
  id: MID,
  projectSections: [{ id: "decisions", title: "Decisions", component: DecisionsSection }],
  homeCards: [{ id: "decisions", component: ProposedCard }],
};
export default mod;
