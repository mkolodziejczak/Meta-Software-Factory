// Two apps, one design system: the factory app (a project's factory) and the metafactory app
// (which designs and generates factories). The server's factory kind decides which one runs.

import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import ErrorBoundary from "./components/ErrorBoundary";
import { AppShell } from "./shell/AppShell";
import { collect, useSystem } from "./modules/registry";
import { ToastProvider, Loading, Page } from "./ds";
import Home from "./factory/Home";
import Work from "./factory/Work";
import NewWork from "./factory/NewWork";
import RunPage from "./factory/RunPage";
import Inbox from "./factory/Inbox";
import Ask from "./factory/Ask";
import Activity from "./factory/Activity";
import Quality from "./factory/Quality";
import Spend from "./factory/Spend";
import Schedules from "./factory/Schedules";
import Project from "./factory/Project";
import FactoryHome from "./factory/config/FactoryHome";
import Workflows from "./factory/config/Workflows";
import Roles from "./factory/config/Roles";
import Rules from "./factory/config/Rules";
import CodingAgents from "./factory/config/CodingAgents";
import Modules from "./factory/config/Modules";
import Privacy from "./factory/config/Privacy";
import Settings from "./factory/config/Settings";
import StandingAgents from "./factory/config/StandingAgents";
import Backlog from "./factory/Backlog";

export default function App() {
  const sys = useSystem();
  const loc = useLocation();
  const kind = sys.data?.factory?.kind ?? (sys.isError ? "factory" : null);
  const moduleRoutes = collect("routes");
  const appNav = collect("nav").filter((n) => n.group === "app").sort((a, b) => (a.order ?? 50) - (b.order ?? 50));
  if (!kind) return <div className="p-10"><Loading rows={3} /></div>;
  const metaHome = kind === "metafactory" && appNav[0]?.to;
  return (
    <ToastProvider>
      <AppShell kind={kind}>
        <ErrorBoundary resetKey={loc.pathname}>
          <Routes>
            <Route path="/" element={metaHome ? <Navigate to={metaHome} replace /> : <Home />} />
            <Route path="/work" element={<Work />} />
            <Route path="/work/new" element={<NewWork />} />
            <Route path="/work/:id" element={<RunPage />} />
            <Route path="/inbox" element={<Inbox />} />
            <Route path="/ask" element={<Ask />} />
            <Route path="/ask/:id" element={<Ask />} />
            <Route path="/activity" element={<Activity />} />
            <Route path="/quality" element={<Quality />} />
            <Route path="/spend" element={<Spend />} />
            <Route path="/schedules" element={<Schedules />} />
            <Route path="/project" element={<Project />} />
            <Route path="/project/:doc" element={<Project />} />
            <Route path="/factory" element={<FactoryHome />} />
            <Route path="/factory/workflows" element={<Workflows />} />
            <Route path="/factory/workflows/:id" element={<Workflows />} />
            <Route path="/factory/roles" element={<Roles />} />
            <Route path="/factory/roles/:id" element={<Roles />} />
            <Route path="/factory/rules" element={<Rules />} />
            <Route path="/factory/rules/:name" element={<Rules />} />
            <Route path="/factory/agents" element={<CodingAgents />} />
            <Route path="/factory/modules" element={<Modules />} />
            <Route path="/factory/modules/:id" element={<Modules />} />
            <Route path="/factory/privacy" element={<Privacy />} />
            <Route path="/factory/settings" element={<Settings />} />
            <Route path="/factory/standing-agents" element={<StandingAgents />} />
            <Route path="/factory/standing-agents/:id" element={<StandingAgents />} />
            <Route path="/backlog" element={<Backlog />} />
            {moduleRoutes.map((r) => <Route key={r.path} path={r.path} element={<r.component />} />)}
            <Route path="*" element={<Page><h1 className="text-[20px] font-[650]">This page does not exist</h1><p className="mt-2 text-ink-2">Pick a section on the left.</p></Page>} />
          </Routes>
        </ErrorBoundary>
      </AppShell>
      {collect("shell").map((S, i) => <S key={i} />)}
    </ToastProvider>
  );
}
