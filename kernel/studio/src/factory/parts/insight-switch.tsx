// An on/off switch with its label. Same look as the design system's Toggle, with the knob anchored
// to the track's left edge (the ds Toggle's knob has no left offset, so it drifts over its label).

import { useId } from "react";
import type { ReactNode } from "react";
import clsx from "clsx";

export function Switch({ checked, onChange, label, description, disabled, title }: {
  checked: boolean; onChange: (v: boolean) => void; label: ReactNode; description?: ReactNode; disabled?: boolean; title?: string;
}) {
  const id = useId();
  return (
    <div className={clsx("flex items-start gap-3", disabled && "opacity-60")} title={title}>
      <button id={id} type="button" role="switch" aria-checked={checked} disabled={disabled} onClick={() => onChange(!checked)}
        className={clsx("relative mt-0.5 h-5 w-9 shrink-0 rounded-full transition-colors disabled:cursor-not-allowed", checked ? "bg-brand" : "bg-rule-strong")}>
        <span className={clsx("absolute left-0 top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform", checked ? "translate-x-[18px]" : "translate-x-0.5")} />
      </button>
      <label htmlFor={id} className={clsx("min-w-0", disabled ? "cursor-not-allowed" : "cursor-pointer")}>
        <span className="block text-[13.5px] text-ink">{label}</span>
        {description && <span className="block text-[12.5px] text-ink-3">{description}</span>}
      </label>
    </div>
  );
}
