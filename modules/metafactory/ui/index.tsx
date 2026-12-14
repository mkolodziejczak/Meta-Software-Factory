import { Boxes, Cpu, Factory, Library } from "lucide-react";
import type { StudioModule } from "@kernel/modules/types";
import Wizard from "./Wizard";
import { CatalogPage, ModulePage } from "./Catalog";
import { FactoriesPage } from "./Factories";
import { KernelPage } from "./Kernel";

const mod: StudioModule = {
  id: "metafactory",
  routes: [
    { path: "/meta/new", component: Wizard },
    { path: "/meta/catalog", component: CatalogPage },
    { path: "/meta/catalog/:id", component: ModulePage },
    { path: "/meta/factories", component: FactoriesPage },
    { path: "/meta/kernel", component: KernelPage },
  ],
  nav: [
    { to: "/meta/new", label: "New factory", icon: <Factory size={15} />, order: 1 },
    { to: "/meta/factories", label: "Factories", icon: <Boxes size={15} />, order: 2 },
    { to: "/meta/catalog", label: "Catalog", icon: <Library size={15} />, order: 3 },
    { to: "/meta/kernel", label: "Kernel", icon: <Cpu size={15} />, section: "bottom" },
  ],
};
export default mod;
