// Themes: presets and an accent on top of the design tokens, each with a light and a dark variant
// (the person's light/dark switch stays theirs). The Appearance page picks them; the choice is a
// module setting, so `factory theme …` and the API change the same thing.

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Check } from "lucide-react";
import { api } from "@kernel/lib/api";
import type { StudioModule } from "@kernel/modules/types";
import { Button, Code, ErrorNote, Input, Loading, useToast } from "@kernel/ds";

const MID = "ux-themes";

interface PresetInfo { id: string; label: string; description: string; swatch: { light: string[]; dark: string[] } }
interface Theme { preset: string; accent: string; light: Record<string, string>; dark: Record<string, string>; presets: PresetInfo[]; accents: string[]; css: string }

function useThemeData() {
  // Keyed on the module's settings, so a change from the generic settings form applies at once.
  const settings = useQuery({ queryKey: ["module-settings"], queryFn: api.moduleSettings, staleTime: 15000 });
  const key = JSON.stringify(settings.data?.values?.[MID] ?? null);
  return useQuery({ queryKey: [MID, "theme", key], queryFn: () => api.module<Theme>(MID, "/theme"), refetchInterval: 20000, placeholderData: (prev) => prev });
}

/** Puts the theme's stylesheet in the page: light tokens on :root, dark ones on [data-theme=dark]. */
function ThemeApplier() {
  const t = useThemeData();
  useEffect(() => {
    if (!t.data?.css) return;
    let el = document.getElementById("ux-themes-style") as HTMLStyleElement | null;
    if (!el) {
      el = document.createElement("style");
      el.id = "ux-themes-style";
      document.head.appendChild(el);
    }
    el.textContent = t.data.css;
    document.documentElement.dataset.palette = t.data.preset;
  }, [t.data?.css, t.data?.preset]);
  useEffect(() => () => { document.getElementById("ux-themes-style")?.remove(); }, []);
  return null;
}

// ---------------------------------------------------------------------------
// Appearance (Factory → Modules → Themes)
// ---------------------------------------------------------------------------

function Appearance() {
  const t = useThemeData();
  const qc = useQueryClient();
  const toast = useToast();
  const [accent, setAccent] = useState("");
  useEffect(() => { setAccent(t.data?.accent ?? ""); }, [t.data?.accent]);
  const save = useMutation({
    mutationFn: (values: Record<string, unknown>) => api.saveModuleSettings(MID, values),
    onSuccess: (_r, values) => {
      toast("preset" in values ? "Theme applied" : (values.accent ? "Accent applied" : "Accent reset to the theme's own"), "pass");
      qc.invalidateQueries({ queryKey: [MID, "theme"] });
      qc.invalidateQueries({ queryKey: ["module-settings"] });
    },
    onError: (e) => toast(`Not saved: ${(e as Error).message}`, "fail"),
  });
  if (t.isError) return <ErrorNote error={t.error} retry={() => t.refetch()} />;
  if (!t.data) return <Loading rows={2} />;
  const d = t.data;
  const validAccent = !accent || CSS.supports("color", accent);
  return (
    <div className="max-w-[880px]">
      <p className="mb-4 max-w-[70ch] text-[13px] text-ink-2">
        The theme applies to everyone who opens this factory. Each one has a light and a dark variant; light or dark is
        chosen per browser with the switch at the bottom of the sidebar. Agents can change it too with <Code>factory theme set &lt;theme&gt;</Code>.
      </p>
      <div role="radiogroup" aria-label="Theme" className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {d.presets.map((p) => {
          const on = p.id === d.preset;
          return (
            <button key={p.id} role="radio" aria-checked={on} disabled={save.isPending} onClick={() => !on && save.mutate({ preset: p.id })}
              className={clsx("flex flex-col justify-start rounded-[var(--radius-md)] border bg-surface p-3 text-left transition-colors",
                on ? "border-brand ring-2 ring-brand/20" : "border-rule hover:border-rule-strong")}>
              <div className="flex w-full gap-2">
                <Mini colours={p.swatch.light} accent={d.accent} />
                <Mini colours={p.swatch.dark} accent={d.accent} dark />
              </div>
              <div className="mt-2.5 flex items-center gap-1.5">
                <span className="text-[13.5px] font-medium text-ink">{p.label}</span>
                {on && <Check size={14} className="text-brand-ink" aria-label="Current theme" />}
              </div>
              <div className="mt-0.5 text-[12.5px] leading-snug text-ink-2">{p.description}</div>
            </button>
          );
        })}
      </div>

      <h3 className="mb-1 mt-7 text-[14px] font-[650] text-ink">Accent colour</h3>
      <p className="mb-3 text-[13px] text-ink-2">Replaces the theme's brand colour (buttons, links, selection) in light and in dark.</p>
      <div className="flex flex-wrap items-center gap-2">
        <button onClick={() => save.mutate({ accent: "" })} aria-pressed={!d.accent}
          className={clsx("h-8 rounded-full border px-3 text-[12.5px]", !d.accent ? "border-brand bg-brand-soft font-medium text-brand-ink" : "border-rule text-ink-2 hover:border-rule-strong")}>
          Theme's own
        </button>
        {d.accents.map((c) => (
          <button key={c} onClick={() => save.mutate({ accent: c })} aria-label={`Accent ${c}`} title={c} aria-pressed={d.accent.toLowerCase() === c}
            className={clsx("flex h-8 w-8 items-center justify-center rounded-full border-2", d.accent.toLowerCase() === c ? "border-ink" : "border-transparent")}>
            <span className="h-6 w-6 rounded-full" style={{ background: c }} />
          </button>
        ))}
        <form className="ml-1 flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (validAccent) save.mutate({ accent: accent.trim() }); }}>
          <input type="color" aria-label="Pick a colour" value={/^#[0-9a-f]{6}$/i.test(accent) ? accent : "#1f6f6a"} onChange={(e) => setAccent(e.target.value)}
            className="h-8 w-9 cursor-pointer rounded-[var(--radius-sm)] border border-rule-strong bg-surface p-0.5" />
          <Input value={accent} onChange={(e) => setAccent(e.target.value)} placeholder="#7c3aed" aria-label="Accent colour" mono className="h-8 w-[120px]!" />
          <Button size="sm" type="submit" disabled={!validAccent || accent.trim() === d.accent} busy={save.isPending}>Use colour</Button>
        </form>
      </div>
      {!validAccent && <div className="mt-1.5 text-[12.5px] text-fail">That is not a colour the browser understands; try a hex value like #7c3aed.</div>}
    </div>
  );
}

/** A tiny window in the theme's colours: page, a card with two lines of text and a button. */
function Mini({ colours, accent, dark }: { colours: string[]; accent: string; dark?: boolean }) {
  const [page, surface, ink, brand] = colours;
  const b = accent ? (dark ? `color-mix(in srgb, ${accent} 78%, white)` : accent) : brand;
  return (
    <div className="h-[58px] flex-1 overflow-hidden rounded-[6px] border border-rule p-1.5" style={{ background: page }} aria-hidden>
      <div className="h-full rounded-[4px] p-1.5" style={{ background: surface }}>
        <div className="h-1.5 w-3/4 rounded-full" style={{ background: ink, opacity: 0.85 }} />
        <div className="mt-1 h-1.5 w-1/2 rounded-full" style={{ background: ink, opacity: 0.4 }} />
        <div className="mt-1.5 h-2.5 w-8 rounded-[3px]" style={{ background: b }} />
      </div>
    </div>
  );
}

const mod: StudioModule = {
  id: MID,
  shell: [ThemeApplier],
  factorySections: [{ id: "appearance", title: "Appearance", component: Appearance }],
};
export default mod;
