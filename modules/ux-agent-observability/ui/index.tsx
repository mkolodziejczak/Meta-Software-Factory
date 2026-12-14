// Agent observability: the Agents page (Insight), a Timeline tab on every run, and the Live
// sessions panel beside a running run. Same data as /api/m/ux-agent-observability/* and
// `factory agents-stats`.

import { Bot } from "lucide-react";
import type { StudioModule } from "@kernel/modules/types";
import AgentsPage from "./AgentsPage";
import { LiveSessionsPanel, TimelineTab } from "./Timeline";
import { MID } from "./data";

const mod: StudioModule = {
  id: MID,
  routes: [{ path: "/agents", component: AgentsPage }],
  nav: [{ to: "/agents", label: "Agents", icon: <Bot size={17} />, group: "insight", order: 11.5 }],
  runTabs: [{ id: "timeline", label: "Timeline", component: TimelineTab }],
  runPanels: [LiveSessionsPanel],
};
export default mod;
