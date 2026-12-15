import { Boxes, Cpu, GitMerge, Layers, Library, Plus } from "lucide-react";
import type { StudioModule } from "@kernel/modules/types";
import Portfolio from "./Portfolio";
import FactoryPage from "./FactoryPage";
import ChangeModules from "./ChangeModules";
import NewFactory from "./NewFactory";
import { CatalogPage, ModulePage } from "./Catalog";
import Presets from "./Presets";
import Harvests from "./Harvests";
import Kernel from "./Kernel";

const I = 17;

const mod: StudioModule = {
  id: "metafactory",
  routes: [
    { path: "/meta", component: Portfolio },
    { path: "/meta/factories", component: Portfolio },
    { path: "/meta/factories/:id", component: FactoryPage },
    { path: "/meta/factories/:id/change", component: ChangeModules },
    { path: "/meta/new", component: NewFactory },
    { path: "/meta/catalog", component: CatalogPage },
    { path: "/meta/catalog/:id", component: ModulePage },
    { path: "/meta/presets", component: Presets },
    { path: "/meta/harvest", component: Harvests },
    { path: "/meta/kernel", component: Kernel },
  ],
  nav: [
    { to: "/meta/factories", label: "Factories", icon: <Boxes size={I} />, group: "app", order: 1 },
    { to: "/meta/new", label: "New factory", icon: <Plus size={I} />, group: "app", order: 2 },
    { to: "/meta/catalog", label: "Catalog", icon: <Library size={I} />, group: "app", order: 3 },
    { to: "/meta/presets", label: "Presets", icon: <Layers size={I} />, group: "app", order: 4 },
    { to: "/meta/harvest", label: "Harvest", icon: <GitMerge size={I} />, group: "app", order: 5 },
    { to: "/meta/kernel", label: "Kernel", icon: <Cpu size={I} />, group: "app", order: 6 },
  ],
};
export default mod;
