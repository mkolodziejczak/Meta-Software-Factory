/**
 * The studio's module seams. A module's UI lives in `src/modules/<id>/index.ts(x)` and exports a
 * `StudioModule` as default; the metafactory writes `src/modules.generated.ts` importing every
 * module the factory has, and builds the studio. Kernel code never imports a module directly.
 */
import type { ComponentType, ReactNode } from "react";

export interface ModuleRoute {
  path: string;
  component: ComponentType;
}

export interface ModuleNavItem {
  to: string;
  label: string;
  icon?: ReactNode;
  /** "main" (default) sits with Teams/Runs; "bottom" next to Settings. */
  section?: "main" | "bottom";
  /** Lower comes first; kernel items are 10, 20, 30… */
  order?: number;
}

export interface RunTab {
  id: string;
  label: string;
  component: ComponentType<{ runId: string; run: any; events: any[] }>;
}

export interface StudioModule {
  id: string;
  routes?: ModuleRoute[];
  nav?: ModuleNavItem[];
  /** Extra tabs on a run's page. */
  runTabs?: RunTab[];
  /** Panels under a run's overview. */
  runPanels?: ComponentType<{ runId: string; run: any; events: any[] }>[];
  /** Sections at the top of Settings (a module's own settings form is rendered automatically). */
  settingsSections?: ComponentType[];
  /** Widgets on the Runs page, above the list. */
  homeWidgets?: ComponentType[];
  /** Always mounted, render-less or overlays: hotkeys, theme appliers, command palettes. */
  shell?: ComponentType[];
}
