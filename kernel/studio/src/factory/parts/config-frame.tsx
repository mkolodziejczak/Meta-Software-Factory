// The Factory area's frame: a secondary navigation column beside the page, the same on every
// configuration screen, plus small pieces the configuration screens share.

import { useState } from "react";
import type { ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import clsx from "clsx";
import { Bot, Boxes, Cpu, FileText, GitBranch, LayoutGrid, Lock, SlidersHorizontal, Users, Workflow } from "lucide-react";
import { useFeatures, useSystem } from "../../modules/registry";
import { Button, Dialog, Page, Textarea } from "../../ds";

interface Item { to: string; label: string; icon: ReactNode; end?: boolean }

export function useFactoryNav(): Item[] {
  const has = useFeatures();
  const s = 15;
  return [
    { to: "/factory", label: "Overview", icon: <LayoutGrid size={s} />, end: true },
    { to: "/factory/workflows", label: "Workflows", icon: <Workflow size={s} /> },
    { to: "/factory/roles", label: "Roles", icon: <Users size={s} /> },
    { to: "/factory/rules", label: "Rules", icon: <FileText size={s} /> },
    { to: "/factory/agents", label: "Coding agents", icon: <Cpu size={s} /> },
    ...(has("standing_agents") ? [{ to: "/factory/standing-agents", label: "Standing agents", icon: <Bot size={s} /> }] : []),
    { to: "/factory/modules", label: "Modules", icon: <Boxes size={s} /> },
    { to: "/factory/privacy", label: "Privacy", icon: <Lock size={s} /> },
    { to: "/factory/settings", label: "Settings", icon: <SlidersHorizontal size={s} /> },
  ];
}

/** Every Factory screen sits in this frame. */
export function FactoryFrame({ children, wide }: { children: ReactNode; wide?: boolean }) {
  const items = useFactoryNav();
  const sys = useSystem();
  return (
    <div className="flex min-h-full">
      <aside className="w-[208px] shrink-0 border-r border-rule" aria-label="Factory sections">
        <div className="sticky top-0 px-3 pb-6 pt-7">
          <Link to="/factory" className="mb-3 flex items-center gap-2 px-2.5 text-[12.5px] text-ink-3 hover:text-ink">
            <GitBranch size={13} />
            <span className="truncate">{sys.data?.factory?.name ?? "This factory"}</span>
          </Link>
          <nav className="flex flex-col gap-px">
            {items.map((i) => (
              <NavLink key={i.to} to={i.to} end={i.end}
                className={({ isActive }) => clsx("flex h-8 items-center gap-2.5 rounded-[var(--radius-sm)] px-2.5 text-[13px] transition-colors",
                  isActive ? "bg-surface font-medium text-ink shadow-[var(--shadow-lift)]" : "text-ink-2 hover:bg-hover hover:text-ink")}>
                <span className="shrink-0 text-ink-3">{i.icon}</span>
                <span className="truncate">{i.label}</span>
              </NavLink>
            ))}
          </nav>
        </div>
      </aside>
      <div className="min-w-0 flex-1">
        <Page wide={wide}>{children}</Page>
      </div>
    </div>
  );
}

/** A small text link used in section actions. */
export function TextLink({ to, children }: { to: string; children: ReactNode }) {
  return <Link to={to} className="text-[13px] text-brand-ink hover:underline">{children}</Link>;
}

/** Asking before something that cannot be undone. */
export function ConfirmDialog({ open, title, children, confirm, busy, onConfirm, onClose }: {
  open: boolean; title: ReactNode; children?: ReactNode; confirm: string; busy?: boolean; onConfirm: () => void; onClose: () => void;
}) {
  return (
    <Dialog open={open} onClose={onClose} title={title} width={460}
      footer={<><Button onClick={onClose}>Keep it</Button><Button variant="danger" busy={busy} onClick={onConfirm}>{confirm}</Button></>}>
      <div className="text-[13.5px] text-ink-2">{children}</div>
    </Dialog>
  );
}

/** A list of short lines edited as one text, one per line. */
export function LinesInput({ value, onChange, rows = 5, placeholder, id }: { value: string[]; onChange: (v: string[]) => void; rows?: number; placeholder?: string; id?: string }) {
  const norm = (t: string) => t.split("\n").map((s) => s.replace(/^\s*[-•*]\s+/, "").trim()).filter(Boolean);
  const [text, setText] = useState(value.join("\n"));
  // Changed from outside (discard, the assistant): show the new value.
  if (norm(text).join("\n") !== value.join("\n")) setText(value.join("\n"));
  return (
    <Textarea id={id} rows={rows} value={text} placeholder={placeholder}
      onChange={(e) => { setText(e.target.value); onChange(norm(e.target.value)); }} />
  );
}

/** "3 roles", "1 step": a quiet count after a title. */
export function Count({ n, one, many }: { n: number; one: string; many?: string }) {
  return <span className="text-[12.5px] text-ink-3">{n} {n === 1 ? one : many ?? `${one}s`}</span>;
}

/** A row in an index list that opens the thing. */
export function IndexRow({ to, title, meta, children, aside }: { to: string; title: ReactNode; meta?: ReactNode; children?: ReactNode; aside?: ReactNode }) {
  return (
    <Link to={to} className="block px-5 py-4 transition-colors hover:bg-hover">
      <div className="flex items-start gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
            <span className="text-[14.5px] font-medium text-ink">{title}</span>
            {meta && <span className="text-[12.5px] text-ink-3">{meta}</span>}
          </div>
          {children && <div className="mt-1 text-[13px] text-ink-2">{children}</div>}
        </div>
        {aside && <div className="shrink-0">{aside}</div>}
      </div>
    </Link>
  );
}

/** Unsaved edits: a quiet bar at the bottom of the page with the save action. */
export function SaveBar({ dirty, busy, onSave, onDiscard, label = "Save changes", problems }: {
  dirty: boolean; busy?: boolean; onSave: () => void; onDiscard: () => void; label?: string; problems?: ReactNode;
}) {
  if (!dirty) return null;
  return (
    <div className="sticky bottom-4 z-10 mt-6 flex items-center gap-3 rounded-[var(--radius-md)] border border-rule-strong bg-surface px-4 py-3 shadow-[var(--shadow-pop)]">
      <span className="h-2 w-2 shrink-0 rounded-full bg-warn" aria-hidden />
      <span className="min-w-0 flex-1 text-[13px] text-ink-2">{problems ?? "You have unsaved changes."}</span>
      <Button variant="ghost" onClick={onDiscard}>Discard</Button>
      <Button variant="primary" busy={busy} onClick={onSave}>{label}</Button>
    </div>
  );
}
