import { NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import ErrorBoundary from "./components/ErrorBoundary";
import { useQuery } from "@tanstack/react-query";
import { Activity, BookmarkCheck, Boxes, Inbox as InboxIcon, ListOrdered, ListTodo, MessageSquare, Radio, Settings as SettingsIcon, Sparkles, Users } from "lucide-react";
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

export default function App() {
  const sys = useQuery({ queryKey: ["system"], queryFn: api.system, refetchInterval: 10000 });
  const nav = useNavigate();
  const location = useLocation();
  const active = sys.data?.scheduler.active.length ?? 0;
  const needsYou = sys.data?.inbox?.needs_you ?? 0;
  const unread = sys.data?.inbox?.unread ?? 0;
  const queued = sys.data?.scheduler.queued.length ?? 0;
  return (
    <div className="flex h-full">
      <aside className="flex w-[220px] shrink-0 flex-col border-r border-line bg-panel">
        <div className="flex h-12 items-center gap-2 px-4 text-[13px] font-semibold tracking-tight">
          <Boxes size={16} className="text-accent" /> Swarm Studio
        </div>
        <div className="px-3 pb-3">
          <button className="btn btn-primary w-full justify-center py-2 text-[13px]" onClick={() => nav("/launch?start=1")}>
            <Sparkles size={14} /> Start a swarm
          </button>
          <div className="mt-1 px-1 text-[10.5px] text-ink-3">A lead, no fixed team or process — it figures it out.</div>
        </div>
        <nav className="flex flex-col gap-0.5 px-2">
          <Item to="/" icon={<Users size={15} />} label="Teams" exact />
          <Item to="/processes" icon={<ListOrdered size={15} />} label="Processes" />
          <Item to="/chat" icon={<MessageSquare size={15} />} label="Threads" />
          <Item to="/recipes" icon={<BookmarkCheck size={15} />} label="Recipes" />
          <Item to="/runs" icon={<Activity size={15} />} label="Runs" badge={active ? String(active) : undefined} />
          <Item to="/backlog" icon={<ListTodo size={15} />} label="Backlog" />
          <Item to="/inbox" icon={<InboxIcon size={15} />} label="Inbox" badge={needsYou ? String(needsYou) : unread ? String(unread) : undefined} />
        </nav>
        <nav className="mt-auto px-2 pb-1"><Item to="/settings" icon={<SettingsIcon size={15} />} label="Settings" /></nav>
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
        </Routes>
        </ErrorBoundary>
      </main>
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
