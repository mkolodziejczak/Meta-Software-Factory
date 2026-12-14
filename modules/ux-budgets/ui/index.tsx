// Budgets: the Budgets page (Insight), a Budget tab on every run, and a compact card on Home when
// any limit is set. Same data as /api/m/ux-budgets/* and `factory budgets`.

import { Gauge } from "lucide-react";
import type { StudioModule } from "@kernel/modules/types";
import BudgetsPage from "./BudgetsPage";
import { BudgetHomeCard, BudgetTab } from "./RunBudget";
import { MID } from "./data";

const mod: StudioModule = {
  id: MID,
  routes: [{ path: "/budgets", component: BudgetsPage }],
  nav: [{ to: "/budgets", label: "Budgets", icon: <Gauge size={17} />, group: "insight", order: 12.5 }],
  runTabs: [{ id: "budget", label: "Budget", component: BudgetTab }],
  homeCards: [{ id: "budget", component: BudgetHomeCard }],
};
export default mod;
