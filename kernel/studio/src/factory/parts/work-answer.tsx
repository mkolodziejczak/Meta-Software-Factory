// Answering what an agent asked, in place: a question (its options or your words) or an approval
// (approve, ask for changes, reject). Used by the run page and the Inbox.

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { Button, Kbd, Textarea, useToast } from "../../ds";

export interface AskedQuestion {
  id: string;
  kind: string;
  text: string;
  options?: string[];
  status: string;
  answer?: string | null;
  decision?: string | null;
  run_id?: string;
}

/** Every query a decision changes. */
export function useInvalidateWork() {
  const qc = useQueryClient();
  return (runId?: string | null) => {
    for (const k of [["home"], ["inbox-counts"], ["inbox-v"], ["work-list"], ["system"]]) qc.invalidateQueries({ queryKey: k });
    if (runId) {
      qc.invalidateQueries({ queryKey: ["run", runId] });
      qc.invalidateQueries({ queryKey: ["run-detail", runId] });
    }
  };
}

const DECISION_WORDS: Record<string, string> = { approve: "Approved", reject: "Rejected", revise: "Asked for changes" };

export function AnsweredNote({ q }: { q: AskedQuestion }) {
  if (q.status === "open") return null;
  if (q.status !== "answered") return <div className="mt-2 text-[13px] text-ink-3">{q.status === "expired" ? "Nobody answered in time; the question expired." : "This question was closed."}</div>;
  return (
    <div className="mt-2 border-l-2 border-rule-strong pl-3 text-[13px] text-ink-2">
      <span className="font-medium text-ink">{q.decision ? DECISION_WORDS[q.decision] ?? q.decision : "You answered"}</span>
      {q.answer && q.answer !== q.decision ? <span className="whitespace-pre-wrap">: {q.answer}</span> : null}
    </div>
  );
}

export function AnswerForm({ q, runId, compact }: { q: AskedQuestion; runId?: string | null; compact?: boolean }) {
  const toast = useToast();
  const invalidate = useInvalidateWork();
  const [text, setText] = useState("");
  const answer = useMutation({
    mutationFn: (body: { answer?: string; decision?: string }) => api.answerQuestion(q.id, body),
    onSuccess: (r, body) => {
      setText("");
      const what = body.decision ? DECISION_WORDS[body.decision] ?? "Answered" : "Answered";
      toast(r.resumed ? `${what}; the work continues` : what, "pass");
      invalidate(runId ?? q.run_id);
    },
    onError: (e) => toast(`Not sent: ${(e as Error).message}`, "fail"),
  });
  if (q.status !== "open") return <AnsweredNote q={q} />;
  const busy = answer.isPending;
  const send = () => { if (text.trim()) answer.mutate({ answer: text.trim() }); };

  if (q.kind === "approval") {
    return (
      <div className="mt-3">
        <Textarea rows={compact ? 2 : 3} value={text} onChange={(e) => setText(e.target.value)} placeholder="A note with your decision (needed when you ask for changes)"
          aria-label="Note with your decision"
          onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && text.trim()) answer.mutate({ decision: "revise", answer: text.trim() }); }} />
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Button variant="primary" size={compact ? "sm" : "md"} busy={busy && answer.variables?.decision === "approve"} disabled={busy}
            onClick={() => answer.mutate({ decision: "approve", answer: text.trim() || "approve" })}>Approve</Button>
          <Button size={compact ? "sm" : "md"} disabled={busy || !text.trim()} busy={busy && answer.variables?.decision === "revise"}
            title={text.trim() ? undefined : "Write what should change first"}
            onClick={() => answer.mutate({ decision: "revise", answer: text.trim() })}>Ask for changes</Button>
          <Button variant="danger" size={compact ? "sm" : "md"} disabled={busy} busy={busy && answer.variables?.decision === "reject"}
            onClick={() => answer.mutate({ decision: "reject", answer: text.trim() || "reject" })}>Reject</Button>
        </div>
      </div>
    );
  }
  return (
    <div className="mt-3">
      {!!q.options?.length && (
        <div className="mb-2.5 flex flex-wrap gap-2" role="group" aria-label="Suggested answers">
          {q.options.map((o) => <Button key={o} size="sm" disabled={busy} onClick={() => answer.mutate({ answer: o })}>{o}</Button>)}
        </div>
      )}
      <Textarea rows={compact ? 2 : 3} value={text} onChange={(e) => setText(e.target.value)} aria-label="Your answer"
        placeholder={q.options?.length ? "Or answer in your own words" : "Your answer; the agent reads it as the next message and carries on"}
        onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) send(); }} />
      <div className="mt-2 flex items-center gap-3">
        <Button variant="primary" size={compact ? "sm" : "md"} busy={busy} disabled={!text.trim()} onClick={send}>Send answer</Button>
        <span className="text-[12px] text-ink-3"><Kbd>Ctrl</Kbd> <Kbd>Enter</Kbd> sends</span>
      </div>
    </div>
  );
}
