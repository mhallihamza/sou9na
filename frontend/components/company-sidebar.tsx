"use client";

import Link from "next/link";
import { DashboardIcon } from "@/app/dashboard/dashboard-icon";
import styles from "@/app/dashboard/dashboard.module.css";
import { followingLabels } from "@/lib/tender-i18n";
import { BrandLockup } from "@/components/capmarches-brand";
import type { Lang } from "@/lib/types";

export type CompanyTab = "feed" | "dossiers" | "profile" | "alerts" | "settings";
export type PreparationView = "vault" | "suppliers" | "alerts";

export function companyTabs(lang: Lang, catalog = false) {
  const ar = lang === "ar";
  return [
    ["feed", catalog ? (ar ? "الفرص" : "Opportunités") : (ar ? "لوحة التحكم" : "Tableau de bord"), "grid"],
    ["dossiers", followingLabels[lang].saved, "folder"],
    ["profile", ar ? "ملف الشركة" : "Profil entreprise", "building"],
    ["alerts", ar ? "التنبيهات والملخصات" : "Alertes et synthèses", "bell"],
  ] as const;
}

export default function CompanySidebar({ lang, tab, catalog, selectTab, savedCount, companyName, preparationView }: {
  lang: Lang;
  tab?: CompanyTab;
  catalog?: boolean;
  selectTab?: (tab: CompanyTab) => void;
  savedCount?: number;
  companyName?: string;
  preparationView?: PreparationView;
}) {
  const ar = lang === "ar";
  const tools = [
    ["vault", ar ? "خزنة الوثائق" : "Coffre-fort", "shield"],
    ["suppliers", ar ? "المورّدون" : "Fournisseurs", "users"],
    ["alerts", ar ? "تذكيرات الملفات" : "Rappels de dossier", "clock"],
  ] as const;
  const toolLinks = tools.map(([view, label, icon]) => (
    <Link key={view} href={`/preparation?view=${view}`} aria-current={preparationView === view ? "page" : undefined}>
      <DashboardIcon name={icon}/><span>{label}</span>
    </Link>
  ));
  return (
    <aside className={styles.sidebar} data-company-sidebar>
      <Link href="/dashboard" className={styles.brand} aria-label="CapMarchés">
        <BrandLockup inverse/>
      </Link>
      <Link href="/dashboard?section=profile" className={styles.workspaceAccount} title={companyName}>
        <DashboardIcon name="building"/><bdi>{companyName || (ar ? "مساحة الشركة" : "Espace entreprise")}</bdi>
      </Link>
      <nav aria-label={ar ? "التنقل الرئيسي" : "Navigation principale"} className={styles.nav}>
        <Link href="/dashboard" aria-current={!catalog && tab === "feed" ? "page" : undefined}><DashboardIcon name="grid"/><span>{ar ? "لوحة التحكم" : "Tableau de bord"}</span></Link>
        <Link href="/offres" aria-current={catalog && tab === "feed" ? "page" : undefined}><DashboardIcon name="search"/><span>{ar ? "الفرص" : "Opportunités"}</span></Link>
        {companyTabs(lang, catalog).filter(([id]) => id !== "feed").map(([id, label, icon]) => {
          const content = <><DashboardIcon name={icon}/><span>{label}</span>{id === "dossiers" && !!savedCount && <small>{savedCount}</small>}</>;
          const current = tab === id ? "page" : undefined;
          if (selectTab && !catalog) return <button key={id} type="button" aria-current={current} onClick={() => selectTab(id)}>{content}</button>;
          return <Link key={id} href={`/dashboard?section=${id}`} aria-current={current}>{content}</Link>;
        })}
        {toolLinks}
        <Link href="/dashboard?section=settings" aria-current={tab === "settings" ? "page" : undefined}>
          <DashboardIcon name="settings"/><span>{ar ? "الإعدادات" : "Paramètres"}</span>
        </Link>
      </nav>
    </aside>
  );
}
