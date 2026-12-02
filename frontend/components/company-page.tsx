"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import styles from "@/app/dashboard/dashboard.module.css";
import CompanyHeader from "@/components/company-header";
import CompanySidebar, { type PreparationView } from "@/components/company-sidebar";
import type { Lang } from "@/lib/types";

export default function CompanyPage({ children, lang, onLanguage, section, label, company = true, companyId, companyName, preparationView, loading }: {
  children: ReactNode;
  lang: Lang;
  onLanguage: () => void;
  section: "offers" | "preparation";
  label: string;
  company?: boolean;
  companyId?: string;
  companyName?: string;
  preparationView?: PreparationView;
  loading?: boolean;
}) {
  const ar = lang === "ar";
  return (
    <div className={`client-workspace ${styles.workspace}`} dir={ar ? "rtl" : "ltr"} lang={lang} data-company-workspace>
      <a className={styles.skip} href="#company-content">{ar ? "انتقل إلى المحتوى" : "Aller au contenu"}</a>
      {company && <CompanySidebar lang={lang} tab={section === "offers" ? "feed" : undefined} catalog={section === "offers"} companyName={companyName} preparationView={preparationView}/>}
      <div className={styles.content}>
        <CompanyHeader lang={lang} onLanguage={onLanguage} company={company} companyId={companyId} companyName={companyName}>
          <Link href="/dashboard">{ar ? "مساحة الشركة" : "Espace entreprise"}</Link>
          <span aria-hidden="true">/</span><strong aria-current="page">{label}</strong>
        </CompanyHeader>
        <main id="company-content" className={styles.main} data-loading={loading || undefined} aria-busy={loading || undefined}>{children}</main>
        <footer className={styles.footer}>{ar ? "© 2026 CapMarchés · ذكاء الصفقات العمومية بالمغرب" : "© 2026 CapMarchés — Intelligence des marchés publics au Maroc"}</footer>
      </div>
    </div>
  );
}
