"use client";

import Link from "next/link";
import { type ReactNode } from "react";
import { clearAuth } from "@/app/lib";
import { DashboardIcon } from "@/app/dashboard/dashboard-icon";
import styles from "@/app/dashboard/dashboard.module.css";
import { Breadcrumbs, Input, Menu } from "@/components/cap-ui";
import ChatPanel from "@/components/chat-panel";
import type { Lang } from "@/lib/types";

export default function CompanyHeader({ lang, onLanguage, company, companyId, companyName, children }: {
  lang: Lang; onLanguage: () => void; company: boolean; companyId?: string; companyName?: string; children: ReactNode;
}) {
  const ar = lang === "ar";
  const tr = (fr: string, arabic: string) => ar ? arabic : fr;
  const initials = companyName?.trim().split(/\s+/).slice(0, 2).map(part => part[0]).join("").toUpperCase();
  return <header className={styles.topbar}>
    <Breadcrumbs label={tr("Fil d’Ariane", "مسار الصفحة")}>{children}</Breadcrumbs>
    <div className={styles.headerTools}>
      {company && <form className={styles.globalSearch} action="/offres" role="search">
        <DashboardIcon name="search"/>
        <Input name="q" type="search" aria-label={tr("Rechercher des opportunités", "البحث عن الفرص")}
          placeholder={tr("Rechercher une opportunité", "البحث عن فرصة")}/>
      </form>}
      {company && <ChatPanel lang={lang} companyId={companyId}/>}
      <button type="button" className={styles.language} onClick={onLanguage} lang={ar ? "fr" : "ar"}>{ar ? "Français" : "العربية"}</button>
      {company && <>
        <Link href="/dashboard?section=alerts" className={styles.iconButton} aria-label={tr("Notifications", "التنبيهات")}>
          <DashboardIcon name="bell"/>
        </Link>
        <Menu label={<span className={styles.avatar} aria-label={tr("Compte entreprise", "حساب الشركة")} title={companyName}>{initials || <DashboardIcon name="building"/>}</span>}>
          <Link href="/dashboard?section=profile">{tr("Profil entreprise", "ملف الشركة")}</Link>
          <Link href="/dashboard?section=settings">{tr("Paramètres du compte", "إعدادات الحساب")}</Link>
          <button type="button" onClick={() => { clearAuth(); window.location.assign("/"); }}>{tr("Se déconnecter", "تسجيل الخروج")}</button>
        </Menu>
      </>}
    </div>
  </header>;
}
