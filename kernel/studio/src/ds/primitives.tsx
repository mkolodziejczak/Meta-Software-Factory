// The building blocks of both apps. Quiet by default: space and type carry the structure,
// borders only where they group something, status colour only for state.

import { createContext, forwardRef, useCallback, useContext, useEffect, useId, useRef, useState } from "react";
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";
import { createPortal } from "react-dom";
import clsx from "clsx";
import { AlertTriangle, Check, CheckCircle2, CircleDashed, Clock, Copy, Info, Loader2, PauseCircle, X, XCircle } from "lucide-react";
import { statusMeta, type Tone } from "./format";

// ---------------------------------------------------------------------------
// Buttons
// ---------------------------------------------------------------------------

type Variant = "primary" | "secondary" | "ghost" | "danger";
type Size = "sm" | "md";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  icon?: ReactNode;
  busy?: boolean;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button({ variant = "secondary", size = "md", icon, busy, className, children, disabled, ...rest }, ref) {
  return (
    <button
      ref={ref}
      disabled={disabled || busy}
      className={clsx(
        "inline-flex select-none items-center justify-center gap-1.5 whitespace-nowrap rounded-[var(--radius-sm)] font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "h-7 px-2.5 text-[12.5px]" : "h-9 px-3.5 text-[13.5px]",
        variant === "primary" && "bg-brand text-on-brand hover:bg-brand-ink",
        variant === "secondary" && "border border-rule-strong bg-surface text-ink hover:bg-hover",
        variant === "ghost" && "text-ink-2 hover:bg-hover hover:text-ink",
        variant === "danger" && "border border-fail/40 bg-surface text-fail hover:bg-fail-soft",
        className,
      )}
      {...rest}
    >
      {busy ? <Loader2 size={14} className="animate-spin" /> : icon}
      {children}
    </button>
  );
});

export function IconButton({ label, children, className, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button type="button" aria-label={label} title={label} className={clsx("inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] text-ink-2 hover:bg-hover hover:text-ink disabled:opacity-40", className)} {...rest}>
      {children}
    </button>
  );
}

// ---------------------------------------------------------------------------
// Status
// ---------------------------------------------------------------------------

const toneText: Record<Tone, string> = {
  neutral: "text-ink-2", brand: "text-brand-ink", pass: "text-pass", warn: "text-warn", fail: "text-fail", run: "text-run", wait: "text-wait",
};
const toneBg: Record<Tone, string> = {
  neutral: "bg-sunk", brand: "bg-brand-soft", pass: "bg-pass-soft", warn: "bg-warn-soft", fail: "bg-fail-soft", run: "bg-run-soft", wait: "bg-wait-soft",
};

export function toneClass(tone: Tone): string {
  return toneText[tone];
}

export function StatusIcon({ status, size = 14 }: { status: string | null | undefined; size?: number }) {
  const m = statusMeta(status);
  const cls = toneText[m.tone];
  if (status === "running") return <Loader2 size={size} className={clsx(cls, "animate-spin")} aria-hidden />;
  if (status === "completed" || status === "passed") return <CheckCircle2 size={size} className={cls} aria-hidden />;
  if (status === "failed") return <XCircle size={size} className={cls} aria-hidden />;
  if (status === "paused") return <PauseCircle size={size} className={cls} aria-hidden />;
  if (status === "waiting_rate_limit") return <Clock size={size} className={cls} aria-hidden />;
  return <CircleDashed size={size} className={cls} aria-hidden />;
}

/** A status with its icon and its word: never colour alone. */
export function Status({ status, label, className }: { status: string | null | undefined; label?: string; className?: string }) {
  const m = statusMeta(status);
  return (
    <span className={clsx("inline-flex items-center gap-1.5 text-[12.5px] font-medium", toneText[m.tone], className)}>
      <StatusIcon status={status} size={13} />
      {label ?? m.label}
    </span>
  );
}

export function Badge({ tone = "neutral", children, className, title }: { tone?: Tone; children: ReactNode; className?: string; title?: string }) {
  return (
    <span title={title} className={clsx("inline-flex h-[22px] items-center gap-1 rounded-full px-2 text-[11.5px] font-medium", toneBg[tone], toneText[tone], className)}>
      {children}
    </span>
  );
}

export function Tag({ children, className, title }: { children: ReactNode; className?: string; title?: string }) {
  return <span title={title} className={clsx("inline-flex h-[22px] items-center rounded-[5px] border border-rule bg-surface px-1.5 text-[11.5px] text-ink-2", className)}>{children}</span>;
}

// ---------------------------------------------------------------------------
// Layout
// ---------------------------------------------------------------------------

export function Page({ children, wide, className }: { children: ReactNode; wide?: boolean; className?: string }) {
  return <div className={clsx("mx-auto w-full px-8 pb-16 pt-7", wide ? "max-w-[1440px]" : "max-w-[1180px]", className)}>{children}</div>;
}

export function PageHeader({ title, description, actions, back, meta }: { title: ReactNode; description?: ReactNode; actions?: ReactNode; back?: ReactNode; meta?: ReactNode }) {
  return (
    <header className="mb-7">
      {back && <div className="mb-2 text-[12.5px] text-ink-3">{back}</div>}
      <div className="flex flex-wrap items-start gap-4">
        <div className="min-w-0 flex-1">
          <h1 className="text-[24px] font-[650] leading-tight tracking-[-0.015em] text-ink">{title}</h1>
          {description && <p className="mt-1.5 max-w-[72ch] text-[14px] text-ink-2">{description}</p>}
          {meta && <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px] text-ink-2">{meta}</div>}
        </div>
        {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
      </div>
    </header>
  );
}

export function Section({ title, description, actions, children, className }: { title?: ReactNode; description?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={clsx("mb-9", className)}>
      {(title || actions) && (
        <div className="mb-3 flex items-end gap-3">
          <div className="min-w-0 flex-1">
            {title && <h2 className="text-[15px] font-[650] text-ink">{title}</h2>}
            {description && <p className="mt-0.5 text-[13px] text-ink-2">{description}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export function Card({ children, className, padded = true, as: As = "div", ...rest }: { children: ReactNode; className?: string; padded?: boolean; as?: "div" | "section" | "article" } & React.HTMLAttributes<HTMLElement>) {
  return <As className={clsx("rounded-[var(--radius-md)] border border-rule bg-surface", padded && "p-5", className)} {...rest}>{children}</As>;
}

export function Divider({ className }: { className?: string }) {
  return <hr className={clsx("border-0 border-t border-rule", className)} />;
}

export function EmptyState({ icon, title, children, action }: { icon?: ReactNode; title: ReactNode; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-2 rounded-[var(--radius-md)] border border-dashed border-rule-strong bg-sunk/60 px-6 py-7">
      {icon && <div className="text-ink-3">{icon}</div>}
      <div className="text-[14px] font-medium text-ink">{title}</div>
      {children && <div className="max-w-[64ch] text-[13px] text-ink-2">{children}</div>}
      {action && <div className="mt-1">{action}</div>}
    </div>
  );
}

export function Callout({ tone = "neutral", title, children, action }: { tone?: Tone; title?: ReactNode; children?: ReactNode; action?: ReactNode }) {
  const Icon = tone === "fail" ? XCircle : tone === "warn" ? AlertTriangle : tone === "pass" ? CheckCircle2 : Info;
  return (
    <div className={clsx("flex gap-3 rounded-[var(--radius-md)] px-4 py-3", toneBg[tone])}>
      <Icon size={16} className={clsx("mt-0.5 shrink-0", toneText[tone])} />
      <div className="min-w-0 flex-1 text-[13px]">
        {title && <div className="font-medium text-ink">{title}</div>}
        {children && <div className="text-ink-2">{children}</div>}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}

export function Spinner({ label }: { label?: string }) {
  return <span className="inline-flex items-center gap-2 text-[13px] text-ink-3"><Loader2 size={14} className="animate-spin" />{label}</span>;
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={clsx("animate-pulse rounded-[var(--radius-sm)] bg-hover", className)} />;
}

export function Loading({ rows = 3 }: { rows?: number }) {
  return <div className="space-y-3" aria-busy>{Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-14 w-full" />)}</div>;
}

export function ErrorNote({ error, retry }: { error: unknown; retry?: () => void }) {
  return <Callout tone="fail" title="This could not be loaded" action={retry && <Button size="sm" onClick={retry}>Try again</Button>}>{String((error as Error)?.message ?? error)}</Callout>;
}

/** A label and a value, stacked; for facts about a thing. */
export function Fact({ label, children, className }: { label: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div className={clsx("min-w-0", className)}>
      <div className="text-[12px] text-ink-3">{label}</div>
      <div className="mt-0.5 truncate text-[14px] text-ink">{children}</div>
    </div>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="inline-flex h-5 min-w-5 items-center justify-center rounded border border-rule-strong bg-surface px-1 font-mono text-[11px] text-ink-2">{children}</kbd>;
}

// ---------------------------------------------------------------------------
// Tabs and segmented control
// ---------------------------------------------------------------------------

export interface TabItem<T extends string> {
  id: T;
  label: ReactNode;
  count?: number | string;
}

export function Tabs<T extends string>({ items, value, onChange, className }: { items: TabItem<T>[]; value: T; onChange: (v: T) => void; className?: string }) {
  return (
    <div role="tablist" className={clsx("flex gap-5 border-b border-rule", className)}>
      {items.map((t) => (
        <button
          key={t.id}
          type="button"
          role="tab"
          aria-selected={value === t.id}
          onClick={() => onChange(t.id)}
          className={clsx("-mb-px flex items-center gap-1.5 border-b-2 pb-2.5 pt-1 text-[13.5px] transition-colors",
            value === t.id ? "border-brand font-medium text-ink" : "border-transparent text-ink-2 hover:text-ink")}
        >
          {t.label}
          {t.count != null && t.count !== "" && <span className="rounded-full bg-sunk px-1.5 text-[11px] text-ink-2">{t.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function Segmented<T extends string>({ items, value, onChange, size = "md" }: { items: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void; size?: Size }) {
  return (
    <div className="inline-flex rounded-[var(--radius-sm)] border border-rule bg-sunk p-0.5">
      {items.map((i) => (
        <button key={i.id} type="button" onClick={() => onChange(i.id)} aria-pressed={value === i.id}
          className={clsx("rounded-[5px] px-2.5 transition-colors", size === "sm" ? "h-6 text-[12px]" : "h-7 text-[12.5px]",
            value === i.id ? "bg-surface font-medium text-ink shadow-[var(--shadow-lift)]" : "text-ink-2 hover:text-ink")}>
          {i.label}
        </button>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Forms
// ---------------------------------------------------------------------------

const fieldCls = "w-full rounded-[var(--radius-sm)] border border-rule-strong bg-surface px-3 text-[13.5px] text-ink placeholder:text-ink-3 outline-none transition-colors focus:border-brand focus:ring-2 focus:ring-brand/15 disabled:bg-sunk disabled:text-ink-3";

export function Field({ label, hint, error, children, htmlFor, className }: { label: ReactNode; hint?: ReactNode; error?: ReactNode; children: ReactNode; htmlFor?: string; className?: string }) {
  return (
    <div className={clsx("mb-4", className)}>
      <label htmlFor={htmlFor} className="mb-1.5 block text-[13px] font-medium text-ink">{label}</label>
      {children}
      {error ? <div className="mt-1 text-[12.5px] text-fail">{error}</div> : hint ? <div className="mt-1 text-[12.5px] text-ink-3">{hint}</div> : null}
    </div>
  );
}

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & { mono?: boolean }>(function Input({ className, mono, ...rest }, ref) {
  return <input ref={ref} className={clsx(fieldCls, "h-9", mono && "font-mono text-[12.5px]", className)} {...rest} />;
});

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement> & { mono?: boolean }>(function Textarea({ className, mono, ...rest }, ref) {
  return <textarea ref={ref} className={clsx(fieldCls, "py-2 leading-relaxed", mono && "font-mono text-[12.5px]", className)} {...rest} />;
});

export function Select({ className, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={clsx(fieldCls, "h-9 pr-8", className)} {...rest}>{children}</select>;
}

export function Toggle({ checked, onChange, label, description, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: ReactNode; description?: ReactNode; disabled?: boolean }) {
  const id = useId();
  return (
    <label htmlFor={id} className={clsx("flex cursor-pointer items-start gap-3", disabled && "cursor-not-allowed opacity-60")}>
      <button id={id} type="button" role="switch" aria-checked={checked} disabled={disabled} onClick={() => onChange(!checked)}
        className={clsx("relative mt-0.5 h-5 w-9 shrink-0 rounded-full transition-colors", checked ? "bg-brand" : "bg-rule-strong")}>
        <span className={clsx("absolute left-0 top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform", checked ? "translate-x-[18px]" : "translate-x-0.5")} />
      </button>
      <span className="min-w-0">
        <span className="block text-[13.5px] text-ink">{label}</span>
        {description && <span className="block text-[12.5px] text-ink-3">{description}</span>}
      </span>
    </label>
  );
}

export function Checkbox({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: ReactNode; disabled?: boolean }) {
  return (
    <label className={clsx("inline-flex cursor-pointer items-center gap-2 text-[13.5px]", disabled && "cursor-not-allowed opacity-60")}>
      <span className={clsx("flex h-4 w-4 items-center justify-center rounded border", checked ? "border-brand bg-brand text-white" : "border-rule-strong bg-surface")}>
        {checked && <Check size={12} strokeWidth={3} />}
      </span>
      <input type="checkbox" className="sr-only" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}

// ---------------------------------------------------------------------------
// Overlays: dialog, drawer, toasts
// ---------------------------------------------------------------------------

const overlayStack: number[] = [];
let overlaySeq = 0;

/** Escape closes the top-most open overlay only (a dialog over a drawer closes the dialog). */
function useEscape(onClose: () => void, open = true) {
  useEffect(() => {
    if (!open) return;
    const id = ++overlaySeq;
    overlayStack.push(id);
    const h = (e: KeyboardEvent) => {
      if (e.key === "Escape" && overlayStack[overlayStack.length - 1] === id) {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", h);
    return () => {
      window.removeEventListener("keydown", h);
      const i = overlayStack.indexOf(id);
      if (i >= 0) overlayStack.splice(i, 1);
    };
  }, [onClose, open]);
}

export function Dialog({ open, onClose, title, description, children, footer, width = 560 }: { open: boolean; onClose: () => void; title: ReactNode; description?: ReactNode; children: ReactNode; footer?: ReactNode; width?: number }) {
  useEscape(onClose, open);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { if (open) ref.current?.focus(); }, [open]);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-[rgb(18_26_28/0.38)] p-6 pt-[10vh]" onMouseDown={onClose}>
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" className="w-full rounded-[var(--radius-lg)] bg-surface shadow-[var(--shadow-pop)] outline-none" style={{ maxWidth: width }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-start gap-3 px-6 pb-2 pt-5">
          <div className="min-w-0 flex-1">
            <h2 className="text-[17px] font-[650] text-ink">{title}</h2>
            {description && <p className="mt-1 text-[13px] text-ink-2">{description}</p>}
          </div>
          <IconButton label="Close" onClick={onClose}><X size={16} /></IconButton>
        </div>
        <div className="px-6 pb-5 pt-2">{children}</div>
        {footer && <div className="flex justify-end gap-2 rounded-b-[var(--radius-lg)] border-t border-rule bg-sunk px-6 py-3">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

export function Drawer({ open, onClose, title, children, width = 640 }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; width?: number }) {
  useEscape(onClose, open);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-40 bg-[rgb(18_26_28/0.25)]" onMouseDown={onClose}>
      <aside className="absolute right-0 top-0 flex h-full flex-col bg-surface shadow-[var(--shadow-pop)]" style={{ width: `min(${width}px, 100vw)` }} onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-3 border-b border-rule px-5 py-3.5">
          <div className="min-w-0 flex-1 truncate text-[15px] font-[650]">{title}</div>
          <IconButton label="Close" onClick={onClose}><X size={16} /></IconButton>
        </div>
        <div className="min-h-0 flex-1 overflow-auto px-5 py-4">{children}</div>
      </aside>
    </div>,
    document.body,
  );
}

interface Toast { id: number; tone: Tone; text: ReactNode }
const ToastCtx = createContext<(text: ReactNode, tone?: Tone) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((text: ReactNode, tone: Tone = "neutral") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, tone, text }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4200);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      {createPortal(
        <div className="pointer-events-none fixed bottom-5 right-5 z-[60] flex flex-col gap-2" role="status" aria-live="polite">
          {toasts.map((t) => (
            <div key={t.id} className="pointer-events-auto flex items-center gap-2 rounded-[var(--radius-md)] bg-ink px-4 py-2.5 text-[13px] text-surface shadow-[var(--shadow-pop)]">
              {t.tone === "pass" && <CheckCircle2 size={15} />}
              {t.tone === "fail" && <XCircle size={15} />}
              {t.text}
            </div>
          ))}
        </div>,
        document.body,
      )}
    </ToastCtx.Provider>
  );
}

export function useToast() {
  return useContext(ToastCtx);
}

// ---------------------------------------------------------------------------
// Code and copying
// ---------------------------------------------------------------------------

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <IconButton label={done ? "Copied" : label} onClick={() => { navigator.clipboard?.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1300); }); }}>
      {done ? <Check size={14} className="text-pass" /> : <Copy size={14} />}
    </IconButton>
  );
}

export function Code({ children, className }: { children: ReactNode; className?: string }) {
  return <code className={clsx("rounded bg-sunk px-1.5 py-0.5 font-mono text-[12px] text-ink", className)}>{children}</code>;
}

export function CodeBlock({ text, className, maxHeight = 420 }: { text: string; className?: string; maxHeight?: number }) {
  return (
    <div className={clsx("group relative rounded-[var(--radius-sm)] border border-rule bg-sunk", className)}>
      <div className="absolute right-1.5 top-1.5 opacity-0 transition-opacity group-hover:opacity-100"><CopyButton text={text} /></div>
      <pre className="overflow-auto p-3 font-mono text-[12px] leading-[1.55] text-ink" style={{ maxHeight }}>{text}</pre>
    </div>
  );
}

/** A command as people would type it. */
export function Command({ argv }: { argv: string[] | null | undefined }) {
  if (!argv?.length) return <span className="text-ink-3">none</span>;
  return <Code>{argv.join(" ")}</Code>;
}
