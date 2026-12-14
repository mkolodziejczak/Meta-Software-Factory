import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@kernel/lib/api";
import type { StudioModule } from "@kernel/modules/types";

interface Theme { preset: string; colours: Record<string, string> }

/** Applies the theme's colours to the studio's CSS variables; refreshes when settings change. */
function ThemeApplier() {
  const q = useQuery({ queryKey: ["module-settings"], queryFn: api.moduleSettings });
  const t = useQuery({ queryKey: ["ux-themes", q.data?.values?.["ux-themes"]], queryFn: () => api.module<Theme>("ux-themes", "/theme"), refetchInterval: 15000 });
  useEffect(() => {
    const root = document.documentElement;
    const applied: string[] = [];
    for (const [k, v] of Object.entries(t.data?.colours ?? {})) {
      root.style.setProperty(`--color-${k}`, v);
      applied.push(`--color-${k}`);
    }
    root.dataset.theme = t.data?.preset ?? "dark";
    return () => applied.forEach((k) => root.style.removeProperty(k));
  }, [t.data]);
  return null;
}

const mod: StudioModule = { id: "ux-themes", shell: [ThemeApplier] };
export default mod;
