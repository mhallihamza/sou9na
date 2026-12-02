"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import OpportunityReview from "@/components/opportunity-review";
import { preparationHref } from "@/components/preparation-link";
import CompanyHeader from "@/components/company-header";
import DashboardOverview, { type PreparationOverview } from "@/components/dashboard-overview";
import { ActionLink, Button, Card, ConfirmDialog, Input, PageHeader, Select, StateMessage } from "@/components/cap-ui";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { nextTask } from "@/components/decision-brief";
import { DecisionStatuses, TenderDeadline } from "@/components/decision-status";
import { preparation } from "@/lib/preparation";
import { DashboardIcon } from "./dashboard-icon";
import styles from "./dashboard.module.css";
import CompanyEvidence from "@/components/company-evidence";
import CompanySettings, { DigestDelivery, WorkspaceMetrics } from "@/components/company-settings";
import settingsStyles from "@/components/company-settings.module.css";
import CompanySidebar, { companyTabs, type CompanyTab } from "@/components/company-sidebar";
import { formatDate as fmtDate, formatRegion, opportunityHref, deadlineTimestamp, decisionAmounts, formatMoney, tenderDecision } from "@/lib/tender-presentation";
import { followingLabels, verdictLabels } from "@/lib/tender-i18n";
import { api } from "@/lib/api";
import type { CompanyProfile, Opportunity } from "@/lib/types";
import { getAuth } from "../lib";
import BrandLoader from "../brand-loader";

// ------------------------------------------------------------------ types
type Lang = "fr" | "ar";
type Verdict = "go" | "study" | "nogo";
type Status = "study" | "prep" | "submitted" | "lost";

type Opp = Opportunity & { sector: keyof typeof SECTORS };

const SECTORS = {
  it: { fr: "Informatique", ar: "المعلوميات" },
  btp: { fr: "BTP", ar: "البناء والأشغال" },
  fournitures: { fr: "Fournitures", ar: "التوريدات" },
  services: { fr: "Services et maintenance", ar: "الخدمات والصيانة" },
  conseil: { fr: "Conseil et études", ar: "الاستشارة والدراسات" },
} as const;

const CITIES = ["Casablanca", "Rabat", "Tanger", "Marrakech", "Agadir"];

// ------------------------------------------------------------------ i18n
const T: Record<Lang, Record<string, string>> = {
  fr: {
    espacePro: "Espace Pro",
    searchPlaceholder: "Objet, référence, acheteur ou ville",
    notifications: "Notifications",
    notifTitle: "Notifications récentes",
    noNotif: "Aucune notification pour l'instant",
    logout: "Déconnexion",
    tabFeed: "Tableau de bord",
    tabDossiers: followingLabels.fr.saved,
    tabProfile: "Profil Entreprise",
    tabAlerts: "Alertes & Synthèse",

    kpi1Title: "Nouvelles opportunités (24h)",
    kpi1Sub: "Scannées dans les avis publics",
    kpi2Title: "Matchs élevés (GO)",
    kpi2Sub: "Match ≥ seuil de recommandation",
    kpi3Title: "Avis à étudier",
    kpi3Sub: "Points de risque à vérifier",
    kpi4Title: "Dossiers suivis",
    kpi4Tag: "Pipeline actif",
    kpi4Sub: "En cours de préparation",

    filterKeyword: "Filtrer par objet, référence...",
    allSectors: "Tous les secteurs",
    allCities: "Toutes les villes",
    allVerdicts: "Tous les verdicts",
    allTypes: "Tous les types",
    typeAO: "Appel d'offres",
    typeBC: "Bon de commande",
    typeConsult: "Consultation",
    verdictGo: "✓ À préparer",
    verdictStudy: "! À étudier",
    verdictNogo: "× À écarter",
    new24: "Nouveaux 24h",
    resetBtn: "Réinitialiser",
    oppsFound: "opportunités trouvées selon vos critères",
    sortBy: "Trier par :",
    sortMatch: "Score de Match (Décroissant)",
    sortDeadline: "Clôture la plus proche",
    noResultsTitle: "Aucune opportunité ne correspond à ces filtres",
    noResultsText: "Essayez de modifier votre recherche ou de réinitialiser vos filtres.",
    newBadge: "NOUVEAU",
    seeAnalysis: "Voir l'analyse",
    match: "MATCH",
    keyDeadline: "Date d'échéance",
    keyCity: "Localisation",
    keyBudget: "Budget / Montant",
    keySector: "Secteur",
    keyGuarantee: "Caution provisoire",
    notProvided: "Non renseigné",

    drawerSubtitle: "Analyse d'opportunité CapMarchés",
    matchLabel: "MATCH /100",
    breakdownHeader: "Détail des facteurs de Match",
    sectorFit: "Adéquation sectorielle",
    keywordFit: "Mots-clés & Métier",
    regionFit: "Proximité géographique",
    sizeFit: "Capacité & Taille",
    historyFit: "Historique & Références",
    risksHeader: "Points à vérifier dans le dossier",
    noRisks: "Aucun point bloquant identifié dans les pièces analysées.",
    risksNote:
      "Actions de vérification déduites du dossier officiel. CapMarchés n'affirme aucune pénalité ni retard non mentionné dans les pièces.",
    recommendationsHeader: "Recommandations",
    adviceHeader: "Conseil CapMarchés",
    openFull: "Voir le dossier complet",
    officialSourceTitle: "Document Officiel & CPS",
    officialSourceDesc:
      "Le résumé CapMarchés est indicatif. Consultez le dossier de consultation officiel avant tout engagement.",
    openSourceBtn: "Ouvrir l'avis sur le portail",
    closeBtn: "Fermer",
    saveDossier: "Enregistrer dans Mes dossiers",
    savedDossier: "Dossier Enregistré",

    dossiersTitle: "Suivi des Dossiers & Candidatures",
    dossiersSub:
      "Organisez vos réponses aux appels d'offres et suivez vos pièces administratives.",
    colStudy: "En cours d'étude",
    colPrep: "Dossier en préparation",
    colSubmitted: "Soumis / Clôturé",
    colLost: "Non retenu",
    emptyStudy: "Aucun dossier en étude",
    emptyPrep: "Aucun dossier en préparation",
    emptySubmitted: "Aucun dossier soumis pour le moment",
    emptyLost: "Aucun dossier non retenu",
    notePlaceholder: "Ajouter une note d'équipe...",
    remove: "Retirer",
    statusStudy: "En étude",
    statusPrep: "En préparation",
    statusSubmitted: "Soumis",
    statusLost: "Non retenu",

    profileHeading: "Profil Entreprise & Capacités",
    profileDesc:
      "Mettez à jour vos critères d'entreprise pour recalculer l'algorithme de Match au prochain passage du pipeline.",
    profileNameLabel: "Nom de l'entreprise",
    profileSectorLabel: "Secteur principal",
    profileSizeLabel: "Taille d'entreprise",
    profileCityLabel: "Régions d'intervention (séparées par des virgules)",
    profileGuaranteeLabel: "Caution provisoire maximale (MAD)",
    profileGuaranteeHint: "Capacité par lot. Laissez vide si elle est inconnue. 0 indique qu’aucune caution ne peut être mobilisée.",
    profileKeywordsLabel: "Mots-clés d'activité (séparés par des virgules)",
    budgetMin: "Budget min (MAD)",
    budgetMax: "Budget max (MAD)",
    certsLabel: "Certifications (séparées par ,)",
    qualifLabel: "Qualification / classement",
    expLabel: "Années d'expérience",
    profileNote: "Enregistrez pour actualiser les décisions liées à vos critères de Match.",
    saveProfileBtn: "Enregistrer les modifications",

    alertsHeading: "Configuration des Alertes & Synthèse",
    alertsDesc:
      "Choisissez quand et comment recevoir vos opportunités personnalisées par email ou WhatsApp.",
    alertDailyTitle: "Synthèse (Email)",
    alertDailySub: "Recevez chaque matin les marchés filtrés pour votre entreprise.",
    alertWaTitle: "Alertes Instantanées WhatsApp",
    alertWaSub: "Soyez notifié dès qu'un Match dépasse votre seuil.",
    alertThreshTitle: "Seuil minimal de Match pour notification",
    lastDigest: "Dernière synthèse",
    noDigest: "Aucune synthèse reçue pour l'instant.",
    saveAlertsBtn: "Sauvegarder mes préférences",

    savedToast: "Opportunité enregistrée dans Mes dossiers",
    removedToast: "Opportunité retirée de vos dossiers",
    profileSavedToast: "Profil entreprise sauvegardé ✅",
    alertSavedToast: "Préférences d'alertes enregistrées.",

    verdictGoPill: "À préparer",
    verdictStudyPill: "À étudier",
    verdictNogoPill: "À écarter",
    reasonGo: "Bonne adéquation sectorielle et géographique. Vérifiez les exigences techniques avant de décider.",
    reasonStudy: "L'opportunité pourrait convenir, mais certaines conditions méritent une vérification.",
    reasonNo: "L'opportunité semble peu adaptée au profil ou présente une contrainte importante.",
    riskDeadline: "Délai à confirmer",
    riskDocs: "Pièces techniques",
    riskGuarantee: "Garantie provisoire élevée",
    riskQualification: "Qualification requise",
    riskVisit: "Visite obligatoire",
    riskPayment: "Conditions de paiement",
    sizeSmall: "TPE / petite entreprise",
    sizePme: "PME",
    sizeLarge: "Grande entreprise",
    footer: "© 2026 CapMarchés — Intelligence des marchés publics au Maroc",
  },
  ar: {
    espacePro: "فضاء المقاولة",
    searchPlaceholder: "الموضوع أو المرجع أو الجهة أو المدينة",
    notifications: "الإشعارات",
    notifTitle: "الإشعارات الأخيرة",
    noNotif: "لا توجد إشعارات حالياً",
    logout: "تسجيل الخروج",
    tabFeed: "لوحة القيادة",
    tabDossiers: "ملفاتي",
    tabProfile: "ملف الشركة",
    tabAlerts: "التنبيهات والملخص",

    kpi1Title: "فرص جديدة (24 ساعة)",
    kpi1Sub: "تم مسحها في الإعلانات العمومية",
    kpi2Title: "توافق مرتفع (تقدّم)",
    kpi2Sub: "توافق فوق حد التوصية",
    kpi3Title: "عروض للدراسة",
    kpi3Sub: "نقاط خطر تتطلب التحقق",
    kpi4Title: "ملفات قيد المتابعة",
    kpi4Tag: "متابعة نشطة",
    kpi4Sub: "قيد التحضير",

    filterKeyword: "تصفية حسب الموضوع أو المرجع...",
    allSectors: "جميع القطاعات",
    allCities: "جميع المدن",
    allVerdicts: "جميع التوصيات",
    allTypes: "كل الأنواع",
    typeAO: "مناقصة",
    typeBC: "أمر بالتأدية",
    typeConsult: "استشارة",
    verdictGo: "✓ تقدّم فقط",
    verdictStudy: "! للدراسة",
    verdictNogo: "× تجاوز",
    new24: "جديد 24س",
    resetBtn: "إعادة ضبط",
    oppsFound: "فرص تم العثور عليها وفق معاييرك",
    sortBy: "ترتيب حسب:",
    sortMatch: "درجة التوافق (تنازلي)",
    sortDeadline: "الاقتراب من آخر أجل",
    noResultsTitle: "لا توجد فرص تطابق هذه المرشحات",
    noResultsText: "جرب تغيير البحث أو إعادة ضبط مرشحات الاختيار.",
    newBadge: "جديد",
    seeAnalysis: "عرض التحليل",
    match: "التوافق",
    keyDeadline: "تاريخ آخر أجل",
    keyCity: "الموقع الجغرافي",
    keyBudget: "الميزانية / المبلغ",
    keySector: "القطاع",
    keyGuarantee: "الضمان المؤقت",
    notProvided: "غير محدد",

    drawerSubtitle: "تحليل الفرصة من CapMarchés",
    matchLabel: "التوافق /100",
    breakdownHeader: "تفاصيل عوامل التوافق",
    sectorFit: "ملاءمة القطاع",
    keywordFit: "الكلمات المفتاحية والمهنة",
    regionFit: "القرب الجغرافي",
    sizeFit: "القدرة والحجم",
    historyFit: "السجل والخبرة السابقة",
    risksHeader: "نقاط يجب التحقق منها في الملف",
    noRisks: "لم يتم تحديد أي نقطة حاجزة في المستندات المحللة.",
    risksNote:
      "إجراءات تحقق مستنتجة من الملف الرسمي. لا يؤكد CapMarchés أي غرامة أو تأخير غير مذكور في المستندات.",
    recommendationsHeader: "التوصيات",
    adviceHeader: "نصيحة CapMarchés",
    openFull: "عرض الملف الكامل",
    officialSourceTitle: "الوثيقة الرسمية ودفتر الشروط",
    officialSourceDesc:
      "ملخص CapMarchés إرشادي. يرجى الاطلاع على ملف الاستشارة الرسمي قبل أي التزام.",
    openSourceBtn: "فتح الإعلان على البوابة",
    closeBtn: "إغلاق",
    saveDossier: "حفظ في ملفاتي",
    savedDossier: "تم حفظ الملف",

    dossiersTitle: "متابعة الملفات الترشيحية",
    dossiersSub: "نظم إجاباتك على طلبات العروض وتابع الوثائق الإدارية.",
    colStudy: "قيد الدراسة",
    colPrep: "الملف قيد التحضير",
    colSubmitted: "تم الإرسال / مغلق",
    colLost: "غير مقبول",
    emptyStudy: "لا يوجد ملف قيد الدراسة",
    emptyPrep: "لا يوجد ملف قيد التحضير",
    emptySubmitted: "لا يوجد ملف مرسل حالياً",
    emptyLost: "لا يوجد ملف غير مقبول",
    notePlaceholder: "أضف ملاحظة للفريق...",
    remove: "إزالة",
    statusStudy: "قيد الدراسة",
    statusPrep: "قيد التحضير",
    statusSubmitted: "تم الإرسال",
    statusLost: "غير مقبول",

    profileHeading: "ملف الشركة والقدرات",
    profileDesc:
      "قم بتحديث معايير شركتك لإعادة حساب خوارزمية التوافق في المرور القادم.",
    profileNameLabel: "اسم الشركة",
    profileSectorLabel: "القطاع الرئيسي",
    profileSizeLabel: "حجم الشركة",
    profileCityLabel: "مناطق التدخل (مفصولة بفواصل)",
    profileGuaranteeLabel: "الحد الأقصى للضمان المؤقت (درهم)",
    profileGuaranteeHint: "السقف لحصة واحدة. اتركه فارغًا إذا كان مجهولًا. القيمة 0 تعني أن الشركة لا تستطيع تقديم ضمان.",
    profileKeywordsLabel: "الكلمات المفتاحية للنشاط (مفصولة بفواصل)",
    budgetMin: "الميزانية الدنيا (درهم)",
    budgetMax: "الميزانية القصوى (درهم)",
    certsLabel: "الشهادات (مفصولة بفواصل)",
    qualifLabel: "التصنيف",
    expLabel: "سنوات الخبرة",
    profileNote: "احفظ لتحديث القرارات المرتبطة بمعايير المطابقة.",
    saveProfileBtn: "حفظ التغييرات",

    alertsHeading: "إعداد التنبيهات والملخص",
    alertsDesc: "اختر وقت وطريقة استلام الفرص المخصصة عبر البريد أو الواتساب.",
    alertDailyTitle: "الملخص (بريد إلكتروني)",
    alertDailySub: "استلم كل صباح الصفقات المفلترة لشركتك.",
    alertWaTitle: "تنبيهات فورية عبر الواتساب",
    alertWaSub: "احصل على إشعار مباشر فور تجاوز درجة التوافق لحدك.",
    alertThreshTitle: "الحد الأدنى للتوافق للإشعار",
    lastDigest: "آخر ملخص",
    noDigest: "لا يوجد ملخص مستلم حالياً.",
    saveAlertsBtn: "حفظ التفضيلات",

    savedToast: "تم حفظ الفرصة في ملفاتي",
    removedToast: "تم إزالة الفرصة من ملفاتك",
    profileSavedToast: "تم حفظ ملف الشركة ✅",
    alertSavedToast: "تم حفظ تفضيلات التنبيهات.",

    verdictGoPill: "تقدّم — ممتازة",
    verdictStudyPill: "للدراسة",
    verdictNogoPill: "تجاوز",
    reasonGo: "توافق جيد مع القطاع والموقع. تحقق من المتطلبات التقنية قبل اتخاذ القرار.",
    reasonStudy: "قد تناسب الفرصة شركتك، لكن بعض الشروط تستحق التحقق.",
    reasonNo: "تبدو الفرصة غير ملائمة للملف أو تتضمن قيداً مهماً.",
    riskDeadline: "تحقق من الأجل",
    riskDocs: "وثائق تقنية",
    riskGuarantee: "ضمان مؤقت مرتفع",
    riskQualification: "مؤهل مطلوب",
    riskVisit: "زيارة إلزامية",
    riskPayment: "شروط الأداء",
    sizeSmall: "مقاولة صغيرة",
    sizePme: "مقاولة متوسطة",
    sizeLarge: "مقاولة كبيرة",
    footer: "© 2026 CapMarchés — ذكاء طلبات العروض العمومية بالمغرب",
  },
};

const PAGE_SIZE = 12;
const WEEK = 7 * 86_400_000;

function upcoming(offer: Opp) {
  return offer.saved ? offer.status === "study" || offer.status === "prep" : offer.verdict !== "nogo" && tenderDecision(offer).state !== "outside";
}

// ------------------------------------------------------------------ opportunity data
function toOpp(o: Opportunity): Opp {
  const sector = (o.sector in SECTORS ? o.sector : "services") as Opp["sector"];
  const statut: Status =
    o.status === "prep" || o.status === "submitted" || o.status === "lost" ? o.status : "study";
  return {
    ...o,
    sector,
    city: formatRegion(o.city),
    status: statut,
    reasons: Array.from(new Set([o.decision_reason, ...o.reasons].filter((reason): reason is string => Boolean(reason)))),
  };
}

// ------------------------------------------------------------------ page
export default function DashboardWorkspace({ catalog = false }: { catalog?: boolean }) {
  const [savingId,setSavingId] = useState<string | null>(null);
  const [lang, setLang] = useState<Lang>("fr");
  const router = useRouter();
  const searchParams = useSearchParams();
  const section = searchParams.get("section");
  const tab: CompanyTab = !catalog && (section === "dossiers" || section === "profile" || section === "alerts" || section === "settings") ? section : "feed";
  const search = catalog ? searchParams.get("q")?.slice(0, 180) || "" : "";
  const [opps, setOpps] = useState<Opp[]>([]);
  const [loading, setLoading] = useState(true);
  const [authenticated, setAuthenticated] = useState(false);
  const [companyId, setCompanyId] = useState("");
  const [initStatus, setInitStatus] = useState<"ready" | "running" | "error">("ready");
  const [apiError, setApiError] = useState("");
  const [companyName, setCompanyName] = useState("");
  const [removeTarget, setRemoveTarget] = useState<Opp | null>(null);
  const [kw, setKw] = useState("");
  const [digestInfo, setDigestInfo] = useState<{
    date: string;
    lines: Array<{
      reference: string;
      objet: string;
      match: number;
      remise?: string;
      verdict?: string;
      confiance?: string;
      risques?: string[];
    }>;
  } | null>(null);
  const [toast, setToast] = useState("");
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    const language = localStorage.getItem("sou9na-lang") === "ar" ? "ar" : "fr";
    setLang(language);
    document.documentElement.lang = language;
    document.documentElement.dir = language === "ar" ? "rtl" : "ltr";
    const auth = getAuth();
    if (!auth) {
      router.replace("/login");
      return;
    }
    if (auth.role === "admin") {
      router.replace("/admin");
    }
    setAuthenticated(auth.role === "entreprise");
  }, [router]);

  useEffect(() => setKw(search), [search]);

  useEffect(() => {
    if (getAuth()?.role !== "entreprise") return;
    let vivant = true;
    let prochain: ReturnType<typeof setTimeout> | undefined;
    function charger() {
      void api.dashboard()
      .then((data) => {
        if (!vivant) return;
        setCompanyId(data.company.company_id);
        setInitStatus(data.init_status);
        if (data.init_status === "running") {
          prochain = setTimeout(charger, 4000);
        }
        setOpps(data.opportunities.map(toOpp));
        setCompanyName(data.company?.nom || "");
        setDigestInfo({
          date: data.date,
          lines: data.digest?.top_matchs || [],
        });
        setApiError("");
      })
      .catch((err: Error) => {
        if (vivant) {
          setApiError(err.message || "API indisponible");
          prochain = setTimeout(charger, 10000);
        }
      })
      .finally(() => {
        if (vivant) setLoading(false);
      });
    }
    charger();
    return () => {
      vivant = false;
      clearTimeout(prochain);
    };
  }, []);

  // filtres
  const [sector, setSector] = useState("all");
  const [city, setCity] = useState("all");
  const [verdict, setVerdict] = useState("all");
  const [otype, setOtype] = useState("all");
  const [sort, setSort] = useState("deadline");

  // drawer + notifications
  const [activeId, setActiveId] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [weekOnly, setWeekOnly] = useState(false);
  const [visibleCount, setVisibleCount] = useState(PAGE_SIZE);
  const [now, setNow] = useState(Date.now);
  const [preparationEnabled, setPreparationEnabled] = useState(false);
  const [overview, setOverview] = useState<PreparationOverview | null>(null);
  const [overviewState, setOverviewState] = useState<"loading" | "unavailable" | "disabled" | "ready">("loading");
  const listRef = useRef<HTMLElement>(null);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (getAuth()?.role !== "entreprise") return;
    let current = true;
    void preparation<{ enabled: boolean }>("/capabilities").then(async result => {
      if (!current) return;
      setPreparationEnabled(result.enabled);
      if (!result.enabled) {
        setOverviewState("disabled");
      } else if (!catalog) {
        const summary = await preparation<PreparationOverview>("/overview");
        if (current) {
          setOverview(summary);
          setOverviewState("ready");
        }
      }
    }).catch(() => { if (current) setOverviewState("unavailable"); });
    return () => { current = false; };
  }, [catalog]);

  useEffect(() => setVisibleCount(PAGE_SIZE), [kw, sector, city, verdict, otype, sort, weekOnly]);

  const [profile, setProfile] = useState<CompanyProfile | null>(null);
  const [profileBusy, setProfileBusy] = useState(false);
  const [profileArea, setProfileArea] = useState<"identity"|"activity"|"finance"|"evidence">("identity");
  const [profileError, setProfileError] = useState("");
  const [fName, setFName] = useState("");
  const [fSector, setFSector] = useState("");
  const [fSize, setFSize] = useState("pme");
  const [fRegions, setFRegions] = useState("");
  const [fGuarantee, setFGuarantee] = useState("");
  const [fBudgetMin, setFBudgetMin] = useState("");
  const [fBudgetMax, setFBudgetMax] = useState("");
  const [fCerts, setFCerts] = useState("");
  const [fQualif, setFQualif] = useState("");
  const [fExp, setFExp] = useState("");
  const [fKeywords, setFKeywords] = useState("");
  const [fIdentity, setFIdentity] = useState({ ice: "", rc: "", if_fiscal: "", cnss_number: "" });
  const [profileSectors, setProfileSectors] = useState<Awaited<ReturnType<typeof api.sectors>>>([]);

  useEffect(() => {
    if (tab !== "profile") return;
    let current = true;
    if (window.location.hash === "#company-evidence") setProfileArea("evidence");
    setProfileBusy(true);
    setProfileError("");
    void api.sectors().then((options) => { if (current) setProfileSectors(options); }).catch(() => {});
    api.profile().then((data) => {
      if (!current) return;
      setProfile(data);
      setFName(data.name);
      setFSector(data.sectors?.[0] ?? "");
      setFSize(data.size ?? "pme");
      setFRegions((data.regions ?? []).join(", "));
      setFGuarantee(data.max_guarantee == null ? "" : String(data.max_guarantee));
      setFBudgetMin(data.budget_min == null ? "" : String(data.budget_min));
      setFBudgetMax(data.budget_max == null ? "" : String(data.budget_max));
      setFCerts((data.certifications ?? []).join(", "));
      setFQualif(data.qualification ?? "");
      setFExp(data.experience_years == null ? "" : String(data.experience_years));
      setFKeywords((data.keywords ?? []).join(", "));
      setFIdentity({ ice: data.ice ?? "", rc: data.rc ?? "", if_fiscal: data.if_fiscal ?? "", cnss_number: data.cnss_number ?? "" });
    }).catch((err: Error) => {
      if (current) { setProfile(null); setProfileError(err.message); }
    }).finally(() => {
      if (current) setProfileBusy(false);
    });
    return () => { current = false; };
  }, [tab]);

  const t = (key: string) => T[lang][key] ?? key;
  const profileText = (fr: string, ar: string) => lang === "ar" ? ar : fr;

  function showToast(msg: string) {
    setToast(msg);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(""), 3200);
  }

  async function saveProfile() {
    if (!profile || profileBusy) return;
    const list = (value: string) => value.split(",").map((item) => item.trim()).filter(Boolean);
    const number = (value: string) => value === "" ? null : Number(value);
    const budgetMin = number(fBudgetMin);
    const budgetMax = number(fBudgetMax);
    if (budgetMin !== null && budgetMax !== null && budgetMin > budgetMax) {
      setProfileError(lang === "fr" ? "Le budget minimum dépasse le budget maximum." : "الحد الأدنى للميزانية يتجاوز الحد الأقصى.");
      return;
    }
    setProfileError("");
    setProfileBusy(true);
    try {
      const next = {
        name: fName.trim(), sectors: Array.from(new Set([fSector, ...(profile.sectors ?? []).slice(1)].filter(Boolean))),
        size: fSize, regions: list(fRegions), keywords: list(fKeywords),
        max_guarantee: number(fGuarantee), budget_min: budgetMin, budget_max: budgetMax,
        certifications: list(fCerts), qualification: fQualif.trim() || null, experience_years: number(fExp),
        ice: fIdentity.ice.trim() || null, rc: fIdentity.rc.trim() || null,
        if_fiscal: fIdentity.if_fiscal.trim() || null, cnss_number: fIdentity.cnss_number.trim() || null,
      };
      const patch = Object.fromEntries(Object.entries(next).filter(([field, value]) =>
        JSON.stringify(value) !== JSON.stringify(profile[field as keyof CompanyProfile] ?? null),
      ));
      const saved = Object.keys(patch).length ? await api.updateProfile(patch) : profile;
      setProfile(saved);
      setCompanyName(saved.name);
      showToast(t("profileSavedToast"));
      void api.dashboard().then((data) => setOpps(data.opportunities.map(toOpp))).catch(() => {});
    } catch (err) {
      setProfileError(err instanceof Error ? err.message : "Erreur");
    } finally {
      setProfileBusy(false);
    }
  }

  async function downloadOriginal(reference: string) {
    setDownloading(reference);
    try {
      await api.downloadArchive(reference);
    } catch (error) {
      showToast(lang === "fr" && error instanceof Error ? error.message : "تعذّر تنزيل ملف ZIP.");
    } finally {
      setDownloading(null);
    }
  }

  function toggleLang() {
    const next: Lang = lang === "fr" ? "ar" : "fr";
    setLang(next);
    localStorage.setItem("sou9na-lang",next);
    document.documentElement.lang = next;
    document.documentElement.dir = next === "ar" ? "rtl" : "ltr";
  }

  const sectors = useMemo(
    () => Array.from(new Set(opps.map((o) => o.sector))),
    [opps],
  );
  const cities = useMemo(
    () => Array.from(new Set(opps.map((o) => o.city))).sort(),
    [opps],
  );

  const deadlines = useMemo(() => new Map(opps.map(o => [o.id, deadlineTimestamp(o.deadline, o.deadline_time)])), [opps]);

  const filtered = useMemo(() => {
    const needle = kw.trim().toLowerCase();
    const out = opps.filter((o) => {
      const matchKw =
        !needle ||
        o.title[lang].toLowerCase().includes(needle) ||
        o.buyer[lang].toLowerCase().includes(needle) ||
        o.city.toLowerCase().includes(needle) ||
        o.source_ref.toLowerCase().includes(needle);
      const matchSector = sector === "all" || o.sector === sector;
      const matchCity = city === "all" || o.city === city;
      const decision = tenderDecision(o).state;
      const matchVerdict = verdict === "all" || decision === verdict || (verdict === "study" && decision === "pending");
      const matchType = otype === "all" || o.opportunity_type === otype;
      const time = deadlines.get(o.id) ?? Infinity;
      return matchKw && matchSector && matchCity && matchVerdict && matchType &&
        (!weekOnly || upcoming(o) && time > now && time - now < WEEK);
    });
    out.sort((a, b) => {
      if (sort === "score") return (tenderDecision(b).score ?? -1) - (tenderDecision(a).score ?? -1);
      const aTime = deadlines.get(a.id) ?? Infinity;
      const bTime = deadlines.get(b.id) ?? Infinity;
      return Number(aTime <= now) - Number(bTime <= now) || (aTime === bTime ? 0 : aTime - bTime);
    });
    return out;
  }, [opps, kw, sector, city, verdict, otype, sort, lang, now, weekOnly, deadlines]);

  const saved = useMemo(() => opps.filter((o) => o.saved), [opps]);
  const activeOpp = activeId ? opps.find((o) => o.id === activeId) : null;


  // ---------------------------------------------------------- actions
  async function toggleSave(o: Opp) {
    if (savingId) return;
    setSavingId(o.id);
    try {
      await api.save(companyId,o.id,!o.saved);
      setOpps(prev => prev.map(x => x.id === o.id ? {...x,saved:!o.saved} : x));
      showToast(o.saved ? t("removedToast") : t("savedToast"));
    } catch (err) { showToast((err as Error).message); }
    finally { setSavingId(null); }
  }

  function changeStatus(id: string, status: Status) {
    setOpps((prev) => prev.map((x) => (x.id === id ? { ...x, status } : x)));
    const ref = opps.find((x) => x.id === id)?.id;
    if (ref) {
      void api.update(companyId, ref, status).catch((err: Error) => {
        showToast(err.message);
      });
    }
  }

  function saveNote(id: string, note: string) {
    setOpps((prev) => prev.map((x) => (x.id === id ? { ...x, note } : x)));
    const ref = opps.find((x) => x.id === id)?.id;
    if (ref) {
      void api.update(companyId, ref, undefined, note).catch((err: Error) => {
        showToast(err.message);
      });
    }
  }

  function resetFilters() {
    setKw("");
    setSector("all");
    setCity("all");
    setVerdict("all");
    setOtype("all");
    setSort("deadline");
    setWeekOnly(false);
  }

  const ar = lang === "ar";
  const loc = (fr: string, arabic: string) => ar ? arabic : fr;
  const navigation = companyTabs(lang, catalog);
  const arrow = <span className={styles.arrow}><DashboardIcon name="arrow"/></span>;
  const listHeading = loc("Opportunités", "الفرص");
  const displayed = filtered.slice(0, visibleCount);
  const closingOffers = opps
    .map(offer => ({ offer, time: deadlines.get(offer.id) ?? Infinity }))
    .filter(({ offer, time }) => Number.isFinite(time) && time > now &&
      upcoming(offer))
    .sort((a, b) => a.time - b.time);
  const closingWeek = closingOffers.filter(({ time }) => time - now < WEEK);
  const followedClosing = closingOffers.filter(({ offer }) => offer.saved);
  const nextClosings = (followedClosing.length ? followedClosing : closingOffers).slice(0, 3);
  const refinementCount = [sector, city, otype].filter(value => value !== "all").length;

  function selectTab(next: typeof tab) {
    router.push(next === "feed" ? "/dashboard" : `/dashboard?section=${next}`);
  }

  function requestFollow(offer: Opp) {
    if (offer.saved) setRemoveTarget(offer);
    else void toggleSave(offer);
  }

  const headerEl = (
    <CompanyHeader lang={lang} onLanguage={toggleLang} company={authenticated} companyId={companyId} companyName={companyName}>
      <Link href="/dashboard">{loc("Espace entreprise", "مساحة الشركة")}</Link><span aria-hidden="true">/</span>
      <strong aria-current="page">{tab === "settings" ? loc("Paramètres du compte", "إعدادات الحساب") : navigation.find(([id]) => id === tab)?.[1]}</strong>
    </CompanyHeader>
  );
  const relevant = closingOffers.map(({ offer }) => offer).filter(offer => {
    const decision = tenderDecision(offer);
    return decision.score != null && (decision.state === "go" || decision.state === "study");
  }).sort((a, b) => (tenderDecision(b).score ?? 0) - (tenderDecision(a).score ?? 0));

  function offerRow(o: Opp) {
    const { estimate, guarantee, exempt } = decisionAmounts(o);
    const { state, score } = tenderDecision(o);
    const risk = o.risks.find(item => item.trim());
    const followLabel = followingLabels[lang][o.saved ? "unfollow" : "follow"];
    return (
      <article className={styles.offer} key={o.id}>
        <div className={styles.offerTop}>
          <div className={styles.offerMeta}>
            <span className={styles.decision} data-state={state}>{verdictLabels[lang][state]}</span>
            <bdi dir="ltr">{o.source_ref}</bdi>
            {o.best_lot != null && <span>{loc("Lot", "الحصة")} {o.best_lot}</span>}
          </div>
          <div className={styles.offerTools}>
            <button type="button" className={styles.iconButton} aria-pressed={o.saved} aria-label={followLabel} title={followLabel} disabled={savingId !== null} onClick={() => requestFollow(o)}>
              <DashboardIcon name="bookmark"/>
            </button>
            <button type="button" className={styles.iconButton} aria-label={loc("Télécharger le DCE", "تحميل ملف المناقصة")} title={loc("Télécharger le DCE", "تحميل ملف المناقصة")} disabled={downloading === o.id} onClick={() => void downloadOriginal(o.id)}>
              <DashboardIcon name="download"/>
            </button>
          </div>
        </div>
        <h3><Link href={opportunityHref(o.id)}>{o.card_title || o.title[lang]}</Link></h3>
        <p className={styles.buyer}><bdi>{o.buyer[lang]}</bdi>{o.city && <> <span aria-hidden="true">·</span> <bdi>{o.city}</bdi></>}</p>
        <dl className={styles.figures}>
          <div><dt>{loc("Clôture", "آخر أجل")}</dt><dd><TenderDeadline offer={o} lang={lang}/></dd></div>
          <div><dt>{loc("Estimation", "التقدير")}</dt><dd>{estimate == null ? "—" : <bdi dir="ltr">{formatMoney(estimate)}</bdi>}</dd></div>
          <div><dt>{loc("Caution", "الضمان")}</dt><dd>{exempt ? loc("Non exigée", "غير مطلوب") : guarantee == null ? "—" : <bdi dir="ltr">{formatMoney(guarantee)}</bdi>}</dd></div>
        </dl>
        {catalog && state !== "outside" && <div className={styles.offerChecks}>
          <DecisionStatuses offer={o} lang={lang}/>
          {risk && <p title={risk}><strong>{loc("Point d’attention", "نقطة انتباه")}</strong> <bdi dir="auto">{risk}</bdi></p>}
        </div>}
        <div className={styles.offerFooter}>
          <div className={styles.offerNext}>
            <p><strong>{loc("Prochaine étape", "الخطوة التالية")}</strong> {nextTask(o, lang)}</p>
            {score != null && <span>{loc("Match", "المطابقة")} <bdi dir="ltr">{score}/100</bdi></span>}
          </div>
          <button type="button" className={styles.analysisButton} onClick={() => setActiveId(o.id)}>{loc("Voir l’analyse", "عرض التحليل")} {arrow}</button>
        </div>
      </article>
    );
  }

  const feedEl = (
    <div className={styles.overviewGrid}>
      <section className={styles.list} ref={listRef} tabIndex={-1} aria-labelledby="opportunities-title">
        <header className={styles.listHeader}>
          <h2 id="opportunities-title">{listHeading}</h2>
          <span aria-live="polite">{filtered.length} {loc(filtered.length === 1 ? "résultat" : "résultats", "نتيجة")}</span>
        </header>
        <div className={styles.listFilters}>
          <div className={styles.toolbar}>
            <label className={styles.search}><DashboardIcon name="search"/><Input type="search" value={kw} onChange={event => setKw(event.target.value)} aria-label={t("searchPlaceholder")} placeholder={t("searchPlaceholder")}/></label>
            <button type="button" className={styles.filterButton} aria-expanded={filtersOpen} aria-controls="advanced-filters" onClick={() => setFiltersOpen(!filtersOpen)}>
              <DashboardIcon name="filter"/>{loc("Filtres", "الفلاتر")}{refinementCount > 0 && <b>{refinementCount}</b>}
            </button>
          </div>
          <div id="advanced-filters" className={styles.refinements} hidden={!filtersOpen}>
            <select aria-label={t("allSectors")} value={sector} onChange={event => setSector(event.target.value)}>
              <option value="all">{t("allSectors")}</option>
              {sectors.map(s => <option key={s} value={s}>{SECTORS[s][lang]}</option>)}
            </select>
            <select aria-label={loc("Région", "الجهة")} value={city} onChange={event => setCity(event.target.value)}>
              <option value="all">{loc("Toutes les régions", "كل الجهات")}</option>
              {cities.map(c => <option key={c} value={c}>{c}</option>)}
            </select>
            <select aria-label={t("allTypes")} value={otype} onChange={event => setOtype(event.target.value)}>
              <option value="all">{t("allTypes")}</option>
              <option value="appel_offres">{t("typeAO")}</option>
              <option value="bon_commande">{t("typeBC")}</option>
              <option value="consultation">{t("typeConsult")}</option>
            </select>
          </div>
          <div className={styles.listControls}>
            <div className={styles.modes} aria-label={loc("Filtrer par décision", "تصفية حسب القرار")}>
              {(["all", "go", "study", "nogo"] as const).map(key => (
                <button key={key} type="button" aria-pressed={verdict === key}
                  onClick={() => setVerdict(key)}>{key === "all" ? loc("Toutes", "الكل") : verdictLabels[lang][key]}</button>
              ))}
            </div>
            <Select aria-label={loc("Tri des opportunités", "ترتيب الفرص")} value={sort} onChange={event => setSort(event.target.value)}>
              <option value="deadline">{loc("Clôture proche", "أقرب إغلاق")}</option>
              <option value="score">{loc("Meilleur Match", "أعلى مطابقة")}</option>
            </Select>
            <button type="button" className={styles.filterButton} aria-pressed={weekOnly} onClick={() => setWeekOnly(!weekOnly)}>
              {loc("Sous 7 jours", "خلال ٧ أيام")}
            </button>
          </div>
          {(weekOnly || refinementCount > 0 || kw || verdict !== "all") && <div className={styles.appliedFilters}>
            {weekOnly && <button type="button" onClick={() => setWeekOnly(false)}>{loc("Clôture sous 7 jours", "إغلاق خلال ٧ أيام")} <span aria-hidden="true">×</span></button>}
            <button type="button" onClick={resetFilters}>{t("resetBtn")}</button>
          </div>}
        </div>
        {displayed.length ? <>
          {displayed.map(offerRow)}
          {displayed.length < filtered.length && <div className={styles.more}><button type="button" onClick={() => setVisibleCount(count => count + PAGE_SIZE)}>{loc("Afficher plus", "عرض المزيد")}</button></div>}
        </> : <div className={styles.empty}>
          <DashboardIcon name="search"/>
          <h3>{opps.length ? t("noResultsTitle") : loc("Aucune opportunité dans votre sélection", "لا توجد فرص في قائمتك")}</h3>
          <p>{opps.length ? t("noResultsText") : loc("Consultez le catalogue ou ajustez vos critères dans votre profil.", "تصفّح قائمة العروض أو عدّل معاييرك في ملف الشركة.")}</p>
          {opps.length ? <button className={styles.analysisButton} onClick={resetFilters} type="button">{t("resetBtn")}</button> : catalog
            ? <button className={styles.analysisButton} onClick={() => selectTab("profile")} type="button">{t("tabProfile")}</button>
            : <Link className={styles.analysisButton} href="/offres">{loc("Explorer les offres", "استكشف العروض")}</Link>}
        </div>}
      </section>

      <aside className={styles.rail} aria-label={loc("Suivi de la sélection", "متابعة الفرص")}>
        <section className={styles.panel}>
          <header><span className={styles.panelIcon}><DashboardIcon name="clock"/></span><div>
            <h2>{loc("Prochaines clôtures", "آجال الإغلاق القادمة")}</h2>
            <p>{followedClosing.length ? loc("Dossiers suivis", "الملفات المتابَعة") : loc("Dans votre sélection", "من قائمة فرصك")}</p>
          </div></header>
          {nextClosings.length ? <ul className={styles.closings}>
            {nextClosings.map(({ offer }) => (
              <li key={offer.id}><button type="button" onClick={() => setActiveId(offer.id)}>
                <div><bdi dir="ltr">{offer.source_ref}</bdi><strong>{offer.card_title || offer.title[lang]}</strong><TenderDeadline offer={offer} lang={lang}/></div>{arrow}
              </button></li>
            ))}
          </ul> : <p className={styles.panelEmpty}>{loc("Aucune date de clôture à venir.", "لا توجد آجال إغلاق قادمة.")}</p>}
        </section>
        <section className={styles.panel}>
          <header><span className={styles.panelIcon}><DashboardIcon name="folder"/></span><div>
            <h2>{loc("Suivi des réponses", "متابعة العروض")}</h2>
            <p>{loc("Avancement des dossiers suivis", "تقدّم الملفات المتابَعة")}</p>
          </div></header>
          <dl className={styles.progress}>
            {(["study", "prep", "submitted"] as const).map((stage, index) => <div key={stage}><dt><span data-stage={stage}/>{t(["statusStudy", "statusPrep", "statusSubmitted"][index])}</dt>
              <dd>{saved.filter(o => o.status === stage).length}</dd></div>)}
          </dl>
          <button type="button" className={styles.panelLink} onClick={() => selectTab("dossiers")}>{loc("Ouvrir mes dossiers", "افتح ملفاتي")}{arrow}</button>
        </section>
      </aside>
    </div>
  );


  function dossierCard(o: Opp) {
    const { state, score } = tenderDecision(o);
    return (
      <article key={o.id} className="min-w-0 rounded-xl border border-line bg-white p-3 space-y-3 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <bdi className="text-muted">{o.source_ref}</bdi>
          {score == null ? <span className="font-semibold text-muted">{verdictLabels[lang][state]}</span>
            : <bdi dir="ltr" className={styles.matchPill}>{score}/100</bdi>}
        </div>
        <h4 className="font-bold text-ink leading-snug" dir="auto"><Link className="hover:underline" href={opportunityHref(o.id)}>{o.card_title || o.title[lang]}</Link></h4>
        <div className="text-[11px] text-muted">
          {o.city} · {fmtDate(o.deadline, lang)}
        </div>
        <input
          type="text"
          defaultValue={o.note}
          onBlur={(e) => saveNote(o.id, e.target.value)}
          placeholder={t("notePlaceholder")}
          aria-label={t("notePlaceholder")}
          className="w-full bg-paper/50 border border-line rounded px-2 py-1 text-[11px] text-ink placeholder-muted focus:bg-white"
        />
        {preparationEnabled && (o.status === "study" || o.status === "prep") && <Link href={preparationHref(o)} className={styles.dossierPrep}>{loc("Préparer l’offre", "تحضير العرض")}{arrow}</Link>}
        <div className="flex items-center justify-between pt-1 text-[10px]">
          <select
            value={o.status}
            aria-label={loc("État du dossier","حالة الملف")}
            onChange={(e) => changeStatus(o.id, e.target.value as Status)}
            className="bg-paper border border-line rounded px-1.5 py-0.5 text-ink font-semibold"
          >
            <option value="study">{t("statusStudy")}</option>
            <option value="prep">{t("statusPrep")}</option>
            <option value="submitted">{t("statusSubmitted")}</option>
            <option value="lost">{t("statusLost")}</option>
          </select>
          <button
            onClick={() => setRemoveTarget(o)}
            className="text-redbrand font-bold hover:underline"
            type="button"
          >
            {t("remove")}
          </button>
        </div>
      </article>
    );
  }

  const dossiersEl = (
    <section className="space-y-4">
      <PageHeader title={loc("Mes dossiers","ملفاتي")} icon={<DashboardIcon name="folder"/>} action={<ActionLink href="/offres" tone="primary">{loc("Explorer les opportunités","استكشف الفرص")}{arrow}</ActionLink>}>
        <p>{t("dossiersSub")}</p>
      </PageHeader>
      <div className={styles.dossierBoard}>
        {(
          [
            ["study", t("colStudy"), t("emptyStudy"), "bg-amberbrand"],
            ["prep", t("colPrep"), t("emptyPrep"), "bg-terra"],
            ["submitted", t("colSubmitted"), t("emptySubmitted"), "bg-greenbrand"],
            ["lost", t("colLost"), t("emptyLost"), "bg-redbrand"],
          ] as const
        ).map(([status, label, empty, dot]) => {
          const list = saved.filter((o) => o.status === status);
          return (
            <div key={status} className="bg-paper/60 border border-line rounded-lg p-3 space-y-3">
              <div className="flex items-center justify-between pb-2 border-b border-line">
                <span className="text-xs font-bold text-ink flex items-center gap-1.5">
                  <span className={`w-2 h-2 rounded-full ${dot}`} />
                  {label}
                </span>
                <span className="text-xs font-bold text-muted">{list.length}</span>
              </div>
              <div className="space-y-3">
                {list.length === 0 ? (
                  <div className="text-center text-xs text-muted py-4">{empty}</div>
                ) : (
                  list.map(dossierCard)
                )}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );

  // ---------------------------------------------------------- profil
  const profileEl = (
    <section className="space-y-5 pb-8">
      <PageHeader title={t("profileHeading")} icon={<DashboardIcon name="building"/>} action={<ActionLink href="/dashboard?section=settings">
          {profileText("Paramètres du compte", "إعدادات الحساب")}
        </ActionLink>}>
          <p>{profileText(
            "Renseignez vos capacités pour évaluer les lots. Préparez vos justificatifs pour répondre aux consultations qui vous intéressent.",
            "أدخل قدرات شركتك لتقييم الحصص، وجهّز وثائقك للمشاركة في طلبات العروض التي تهمك.",
          )}</p>
      </PageHeader>
      {profile && <>
        <WorkspaceMetrics items={[
          {label:profileText("Identifiants administratifs saisis", "المعرّفات الإدارية المدخلة"),value:[profile.ice,profile.rc,profile.if_fiscal,profile.cnss_number].filter(Boolean).length},
          {label:profileText("Zones d’intervention", "مناطق العمل"),value:profile.regions?.length ?? 0},
          {label:profileText("Certifications déclarées", "الشهادات المصرّح بها"),value:profile.certifications?.length ?? 0},
        ]}/>
        <nav aria-label={profileText("Sections du profil", "أقسام الملف التعريفي")} className={settingsStyles.nav}>{([
          ["identity","Identité","الهوية"], ["activity","Activité et qualifications","النشاط والتأهيلات"], ["finance","Capacité financière","القدرة المالية"], ["evidence","Justificatifs","الوثائق الداعمة"],
        ] as const).map(([key,fr,ar])=><button key={key} type="button" aria-pressed={profileArea===key} onClick={()=>setProfileArea(key)}>{profileText(fr,ar)}</button>)}</nav>
      </>}
      <div hidden={profileArea==="evidence" && !!profile} className="space-y-6 rounded-2xl border border-line bg-white p-4 shadow-sm sm:p-6">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void saveProfile();
          }}
          className="space-y-5"
        >
          {profileError && <p role="alert" className="text-xs text-red-700">{profileError}</p>}
          {!profile && profileBusy && <p role="status" className="text-sm text-muted">{profileText("Chargement du profil…", "جارٍ تحميل الملف…")}</p>}
          <fieldset disabled={!profile || profileBusy} className="min-w-0 space-y-6 disabled:opacity-60 [&_input]:min-h-11 [&_select]:min-h-11">
            <section hidden={profileArea!=="identity"} aria-labelledby="profile-identity" className="space-y-3">
              <div>
                <h3 id="profile-identity" className="font-display text-xl font-bold text-ink">{profileText("Identité administrative", "الهوية الإدارية")}</h3>
                <p className="mt-1 text-sm text-muted">{profileText("Utilisez les identifiants figurant sur vos documents officiels.", "استعمل المعرّفات الواردة في وثائق شركتك الرسمية.")}</p>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
            <label className="block text-xs font-bold text-ink">
              {t("profileNameLabel")}
              <input required={profileArea==="identity"} value={fName} onChange={(e) => setFName(e.target.value)}
                className="mt-1 w-full bg-paper/50 border border-line rounded px-3 py-2 text-xs font-semibold text-ink" />
            </label>
            {([
              ["ice", "Identifiant commun de l’entreprise (ICE)", "المعرّف الموحد للمقاولة (ICE)", 32],
              ["rc", "Numéro du registre du commerce (RC)", "رقم السجل التجاري (RC)", 64],
              ["if_fiscal", "Identifiant fiscal (IF)", "المعرّف الضريبي (IF)", 32],
              ["cnss_number", "Numéro d’affiliation CNSS de l’entreprise", "رقم انخراط الشركة في الصندوق الوطني للضمان الاجتماعي", 32],
            ] as const).map(([key, fr, ar, maxLength]) => (
              <label key={key} className="block text-xs font-bold text-ink">
                {profileText(fr, ar)}
                <input dir="ltr" autoComplete="off" maxLength={maxLength} value={fIdentity[key]}
                  onChange={(event) => setFIdentity({ ...fIdentity, [key]: event.target.value })}
                  className="mt-1 w-full rounded border border-line bg-paper/50 px-3 py-2 text-sm font-semibold text-ink" />
              </label>
            ))}
              </div>
            </section>
            <section hidden={profileArea!=="activity"} aria-labelledby="profile-activity" className="space-y-3">
              <h3 id="profile-activity" className="font-display text-xl font-bold text-ink">{profileText("Activité et qualifications", "النشاط والتأهيلات")}</h3>
              <div className="grid gap-4 sm:grid-cols-2">
            <label className="block text-xs font-bold text-ink">
              {t("profileSectorLabel")}
              <select value={fSector} onChange={(e) => setFSector(e.target.value)}
                className="mt-1 w-full bg-paper/50 border border-line rounded px-3 py-2 text-xs font-semibold text-ink">
                {!fSector && <option value="">{profileText("Choisir un secteur", "اختر قطاعًا")}</option>}
                {fSector && !profileSectors.some((item) => item.code === fSector) && (profileSectors.length > 0 || !(fSector in SECTORS)) &&
                  <option value={fSector}>{fSector}</option>}
                {profileSectors.length > 0
                  ? profileSectors.map((item) => <option key={item.code} value={item.code}>{lang === "ar" ? item.label_ar : item.label_fr}</option>)
                  : (Object.keys(SECTORS) as (keyof typeof SECTORS)[]).map((key) => <option key={key} value={key}>{SECTORS[key][lang]}</option>)}
              </select>
            </label>
            <label className="block text-xs font-bold text-ink">
              {t("profileSizeLabel")}
              <select value={fSize} onChange={(e) => setFSize(e.target.value)}
                className="mt-1 w-full bg-paper/50 border border-line rounded px-3 py-2 text-xs font-semibold text-ink">
                <option value="petite">{t("sizeSmall")}</option>
                <option value="pme">{t("sizePme")}</option>
                <option value="grande">{t("sizeLarge")}</option>
              </select>
            </label>
            <label className="block text-xs font-bold text-ink">
              {t("profileCityLabel")}
              <input value={fRegions} onChange={(e) => setFRegions(e.target.value)} placeholder="Casablanca, Rabat"
                className="mt-1 w-full bg-paper/50 border border-line rounded px-3 py-2 text-xs font-semibold text-ink" />
            </label>
            <label className="block text-xs font-bold text-ink">
              {t("certsLabel")}
              <input value={fCerts} onChange={(e) => setFCerts(e.target.value)} placeholder="ISO 9001, ISO 14001"
                className="mt-1 w-full bg-paper/50 border border-line rounded px-3 py-2 text-xs font-semibold text-ink" />
            </label>
            <label className="block text-xs font-bold text-ink">
              {t("qualifLabel")}
              <input value={fQualif} onChange={(e) => setFQualif(e.target.value)} placeholder="Classe II — Travaux publics"
                className="mt-1 w-full bg-paper/50 border border-line rounded px-3 py-2 text-xs font-semibold text-ink" />
            </label>
            <label className="block text-xs font-bold text-ink">
              {t("expLabel")}
              <input type="number" min={0} value={fExp} onChange={(e) => setFExp(e.target.value)}
                className="mt-1 w-full bg-paper/50 border border-line rounded px-3 py-2 text-xs font-semibold text-ink" />
            </label>
            <label className="block text-xs font-bold text-ink">
              {t("profileKeywordsLabel")}
              <input value={fKeywords} onChange={(e) => setFKeywords(e.target.value)} placeholder="maintenance, informatique"
                className="mt-1 w-full bg-paper/50 border border-line rounded px-3 py-2 text-xs font-semibold text-ink" />
            </label>
              </div>
            </section>
            <section hidden={profileArea!=="finance"} aria-labelledby="profile-finance" className="space-y-3">
              <div>
                <h3 id="profile-finance" className="font-display text-xl font-bold text-ink">{profileText("Capacité financière", "القدرة المالية")}</h3>
                <p className="mt-1 text-sm text-muted">{profileText("Indiquez la fourchette de marchés que vous visez et le montant de la caution que vous pouvez mobiliser par lot.", "حدّد نطاق قيمة الصفقات التي تستهدفها ومبلغ الضمان الذي يمكنك توفيره لكل حصة.")}</p>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <label className="block text-xs font-bold text-ink">
                  {t("budgetMin")}
                  <input type="number" min={0} step="0.01" value={fBudgetMin} onChange={(e) => setFBudgetMin(e.target.value)}
                    className="mt-1 w-full rounded border border-line bg-paper/50 px-3 py-2 text-sm font-semibold text-ink" />
                </label>
                <label className="block text-xs font-bold text-ink">
                  {t("budgetMax")}
                  <input type="number" min={0} step="0.01" value={fBudgetMax} onChange={(e) => setFBudgetMax(e.target.value)}
                    className="mt-1 w-full rounded border border-line bg-paper/50 px-3 py-2 text-sm font-semibold text-ink" />
                </label>
                <label className="block text-xs font-bold text-ink">
                  {t("profileGuaranteeLabel")}
                  <input type="number" min={0} max={2147483647} step={1} value={fGuarantee} onChange={(e) => setFGuarantee(e.target.value)}
                    className="mt-1 w-full rounded border border-line bg-paper/50 px-3 py-2 text-sm font-semibold text-ink" />
                  <span className="mt-1 block font-normal text-muted">{t("profileGuaranteeHint")}</span>
                </label>
              </div>
            </section>
          </fieldset>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
            <span className="text-xs text-muted">{t("profileNote")}</span>
            <button type="submit" disabled={!profile || profileBusy}
              className="min-h-11 rounded-lg bg-greenbrand px-5 text-sm font-bold text-white shadow-sm hover:bg-[#18553f] disabled:opacity-50">
              {profileBusy && profile ? profileText("Enregistrement…", "جارٍ الحفظ…") : t("saveProfileBtn")}
            </button>
          </div>
        </form>
      </div>
      {profile && profileArea==="evidence" && <CompanyEvidence lang={lang} vaultEnabled={preparationEnabled} />}
    </section>
  );

  // ---------------------------------------------------------- alertes
  const alertsEl = (
    <section className={styles.digest} aria-labelledby="alerts-heading">
      <PageHeader title={loc("Alertes et synthèses", "التنبيهات والملخصات")} id="alerts-heading" icon={<DashboardIcon name="bell"/>}
        action={preparationEnabled && <ActionLink href="/preparation?view=alerts">{loc("Rappels de dossier", "تذكيرات الملفات")}{arrow}</ActionLink>}>
        <p>{loc("Consultez les opportunités repérées dans votre veille quotidienne.", "اطّلع على الفرص التي رصدتها المتابعة اليومية.")}</p>
      </PageHeader>
      <div className={settingsStyles.layout}>
      <Card id="daily-digest" title={loc("Dernière synthèse", "آخر ملخص")} icon={<DashboardIcon name="bell"/>}
        action={digestInfo?.date && <time className="text-sm text-muted" dateTime={digestInfo.date}>{fmtDate(digestInfo.date,lang)}</time>}>
        {loading ? <StateMessage state="loading" title={loc("Chargement de la synthèse…", "جارٍ تحميل الملخص…")}/>
          : apiError ? <StateMessage state="error" title={loc("La synthèse est temporairement indisponible.", "الملخص غير متاح مؤقتًا.")}>
            <Button onClick={() => window.location.reload()}>{loc("Réessayer", "إعادة المحاولة")}</Button>
          </StateMessage>
          : digestInfo?.lines.length ? <ul className={styles.digestItems}>
          {digestInfo.lines.map(item => {
            const offer = opps.find(o => o.id === item.reference);
            const decision = offer ? tenderDecision(offer) : null;
            return <li key={item.reference}>
              <div><bdi dir="ltr">{offer?.source_ref || item.reference}</bdi><h3>{offer?.card_title || item.objet || item.reference}</h3></div>
              {decision?.score != null && <bdi dir="ltr" className={styles.matchPill}>{decision.score}/100</bdi>}
              <Link href={opportunityHref(item.reference)} className={styles.dossierPrep}>{loc("Ouvrir le dossier", "افتح الملف")}{arrow}</Link>
            </li>;
          })}
        </ul> : <StateMessage title={loc("Aucune opportunité dans la synthèse du jour.", "لا توجد فرص في ملخص اليوم.")}>
          <ActionLink href="/offres">{loc("Consulter les opportunités","عرض الفرص")}</ActionLink>
        </StateMessage>}
      </Card>
      {authenticated && <DigestDelivery lang={lang}/>}
      </div>
    </section>
  );

  // ---------------------------------------------------------- drawer
  const drawerEl = activeOpp ? <OpportunityReview key={activeOpp.id} offer={activeOpp} lang={lang} saving={savingId!==null}
    onClose={()=>setActiveId(null)} onSave={()=>requestFollow(activeOpp)}/> : null;

  // ---------------------------------------------------------- render
  const preparationSteps = lang === "fr"
    ? [
        "Synchronisation de votre entreprise et de son profil",
        "Analyse des offres documentées correspondantes",
        "Préparation de votre sélection et de vos alertes",
      ]
    : [
        "مزامنة شركتك وملفها التعريفي",
        "تحليل العروض الموثّقة المطابقة",
        "تجهيز قائمتك المختارة وتنبيهاتك",
      ];

  const openingPage = !apiError && (loading && (tab === "feed" || tab === "dossiers") ||
    tab === "feed" && initStatus === "running");
  return (
    <div className={`client-workspace ${styles.workspace}`} dir={ar ? "rtl" : "ltr"} lang={lang} data-company-workspace>
      <a className={styles.skip} href="#dashboard-content">{loc("Aller au contenu", "انتقل إلى المحتوى")}</a>
      <CompanySidebar lang={lang} tab={tab} catalog={catalog} selectTab={selectTab} savedCount={saved.length} companyName={companyName}/>
      <div className={styles.content}>
      {headerEl}

      <main className={styles.main} id="dashboard-content" data-loading={openingPage || undefined} aria-busy={openingPage || undefined}>
        {apiError && (tab === "feed" || tab === "dossiers") && (
          <section role="alert" className="rounded-lg border border-line bg-white p-5">
            <p>{lang === "fr" ? "Les opportunités sont temporairement indisponibles." : "الفرص غير متاحة مؤقتًا."}</p>
            <button type="button" className="review-secondary mt-3" onClick={() => window.location.reload()}>
              {lang === "fr" ? "Réessayer" : "إعادة المحاولة"}
            </button>
          </section>
        )}
        {loading && !apiError && (tab === "feed" || tab === "dossiers") && (
          <BrandLoader compact label={tab === "dossiers" ? loc("Chargement de vos dossiers…", "جارٍ تحميل ملفاتك…") : loc("Chargement des opportunités…", "جارٍ تحميل الفرص…")}/>
        )}
        {tab === "feed" && !apiError && initStatus === "running" && <BrandLoader compact
          label={loc("Préparation de votre espace CapMarchés…", "جارٍ تجهيز مساحة CapMarchés الخاصة بك…")} showProgress steps={preparationSteps}/>}
        {tab === "feed" && !apiError && initStatus === "error" && (
          <div role="alert" className="rounded-lg border border-line bg-white p-4 text-sm text-ink">
            {lang === "fr"
              ? "La première analyse n’a pas abouti. Contactez CapMarchés pour relancer la préparation."
              : "تعذّر إتمام التحليل الأول. تواصل مع CapMarchés لإعادة تشغيله."}
          </div>
        )}
        {tab === "feed" && !loading && !apiError && initStatus === "ready" && (
          <>
            {catalog ? <><PageHeader id="catalog-title" title={loc("Opportunités", "الفرص")} icon={<DashboardIcon name="search"/>}>
              <p>{loc("Recherchez les marchés analysés pour votre entreprise et comparez les échéances.", "ابحث عن الصفقات المحلّلة لشركتك وقارن آجالها.")}</p>
            </PageHeader>{feedEl}</> : <DashboardOverview lang={lang} company={companyName} recommendations={relevant.slice(0, 3).map(offerRow)}
              relevantCount={relevant.length} closings={nextClosings.map(({ offer }) => offer)} closingCount={closingWeek.length}
              summary={overview} summaryState={overviewState}/>}
          </>
        )}
        {tab === "dossiers" && !loading && !apiError && dossiersEl}
        {tab === "profile" && profileEl}
        {tab === "alerts" && alertsEl}
        {tab === "settings" && <CompanySettings lang={lang}/>}
      </main>

      <footer className={styles.footer}>{t("footer")}</footer>
      </div>

      {drawerEl}
      {removeTarget && <ConfirmDialog title={loc("Retirer cette opportunité de Mes dossiers ?", "إزالة هذه الفرصة من ملفاتي؟")}
        confirm={t("remove")} cancel={loc("Annuler", "إلغاء")} onClose={() => setRemoveTarget(null)}
        onConfirm={() => { setRemoveTarget(null); void toggleSave(removeTarget); }}/> }


      {toast && (
        <div role="status" className={styles.toast}>
          {toast}
        </div>
      )}
    </div>
  );
}
