import { useQuery } from "@tanstack/react-query";
import { MODULES } from "../modules.generated";
import { api } from "../lib/api";
import type { StudioModule } from "./types";

export const modules: StudioModule[] = MODULES;

/** Every module's contributions to one seam, in module order. */
export function collect<K extends keyof StudioModule>(key: K): NonNullable<StudioModule[K]> extends (infer T)[] ? T[] : never {
  return modules.flatMap((m) => ((m[key] as unknown as any[]) ?? [])) as any;
}

export function useSystem() {
  return useQuery({ queryKey: ["system"], queryFn: api.system, refetchInterval: 8000 });
}

/** Kernel features this factory has switched on (all of them while the server has not said). */
export function useFeatures(): (feature: string) => boolean {
  const sys = useSystem();
  const features = sys.data?.factory?.features;
  return (f: string) => (features ? features.includes(f) : true);
}
