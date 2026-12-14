// The frame both apps share: a quiet sidebar (identity, grouped navigation, live status, theme)
// and the page. Which entries appear depends on the app kind and the factory's features/modules.

import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { Activity, BarChart3, CalendarClock, FolderGit2, Home, Inbox, ListChecks, ListTodo, MessageSquare, Moon, Settings2, ShieldCheck, Sun, Wallet } from "lucide-react";
import { api } from "../lib/api";
import { collect, useFeatures, useSystem } from "../modules/registry";
import type { ModuleNavItem, NavGroup } from "../modules/types";

export interface NavEntry {
  to: string;
  label: string;
  icon: ReactNode;
  group: NavGroup;
  order: number;
  badge?: number;
  end?: boolean;
}

const I = 17;

/** The factory app's own entries (the metafactory reuses the team-related ones). */
export function useNav(kind: string): NavEntry[] {
  const has = useFeatures();
  const inbox = useQuery({ queryKey: ["inbox-counts"], queryFn: async () => (await api.inbox("open")).needs_you, refetchInterval: 10000 });
  const meta = kind === "metafactory";
  const entries: NavEntry[] = [
    ...(meta ? [] : [{ to: "/", label: "Home", icon: <Home size={I} />, group: "work" as NavGroup, order: 1, end: true }]),
    { to: "/work", label: meta ? "Team work" : "Work", icon: <ListChecks size={I} />, group: "work", order: 2 },
    { to: "/inbox", label: "Inbox", icon: <Inbox size={I} />, group: "work", order: 3, badge: inbox.data || undefined },
    ...(has("chat") ? [{ to: "/ask", label: meta ? "Ask the team" : "Ask the team", icon: <MessageSquare size={I} />, group: "work" as NavGroup, order: 4 }] : []),
    ...(has("backlog") ? [{ to: "/backlog", label: "Backlog", icon: <ListTodo size={I} />, group: "work" as NavGroup, order: 5 }] : []),
    { to: "/activity", label: "Activity", icon: <Activity size={I} />, group: "insight", order: 10 },
    ...(meta ? [] : [{ to: "/quality", label: "Quality", icon: <ShieldCheck size={I} />, group: "insight" as NavGroup, order: 11 }]),
    { to: "/spend", label: "Spend", icon: <Wallet size={I} />, group: "insight", order: 12 },
    ...(has("schedules") ? [{ to: "/schedules", label: "Schedules", icon: <CalendarClock size={I} />, group: "insight" as NavGroup, order: 13 }] : []),
    ...(meta ? [] : [{ to: "/project", label: "Project", icon: <FolderGit2 size={I} />, group: "project" as NavGroup, order: 20 }]),
    { to: "/factory", label: meta ? "Configuration" : "Factory", icon: <Settings2 size={I} />, group: "project", order: 21 },
  ];
  const navItems = collect("nav") as ModuleNavItem[];
  const badges = useQuery({
    queryKey: ["nav-badges", navItems.map((n) => n.to).join("|")],
    queryFn: async () => Object.fromEntries(await Promise.all(navItems.filter((n) => n.badge).map(async (n) => [n.to, await n.badge!().catch(() => 0)] as const))),
    refetchInterval: 15000,
    enabled: navItems.some((n) => n.badge),
  });
  for (const n of navItems) {
    entries.push({ to: n.to, label: n.label, icon: n.icon ?? <BarChart3 size={I} />, group: n.group ?? "work", order: n.order ?? 50, badge: badges.data?.[n.to] || undefined });
  }
  return entries.sort((a, b) => a.order - b.order);
}

const GROUP_TITLES: Record<NavGroup, string | null> = { app: null, work: null, insight: "Insight", project: "This factory", bottom: null };

export function useTheme(): [string, (t: string) => void] {
  const [theme, setTheme] = useState<string>(() => localStorage.getItem("factory-theme") || "light");
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("factory-theme", theme);
  }, [theme]);
  return [theme, setTheme];
}

export function AppShell({ kind, children }: { kind: string; children: ReactNode }) {
  const sys = useSystem();
  const nav = useNav(kind);
  const [theme, setTheme] = useTheme();
  const loc = useLocation();
  const f = sys.data?.factory;
  const active = sys.data?.scheduler.active.length ?? 0;
  const queued = sys.data?.scheduler.queued.length ?? 0;
  const groups: NavGroup[] = kind === "metafactory" ? ["app", "work", "insight", "project"] : ["app", "work", "insight", "project"];
  useEffect(() => { document.title = f?.name ? `${f.name}` : "Software factory"; }, [f?.name]);
  return (
    <div className="flex h-full">
      <aside className="flex w-[232px] shrink-0 flex-col border-r border-rule bg-surface">
        <div className="px-5 pb-4 pt-5">
          <div className="flex items-center gap-2.5">
            <FactoryMark kind={kind} />
            <div className="min-w-0">
              <div className="truncate text-[14.5px] font-[650] leading-tight text-ink" title={f?.description || f?.name}>{f?.name ?? "Factory"}</div>
              <div className="truncate text-[12px] text-ink-3">{kind === "metafactory" ? "Metafactory" : workspaceLine(f?.workspaces)}</div>
            </div>
          </div>
        </div>
        <nav className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-3 pb-4" aria-label="Main">
          {groups.map((g) => {
            const items = nav.filter((n) => n.group === g);
            if (!items.length) return null;
            return (
              <div key={g}>
                {GROUP_TITLES[g] && <div className="mb-1 px-2.5 text-[12px] text-ink-3">{GROUP_TITLES[g]}</div>}
                <div className="flex flex-col gap-px">
                  {items.map((n) => <NavItem key={n.to} entry={n} />)}
                </div>
              </div>
            );
          })}
        </nav>
        <div className="border-t border-rule px-4 py-3">
          <div className="flex items-center gap-2 text-[12px] text-ink-2" title={`${active} working, ${queued} queued, up to ${sys.data?.scheduler.max_concurrent ?? "–"} at once`}>
            <span className={clsx("h-2 w-2 rounded-full", active ? "live-dot bg-run" : sys.isError ? "bg-fail" : "bg-rule-strong")} />
            <span className="flex-1">{sys.isError ? "Engine offline" : active ? `${active} working${queued ? `, ${queued} queued` : ""}` : "Idle"}</span>
            <button className="rounded p-1 text-ink-3 hover:bg-hover hover:text-ink" aria-label={theme === "dark" ? "Use light theme" : "Use dark theme"} title={theme === "dark" ? "Light theme" : "Dark theme"}
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
              {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
            </button>
          </div>
        </div>
      </aside>
      <main className="min-h-0 min-w-0 flex-1 overflow-y-auto" key={loc.pathname.split("/")[1]}>
        {children}
      </main>
    </div>
  );
}

function workspaceLine(ws?: { id: string }[]): string {
  if (!ws?.length) return "Software factory";
  return ws.length === 1 ? ws[0].id : `${ws.length} repositories`;
}

function NavItem({ entry }: { entry: NavEntry }) {
  return (
    <NavLink to={entry.to} end={entry.end}
      className={({ isActive }) => clsx("flex h-9 items-center gap-2.5 rounded-[var(--radius-sm)] px-2.5 text-[13.5px] transition-colors",
        isActive ? "bg-brand-soft font-medium text-brand-ink" : "text-ink-2 hover:bg-hover hover:text-ink")}>
      <span className="shrink-0">{entry.icon}</span>
      <span className="min-w-0 flex-1 truncate">{entry.label}</span>
      {entry.badge ? <span className="rounded-full bg-wait px-1.5 text-[11px] font-medium text-white">{entry.badge}</span> : null}
    </NavLink>
  );
}

/** The factory's mark: a short line of stations, the app's motif in miniature. */
export function FactoryMark({ kind }: { kind: string }) {
  return (
    <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[9px] bg-brand text-on-brand" aria-hidden>
      <svg width="20" height="12" viewBox="0 0 20 12">
        <line x1="2" y1="6" x2="18" y2="6" stroke="currentColor" strokeOpacity="0.55" strokeWidth="1.6" />
        <circle cx="3.5" cy="6" r="2.4" fill="currentColor" />
        <rect x="8" y="3.5" width="5" height="5" transform="rotate(45 10.5 6)" fill="currentColor" />
        {kind === "metafactory" ? <circle cx="16.5" cy="6" r="2.6" fill="none" stroke="currentColor" strokeWidth="1.6" /> : <circle cx="16.5" cy="6" r="2.4" fill="currentColor" />}
      </svg>
    </span>
  );
}
