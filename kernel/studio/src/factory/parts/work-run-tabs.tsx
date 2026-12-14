// The run page's tabs beyond the overview: what changed in the code, every check that ran, what
// the agents said to each other, and each agent session with its exact prompt and transcript.

import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowRight, ChevronDown, ChevronRight, FileText, GitCommit, Megaphone } from "lucide-react";
import { v, type RunView } from "../../lib/v";
import { vw, type AgentSession, type ConversationMessage, type TranscriptEntry } from "../../lib/v_work";
import {
  Card, ChangeCount, Checkbox, Code, CodeBlock, DiffView, EmptyState, ErrorNote, Fact, Loading, Markdown, Section, Segmented, Status, Tag,
  clock, dateTime, duration, plural, since, spendUnit, tokens,
} from "../../ds";
import { roleName, stepName } from "./work-bits";
import { CheckOutput, Verdicts } from "./work-step";

// ---------------------------------------------------------------------------
// Changes
// ---------------------------------------------------------------------------

export function ChangesTab({ runId, live }: { runId: string; live: boolean }) {
  const q = useQuery({ queryKey: ["run-changes", runId], queryFn: () => v.changes(runId), refetchInterval: live ? 6000 : false });
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={3} />;
  const { tracked, repos } = q.data;
  if (!tracked) {
    return <EmptyState title="Changes were not recorded for this run">The factory records a starting point when work begins; this run has none (it may have started before changes were tracked, or it works outside a git repository). Its report and hand-off notes still say what it did.</EmptyState>;
  }
  const files = repos.reduce((a, r) => a + r.files.length, 0);
  if (!files && !repos.some((r) => r.commits.length)) return <EmptyState title="No code changed">{live ? "Nothing yet. Changes show up here as the agents edit files." : "This run left the code as it found it."}</EmptyState>;
  return (
    <div>
      {repos.map((r) => {
        const add = r.files.reduce((a, f) => a + f.additions, 0);
        const del = r.files.reduce((a, f) => a + f.deletions, 0);
        return (
          <Section key={r.repo} title={r.name}
            description={<span className="inline-flex flex-wrap items-center gap-x-2">{plural(r.files.length, "file")} changed <ChangeCount additions={add} deletions={del} />{r.commits.length ? <span>, {plural(r.commits.length, "commit")}</span> : <span>, not committed</span>}</span>}>
            {r.error && <p className="mb-3 text-[13px] text-fail">{r.error}</p>}
            {r.commits.length > 0 && (
              <Card padded={false} className="mb-4 divide-y divide-rule">
                {r.commits.map((c) => (
                  <div key={c.sha} className="flex items-center gap-3 px-4 py-2 text-[13px]">
                    <GitCommit size={14} className="shrink-0 text-ink-3" />
                    <span className="min-w-0 flex-1 truncate text-ink">{c.subject}</span>
                    <Code>{c.sha.slice(0, 7)}</Code>
                    <span className="text-[12px] text-ink-3">{since(c.at)}</span>
                  </div>
                ))}
              </Card>
            )}
            {r.files.length > 0 && <DiffView files={r.files} diff={r.diff} />}
            {r.truncated && <p className="mt-2 text-[12.5px] text-ink-3">The diff is long; only part of it is shown.</p>}
          </Section>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Checks
// ---------------------------------------------------------------------------

export function ChecksTab({ runId, run, live }: { runId: string; run: RunView; live: boolean }) {
  const q = useQuery({ queryKey: ["run-checks", runId], queryFn: () => v.checks(runId), refetchInterval: live ? 5000 : false });
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={3} />;
  if (!q.data.length) return <EmptyState title="No checks have run yet">{live ? "Checks run between the steps; their verdicts show up here." : "This run had no checks."}</EmptyState>;
  const label = (id: string) => stepName(run.steps.find((s) => s.id === id.replace(/[[#].*$/, ""))?.label ?? id);
  const passed = q.data.filter((g) => g.passed).length;
  return (
    <div>
      <p className="mb-4 text-[13px] text-ink-2">{plural(q.data.length, "check")} ran, {passed} passed{q.data.length - passed ? `, ${q.data.length - passed} failed` : ""}. Checks are programs, not agents: the same input gives the same verdict.</p>
      <div className="space-y-3">
        {q.data.map((g) => (
          <Card key={g.id + g.at} className={clsx("border-l-[3px]", g.passed ? "border-l-pass" : "border-l-fail")}>
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-[14px] font-medium text-ink">{label(g.id)}</span>
              <Status status={g.passed ? "passed" : "failed"} label={g.passed ? "Passed" : "Failed"} />
              <span className="ml-auto text-[12px] text-ink-3" title={dateTime(g.at)}>{clock(g.at)}</span>
            </div>
            <div className="mt-2"><Verdicts gates={[{ passed: g.passed, reason: g.reason, ts: g.at, phase: g.id }]} /></div>
            <div className="mt-3"><CheckOutput g={g} /></div>
          </Card>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Conversation
// ---------------------------------------------------------------------------

const KIND_WORDS: Record<ConversationMessage["kind"], string> = {
  delegate: "handed a task to", reply: "reported back to", notice: "posted on the board", message: "wrote to", answer: "answered",
  channel: "opened a channel", handoff: "left a hand-off note", question: "asked", your_answer: "answered", consult: "asked", tell: "handed a task to",
};

export function ConversationTab({ runId, live }: { runId: string; live: boolean }) {
  const q = useQuery({ queryKey: ["run-conversation", runId], queryFn: () => vw.conversation(runId), refetchInterval: live ? 4000 : false });
  const [who, setWho] = useState<string | null>(null);
  const [notices, setNotices] = useState(true);
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={4} />;
  const { messages, participants } = q.data;
  if (!messages.length) return <EmptyState title="No one has said anything yet">Tasks handed to helpers, their reports, messages between roles, board notices and hand-off notes show up here as they happen.</EmptyState>;
  const shown = messages.filter((m) => (!who || m.from === who || m.to === who) && (notices || m.kind !== "notice"));
  const noticeCount = messages.filter((m) => m.kind === "notice").length;
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <span className="mr-1 text-[12.5px] text-ink-3">Show</span>
        <Chip on={!who} onClick={() => setWho(null)}>Everyone</Chip>
        {participants.map((p) => <Chip key={p.id} on={who === p.id} onClick={() => setWho(who === p.id ? null : p.id)}>{roleName(p.id)} <span className="text-ink-3">{p.count}</span></Chip>)}
        {noticeCount > 0 && <span className="ml-auto"><Checkbox checked={notices} onChange={setNotices} label={<span className="text-[12.5px] text-ink-2">Board notices ({noticeCount})</span>} /></span>}
      </div>
      <ol className="space-y-2.5">
        {shown.map((m) => <MessageRow key={m.id} m={m} runId={runId} />)}
      </ol>
    </div>
  );
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" aria-pressed={on} onClick={onClick}
      className={clsx("inline-flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-[12.5px] transition-colors", on ? "border-brand bg-brand-soft text-ink" : "border-rule-strong text-ink-2 hover:bg-hover")}>
      {children}
    </button>
  );
}

/** The rest of a message after its first line, as plain text. */
function preview(m: ConversationMessage): string {
  if (m.title.endsWith("…")) return "";
  const rest = m.body.trim().startsWith(m.title) ? m.body.trim().slice(m.title.length) : m.body;
  return rest.replace(/\*\*|`|^#+\s*/gm, "").replace(/\s+/g, " ").trim().slice(0, 240);
}

function MessageRow({ m, runId }: { m: ConversationMessage; runId: string }) {
  const [open, setOpen] = useState(false);
  const note = useQuery({ queryKey: ["note", runId, m.artifact], queryFn: () => v.note(runId, m.artifact!), enabled: open && !!m.artifact });
  const reply = m.kind === "reply" || m.kind === "answer" || m.kind === "your_answer";
  const body = m.kind === "handoff" ? note.data?.content ?? "" : m.body;
  const expandable = m.kind === "handoff" || (m.body && m.body.trim() !== m.title.trim());
  if (m.kind === "notice" || m.kind === "channel") {
    return (
      <li className="flex items-start gap-2.5 rounded-[var(--radius-sm)] border border-dashed border-rule-strong px-3 py-2 text-[13px]">
        <Megaphone size={14} className="mt-[3px] shrink-0 text-ink-3" />
        <span className="shrink-0 font-medium text-ink">{roleName(m.from)}</span>
        <span className="min-w-0 flex-1 whitespace-pre-wrap text-ink-2">{m.body || m.title}</span>
        <span className="shrink-0 text-[12px] text-ink-3">{clock(m.ts)}</span>
      </li>
    );
  }
  return (
    <li className={clsx("rounded-[var(--radius-md)] border border-rule bg-surface", reply ? "ml-10" : "mr-10")}>
      <button type="button" className="block w-full px-4 py-3 text-left" onClick={() => expandable && setOpen(!open)} aria-expanded={expandable ? open : undefined} disabled={!expandable}>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[12.5px]">
          {m.kind === "handoff" ? <FileText size={13} className="text-ink-3" /> : null}
          <span className="font-medium text-ink">{m.from === "you" ? "You" : roleName(m.from)}</span>
          <span className="text-ink-3">{KIND_WORDS[m.kind]}</span>
          {m.kind !== "handoff" && <><ArrowRight size={12} className="text-ink-3" aria-hidden /><span className="font-medium text-ink">{m.to === "you" ? "you" : roleName(m.to)}</span></>}
          {m.pending && <Status status="running" label="working on it" />}
          {m.is_error && <Status status="failed" label="error" />}
          <span className="ml-auto text-[12px] text-ink-3">{m.step_label ? `${stepName(m.step_label)}, ` : ""}{clock(m.ts)}</span>
        </div>
        <div className={clsx("mt-1 text-[13.5px] text-ink", !open && "line-clamp-2")}>{m.kind === "handoff" ? m.title.replace(/^Hand-off note: /, "") : m.title}</div>
        {!open && expandable && m.kind !== "handoff" && preview(m) && <div className="mt-0.5 line-clamp-1 text-[12.5px] text-ink-3">{preview(m)}</div>}
      </button>
      {open && (
        <div className="border-t border-rule px-4 py-3">
          {m.kind === "handoff" && note.isLoading ? <Loading rows={1} /> : <div className="max-w-[76ch]"><Markdown text={body} /></div>}
          {m.child_run && <Link to={`/work/${m.child_run}`} className="mt-2 inline-block text-[13px] text-brand-ink hover:underline">Open that session</Link>}
        </div>
      )}
    </li>
  );
}

// ---------------------------------------------------------------------------
// Agents
// ---------------------------------------------------------------------------

export function AgentsTab({ runId, live, selected, onSelect }: { runId: string; live: boolean; selected: number | null; onSelect: (i: number) => void }) {
  const q = useQuery({ queryKey: ["run-sessions", runId], queryFn: () => vw.sessions(runId), refetchInterval: live ? 4000 : false });
  const sessions = q.data ?? [];
  useEffect(() => { if (selected == null && sessions.length) onSelect(sessions[sessions.length - 1].index); }, [sessions.length]); // eslint-disable-line react-hooks/exhaustive-deps
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={4} />;
  if (!sessions.length) return <EmptyState title="No agent has worked on this yet">{live ? "Each agent session shows up here when it starts, with its prompt and everything it does." : "This run had no agent sessions."}</EmptyState>;
  const cur = sessions.find((s) => s.index === selected) ?? sessions[0];
  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[300px_minmax(0,1fr)]">
      <nav aria-label="Agent sessions">
        <ul className="space-y-1">
          {sessions.map((s) => (
            <li key={s.index}>
              <button type="button" onClick={() => onSelect(s.index)} aria-current={s.index === cur.index}
                className={clsx("w-full rounded-[var(--radius-sm)] px-3 py-2 text-left transition-colors", s.index === cur.index ? "bg-brand-soft" : "hover:bg-hover")}>
                <div className="flex items-center gap-2">
                  <Status status={s.status} label="" />
                  <span className="min-w-0 flex-1 truncate text-[13.5px] font-medium text-ink">{roleName(s.role)}</span>
                  <span className="text-[12px] tabular-nums text-ink-2">{spendOf(s)}</span>
                </div>
                <div className="ml-[21px] truncate text-[12px] text-ink-3">{stepName(s.step_label)}{s.item ? `: ${s.item}` : ""}{s.duration_s ? `, ${duration(s.duration_s)}` : ""}</div>
              </button>
            </li>
          ))}
        </ul>
      </nav>
      <SessionView key={cur.index} runId={runId} s={cur} live={live && (cur.status === "running" || cur.status === "waiting_rate_limit")} />
    </div>
  );
}

const spendOf = (s: AgentSession) => spendUnit({ usd: s.usd, input_tokens: s.input_tokens, output_tokens: s.output_tokens, premium_requests: s.premium_requests });

function SessionView({ runId, s, live }: { runId: string; s: AgentSession; live: boolean }) {
  const [view, setView] = useState<"transcript" | "prompt">("transcript");
  const q = useQuery({ queryKey: ["run-session", runId, s.index], queryFn: () => vw.session(runId, s.index), refetchInterval: live ? 3000 : false });
  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <h3 className="text-[16px] font-[650] text-ink">{roleName(s.role)}</h3>
          <p className="mt-0.5 text-[13px] text-ink-2">{stepName(s.step_label)}{s.item ? `, on ${s.item}` : ""}{s.round != null ? `, round ${s.round}` : ""}</p>
        </div>
        <Status status={s.status} />
      </div>
      <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Fact label="Coding agent">{s.provider_label || s.provider || "–"}{s.model ? <span className="text-ink-3"> {s.model}</span> : null}</Fact>
        <Fact label="Took">{s.duration_s ? duration(s.duration_s) : s.started_at ? `since ${clock(s.started_at)}` : "–"}</Fact>
        <Fact label="Spend">{spendOf(s)}</Fact>
        <Fact label="Tokens in / out">{tokens(s.input_tokens)} / {tokens(s.output_tokens)}</Fact>
      </div>
      <p className="mt-2 text-[12.5px] text-ink-3">{plural(s.tool_calls, "tool call")}{s.turns ? `, ${plural(s.turns, "turn")}` : ""}{s.rate_limit_waits ? `, waited for the usage limit ${plural(s.rate_limit_waits, "time")}` : ""}. Started {dateTime(s.started_at)}.</p>
      {s.error && <p className="mt-3 rounded-[var(--radius-sm)] bg-fail-soft px-3 py-2 text-[13px] text-fail">{s.error}</p>}
      <div className="mb-4 mt-5 flex items-center gap-3">
        <Segmented value={view} onChange={setView} items={[{ id: "transcript", label: "Transcript" }, { id: "prompt", label: "Prompt" }]} />
        {view === "prompt" && <span className="text-[12.5px] text-ink-3">Exactly what the agent was given.</span>}
      </div>
      {q.isError ? <ErrorNote error={q.error} retry={() => q.refetch()} /> : !q.data ? <Loading rows={4} /> : view === "prompt" ? (
        q.data.prompt ? <CodeBlock text={q.data.prompt} maxHeight={720} className="[&_pre]:whitespace-pre-wrap [&_pre]:break-words" /> : <div className="text-[13px] text-ink-3">The prompt of this session was not kept.</div>
      ) : <Transcript entries={q.data.entries} />}
    </div>
  );
}

function Transcript({ entries }: { entries: TranscriptEntry[] }) {
  const [thinking, setThinking] = useState(false);
  const hasThinking = entries.some((e) => e.kind === "thinking");
  const shown = useMemo(() => entries.filter((e) => thinking || e.kind !== "thinking"), [entries, thinking]);
  if (!entries.length) return <div className="text-[13px] text-ink-3">Nothing recorded yet.</div>;
  return (
    <div>
      {hasThinking && <div className="mb-3"><Checkbox checked={thinking} onChange={setThinking} label={<span className="text-[12.5px] text-ink-2">Show the agent's thinking</span>} /></div>}
      <ol className="space-y-2">
        {shown.map((e, i) => <TranscriptRow key={i} e={e} />)}
      </ol>
    </div>
  );
}

function TranscriptRow({ e }: { e: TranscriptEntry }) {
  const [open, setOpen] = useState(false);
  if (e.kind !== "tool") {
    if (e.kind === "result") return <li><CodeBlock text={e.text} maxHeight={240} /></li>;
    return <PlainRow kind={e.kind} text={e.text} />;
  }
  return <ToolRow e={e} open={open} setOpen={setOpen} />;
}

function PlainRow({ kind, text }: { kind: string; text: string }) {
  if (kind === "text") return <li className="max-w-[80ch] py-1"><Markdown text={text} className="text-[13.5px]" /></li>;
  if (kind === "thinking") return <li className="max-w-[80ch] whitespace-pre-wrap py-1 text-[13px] italic text-ink-3">{text}</li>;
  if (kind === "notice") return <li className="text-[12.5px] text-warn">{text}</li>;
  return <li className="text-[13px] text-fail">{text}</li>;
}

function ToolRow({ e, open, setOpen }: { e: Extract<TranscriptEntry, { kind: "tool" }>; open: boolean; setOpen: (o: boolean) => void }) {
  const input = e.input == null ? "" : typeof e.input === "string" ? e.input : JSON.stringify(e.input, null, 2);
  const summary = e.text.startsWith(e.tool) ? e.text.slice(e.tool.length).trim() : e.text;
  return (
    <li className="rounded-[var(--radius-sm)] border border-rule">
      <button type="button" className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-[12.5px] hover:bg-hover" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? <ChevronDown size={13} className="shrink-0 text-ink-3" /> : <ChevronRight size={13} className="shrink-0 text-ink-3" />}
        <Tag className="shrink-0 font-mono">{e.tool}</Tag>
        <span className="min-w-0 flex-1 truncate font-mono text-[12px] text-ink-2">{summary}</span>
        {e.is_error && <span className="shrink-0 text-fail">error</span>}
        <span className="shrink-0 text-[11.5px] text-ink-3">{clock(e.ts)}</span>
      </button>
      {open && (
        <div className="space-y-2 border-t border-rule px-3 py-2">
          {input && <div><div className="mb-1 text-[12px] text-ink-3">Input</div><CodeBlock text={input} maxHeight={260} /></div>}
          <div><div className="mb-1 text-[12px] text-ink-3">Result</div>{e.output != null ? <CodeBlock text={e.output || "(empty)"} maxHeight={320} /> : <div className="text-[12.5px] text-ink-3">No result yet.</div>}</div>
        </div>
      )}
    </li>
  );
}
