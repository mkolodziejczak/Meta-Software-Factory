// A Markdown document that can be read and edited in place: knowledge documents, rules.

import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil } from "lucide-react";
import { Button, Card, ErrorNote, Loading, Markdown, Textarea, useToast } from "../../ds";

export function MarkdownDoc({ queryKey, load, save, invalidate = [], saveLabel = "Save", savedToast = "Saved", empty, actions, readOnly, startEditing, onEditingChange }: {
  queryKey: unknown[];
  load: () => Promise<{ content: string }>;
  save?: (content: string) => Promise<unknown>;
  invalidate?: unknown[][];
  saveLabel?: string;
  savedToast?: string;
  empty?: ReactNode;
  actions?: ReactNode;
  readOnly?: boolean;
  startEditing?: boolean;
  onEditingChange?: (editing: boolean) => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey, queryFn: load });
  const [editing, setEditingState] = useState(!!startEditing);
  const [text, setText] = useState("");
  const setEditing = (v: boolean) => { setEditingState(v); onEditingChange?.(v); };
  useEffect(() => { if (q.data && !editing) setText(q.data.content); }, [q.data, editing]);
  const m = useMutation({
    mutationFn: () => save!(text),
    onSuccess: () => {
      toast(savedToast, "pass");
      setEditing(false);
      qc.invalidateQueries({ queryKey });
      for (const k of invalidate) qc.invalidateQueries({ queryKey: k });
    },
    onError: (e) => toast(`Not saved: ${(e as Error).message}`, "fail"),
  });
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!q.data) return <Loading rows={4} />;
  if (editing) {
    return (
      <div>
        <Textarea mono aria-label="Document text" rows={Math.min(34, Math.max(14, text.split("\n").length + 2))} value={text} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "s" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); m.mutate(); } }} />
        <div className="mt-3 flex items-center gap-2">
          <Button variant="primary" busy={m.isPending} onClick={() => m.mutate()}>{saveLabel}</Button>
          <Button variant="ghost" onClick={() => { setText(q.data!.content); setEditing(false); }}>Cancel</Button>
          <span className="ml-auto text-[12px] text-ink-3">Markdown. Ctrl+S saves.</span>
        </div>
      </div>
    );
  }
  return (
    <div>
      {(actions || (save && !readOnly)) && (
        <div className="mb-3 flex items-center justify-end gap-2">
          {actions}
          {save && !readOnly && <Button size="sm" icon={<Pencil size={13} />} onClick={() => setEditing(true)}>Edit</Button>}
        </div>
      )}
      <Card>
        {q.data.content.trim() ? <Markdown text={q.data.content} /> : <div className="text-[13px] text-ink-3">{empty ?? "This document is empty."}</div>}
      </Card>
    </div>
  );
}
