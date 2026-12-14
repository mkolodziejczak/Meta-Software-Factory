import { NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import ErrorBoundary from "./components/ErrorBoundary";
import { useQuery } from "@tanstack/react-query";
import { Activity, BookmarkCheck, Boxes, Inbox as InboxIcon, ListOrdered, ListTodo, MessageSquare, Radio, Settings as SettingsIcon, Sparkles, Users, Workflow } from "lucide-react";
import clsx from "clsx";
import { api } from "./lib/api";
import TeamsPage from "./pages/Teams";
import TeamEditor from "./pages/TeamEditor";
import ProcessesPage from "./pages/Processes";
import ProcessEditor from "./pages/ProcessEditor";
import LaunchPage from "./pages/Launch";
import InboxPage from "./pages/Inbox";
import BacklogPage from "./pages/Backlog";
import RunsPage from "./pages/Runs";
import RunMonitor from "./pages/RunMonitor";
import ChatPage from "./pages/Chat";
import RecipesPage from "./pages/Recipes";
import SettingsPage from "./pages/Settings";
import { PipelineLaunchPage, PipelinesPage } from "./pages/Pipelines";
import { collect, useFeatures } from "./modules/registry";

export default function App() {
  const sys = useQuery({ queryKey: ["system"], queryFn: api.system, refetchInterval: 10000 });
  const nav = useNavigate();
  const location = useLocation();
  const active = sys.data?.scheduler.active.length ?? 0;
  const needsYou = sys.data?.inbox?.needs_you ?? 0;
  const unread = sys.data?.inbox?.unread ?? 0;
  const queued = sys.data?.scheduler.queued.length ?? 0;
  const has = useFeatures();
  const name = sys.data?.factory?.name ?? "Factory";
  const navItems = collect("nav");
  const mainNav = navItems.filter((n) => (n.section ?? "main") === "main").sort((a, b) => (a.order ?? 100) - (b.order ?? 100));
  const bottomNav = navItems.filter((n) => n.section === "bottom");
  const shell = collect("shell");
  const routes = collect("routes");
  return (
    <div className="flex h-full">
      <aside className="flex w-[220px] shrink-0 flex-col border-r border-line bg-panel">
        <div className="flex h-12 items-center gap-2 px-4 text-[13px] font-semibold tracking-tight">
          <Boxes size={16} className="text-accent" /> <span className="truncate" title={sys.data?.factory?.description || name}>{name}</span>
        </div>
        <div className="px-3 pb-3">
          <button className="btn btn-primary w-full justify-center py-2 text-[13px]" onClick={() => nav("/launch?start=1")}>
            <Sparkles size={14} /> Give it work
          </button>
          <div className="mt-1 px-1 text-[10.5px] text-ink-3">Describe the work; the lead organises it.</div>
        </div>
        <nav className="flex flex-col gap-0.5 px-2">
          {mainNav.filter((n) => (n.order ?? 100) < 10).map((n) => <Item key={n.to} to={n.to} icon={n.icon ?? <Boxes size={15} />} label={n.label} />)}
          <Item to="/" icon={<Users size={15} />} label="Teams" exact />
          <Item to="/processes" icon={<ListOrdered size={15} />} label="Processes" />
          <Item to="/pipelines" icon={<Workflow size={15} />} label="Pipelines" />
          {has("chat") && <Item to="/chat" icon={<MessageSquare size={15} />} label="Threads" />}
          {has("recipes") && <Item to="/recipes" icon={<BookmarkCheck size={15} />} label="Recipes" />}
          <Item to="/runs" icon={<Activity size={15} />} label="Runs" badge={active ? String(active) : undefined} />
          {has("backlog") && <Item to="/backlog" icon={<ListTodo size={15} />} label="Backlog" />}
          <Item to="/inbox" icon={<InboxIcon size={15} />} label="Inbox" badge={needsYou ? String(needsYou) : unread ? String(unread) : undefined} />
          {mainNav.filter((n) => (n.order ?? 100) >= 10).map((n) => <Item key={n.to} to={n.to} icon={n.icon ?? <Boxes size={15} />} label={n.label} />)}
        </nav>
        <nav className="mt-auto px-2 pb-1">
          {bottomNav.map((n) => <Item key={n.to} to={n.to} icon={n.icon ?? <Boxes size={15} />} label={n.label} />)}
          <Item to="/settings" icon={<SettingsIcon size={15} />} label="Settings" />
        </nav>
        <div className="space-y-1 border-t border-line px-4 py-3 text-[11px] text-ink-3">
          <div className="flex items-center gap-1.5"><Radio size={11} className={clsx(active ? "text-run" : "text-ink-3")} /> {active} active · {queued} queued · cap {sys.data?.scheduler.max_concurrent ?? "–"}</div>
          {sys.data?.api_key_present && <div className="text-warn">API key in environment</div>}
          <div className="mono truncate">{sys.data?.claude_version ?? (sys.isError ? "server offline" : "…")}</div>
        </div>
      </aside>
      <main className="min-h-0 min-w-0 flex-1">
        <ErrorBoundary resetKey={location.pathname}>
        <Routes>
          <Route path="/" element={<TeamsPage />} />
          <Route path="/agents" element={<TeamsPage tab="agents" />} />
          <Route path="/teams/:id" element={<TeamEditor />} />
          <Route path="/processes" element={<ProcessesPage />} />
          <Route path="/processes/:id" element={<ProcessEditor />} />
          <Route path="/launch" element={<LaunchPage />} />
          <Route path="/chat" element={<ChatPage />} />
          <Route path="/recipes" element={<RecipesPage />} />
          <Route path="/inbox" element={<InboxPage />} />
          <Route path="/backlog" element={<BacklogPage />} />
          <Route path="/runs" element={<RunsPage />} />
          <Route path="/runs/:id" element={<RunMonitor />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/pipelines" element={<PipelinesPage />} />
          <Route path="/pipelines/:id" element={<PipelineLaunchPage />} />
          {routes.map((r) => <Route key={r.path} path={r.path} element={<r.component />} />)}
        </Routes>
        </ErrorBoundary>
      </main>
      {shell.map((C, i) => <C key={i} />)}
    </div>
  );
}

function Item({ to, icon, label, exact, badge }: { to: string; icon: React.ReactNode; label: string; exact?: boolean; badge?: string }) {
  return (
    <NavLink to={to} end={exact} className={({ isActive }) => clsx("flex items-center gap-2.5 rounded px-3 py-2 text-[13px]", isActive ? "bg-panel-2 text-ink" : "text-ink-2 hover:bg-panel-2/60 hover:text-ink")}>
      {icon} {label}
      {badge && <span className="ml-auto rounded-full bg-run/20 px-1.5 text-[10.5px] text-run">{badge}</span>}
    </NavLink>
  );
}
