"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { preparation } from "@/lib/preparation";
import type { Lang, Opportunity } from "@/lib/types";

export function preparationHref(offer: Opportunity, section?: string) {
  const query = new URLSearchParams({ reference: offer.id });
  if (offer.multi_lot && offer.best_lot != null) query.set("lot", String(offer.best_lot));
  if (section) query.set("section", section);
  return "/preparation?" + query;
}

export default function PreparationLink({ lang, offer, className = "review-primary" }: {
  lang: Lang;
  offer: Opportunity;
  className?: string;
}) {
  const [available, setAvailable] = useState<boolean | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    void preparation<{ enabled: boolean }>("/capabilities").then(result => {
      if (active) setAvailable(result.enabled);
    }).catch(() => {
      if (active) { setFailed(true); setAvailable(false); }
    });
    return () => { active = false; };
  }, []);
  const ar = lang === "ar";
  const label = ar ? "تحضير العرض" : "Préparer l’offre";
  if (available === false) return <span className="text-xs" role="status">
    {failed ? (ar ? "تعذّر تحميل مساعد التحضير" : "Assistant temporairement indisponible")
      : (ar ? "التحضير غير متاح لهذا الحساب" : "Préparation indisponible pour ce compte")}
  </span>;
  // The preparation screen verifies access again. The navigation target is available while capabilities load.
  return <Link className={className} href={preparationHref(offer)}>{label}</Link>;
}
