/**
 * The studio's module seams. A module's UI lives in `src/modules/<id>/index.ts(x)` and default-
 * exports a `StudioModule`; the metafactory writes `src/modules.generated.ts` importing every module
 * the factory has. Kernel code never imports a module directly.
 */
import type { ComponentType, ReactNode } from "react";
import type { RunView } from "../lib/v";

export interface ModuleRoute {
  path: string;
  component: ComponentType;
}

/** Where a navigation entry sits in the sidebar. */
export type NavGroup = "app" | "work" | "insight" | "project" | "bottom";

export interface ModuleNavItem {
  to: string;
  label: string;
  icon?: ReactNode;
  /** "app": the app's own top section (the metafactory's pages); default "work". */
  group?: NavGroup;
  /** Lower comes first within the group. */
  order?: number;
  /** Badge count source (a query key + fetcher), optional. */
  badge?: () => Promise<number>;
}

export interface RunTab {
  id: string;
  label: string;
  component: ComponentType<{ runId: string; run: RunView }>;
  /** Show the tab only on runs this returns true for (e.g. runs of one workflow). Default: every run. */
  when?: (run: RunView) => boolean;
}

export interface Panel {
  id: string;
  title?: string;
  component: ComponentType;
  /** Home cards: how many of the two columns it spans. */
  span?: 1 | 2;
}

export interface StudioModule {
  id: string;
  routes?: ModuleRoute[];
  nav?: ModuleNavItem[];
  /** Cards on Home, after the factory's own sections. */
  homeCards?: Panel[];
  /** Extra tabs on a run's page. */
  runTabs?: RunTab[];
  /** Panels beside a run's overview. */
  runPanels?: ComponentType<{ runId: string; run: RunView }>[];
  /** Sections on the Project page (what the factory knows). */
  projectSections?: Panel[];
  /** Pages under Factory (configuration); a module's settings form is rendered automatically. */
  factorySections?: Panel[];
  /** Tabs on Work that list work from elsewhere (e.g. GitHub issues). */
  workSources?: Panel[];
  /** Always mounted, render-less or overlays: hotkeys, theme appliers. */
  shell?: ComponentType[];
}
