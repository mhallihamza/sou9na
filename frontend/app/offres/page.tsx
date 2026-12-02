"use client";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import DashboardWorkspace from "@/app/dashboard/dashboard-workspace";
import BrandLoader from "@/app/brand-loader";
import OfferDetail from "./offer-detail";

function OffersRoute() {
  const reference = useSearchParams().get("reference")?.trim();
  return reference ? <OfferDetail key={reference} reference={reference}/> : <DashboardWorkspace catalog/>;
}

export default function OffersPage() {
  return <Suspense fallback={<BrandLoader label="Ouverture de l’espace…"/>}><OffersRoute/></Suspense>;
}
