"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import DecisionBrief from "./decision-brief";
import OpportunityLots from "./opportunity-lots";
import ReviewPlan from "./review-plan";
import OfferOverview from "./offer-overview";
import styles from "./tender-workspace.module.css";
import PreparationLink from "./preparation-link";
import { api } from "@/lib/api";
import { formatRegion, opportunityHref } from "@/lib/tender-presentation";
import { followingLabels } from "@/lib/tender-i18n";
import type { Lang, Opportunity, OpportunityDetail } from "@/lib/types";

export default function OpportunityReview({ offer, lang, onClose, onSave, saving }: {
  offer: Opportunity; lang: Lang; onClose: () => void; onSave: () => void; saving: boolean;
}) {
  const node = useRef<HTMLDialogElement>(null);
  const [detail,setDetail] = useState<OpportunityDetail | null>(null);
  const [error,setError] = useState(false);
  const [attempt,setAttempt] = useState(0);
  const [view,setView] = useState<"summary" | "plan" | "score">("summary");
  useEffect(() => {
    const dialog = node.current!;
    const overflow = document.body.style.overflow;
    const trigger = document.activeElement as HTMLElement | null;
    dialog.showModal();
    document.body.style.overflow = "hidden";
    return () => { dialog.close(); document.body.style.overflow = overflow; trigger?.focus(); };
  }, []);
  useEffect(() => {
    let current = true;
    setError(false);
    api.opportunityDetail(offer.id).then(value => { if(current) setDetail(value); }).catch(() => { if(current) setError(true); });
    return () => { current = false; };
  }, [offer.id,attempt]);
  const ar = lang === "ar";
  const o = detail?.opportunity ?? offer;
  const factors = [["secteur", ar ? "القطاع" : "Secteur",25],["region",ar ? "الجهة" : "Région",15],
    ["size",ar ? "الميزانية المستهدفة" : "Budget cible",20],["caution",ar ? "الضمان" : "Caution",10],
    ["delai",ar ? "التنفيذ" : "Exécution",10],["keywords",ar ? "التأهيلات" : "Qualifications",15],["history",ar ? "السجل" : "Historique",5]] as const;
  const views = [
    ["summary", ar ? "القرار والملخص" : "Décision et résumé"],
    ["plan", ar ? "المخاطر وخطوات التحضير" : "Risques et préparation"],
    ["score", o.multi_lot ? (ar ? "مقارنة الحصص" : "Comparer les lots") : (ar ? "تفاصيل المطابقة" : "Détail du Match")],
  ] as const;
  return <dialog ref={node} className={`review-drawer ${styles.dialog}`} aria-labelledby="review-title" lang={lang} dir={ar?"rtl":"ltr"} onCancel={onClose}
    onClick={event => { if (event.target === node.current) { const rect = node.current.getBoundingClientRect(); if(event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) onClose(); } }}>
    <div className="review-drawer-shell">
      <header className={styles.dialogTop}>
        <span>{ar ? "تحليل الفرصة" : "Analyse de l’opportunité"}</span>
        <div>
          <Link className="review-secondary" href={opportunityHref(o.id)}>{ar ? "فتح الملف الكامل" : "Voir le dossier complet"}</Link>
          <button type="button" className={styles.close} onClick={onClose} aria-label={ar ? "إغلاق" : "Fermer"} autoFocus>×</button>
        </div>
      </header>
      <div className="drawer-scroll">
        <div className="review-heading"><bdi dir="ltr">{o.source_ref}</bdi><h1 id="review-title" dir="auto">{o.card_title || o.title[lang]}</h1>
          <p><bdi>{o.buyer[lang]}</bdi>{o.city && <> · <bdi dir="ltr">{formatRegion(o.city)}</bdi></>}</p></div>
        <div className={styles.reviewNavigation} role="group" aria-label={ar ? "أقسام التحليل" : "Sections de l’analyse"}>
          {views.map(([key,label]) => <button type="button" key={key} aria-pressed={view===key} onClick={()=>setView(key)}>{label}</button>)}
        </div>
        {view==="summary" && <div className={styles.analysisSections}>
          <DecisionBrief offer={o} lang={lang} analysis={detail?.analysis} overview/>
          <OfferOverview offer={o} actions={detail?.analysis.actions ?? []} lang={lang}/>
        </div>}
        {view==="plan" && (detail ? <ReviewPlan detail={detail} lang={lang}/> : <section className="plan-panel plan-pending">
            {!error ? <p role="status">{ar ? "جارٍ تحميل المخاطر والمراجع…" : "Chargement des risques et des pièces citées…"}</p>
              : <button type="button" className="review-secondary" onClick={()=>setAttempt(v=>v+1)}>{ar ? "إعادة تحميل التحليل" : "Réessayer de charger l’analyse"}</button>}
          </section>)}
        {view==="score" && (o.multi_lot ? <OpportunityLots reference={o.id} lots={o.lots ?? []} lang={lang}/> : <section className={styles.scoreDetails}>
          <h2>{ar ? "تفاصيل احتساب المطابقة" : "Comprendre le Match"}</h2>
          <p>{ar ? "مساهمة كل عامل في آخر تقييم مسجل." : "Contribution de chaque facteur au dernier score enregistré."}</p>
          <dl>{factors.map(([key,label,max]) => <div key={key}><dt>{label}</dt><dd><bdi>{typeof o.breakdown?.[key] === "number" ? o.breakdown[key] + " / " + max : "—"}</bdi></dd></div>)}</dl>
        </section>)}
      </div>
      <footer className="drawer-actions">
        <button type="button" className="review-secondary" disabled={saving} aria-pressed={offer.saved} onClick={onSave}>{followingLabels[lang][offer.saved ? "unfollow" : "follow"]}</button>
        <Link className="review-secondary" href={opportunityHref(o.id)+"#eligibilite"}>{ar ? "تحليل الأهلية" : "Analyse d’éligibilité"}</Link>
        <PreparationLink lang={lang} offer={o}/>
      </footer>
    </div>
  </dialog>;
}
