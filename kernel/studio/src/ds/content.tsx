// Rendering documents (Markdown) and code changes (unified diffs).

import { useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import clsx from "clsx";
import { ChevronDown, ChevronRight, FileMinus, FilePen, FilePlus } from "lucide-react";

export function Markdown({ text, className }: { text: string | null | undefined; className?: string }) {
  if (!text?.trim()) return null;
  return (
    <div className={clsx("doc", className)}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ a: ({ node: _n, ...p }) => <a {...p} target="_blank" rel="noreferrer" /> }}>{text}</ReactMarkdown>
    </div>
  );
}

export interface DiffFile {
  path: string;
  status: string;
  additions: number;
  deletions: number;
  binary?: boolean;
}

interface Section { path: string; lines: string[] }

function splitDiff(diff: string): Section[] {
  const out: Section[] = [];
  let cur: Section | null = null;
  for (const line of diff.split("\n")) {
    if (line.startsWith("diff --git ")) {
      const m = line.match(/ b\/(.+)$/);
      cur = { path: m ? m[1] : line, lines: [] };
      out.push(cur);
      continue;
    }
    if (!cur) continue;
    if (line.startsWith("index ") || line.startsWith("--- ") || line.startsWith("+++ ") || line.startsWith("new file mode") || line.startsWith("deleted file mode") || line.startsWith("similarity index") || line.startsWith("rename ")) continue;
    cur.lines.push(line);
  }
  return out;
}

const FileIcon = ({ status }: { status: string }) =>
  status === "added" ? <FilePlus size={14} className="text-pass" /> : status === "deleted" ? <FileMinus size={14} className="text-fail" /> : <FilePen size={14} className="text-ink-3" />;

export function ChangeCount({ additions, deletions }: { additions: number; deletions: number }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-[12px] tabular-nums">
      <span className="text-pass">+{additions}</span>
      <span className="text-fail">−{deletions}</span>
    </span>
  );
}

/** Files with their counts; each opens to its hunks. */
export function DiffView({ files, diff, defaultOpen = 3 }: { files: DiffFile[]; diff: string; defaultOpen?: number }) {
  const sections = useMemo(() => splitDiff(diff), [diff]);
  const byPath = useMemo(() => Object.fromEntries(sections.map((s) => [s.path, s])), [sections]);
  const [open, setOpen] = useState<Record<string, boolean>>(() => Object.fromEntries(files.slice(0, defaultOpen).map((f) => [f.path, true])));
  return (
    <div className="overflow-hidden rounded-[var(--radius-md)] border border-rule bg-surface">
      {files.map((f, i) => {
        const sec = byPath[f.path];
        const isOpen = open[f.path];
        return (
          <div key={f.path} className={clsx(i > 0 && "border-t border-rule")}>
            <button className="flex w-full items-center gap-2 px-4 py-2.5 text-left hover:bg-hover" onClick={() => setOpen({ ...open, [f.path]: !isOpen })} aria-expanded={isOpen}>
              {isOpen ? <ChevronDown size={14} className="text-ink-3" /> : <ChevronRight size={14} className="text-ink-3" />}
              <FileIcon status={f.status} />
              <span className="min-w-0 flex-1 truncate font-mono text-[12.5px] text-ink">{f.path}</span>
              {f.binary ? <span className="text-[12px] text-ink-3">binary</span> : <ChangeCount additions={f.additions} deletions={f.deletions} />}
            </button>
            {isOpen && (
              <div className="overflow-x-auto border-t border-rule bg-surface py-1">
                {!sec ? <div className="px-4 py-2 text-[12.5px] text-ink-3">No textual changes to show.</div> : sec.lines.map((ln, k) => (
                  <div key={k} className={clsx("diff-line", ln.startsWith("+") ? "diff-add" : ln.startsWith("-") ? "diff-del" : ln.startsWith("@@") ? "diff-hunk" : "text-ink-2")}>{ln || " "}</div>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
