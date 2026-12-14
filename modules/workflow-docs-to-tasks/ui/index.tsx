// Docs to tasks: the project's board. Documentation is split into cards (the Docs to tasks
// workflow); cards move from Backlog to Done; starting a card hands it to the factory as work.
// Everything here goes through /api/m/workflow-docs-to-tasks, the same API `factory board …` uses.

import { useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent, ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  AlertTriangle, Ban, Bot, Check, CircleDot, FileText, FileUp, Lock, MoreHorizontal, Play, Plus, Search, SquareKanban, Trash2, X,
} from "lucide-react";
import { api } from "@kernel/lib/api";
import { v } from "@kernel/lib/v";
import type { StudioModule } from "@kernel/modules/types";
import {
  Badge, Button, Callout, Card, Checkbox, Dialog, Drawer, EmptyState, ErrorNote, Field, IconButton, Input, Loading, Markdown,
  Page, PageHeader, Section, Segmented, Select, Spinner, Status, Tag, Textarea, Toggle, WorkLine, dateTime, humanize, plural,
  since, statusMeta, useToast,
} from "@kernel/ds";

const MID = "workflow-docs-to-tasks";
const KEY = [MID, "board"];

// ---------------------------------------------------------------------------
// Types and API
// ---------------------------------------------------------------------------

type ColumnId = "backlog" | "ready" | "in_progress" | "review" | "done";
interface Criterion { text: string; done: boolean }
interface DocRef { path: string; section: string }
interface RunLink { run_id: string; workflow: string; status: string; started_at: string | null; finished_at: string | null; error: string | null; by?: string }
interface CardData {
  id: string; title: string; description: string; acceptance_criteria: Criterion[]; doc_refs: DocRef[]; depends_on: string[];
  estimate: "" | "S" | "M" | "L"; labels: string[]; epic: string | null; suggested_workflow: string | null; workflow: string | null;
  column: ColumnId; blocked: boolean; blocked_reason: string; failed: { run_id: string; at: string; error: string; cancelled?: boolean } | null;
  failures: number; runs: RunLink[]; source: { kind: string; run_id?: string; docs_path?: string }; created_at: string; updated_at: string;
  moved_at: string; unmet: string[]; running: boolean; run: RunLink | null; started: boolean;
}
interface Epic { id: string; title: string; description: string }
interface ImportRun { run_id: string; docs_path: string; granularity: string; started_at: string; status: string; finished_at?: string; error?: string; report?: { added: number; updated: number; unchanged: number; kept_started: number } }
interface Autopilot { enabled: boolean; max_parallel: number; auto_done: boolean; stopped_reason: string | null; stopped_at: string | null }
interface BoardData {
  columns: { id: ColumnId; name: string }[]; cards: CardData[]; epics: Epic[]; labels: string[];
  open_questions: { text: string; doc_ref?: DocRef | null; docs_path?: string; run_id?: string }[]; imports: ImportRun[];
  counts: Record<string, number>; autopilot: Autopilot; defaults?: { granularity: string };
}
interface WorkflowOpt { id: string; kind: "process" | "pipeline"; name: string; description: string }
interface DocData { path: string; text: string; section: string; section_text: string | null; truncated: boolean }

const json = (body: unknown, method = "POST"): RequestInit => ({ method, body: JSON.stringify(body) });
const b = {
  board: () => api.module<BoardData>(MID, "/board"),
  workflows: () => api.module<WorkflowOpt[]>(MID, "/workflows"),
  add: (body: Partial<CardData> & { column?: ColumnId }) => api.module<CardData>(MID, "/cards", json(body)),
  edit: (id: string, body: Partial<CardData>) => api.module<CardData>(MID, `/cards/${enc(id)}`, json(body, "PATCH")),
  move: (id: string, column: ColumnId, index?: number | null) => api.module<CardData>(MID, `/cards/${enc(id)}/move`, json({ column, index })),
  remove: (id: string) => api.module<{ deleted: string }>(MID, `/cards/${enc(id)}`, { method: "DELETE" }),
  start: (id: string, body: { workflow?: string; force?: boolean }) =>
    api.module<{ card: CardData; run: { run_id: string; workflow: string; workflow_name: string } }>(MID, `/cards/${enc(id)}/start`, json(body)),
  import: (body: { docs_path: string; granularity: string; notes: string }) => api.module<{ run_id: string; docs_path: string }>(MID, "/import", json(body)),
  doc: (path: string, section: string) => api.module<DocData>(MID, `/doc?${new URLSearchParams({ path, section })}`),
  autopilot: (body: Partial<{ enabled: boolean; max_parallel: number }>) => api.module<Autopilot>(MID, "/autopilot", json(body, "PUT")),
};
const enc = encodeURIComponent;

const COLUMN_NAMES: Record<ColumnId, string> = { backlog: "Backlog", ready: "Ready", in_progress: "In progress", review: "Review", done: "Done" };
const COLUMN_EMPTY: Record<ColumnId, string> = {
  backlog: "Import documentation or add a card.",
  ready: "Move cards here when they can be worked on.",
  in_progress: "Start a Ready card to hand it to the factory.",
  review: "Finished work waits here for you.",
  done: "Nothing finished yet.",
};
const ACTIVE = new Set(["pending", "queued", "running", "paused", "waiting_rate_limit"]);

function useBoard() {
  return useQuery({
    queryKey: KEY, queryFn: b.board,
    refetchInterval: (q) => (q.state.data && (q.state.data.cards.some((c) => c.running) || q.state.data.imports.some((i) => ACTIVE.has(i.status))) ? 4000 : 10000),
  });
}

function useWorkflows() {
  return useQuery({ queryKey: [MID, "workflows"], queryFn: b.workflows, staleTime: 60000 });
}

/** Mutations on the board: invalidate it, toast the outcome. */
function useBoardAction<A>(fn: (a: A) => Promise<unknown>, done?: (a: A, r: any) => string | null) {
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: fn,
    onSuccess: (r, a) => { const t = done?.(a, r); if (t) toast(t, "pass"); qc.invalidateQueries({ queryKey: KEY }); },
    onError: (e) => { toast(errorText(e), "fail"); qc.invalidateQueries({ queryKey: KEY }); },
  });
}

function errorText(e: unknown): string {
  const m = String((e as Error)?.message ?? e);
  try {
    const d = JSON.parse(m);
    if (d?.problems) return d.problems.join("; ");
  } catch { /* plain text */ }
  return m;
}

// ---------------------------------------------------------------------------
// The board page
// ---------------------------------------------------------------------------

function BoardPage() {
  const q = useBoard();
  const [params, setParams] = useSearchParams();
  const [epic, setEpic] = useState("");
  const [label, setLabel] = useState("");
  const [text, setText] = useState("");
  const [importing, setImporting] = useState(false);
  const [adding, setAdding] = useState(false);
  const [starting, setStarting] = useState<string | null>(null);
  const open = params.get("card");
  const setOpen = (id: string | null) => { const n = new URLSearchParams(params); if (id) n.set("card", id); else n.delete("card"); setParams(n, { replace: true }); };

  if (q.isError) return <Page wide><ErrorNote error={q.error} retry={() => q.refetch()} /></Page>;
  const d = q.data;
  const needle = text.trim().toLowerCase();
  const visible = (c: CardData) => (!epic || c.epic === epic) && (!label || c.labels.includes(label))
    && (!needle || `${c.id} ${c.title} ${c.description}`.toLowerCase().includes(needle));
  const filtered = !!(epic || label || needle);
  const openCard = d?.cards.find((c) => c.id === open) ?? null;

  return (
    <Page wide>
      <PageHeader
        title="Board"
        description="Your documentation split into tasks, from Backlog to Done. Start a card to hand it to the factory."
        actions={d && d.cards.length > 0 ? <>
          <Button icon={<Plus size={15} />} onClick={() => setAdding(true)}>Add card</Button>
          <Button variant="primary" icon={<FileUp size={15} />} onClick={() => setImporting(true)}>Import from documentation</Button>
        </> : undefined /* the empty board offers both itself */}
      />
      {!d ? <Loading rows={4} /> : (
        <>
          <ImportBanner imports={d.imports} />
          <div className={clsx("mb-4 flex flex-wrap items-center gap-3", !d.cards.length && !d.autopilot.enabled && "hidden")}>
            {d.epics.length > 0 && (
              <Select aria-label="Epic" className="!w-auto min-w-[170px]" value={epic} onChange={(e) => setEpic(e.target.value)}>
                <option value="">Every epic</option>
                {d.epics.map((e) => <option key={e.id} value={e.id}>{e.title}</option>)}
              </Select>
            )}
            {d.labels.length > 0 && (
              <Select aria-label="Label" className="!w-auto min-w-[150px]" value={label} onChange={(e) => setLabel(e.target.value)}>
                <option value="">Every label</option>
                {d.labels.map((l) => <option key={l} value={l}>{l}</option>)}
              </Select>
            )}
            <div className="relative min-w-[200px] max-w-[320px] flex-1">
              <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-3" />
              <Input aria-label="Search cards" className="pl-8" placeholder="Search cards" value={text} onChange={(e) => setText(e.target.value)} />
            </div>
            {filtered && <Button size="sm" variant="ghost" onClick={() => { setEpic(""); setLabel(""); setText(""); }}>Clear filters</Button>}
            <div className="ml-auto"><AutopilotControl a={d.autopilot} /></div>
          </div>
          {d.autopilot.stopped_reason && !d.autopilot.enabled && (
            <div className="mb-4"><Callout tone="warn" title="The autopilot stopped">{d.autopilot.stopped_reason}{d.autopilot.stopped_at ? ` (${since(d.autopilot.stopped_at)})` : ""}</Callout></div>
          )}
          {d.cards.length === 0 ? (
            <EmptyState icon={<SquareKanban size={22} />} title="The board is empty"
              action={<div className="flex gap-2"><Button variant="primary" icon={<FileUp size={14} />} onClick={() => setImporting(true)}>Import from documentation</Button><Button icon={<Plus size={14} />} onClick={() => setAdding(true)}>Add card</Button></div>}>
              Point the factory at a spec, PRDs or design docs. An analyst splits them into tasks with testable acceptance criteria, a reviewer checks the split against the documents, and the tasks land here in Backlog.
            </EmptyState>
          ) : (
            <Columns d={d} visible={visible} onOpen={setOpen} onStart={setStarting} />
          )}
          {filtered && d.cards.length > 0 && <div className="mt-3 text-[12.5px] text-ink-3">{plural(d.cards.filter(visible).length, "card")} of {d.cards.length} shown</div>}
          {d.open_questions.length > 0 && <OpenQuestions qs={d.open_questions} />}
        </>
      )}
      <ImportDialog open={importing} onClose={() => setImporting(false)} />
      <AddDialog open={adding} onClose={() => setAdding(false)} onAdded={(id) => setOpen(id)} />
      {d && openCard && <CardDrawer key={openCard.id} card={openCard} d={d} onClose={() => setOpen(null)} onStart={() => setStarting(openCard.id)} />}
      {d && open && !openCard && q.isFetched && <MissingCard id={open} onClose={() => setOpen(null)} />}
      {d && starting && d.cards.find((c) => c.id === starting) && (
        <StartDialog card={d.cards.find((c) => c.id === starting)!} d={d} onClose={() => setStarting(null)} />
      )}
    </Page>
  );
}

function MissingCard({ id, onClose }: { id: string; onClose: () => void }) {
  return (
    <Drawer open onClose={onClose} title={id} width={520}>
      <EmptyState title="This card is no longer on the board">It was deleted, or the link points to another factory's board.</EmptyState>
    </Drawer>
  );
}

// ---------------------------------------------------------------------------
// Columns and drag and drop
// ---------------------------------------------------------------------------

interface Over { column: ColumnId; before: string | null }

function Columns({ d, visible, onOpen, onStart }: { d: BoardData; visible: (c: CardData) => boolean; onOpen: (id: string) => void; onStart: (id: string) => void }) {
  const qc = useQueryClient();
  const [drag, setDrag] = useState<string | null>(null);
  const [over, setOver] = useState<Over | null>(null);
  const move = useBoardAction(
    (a: { id: string; column: ColumnId; index: number | null; from: ColumnId }) => b.move(a.id, a.column, a.index),
    (a) => (a.from !== a.column ? `Moved to ${COLUMN_NAMES[a.column]}` : null),
  );

  const drop = (target: Over) => {
    const id = drag;
    setDrag(null);
    setOver(null);
    if (!id || target.before === id) return;
    const others = d.cards.filter((c) => c.column === target.column && c.id !== id);
    const shown = others.filter(visible);
    let index: number;
    if (target.before) index = others.findIndex((c) => c.id === target.before);
    else index = shown.length ? others.findIndex((c) => c.id === shown[shown.length - 1].id) + 1 : others.length;
    const card = d.cards.find((c) => c.id === id);
    if (!card) return;
    // Show it where it was dropped at once; the board's answer confirms it.
    qc.setQueryData<BoardData>(KEY, (old) => {
      if (!old) return old;
      const rest = old.cards.filter((c) => c.id !== id);
      const inCol = rest.map((c, i) => [c, i] as const).filter(([c]) => c.column === target.column);
      const at = index < inCol.length ? inCol[index][1] : inCol.length ? inCol[inCol.length - 1][1] + 1 : rest.length;
      rest.splice(at, 0, { ...card, column: target.column });
      return { ...old, cards: rest };
    });
    move.mutate({ id, column: target.column, index, from: card.column });
  };

  return (
    <div className="-mx-1 overflow-x-auto px-1 pb-2">
      <div className="grid min-w-[1000px] grid-cols-5 gap-2.5">
        {d.columns.map((col) => {
          const all = d.cards.filter((c) => c.column === col.id);
          const cards = all.filter(visible);
          const running = all.filter((c) => c.running).length;
          const isOver = over?.column === col.id;
          return (
            <section key={col.id} aria-label={`${col.name}, ${plural(all.length, "card")}`}
              className={clsx("flex min-h-[420px] flex-col rounded-[var(--radius-md)] border bg-sunk transition-colors",
                isOver && drag ? "border-brand/60 bg-brand-soft/40" : "border-rule")}
              onDragOver={(e) => { if (!drag) return; e.preventDefault(); e.dataTransfer.dropEffect = "move"; if (!isOver || over?.before !== null) setOver({ column: col.id, before: null }); }}
              onDragLeave={(e) => { if (!(e.currentTarget as HTMLElement).contains(e.relatedTarget as Node)) setOver((o) => (o?.column === col.id ? null : o)); }}
              onDrop={(e) => { e.preventDefault(); drop(over?.column === col.id ? over : { column: col.id, before: null }); }}>
              <header className="flex items-center gap-2 px-3 pb-2 pt-3">
                <h2 className="text-[13px] font-[650] text-ink">{col.name}</h2>
                <span className="rounded-full bg-surface px-1.5 text-[11.5px] tabular-nums text-ink-2 ring-1 ring-rule">{all.length}</span>
                {col.id === "in_progress" && running > 0 && <span className="ml-auto text-[11.5px] text-run">{running} working</span>}
              </header>
              <div className="flex flex-1 flex-col gap-2 px-2 pb-2">
                {cards.map((c) => (
                  <div key={c.id}
                    onDragOver={(e) => {
                      if (!drag) return;
                      e.preventDefault();
                      e.stopPropagation();
                      const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
                      const i = cards.indexOf(c);
                      const before = e.clientY < r.top + r.height / 2 ? c.id : (cards[i + 1]?.id ?? null);
                      if (over?.column !== col.id || over.before !== before) setOver({ column: col.id, before });
                    }}>
                    {isOver && drag && over?.before === c.id && drag !== c.id && <DropLine />}
                    <BoardCard c={c} d={d} dragging={drag === c.id} onOpen={() => onOpen(c.id)} onStart={() => onStart(c.id)}
                      onDragStart={() => setDrag(c.id)} onDragEnd={() => { setDrag(null); setOver(null); }}
                      onMove={(column) => move.mutate({ id: c.id, column, index: null, from: c.column })} />
                  </div>
                ))}
                {isOver && drag && over?.before === null && <DropLine />}
                {!all.length && <p className="px-1.5 py-2 text-[12.5px] text-ink-3">{COLUMN_EMPTY[col.id]}</p>}
                {all.length > 0 && !cards.length && <p className="px-1.5 py-2 text-[12.5px] text-ink-3">No card here matches the filters.</p>}
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}

function DropLine() {
  return <div className="mb-2 h-[3px] rounded-full bg-brand" aria-hidden />;
}

function BoardCard({ c, d, dragging, onOpen, onStart, onDragStart, onDragEnd, onMove }: {
  c: CardData; d: BoardData; dragging: boolean; onOpen: () => void; onStart: () => void; onDragStart: () => void; onDragEnd: () => void; onMove: (col: ColumnId) => void;
}) {
  const epic = d.epics.find((e) => e.id === c.epic);
  const checked = c.acceptance_criteria.filter((x) => x.done).length;
  const onKey = (e: ReactKeyboardEvent) => { if ((e.key === "Enter" || e.key === " ") && e.target === e.currentTarget) { e.preventDefault(); onOpen(); } };
  return (
    <article
      draggable
      tabIndex={0}
      role="button"
      aria-label={`${c.id}: ${c.title}`}
      onDragStart={(e) => { e.dataTransfer.setData("text/plain", c.id); e.dataTransfer.effectAllowed = "move"; onDragStart(); }}
      onDragEnd={onDragEnd}
      onClick={onOpen}
      onKeyDown={onKey}
      className={clsx("group cursor-pointer rounded-[var(--radius-sm)] border bg-surface px-3 py-2.5 text-left outline-none transition-[border-color,opacity,box-shadow]",
        "hover:border-rule-strong focus-visible:ring-2 focus-visible:ring-brand/40",
        c.failed ? "border-fail/40" : "border-rule", dragging && "opacity-40")}
    >
      <div className="flex items-center gap-2">
        <span className="truncate font-mono text-[11px] text-ink-3">{c.id}</span>
        <span className="ml-auto flex items-center gap-1.5">
          {c.estimate && <span title={`Estimate: ${c.estimate === "S" ? "small" : c.estimate === "M" ? "medium" : "large"}`} className="inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-[4px] bg-sunk px-1 text-[10.5px] font-semibold text-ink-2 ring-1 ring-rule">{c.estimate}</span>}
          <CardMenu c={c} onOpen={onOpen} onStart={onStart} onMove={onMove} />
        </span>
      </div>
      <div className="mt-1 line-clamp-3 text-[13.5px] font-medium leading-snug text-ink">{c.title}</div>
      {epic && <div className="mt-1 truncate text-[12px] text-ink-3">{epic.title}</div>}
      {c.labels.length > 0 && <div className="mt-2 flex flex-wrap gap-1">{c.labels.slice(0, 4).map((l) => <Tag key={l} className="!h-[20px] !text-[11px]">{l}</Tag>)}</div>}
      <CardState c={c} checked={checked} />
    </article>
  );
}

function CardState({ c, checked }: { c: CardData; checked: number }) {
  const lines: ReactNode[] = [];
  if (c.blocked) lines.push(<span key="b" className="inline-flex items-center gap-1 text-warn"><Ban size={12} />Blocked{c.blocked_reason ? `: ${c.blocked_reason}` : ""}</span>);
  if (c.unmet.length && !["done", "review"].includes(c.column)) lines.push(<span key="u" className="inline-flex items-center gap-1 text-ink-2"><Lock size={12} className="text-ink-3" />Waits for {c.unmet.join(", ")}</span>);
  if (c.failed && !c.running) lines.push(<span key="f" className="inline-flex items-start gap-1 text-fail"><AlertTriangle size={12} className="mt-[2px] shrink-0" /><span className="line-clamp-2">{c.failed.cancelled ? "Cancelled" : "Failed"}{c.failures > 1 ? ` ${c.failures} times` : ""}: {c.failed.error}</span></span>);
  if (c.column === "review" && c.run?.status === "completed") lines.push(<span key="r" className="inline-flex items-center gap-1 text-pass"><Check size={12} />Work finished; check it</span>);
  return (
    <>
      {lines.length > 0 && <div className="mt-2 space-y-1 text-[12px]">{lines}</div>}
      {c.running && c.run && <RunLine run={c.run} />}
      {c.acceptance_criteria.length > 0 && checked > 0 && (
        <div className="mt-2 text-[11.5px] text-ink-3">{checked} of {c.acceptance_criteria.length} criteria checked</div>
      )}
    </>
  );
}

/** A linked run that is still going: its status and its line of steps. */
function RunLine({ run }: { run: RunLink }) {
  const q = useQuery({ queryKey: ["run-lite", run.run_id], queryFn: () => v.run(run.run_id), refetchInterval: 5000 });
  const current = q.data?.steps.find((s) => s.status === "running");
  const status = q.data?.item.status ?? run.status;
  return (
    <div className="mt-2.5 border-t border-rule pt-2">
      <div className="flex items-center gap-2">
        <Status status={status} label={status === "running" && current ? current.label : statusMeta(status).label} className="min-w-0 truncate !text-[12px]" />
      </div>
      {q.data?.steps.length ? <WorkLine className="mt-1.5" steps={q.data.steps} size="compact" /> : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Card menu: the keyboard way to move, start, open, delete
// ---------------------------------------------------------------------------

function CardMenu({ c, onOpen, onStart, onMove }: { c: CardData; onOpen: () => void; onStart: () => void; onMove: (col: ColumnId) => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const first = ref.current?.querySelector<HTMLButtonElement>("[role=menuitem]");
    first?.focus();
    const away = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node) && !btn.current?.contains(e.target as Node)) setOpen(false); };
    window.addEventListener("mousedown", away);
    return () => window.removeEventListener("mousedown", away);
  }, [open]);
  const close = () => { setOpen(false); btn.current?.focus(); };
  const pick = (fn: () => void) => () => { setOpen(false); fn(); };
  const onKey = (e: ReactKeyboardEvent) => {
    e.stopPropagation();
    const items = Array.from(ref.current?.querySelectorAll<HTMLButtonElement>("[role=menuitem]") ?? []);
    const i = items.indexOf(document.activeElement as HTMLButtonElement);
    if (e.key === "Escape") { e.preventDefault(); close(); }
    if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length]?.focus(); }
    if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length]?.focus(); }
    if (e.key === "Tab") setOpen(false);
  };
  return (
    <span className="relative" onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
      <button ref={btn} type="button" aria-label={`Actions for ${c.id}`} title="Actions" aria-haspopup="menu" aria-expanded={open}
        className="inline-flex h-6 w-6 items-center justify-center rounded-[var(--radius-sm)] text-ink-2 opacity-60 hover:bg-hover hover:text-ink focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 group-hover:opacity-100"
        onClick={() => setOpen((o) => !o)}>
        <MoreHorizontal size={15} />
      </button>
      {open && (
        <div ref={ref} role="menu" aria-label={`Actions for ${c.id}`} onKeyDown={onKey}
          className="absolute right-0 top-7 z-30 w-[200px] rounded-[var(--radius-md)] border border-rule bg-surface py-1 shadow-[var(--shadow-pop)]">
          <MenuItem onClick={pick(onOpen)}>Open</MenuItem>
          {!c.running && c.column !== "done" && <MenuItem onClick={pick(onStart)}>Start…</MenuItem>}
          <div className="mx-3 mb-1 mt-1.5 text-[11.5px] text-ink-3">Move to</div>
          {(Object.keys(COLUMN_NAMES) as ColumnId[]).filter((col) => col !== c.column).map((col) => (
            <MenuItem key={col} onClick={pick(() => onMove(col))}>{COLUMN_NAMES[col]}</MenuItem>
          ))}
        </div>
      )}
    </span>
  );
}

function MenuItem({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button role="menuitem" type="button" onClick={onClick}
      className="block w-full px-3 py-1.5 text-left text-[13px] text-ink outline-none hover:bg-hover focus-visible:bg-hover">
      {children}
    </button>
  );
}

// ---------------------------------------------------------------------------
// Autopilot, imports, open questions
// ---------------------------------------------------------------------------

function AutopilotControl({ a }: { a: Autopilot }) {
  const set = useBoardAction((body: Partial<{ enabled: boolean; max_parallel: number }>) => b.autopilot(body),
    (body) => (body.enabled === undefined ? `Up to ${body.max_parallel} at a time` : body.enabled ? "Autopilot on" : "Autopilot off"));
  return (
    <div className="flex items-center gap-3 rounded-[var(--radius-md)] border border-rule bg-surface py-1.5 pl-3 pr-1.5">
      <Toggle checked={a.enabled} onChange={(on) => set.mutate({ enabled: on })} label={<span className="inline-flex items-center gap-1.5"><Bot size={14} className="text-ink-3" />Autopilot</span>} />
      <Select aria-label="Cards worked on at once" className="!h-7 !w-auto !py-0 !text-[12.5px]" value={a.max_parallel}
        onChange={(e) => set.mutate({ max_parallel: Number(e.target.value) })} title="How many cards the autopilot keeps in progress at once">
        {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n} at a time</option>)}
      </Select>
    </div>
  );
}

function ImportBanner({ imports }: { imports: ImportRun[] }) {
  const [hidden, setHidden] = useState<string | null>(() => sessionStorage.getItem(`${MID}:seen-import`));
  const live = imports.filter((i) => ACTIVE.has(i.status));
  const recent = imports.find((i) => !ACTIVE.has(i.status) && i.finished_at && Date.now() - new Date(i.finished_at).getTime() < 3600_000);
  if (!live.length && (!recent || hidden === recent.run_id)) return null;
  const dismiss = (id: string) => { sessionStorage.setItem(`${MID}:seen-import`, id); setHidden(id); };
  return (
    <div className="mb-5 space-y-2">
      {live.map((i) => (
        <Card key={i.run_id} padded={false} className="px-4 py-3">
          <div className="flex flex-wrap items-center gap-3">
            <Spinner />
            <div className="min-w-0 flex-1 text-[13.5px] text-ink">Splitting <span className="font-mono text-[12.5px]">{i.docs_path}</span> into tasks <span className="text-ink-3">({i.granularity}, started {since(i.started_at)})</span></div>
            <ImportLine runId={i.run_id} />
            <Link to={`/work/${i.run_id}`} className="text-[13px] text-brand-ink hover:underline">Open the run</Link>
          </div>
        </Card>
      ))}
      {recent && !live.length && (
        recent.status === "completed" ? (
          <Callout tone="pass" title={`The tasks from ${recent.docs_path} are on the board`}
            action={<BannerActions runId={recent.run_id} onDismiss={() => dismiss(recent.run_id)} />}>
            {recent.report ? `${plural(recent.report.added, "new card")} in Backlog, ${recent.report.updated} updated, ${recent.report.unchanged} unchanged${recent.report.kept_started ? `, ${recent.report.kept_started} already started and left alone` : ""}.` : "The tasks are in Backlog."}
          </Callout>
        ) : (
          <Callout tone="fail" title={`Splitting ${recent.docs_path} into tasks ${recent.status === "cancelled" ? "was cancelled" : "failed"}`}
            action={<BannerActions runId={recent.run_id} onDismiss={() => dismiss(recent.run_id)} />}>
            {recent.error ?? "Open the run to see where it stopped."}
          </Callout>
        )
      )}
    </div>
  );
}

function BannerActions({ runId, onDismiss }: { runId: string; onDismiss: () => void }) {
  return (
    <div className="flex items-center gap-2">
      <Link to={`/work/${runId}`} className="text-[13px] text-brand-ink hover:underline">Open the run</Link>
      <IconButton label="Dismiss" className="!h-7 !w-7" onClick={onDismiss}><X size={14} /></IconButton>
    </div>
  );
}

function ImportLine({ runId }: { runId: string }) {
  const q = useQuery({ queryKey: ["run-lite", runId], queryFn: () => v.run(runId), refetchInterval: 4000 });
  const current = q.data?.steps.find((s) => s.status === "running");
  return (
    <div className="flex items-center gap-3">
      {current && <span className="text-[12.5px] text-ink-2">{current.label}</span>}
      {q.data?.steps.length ? <WorkLine steps={q.data.steps} size="compact" /> : null}
    </div>
  );
}

function OpenQuestions({ qs }: { qs: BoardData["open_questions"] }) {
  const [doc, setDoc] = useState<DocRef | null>(null);
  return (
    <Section className="mt-9" title="Open questions from the documentation" description="The documents leave these open. The analyst assumed an answer in the cards concerned; if it guessed wrong, change the documentation or the cards.">
      <Card padded={false} className="divide-y divide-rule">
        {qs.map((q, i) => (
          <div key={i} className="flex items-start gap-3 px-4 py-3 text-[13.5px]">
            <CircleDot size={14} className="mt-[3px] shrink-0 text-wait" />
            <div className="min-w-0 flex-1 text-ink">{q.text}</div>
            {q.doc_ref?.path && <DocLink r={q.doc_ref} onOpen={setDoc} />}
          </div>
        ))}
      </Card>
      {doc && <DocDialog r={doc} onClose={() => setDoc(null)} />}
    </Section>
  );
}

// ---------------------------------------------------------------------------
// Dialogs: import, add, start, documentation
// ---------------------------------------------------------------------------

const GRAIN: Record<string, string> = {
  coarse: "A few large tasks per feature area.",
  normal: "One task per capability a person can check.",
  fine: "Many small tasks, each verifiable on its own.",
};

function ImportDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [path, setPath] = useState("docs");
  const [grain, setGrain] = useState<string | null>(null);
  const [notes, setNotes] = useState("");
  const board = useQuery({ queryKey: KEY, queryFn: b.board, enabled: open });
  const dflt = board.data?.defaults?.granularity || "normal";
  const g = grain ?? dflt;
  const run = useBoardAction((body: { docs_path: string; granularity: string; notes: string }) => b.import(body), () => "Import started");
  const submit = () => run.mutate({ docs_path: path.trim(), granularity: g, notes }, { onSuccess: () => { onClose(); setNotes(""); } });
  return (
    <Dialog open={open} onClose={onClose} title="Import from documentation" width={560}
      description="An analyst reads every document and splits it into tasks, a reviewer checks the split against the documents, and the tasks land in Backlog. Cards that are already there are updated, never duplicated; started cards are left alone."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" busy={run.isPending} disabled={!path.trim()} onClick={submit}>Split into tasks</Button></>}>
      <div>
        <Field label="Documentation" hint="A file or a folder, relative to the project's workspace. Markdown, text or reStructuredText.">
          <Input mono autoFocus value={path} onChange={(e) => setPath(e.target.value)} placeholder="docs/ or docs/spec.md"
            onKeyDown={(e) => { if (e.key === "Enter" && path.trim()) { e.preventDefault(); submit(); } }} />
        </Field>
        <Field label="Task size" hint={GRAIN[g]}>
          <Segmented value={g} onChange={setGrain} items={[{ id: "coarse", label: "Coarse" }, { id: "normal", label: "Normal" }, { id: "fine", label: "Fine" }]} />
        </Field>
        <Field label="Notes for the analyst (optional)" hint="Parts to leave out, an order you want, constraints not written in the documents.">
          <Textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        {run.isError && <Callout tone="fail" title="The import did not start">{errorText(run.error)}</Callout>}
      </div>
    </Dialog>
  );
}

function AddDialog({ open, onClose, onAdded }: { open: boolean; onClose: () => void; onAdded: (id: string) => void }) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [column, setColumn] = useState<ColumnId>("backlog");
  const add = useBoardAction((body: Partial<CardData> & { column: ColumnId }) => b.add(body), (_a, r: CardData) => `Added ${r.id}`);
  const submit = () => add.mutate({ title: title.trim(), description, column }, {
    onSuccess: (r: any) => { onClose(); setTitle(""); setDescription(""); onAdded(r.id); },
  });
  return (
    <Dialog open={open} onClose={onClose} title="Add a card" description="You can add acceptance criteria, documentation and dependencies once it is on the board."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" busy={add.isPending} disabled={!title.trim()} onClick={submit}>Add card</Button></>}>
      <div>
        <Field label="Title"><Input autoFocus value={title} onChange={(e) => setTitle(e.target.value)} placeholder="What changes, for whom"
          onKeyDown={(e) => { if (e.key === "Enter" && title.trim()) { e.preventDefault(); submit(); } }} /></Field>
        <Field label="Description (optional)"><Textarea rows={4} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
        <Field label="Column">
          <Segmented value={column} onChange={setColumn} items={[{ id: "backlog", label: "Backlog" }, { id: "ready", label: "Ready" }]} />
        </Field>
        {add.isError && <Callout tone="fail" title="The card was not added">{errorText(add.error)}</Callout>}
      </div>
    </Dialog>
  );
}

function workflowLabel(w: WorkflowOpt | undefined, id: string | null): string {
  return w?.name ?? (id ? humanize(id) : "");
}

function StartDialog({ card, d, onClose }: { card: CardData; d: BoardData; onClose: () => void }) {
  const wfs = useWorkflows();
  const nav = useNavigate();
  const toast = useToast();
  const qc = useQueryClient();
  const list = wfs.data ?? [];
  const preferred = [card.workflow, card.suggested_workflow].find((x) => x && list.some((w) => w.id === x)) ?? list.find((w) => w.kind === "process")?.id ?? list[0]?.id ?? "";
  const [choice, setChoice] = useState<string>("");
  const wf = choice || preferred;
  const [force, setForce] = useState(false);
  const start = useMutation({
    mutationFn: () => b.start(card.id, { workflow: wf, force }),
    onSuccess: (r) => { toast(`Started ${card.id}`, "pass"); qc.invalidateQueries({ queryKey: KEY }); onClose(); void r; },
  });
  const holdUp = card.unmet.length > 0 || card.blocked;
  const titles = (ids: string[]) => ids.map((id) => d.cards.find((c) => c.id === id)).filter(Boolean).map((c) => `${c!.id} (${COLUMN_NAMES[c!.column]})`).join(", ");
  return (
    <Dialog open onClose={onClose} title={`Start ${card.id}`} width={540}
      description="The factory works on this card with the workflow you choose, in the project's workspace. The card moves to In progress, and to Review when the work is done."
      footer={<>
        <Button variant="ghost" onClick={onClose}>Cancel</Button>
        {start.data && <Button onClick={() => nav(`/work/${start.data.run.run_id}`)}>Open the run</Button>}
        <Button variant="primary" icon={<Play size={14} />} busy={start.isPending} disabled={!wf || (holdUp && !force)} onClick={() => start.mutate()}>Start</Button>
      </>}>
      <div className="mb-4 text-[14px] font-medium text-ink">{card.title}</div>
      {wfs.isLoading ? <Loading rows={1} /> : (
        <Field label="Workflow" hint={list.find((w) => w.id === wf)?.description}>
          <Select value={wf} onChange={(e) => setChoice(e.target.value)}>
            {list.map((w) => <option key={w.id} value={w.id}>{w.name}{w.id === card.suggested_workflow ? ", suggested" : ""}</option>)}
          </Select>
        </Field>
      )}
      {holdUp && (
        <Callout tone="warn" title={card.blocked ? "This card is marked blocked" : "Its dependencies are not done"}>
          {card.blocked && <div>{card.blocked_reason || "Someone marked it blocked."}</div>}
          {card.unmet.length > 0 && <div>It builds on {titles(card.unmet)}. Starting now means working without that in place.</div>}
          <div className="mt-2"><Checkbox checked={force} onChange={setForce} label="Start anyway" /></div>
        </Callout>
      )}
      {start.isError && <div className="mt-3"><Callout tone="fail" title="The work did not start">{errorText(start.error)}</Callout></div>}
    </Dialog>
  );
}

function DocLink({ r, onOpen }: { r: DocRef; onOpen: (r: DocRef) => void }) {
  return (
    <button type="button" onClick={() => onOpen(r)} className="inline-flex max-w-full items-center gap-1.5 text-left text-[13px] text-brand-ink hover:underline">
      <FileText size={13} className="shrink-0" />
      <span className="truncate"><span className="font-mono text-[12px]">{r.path}</span>{r.section ? <span className="text-ink-2"> {r.section}</span> : null}</span>
    </button>
  );
}

function DocDialog({ r, onClose }: { r: DocRef; onClose: () => void }) {
  const q = useQuery({ queryKey: [MID, "doc", r.path, r.section], queryFn: () => b.doc(r.path, r.section) });
  const [whole, setWhole] = useState(false);
  const part = q.data?.section_text;
  return (
    <Dialog open onClose={onClose} title={r.path} width={780}
      description={r.section ? (part || !q.data ? `Section: ${r.section}` : `The section "${r.section}" was not found; showing the whole document.`) : undefined}
      footer={part ? <Button variant="ghost" onClick={() => setWhole((w) => !w)}>{whole ? "Show only the section" : "Show the whole document"}</Button> : undefined}>
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !q.data ? <Loading rows={3} /> : (
        <div className="max-h-[60vh] overflow-y-auto pr-1">
          <Markdown text={part && !whole ? part : q.data.text} />
          {q.data.truncated && <p className="mt-3 text-[12.5px] text-ink-3">The document is long; only its beginning is shown.</p>}
        </div>
      )}
    </Dialog>
  );
}

// ---------------------------------------------------------------------------
// The card drawer: every field editable
// ---------------------------------------------------------------------------

interface Draft {
  title: string; description: string; acceptance_criteria: Criterion[]; doc_refs: DocRef[]; depends_on: string[]; estimate: string;
  labels: string; epic: string; workflow: string; blocked: boolean; blocked_reason: string;
}

const draftOf = (c: CardData): Draft => ({
  title: c.title, description: c.description, acceptance_criteria: c.acceptance_criteria.map((x) => ({ ...x })), doc_refs: c.doc_refs.map((x) => ({ ...x })),
  depends_on: [...c.depends_on], estimate: c.estimate, labels: c.labels.join(", "), epic: c.epic ?? "", workflow: c.workflow ?? "",
  blocked: c.blocked, blocked_reason: c.blocked_reason,
});

function CardDrawer({ card, d, onClose, onStart }: { card: CardData; d: BoardData; onClose: () => void; onStart: () => void }) {
  const [draft, setDraft] = useState<Draft>(() => draftOf(card));
  const base = useMemo(() => draftOf(card), [card.updated_at]); // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = JSON.stringify(draft) !== JSON.stringify(base);
  const wfs = useWorkflows();
  const [doc, setDoc] = useState<DocRef | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [newCrit, setNewCrit] = useState("");
  const [newRef, setNewRef] = useState({ path: "", section: "" });
  const set = <K extends keyof Draft>(k: K, val: Draft[K]) => setDraft((x) => ({ ...x, [k]: val }));
  const save = useBoardAction((body: Partial<CardData>) => b.edit(card.id, body), () => "Saved");
  const tick = useBoardAction((crit: Criterion[]) => b.edit(card.id, { acceptance_criteria: crit }), () => null);
  const move = useBoardAction((column: ColumnId) => b.move(card.id, column), (c) => `Moved to ${COLUMN_NAMES[c]}`);
  const del = useBoardAction(() => b.remove(card.id), () => `Deleted ${card.id}`);
  useEffect(() => { if (!dirty) setDraft(base); }, [base]); // eslint-disable-line react-hooks/exhaustive-deps

  const body = (): Partial<CardData> => ({
    title: draft.title.trim(), description: draft.description, acceptance_criteria: draft.acceptance_criteria.filter((c) => c.text.trim()),
    doc_refs: draft.doc_refs.filter((r) => r.path.trim()), depends_on: draft.depends_on, estimate: draft.estimate as CardData["estimate"],
    labels: draft.labels.split(",").map((s) => s.trim()).filter(Boolean), epic: draft.epic || null, workflow: draft.workflow || null,
    blocked: draft.blocked, blocked_reason: draft.blocked ? draft.blocked_reason : "",
  });
  const toggle = (i: number, done: boolean) => {
    const crit = draft.acceptance_criteria.map((c, j) => (j === i ? { ...c, done } : c));
    set("acceptance_criteria", crit);
    if (!dirty) tick.mutate(crit.filter((c) => c.text.trim()));
  };
  const others = d.cards.filter((c) => c.id !== card.id && !draft.depends_on.includes(c.id));
  const epic = d.epics.find((e) => e.id === card.epic);
  const list = wfs.data ?? [];
  const suggested = list.find((w) => w.id === card.suggested_workflow);
  const checked = draft.acceptance_criteria.filter((c) => c.done).length;

  return (
    <Drawer open onClose={onClose} width={680} title={<span className="flex items-center gap-2"><span className="font-mono text-[13px] font-normal text-ink-3">{card.id}</span><span className="truncate">{card.title}</span></span>}>
      <div className="mb-5 flex flex-wrap items-center gap-2">
        <Badge tone={card.column === "done" ? "pass" : card.column === "in_progress" ? "run" : card.column === "review" ? "wait" : "neutral"}>{COLUMN_NAMES[card.column]}</Badge>
        {card.blocked && <Badge tone="warn"><Ban size={11} />Blocked</Badge>}
        {epic && <span className="text-[12.5px] text-ink-2">{epic.title}</span>}
        <span className="text-[12.5px] text-ink-3">{card.source.kind === "import" ? <>from <span className="font-mono text-[12px]">{card.source.docs_path}</span></> : "added by hand"}, updated {since(card.updated_at)}</span>
        <div className="ml-auto flex items-center gap-2">
          <Select aria-label="Move to" className="!h-8 !w-auto !text-[12.5px]" value="" onChange={(e) => e.target.value && move.mutate(e.target.value as ColumnId)}>
            <option value="">Move to…</option>
            {(Object.keys(COLUMN_NAMES) as ColumnId[]).filter((c) => c !== card.column).map((c) => <option key={c} value={c}>{COLUMN_NAMES[c]}</option>)}
          </Select>
          <Button variant="primary" size="sm" icon={<Play size={13} />} disabled={card.running || card.column === "done"} onClick={onStart}>Start</Button>
        </div>
      </div>
      {card.running && card.run && <div className="mb-5 rounded-[var(--radius-md)] border border-rule px-3 pb-3"><RunLine run={card.run} /><Link to={`/work/${card.run.run_id}`} className="mt-2 inline-block text-[13px] text-brand-ink hover:underline">Open the run</Link></div>}
      {card.failed && !card.running && (
        <div className="mb-5"><Callout tone="fail" title={card.failed.cancelled ? "The last run was cancelled" : `The last run failed${card.failures > 1 ? ` (${card.failures} failures so far)` : ""}`}
          action={<Link to={`/work/${card.failed.run_id}`} className="text-[13px] text-brand-ink hover:underline">Open the run</Link>}>{card.failed.error}</Callout></div>
      )}
      {card.unmet.length > 0 && card.column !== "done" && (
        <div className="mb-5"><Callout tone="neutral" title={`Waits for ${card.unmet.join(", ")}`}>It can start once {card.unmet.length === 1 ? "that card is" : "those cards are"} done, or you start it anyway.</Callout></div>
      )}

      <div>
        <Field label="Title"><Input value={draft.title} onChange={(e) => set("title", e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && dirty && draft.title.trim()) { e.preventDefault(); save.mutate(body()); } }} /></Field>
        <Field label="Description"><Textarea rows={5} value={draft.description} onChange={(e) => set("description", e.target.value)} /></Field>

        <div className="mb-4">
          <div className="mb-1.5 flex items-baseline gap-2">
            <span className="text-[13px] font-medium text-ink">Acceptance criteria</span>
            {draft.acceptance_criteria.length > 0 && <span className="text-[12px] text-ink-3">{checked} of {draft.acceptance_criteria.length} checked</span>}
          </div>
          <div className="space-y-1">
            {draft.acceptance_criteria.map((c, i) => (
              <div key={i} className="group flex items-start gap-2">
                <span className="mt-2"><Checkbox checked={c.done} onChange={(x) => toggle(i, x)} label={<span className="sr-only">Checked</span>} /></span>
                <Textarea rows={1} aria-label={`Criterion ${i + 1}`} className={clsx("min-h-[34px] resize-y !py-1.5 !text-[13px]", c.done && "text-ink-2 line-through decoration-ink-3")} value={c.text}
                  onChange={(e) => set("acceptance_criteria", draft.acceptance_criteria.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))} />
                <IconButton type="button" label={`Remove criterion ${i + 1}`} className="mt-0.5 opacity-50 group-hover:opacity-100" onClick={() => set("acceptance_criteria", draft.acceptance_criteria.filter((_, j) => j !== i))}><X size={14} /></IconButton>
              </div>
            ))}
          </div>
          <div className="mt-2 flex gap-2">
            <Input aria-label="New criterion" className="!h-8 !text-[13px]" placeholder="Add a testable criterion" value={newCrit} onChange={(e) => setNewCrit(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && newCrit.trim()) { e.preventDefault(); set("acceptance_criteria", [...draft.acceptance_criteria, { text: newCrit.trim(), done: false }]); setNewCrit(""); } }} />
            <Button size="sm" type="button" disabled={!newCrit.trim()} onClick={() => { set("acceptance_criteria", [...draft.acceptance_criteria, { text: newCrit.trim(), done: false }]); setNewCrit(""); }}>Add</Button>
          </div>
        </div>

        <div className="mb-4">
          <div className="mb-1.5 text-[13px] font-medium text-ink">Documentation</div>
          {draft.doc_refs.length ? (
            <ul className="space-y-1">
              {draft.doc_refs.map((r, i) => (
                <li key={i} className="group flex items-center gap-2">
                  <div className="min-w-0 flex-1"><DocLink r={r} onOpen={setDoc} /></div>
                  <IconButton type="button" label={`Remove ${r.path}`} className="!h-7 !w-7 opacity-50 group-hover:opacity-100" onClick={() => set("doc_refs", draft.doc_refs.filter((_, j) => j !== i))}><X size={13} /></IconButton>
                </li>
              ))}
            </ul>
          ) : <p className="text-[12.5px] text-ink-3">No documentation linked.</p>}
          <div className="mt-2 flex gap-2">
            <Input aria-label="Document path" mono className="!h-8" placeholder="docs/spec.md" value={newRef.path} onChange={(e) => setNewRef({ ...newRef, path: e.target.value })} />
            <Input aria-label="Section" className="!h-8 !text-[13px]" placeholder="Section (optional)" value={newRef.section} onChange={(e) => setNewRef({ ...newRef, section: e.target.value })} />
            <Button size="sm" type="button" disabled={!newRef.path.trim()} onClick={() => { set("doc_refs", [...draft.doc_refs, { path: newRef.path.trim(), section: newRef.section.trim() }]); setNewRef({ path: "", section: "" }); }}>Link</Button>
          </div>
        </div>

        <div className="mb-4">
          <div className="mb-1.5 text-[13px] font-medium text-ink">Depends on</div>
          <div className="flex flex-wrap items-center gap-1.5">
            {draft.depends_on.map((id) => {
              const dep = d.cards.find((c) => c.id === id);
              return (
                <span key={id} className="inline-flex h-7 items-center gap-1.5 rounded-[var(--radius-sm)] border border-rule bg-surface pl-2 pr-1 text-[12.5px]">
                  {dep?.column === "done" ? <Check size={12} className="text-pass" /> : <Lock size={12} className="text-ink-3" />}
                  <span className="font-mono text-[11.5px] text-ink-2">{id}</span>
                  <span className="max-w-[220px] truncate text-ink">{dep?.title ?? "no longer on the board"}</span>
                  <IconButton type="button" label={`Remove dependency ${id}`} className="!h-5 !w-5" onClick={() => set("depends_on", draft.depends_on.filter((x) => x !== id))}><X size={12} /></IconButton>
                </span>
              );
            })}
            {others.length > 0 && (
              <Select aria-label="Add a dependency" className="!h-7 !w-auto !text-[12.5px]" value="" onChange={(e) => e.target.value && set("depends_on", [...draft.depends_on, e.target.value])}>
                <option value="">Add a dependency…</option>
                {others.map((c) => <option key={c.id} value={c.id}>{c.id}: {c.title.slice(0, 60)}</option>)}
              </Select>
            )}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-x-4">
          <Field label="Estimate">
            <Segmented value={draft.estimate || "none"} onChange={(x) => set("estimate", x === "none" ? "" : x)}
              items={[{ id: "S", label: "Small" }, { id: "M", label: "Medium" }, { id: "L", label: "Large" }, { id: "none", label: "None" }]} />
          </Field>
          <Field label="Labels" hint="Separated by commas"><Input value={draft.labels} onChange={(e) => set("labels", e.target.value)} /></Field>
          <Field label="Epic">
            <Select value={draft.epic} onChange={(e) => set("epic", e.target.value)}>
              <option value="">None</option>
              {d.epics.map((e) => <option key={e.id} value={e.id}>{e.title}</option>)}
            </Select>
          </Field>
          <Field label="Workflow" hint={suggested ? `Suggested: ${suggested.name}` : "When none is chosen, the factory's first workflow."}>
            <Select value={draft.workflow} onChange={(e) => set("workflow", e.target.value)}>
              <option value="">{suggested ? `Suggested (${suggested.name})` : "Default"}</option>
              {list.map((w) => <option key={w.id} value={w.id}>{workflowLabel(w, w.id)}</option>)}
            </Select>
          </Field>
        </div>
        <div className="mb-4">
          <Toggle checked={draft.blocked} onChange={(x) => set("blocked", x)} label="Blocked" description="The autopilot skips blocked cards; starting one asks first." />
          {draft.blocked && <Input className="mt-2" aria-label="Why it is blocked" placeholder="Why it is blocked (optional)" value={draft.blocked_reason} onChange={(e) => set("blocked_reason", e.target.value)} />}
        </div>
        <div className="sticky bottom-0 -mx-5 flex items-center gap-2 border-t border-rule bg-surface px-5 py-3">
          <Button type="button" disabled={!dirty || !draft.title.trim()} busy={save.isPending} onClick={() => save.mutate(body())}>Save changes</Button>
          {dirty && <Button type="button" variant="ghost" onClick={() => setDraft(base)}>Discard</Button>}
          {dirty && <span className="text-[12.5px] text-ink-3">Unsaved changes</span>}
          <Button type="button" variant="ghost" className="ml-auto !text-fail" icon={<Trash2 size={14} />} onClick={() => setConfirm(true)}>Delete</Button>
        </div>
      </div>

      <Section className="mt-7" title="Work on this card">
        {card.runs.length ? (
          <Card padded={false} className="divide-y divide-rule">
            {[...card.runs].reverse().map((r) => (
              <Link key={r.run_id} to={`/work/${r.run_id}`} className="block px-4 py-2.5 hover:bg-hover">
                <div className="flex items-center gap-3 text-[13px]">
                  <Status status={r.status} />
                  <span className="text-ink">{workflowLabel(list.find((w) => w.id === r.workflow), r.workflow)}</span>
                  <span className="text-ink-3" title={dateTime(r.started_at)}>{r.by === "autopilot" ? "started by the autopilot " : ""}{since(r.started_at)}</span>
                  <span className="ml-auto font-mono text-[11.5px] text-ink-3">{r.run_id}</span>
                </div>
                {r.error && <p className="mt-1 line-clamp-2 text-[12.5px] text-fail">{r.error}</p>}
              </Link>
            ))}
          </Card>
        ) : <p className="text-[13px] text-ink-3">Not started yet. Start it to hand it to the factory; each run shows up here.</p>}
      </Section>

      {doc && <DocDialog r={doc} onClose={() => setDoc(null)} />}
      <Dialog open={confirm} onClose={() => setConfirm(false)} title={`Delete ${card.id}?`} description="The card leaves the board. Work it started stays in Work; cards that depended on it no longer wait for it."
        footer={<><Button variant="ghost" onClick={() => setConfirm(false)}>Keep it</Button><Button variant="danger" busy={del.isPending} onClick={() => del.mutate(undefined, { onSuccess: () => { setConfirm(false); onClose(); } })}>Delete card</Button></>}>
        <div className="text-[14px] text-ink">{card.title}</div>
      </Dialog>
    </Drawer>
  );
}

// ---------------------------------------------------------------------------
// Home card
// ---------------------------------------------------------------------------

function HomeBoard() {
  const q = useBoard();
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={2} />;
  const d = q.data;
  if (!d.cards.length) {
    return (
      <Card>
        <p className="text-[13px] text-ink-2">Import a spec or design docs and the factory splits them into tasks you can start one by one.</p>
        <Link to="/board"><Button size="sm" className="mt-3" icon={<FileUp size={13} />}>Import from documentation</Button></Link>
      </Card>
    );
  }
  const next = d.cards.filter((c) => c.column === "ready" && !c.unmet.length && !c.blocked && !c.running).slice(0, 3);
  const working = d.cards.filter((c) => c.running);
  return (
    <Card padded={false}>
      <div className="grid grid-cols-5 divide-x divide-rule border-b border-rule">
        {d.columns.map((c) => (
          <Link key={c.id} to="/board" className="px-2 py-3 text-center hover:bg-hover">
            <div className="text-[18px] font-[650] tabular-nums text-ink">{d.counts[c.id] ?? 0}</div>
            <div className="text-[11.5px] leading-tight text-ink-3">{c.name}</div>
          </Link>
        ))}
      </div>
      <div className="px-4 py-3">
        {working.length > 0 && <div className="mb-2 text-[12.5px] text-run">{plural(working.length, "card")} being worked on{d.autopilot.enabled ? ", autopilot on" : ""}</div>}
        <div className="mb-1.5 text-[12.5px] text-ink-3">{next.length ? "Next up" : "Nothing is ready to start"}</div>
        {next.map((c) => (
          <Link key={c.id} to={`/board?card=${enc(c.id)}`} className="flex items-baseline gap-2 py-1 text-[13px] hover:underline">
            <span className="shrink-0 font-mono text-[11.5px] text-ink-3">{c.id}</span>
            <span className="truncate text-ink">{c.title}</span>
          </Link>
        ))}
        <Link to="/board" className="mt-2 inline-block text-[13px] text-brand-ink hover:underline">Open the board</Link>
      </div>
    </Card>
  );
}

const mod: StudioModule = {
  id: MID,
  routes: [{ path: "/board", component: BoardPage }],
  nav: [{ to: "/board", label: "Board", icon: <SquareKanban size={17} />, group: "work", order: 2.5 }],
  homeCards: [{ id: "board", title: "Board", component: HomeBoard }],
};

export default mod;
