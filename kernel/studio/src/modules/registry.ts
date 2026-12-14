import { useQuery } from "@tanstack/react-query";
import { MODULES } from "../modules.generated";
import { api } from "../lib/api";
import type { StudioModule } from "./types";

export const modules: StudioModule[] = MODULES;

export function collect<K extends keyof StudioModule>(key: K): NonNullable<StudioModule[K]> extends (infer T)[] ? T[] : never {
  return modules.flatMap((m) => ((m[key] as unknown as any[]) ?? [])) as any;
}

/** Kernel features this factory has switched on (all of them when the server does not say). */
export function useFeatures(): (feature: string) => boolean {
  const sys = useQuery({ queryKey: ["system"], queryFn: api.system, refetchInterval: 10000 });
  const features = sys.data?.factory?.features;
  return (f: string) => (features ? features.includes(f) : true);
}
