import { Suspense } from "react";
import BrandLoader from "../brand-loader";
import DashboardWorkspace from "./dashboard-workspace";

export default function DashboardPage() {
  return <Suspense fallback={<BrandLoader label="Ouverture du tableau de bord…"/>}><DashboardWorkspace/></Suspense>;
}
