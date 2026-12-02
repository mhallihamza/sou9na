"use client";

import BrandLoader from "@/app/brand-loader";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { decisionAmounts, formatDeadline, formatMoney, formatRegion, sourceHref } from "@/lib/tender-presentation";
import { getAuth } from "@/app/lib";
import BidMargin from "@/components/bid-margin";
import PreparationLink, { preparationHref } from "@/components/preparation-link";
import DecisionBrief from "@/components/decision-brief";
import ReviewPlan from "@/components/review-plan";
import OfferOverview from "@/components/offer-overview";
import styles from "@/components/tender-workspace.module.css";
import CompanyPage from "@/components/company-page";
import { loginHref } from "@/lib/session-destination";
import PenaltySummary, { isDelayPenalty } from "@/components/penalty-summary";
import SourceReference from "@/components/source-reference";
import OpportunityLots from "@/components/opportunity-lots";
import SubmissionPlan, { hasSubmissionPlan } from "@/components/submission-plan";
import type { Lang, Opportunity, OpportunityAction, OpportunityDetail } from "@/lib/types";
import { ActionLink, Card, PageHeader, StateMessage, Button, ConfirmDialog } from "@/components/cap-ui";
import { preparation } from "@/lib/preparation";
import TenderEligibility from "@/components/tender-eligibility";

const T: Record<Lang, Record<string, string>> = {
  fr: {
    back: "Tableau de bord",
    langSwitch: "العربية",
    loading: "Ouverture du dossier…",
    missingRef: "Référence d’offre manquante.",
    unavailable: "Dossier indisponible",
    backBoard: "Retour au tableau de bord",
    deadline: "Date limite",
    estimate: "Estimation",
    guarantee: "Caution provisoire",
    confidence: "Confiance documentaire",
    confEleve: "Élevée",
    confMoyen: "Moyenne",
    confFaible: "Faible",
    notRequired: "Non exigée",
    outOfBudget: "Hors budget",
    match: "Match",
    lot: "Lot",
    verdictGo: "À préparer",
    verdictStudy: "À étudier",
    verdictNogo: "À écarter",
    tabDecision: "Décision",
    tabLots: "Lots",
    tabRequirements: "Exigences",
    tabAnalysis: "Risques et plan",
    tabDocuments: "Documents",
    decisionTitle: "Décision de soumission",
    verifyShort: "À vérifier",
    quantities: "quantités",
    checklist: "pièces à remettre",
    requirementsTitle: "Exigences et pièces à remettre",
    requirementsEmpty: "Les pièces à remettre restent à établir à partir des documents officiels.",
    checksTitle: "Points à vérifier dans le dossier",
    checksEmpty: "Aucun point supplémentaire consigné dans cette analyse.",
    evidenceTitle: "Justifications et références",
    docsTitle: "Documents du dossier",
    docsEmpty: "Aucune pièce indexée. Le bouton ZIP permet de récupérer le dossier officiel.",
    sectionsTitle: "Articles extraits du dossier",
    article: "Extrait",
    actionsTitle: "Actions du dossier",
    save: "Suivre",
    saved: "Dossier suivi",
    zipButton: "Télécharger le dossier ZIP",
    pdfButton: "Télécharger le rapport PDF",
    zipShort: "ZIP ↓",
    retrieving: "Récupération…",
    preparing: "Préparation du PDF…",
    official: "Consulter l’avis officiel ↗",
    zipWait: "La récupération initiale du dossier officiel peut prendre quelques instants.",
    downloadFail: "Le document n’a pas pu être téléchargé.",
    saveFail: "Le suivi du dossier n’a pas pu être mis à jour.",
    page: "p.",
  },
  ar: {
    back: "لوحة التحكم",
    langSwitch: "Français",
    loading: "جارٍ فتح الملف…",
    missingRef: "مرجع العرض مفقود.",
    unavailable: "الملف غير متاح",
    backBoard: "العودة إلى لوحة التحكم",
    deadline: "آخر أجل",
    estimate: "التقدير",
    guarantee: "الكفالة المؤقتة",
    confidence: "موثوقية المستندات",
    confEleve: "عالية",
    confMoyen: "متوسطة",
    confFaible: "منخفضة",
    notRequired: "غير مطلوبة",
    outOfBudget: "خارج الميزانية",
    match: "التوافق",
    lot: "الحصة",
    verdictGo: "تقديم",
    verdictStudy: "للدراسة",
    verdictNogo: "لا يقدم",
    tabDecision: "القرار",
    tabLots: "الحصص",
    tabRequirements: "المتطلبات",
    tabAnalysis: "المخاطر وخطة التحضير",
    tabDocuments: "الوثائق",
    decisionTitle: "قرار التقديم",
    verifyShort: "للتحقق",
    quantities: "الكميات",
    checklist: "الوثائق المطلوبة",
    requirementsTitle: "المتطلبات والوثائق المطلوبة",
    requirementsEmpty: "الوثائق المطلوبة مستنتجة من الملفات الرسمية.",
    checksTitle: "نقاط يجب التحقق منها في الملف",
    checksEmpty: "لا توجد نقاط إضافية مسجلة في هذا التحليل.",
    evidenceTitle: "التبريرات والمراجع",
    docsTitle: "وثائق الملف",
    docsEmpty: "لا توجد وثيقة مفهرسة. زر ZIP يسمح باسترجاع الملف الرسمي.",
    sectionsTitle: "المقتطفات المستخرجة من الملف",
    article: "مقتطف",
    actionsTitle: "إجراءات الملف",
    save: "متابعة الملف",
    saved: "الملف متابع",
    zipButton: "تنزيل ملف ZIP",
    pdfButton: "تنزيل التقرير PDF",
    zipShort: "ZIP ↓",
    retrieving: "جارٍ الاسترجاع…",
    preparing: "جارٍ إعداد PDF…",
    official: "الاطلاع على الإعلان الرسمي ↗",
    zipWait: "قد يستغرق استرجاع الملف الرسمي الأولي بضع لحظات.",
    downloadFail: "تعذر تنزيل المستند.",
    saveFail: "تعذر تحديث متابعة الملف.",
    page: "ص.",
  },
};

const actionLabels: Record<Lang, Record<OpportunityAction["status"], string>> = {
  fr: {
    published: "Publié",
    document: "Exigence du dossier",
    verify: "À confirmer",
    decision: "Décision conseillée",
    risk: "Point d’attention",
    recommendation: "Action recommandée",
  },
  ar: {
    published: "منشور",
    document: "شرط في الملف",
    verify: "للتأكيد",
    decision: "القرار المقترح",
    risk: "نقطة انتباه",
    recommendation: "الإجراء الموصى به",
  },
};

function sourceCaption(item: OpportunityAction, lang: Lang) {
  const t = T[lang];
  return [
    item.source.filename || item.source.reference,
    item.source.article,
    item.source.pages ? `${t.page} ${item.source.pages}` : null,
  ].filter(Boolean).join(" · ");
}

function ActionCard({ item, reference, lang, expanded = false }: { item: OpportunityAction; reference: string; lang: Lang; expanded?: boolean }) {
  const t = T[lang];
  const attention = item.status === "risk" || item.status === "verify";
  const source = sourceCaption(item, lang);
  const href = item.source.filename ? sourceHref(reference, item.source.filename, item.source.pages) : item.source.url;
  const lines = item.action.split(" • ");

  return (
    <article className={expanded ? "pb-1" : `rounded-xl border p-5 ${attention ? "border-amberbrand/25 bg-amberbg/50" : "border-line/80 bg-surface"}`}>
      {!expanded && (
        <>
          <p className={`text-xs font-bold ${attention ? "text-amberbrand" : "text-greenbrand"}`}>
            {actionLabels[lang][item.status]}
          </p>
          <h3 className="premium-title mt-1 text-base font-bold text-ink">{item.title}</h3>
        </>
      )}
      {isDelayPenalty(item) ? <PenaltySummary item={item} lang={lang}/> : lines.length > 1 ? (
        <ul className="mt-2 list-disc space-y-1 ps-4 text-sm leading-relaxed text-ink/80">
          {lines.map((line, index) => <li key={index}>{line}</li>)}
        </ul>
      ) : (
        <p className="mt-2 text-sm leading-relaxed text-ink/80">{item.action}</p>
      )}
      <div className="mt-3 break-words text-xs text-muted">{item.source.filename
        ? <SourceReference source={item.source} reference={reference} lang={lang}
            excerpt={item.excerpt ?? (item.status === "document" ? item.action : undefined)}/>
        : href ? <a className="text-greenbrand underline" href={href}>{source}</a> : source}</div>
      {!expanded && attention && <span className="sr-only">{t.verifyShort}</span>}
    </article>
  );
}

const sectionTitle = "premium-title text-2xl font-semibold text-ink";
const secondary = "premium-btn premium-btn-secondary w-full";

function PreparationProgress({ offer, lang }: {offer:Opportunity;lang:Lang}) {
  const [summary,setSummary]=useState<{progress?:{completed:number;total:number};audit:{severity:string;code:string;message:string}[]}|null>();
  const [unavailable,setUnavailable]=useState(false);
  const lot=offer.multi_lot?offer.best_lot:0;
  const ar=lang==="ar";
  useEffect(()=>{
    if(lot==null)return;
    let active=true;
    const query=new URLSearchParams({reference:offer.id,lot:String(lot)});
    void preparation<typeof summary>(`/rooms?${query}`).then(value=>{if(active)setSummary(value);})
      .catch(()=>{if(active)setUnavailable(true);});
    return()=>{active=false;};
  },[offer.id,lot]);
  if(lot==null)return <p className="text-sm text-muted">{ar?"اختر حصة لعرض تقدّم التحضير.":"Sélectionnez un lot pour consulter son avancement."}</p>;
  if(unavailable)return <p className="text-sm text-muted">{ar?"تعذّر تحميل تقدّم التحضير.":"Avancement de préparation indisponible."}</p>;
  if(summary===undefined)return <p className="text-sm text-muted" role="status">{ar?"جارٍ تحميل التقدّم…":"Chargement de l’avancement…"}</p>;
  if(!summary)return <p className="text-sm text-muted">{ar?"لم يبدأ تحضير هذه الصفقة بعد.":"Aucun dossier de préparation ouvert pour cette consultation."}</p>;
  const pending=summary.audit.filter(issue=>issue.severity==="blocker");
  return <div className="space-y-2 mb-3">
    {summary.progress && <p className="text-sm"><strong><bdi>{summary.progress.completed} / {summary.progress.total}</bdi></strong> {ar?"متطلبات إلزامية معالجة":"exigences obligatoires traitées"}</p>}
    {pending.length>0 && <p className="text-sm text-muted">{pending.length} {ar?"نقاط مانعة قبل المراجعة النهائية":"points bloquants avant la revue finale"}</p>}
  </div>;
}

export default function OfferDetail({ reference }: { reference: string }) {
  const [lang, setLang] = useState<Lang>("fr");
  const [detail, setDetail] = useState<OpportunityDetail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"zip" | "pdf" | null>(null);
  const [downloadError, setDownloadError] = useState<{ kind: "zip" | "pdf"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [draftNote,setDraftNote] = useState<string | null>(null);
  const [notice,setNotice] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [activeSection,setActiveSection] = useState("decision");
  const [saveError, setSaveError] = useState<"follow" | "note" | null>(null);

  const t = (key: string) => T[lang][key] ?? key;

  useEffect(() => {
    const sync = () => setActiveSection(window.location.hash.slice(1) || "decision");
    sync();
    window.addEventListener("hashchange",sync);
    return () => window.removeEventListener("hashchange",sync);
  },[reference]);

  useEffect(() => {
    const saved: Lang = window.localStorage.getItem("sou9na-lang") === "ar" ? "ar" : "fr";
    setLang(saved);
    document.documentElement.lang = saved;
    document.documentElement.dir = saved === "ar" ? "rtl" : "ltr";

    if (!getAuth()) {
      window.location.replace(loginHref(window.location.pathname, window.location.search));
      return;
    }

    let controller: AbortController | undefined;
    function refresh() {
      if (controller) return;
      const request = new AbortController();
      controller = request;
      const signal = AbortSignal.any([request.signal, AbortSignal.timeout(25_000)]);
      api.opportunityDetail(reference, signal).then((result) => {
        if (request.signal.aborted) return;
        setDetail(result);
        setError("");
      }).catch(() => {
        if (!request.signal.aborted) setError(T[saved].unavailable);
      }).finally(() => {
        if (controller === request) controller = undefined;
      });
    }
    refresh();
    window.addEventListener("focus", refresh);
    return () => {
      controller?.abort();
      window.removeEventListener("focus", refresh);
    };
  }, [reference, loadAttempt]);

  function toggleLang() {
    const next: Lang = lang === "fr" ? "ar" : "fr";
    setLang(next);
    window.localStorage.setItem("sou9na-lang", next);
    document.documentElement.lang = next;
    document.documentElement.dir = next === "ar" ? "rtl" : "ltr";
  }

  async function download(kind: "zip" | "pdf") {
    if (busy) return;
    setBusy(kind);
    setDownloadError(null);
    try {
      await (kind === "zip" ? api.downloadArchive(reference) : api.downloadReport(reference));
    } catch (err) {
      setDownloadError({ kind, text: err instanceof Error ? err.message : t("downloadFail") });
    } finally {
      setBusy(null);
    }
  }

  const ar = lang === "ar";
  const dossierLabel = ar ? "الملف الكامل" : "Dossier complet";
  const companySession = getAuth()?.role === "entreprise";
  if (!detail) return <CompanyPage lang={lang} onLanguage={toggleLang} section="offers" label={dossierLabel} company={companySession} loading={!error}>
    {!error ? <BrandLoader compact label={t("loading")}/> : <section className={styles.hero}>
      <div>
        <div className={styles.metadata}><bdi dir="ltr">{reference}</bdi></div>
        <h1>{dossierLabel}</h1>
        <p role="alert">{t("unavailable")}</p>
      </div>
      <div className={styles.heroActions}>
        <Button onClick={() => { setError(""); setLoadAttempt(attempt => attempt + 1); }}>{ar ? "إعادة المحاولة" : "Réessayer"}</Button>
        <Link className={styles.follow} href="/offres">{ar ? "العودة إلى العروض" : "Retour aux offres"}</Link>
      </div>
    </section>}
  </CompanyPage>;

  const { company, opportunity: o, analysis: a, documents, sections } = detail;

  async function toggleSaved() {
    setSaving(true);
    setSaveError(null);
    try {
      await api.save(company.company_id, o.id, !o.saved);
      setDetail((current) => current && {
        ...current,
        opportunity: { ...current.opportunity, saved: !o.saved },
      });
    } catch {
      setSaveError("follow");
    } finally {
      setSaving(false);
    }
  }

  const actions = a.actions || [];
  const decisions = actions.filter(item => item.status === "decision" && (!o.multi_lot || item.lot == null || item.lot === o.best_lot));
  const requirements = actions.filter(item => item.status === "document");
  const { estimate } = decisionAmounts(o);
  const showSubmission = hasSubmissionPlan(o, actions);
  async function saveDecisionNote() {
    if (draftNote === null || saving) return;
    const note = draftNote.trim();
    setSaving(true);
    setSaveError(null);
    setNotice("");
    try {
      await api.update(company.company_id,o.id,undefined,note);
      setDetail(current => current && {...current,opportunity:{...current.opportunity,saved:true,note}});
      setDraftNote(null);
      setNotice(lang === "ar" ? "حُفظت الملاحظة في الملفات المتابَعة." : "Note enregistrée dans les dossiers suivis.");
    } catch { setSaveError("note"); }
    finally { setSaving(false); }
  }
  const tabs = [
    ["decision", ar ? "نظرة عامة" : "Vue d’ensemble"],
    ...(companySession ? [["eligibilite", ar ? "الأهلية" : "Éligibilité"]] : []),
    ...(showSubmission ? [["depot", ar ? "خطوات الإيداع" : "Plan de dépôt"]] : []),
    ["analyse", t("tabAnalysis")],
    ...(o.multi_lot ? [["lots", t("tabLots")]] : []),
    ["exigences", t("tabRequirements")],
    ["documents", t("tabDocuments")],
  ];
  const visibleSection = tabs.some(([key]) => key === activeSection) ? activeSection : "decision";

  return (
    <CompanyPage lang={lang} onLanguage={toggleLang} section="offers" label={dossierLabel} company={companySession} companyId={company.company_id} companyName={company.nom}>
        <header className={styles.hero}>
          <div>
            <div className={styles.metadata}>
              <span>{dossierLabel}</span>
              <bdi dir="ltr">{o.source_ref}</bdi>
              {o.city && <bdi>{formatRegion(o.city)}</bdi>}
            </div>
            <PageHeader embedded title={<bdi>{o.card_title || o.title[lang]}</bdi>}>
              <p><bdi>{o.buyer[lang] || o.buyer.fr}</bdi></p>
            </PageHeader>
          </div>
          <div className={styles.heroActions}>
            {companySession && <PreparationLink lang={lang} offer={o} className={styles.download}/>}
            <Button disabled={!!busy} onClick={() => void download("zip")}>
              {busy === "zip" ? t("retrieving") : t("zipButton")}
            </Button>
            <button type="button" className={styles.follow} disabled={saving} aria-pressed={o.saved} onClick={() => {
              if (o.saved) setConfirmRemove(true);
              else void toggleSaved();
            }}>
              {o.saved ? t("saved") : t("save")}
            </button>
          </div>
          {downloadError?.kind === "zip" && <p role="alert" className={styles.heroFeedback}>{downloadError.text}</p>}
          {saveError === "follow" && <p role="alert" className={styles.heroFeedback}>{t("saveFail")}</p>}
          {busy === "zip" && <p role="status" className={styles.heroFeedback}>{t("zipWait")}</p>}
          <dl className={styles.facts}>
            <div><dt>{ar ? "أجل الإيداع" : "Clôture du dépôt"}</dt><dd><bdi>{formatDeadline(o.deadline, o.deadline_time, lang)}</bdi></dd></div>
            <div><dt>{ar ? "التقدير المنشور" : "Estimation publiée"}{o.multi_lot && o.best_lot != null ? ` · ${ar ? "الحصة" : "Lot"} ${o.best_lot}` : ""}</dt>
              <dd><bdi>{estimate == null ? (ar ? "غير محدد" : "Non établie") : formatMoney(estimate, lang)}</bdi></dd></div>
            {o.multi_lot && !!o.lots?.length && <div><dt>{ar ? "الحصص" : "Lots identifiés"}</dt><dd><a href="#lots">{o.lots.length}</a></dd></div>}
          </dl>
        </header>

        <nav aria-label={ar ? "أقسام الملف" : "Sections du dossier"} className={styles.toc}>
          {tabs.map(([id, label]) => <a key={id} href={"#" + id} aria-current={visibleSection===id?"location":undefined} onClick={event=>{
            event.preventDefault();
            window.history.pushState(null,"","#"+id);
            setActiveSection(id);
          }}>{label}</a>)}
        </nav>

        <div hidden={visibleSection!=="decision"}>
        <section id="decision" className="space-y-4">
          <div className={styles.analysisSections}>
            <DecisionBrief offer={o} lang={lang} analysis={a} overview/>
          </div>
          <OfferOverview offer={o} actions={actions} lang={lang}/>
          {companySession && <Card title={ar?"مساحة إعداد العرض":"Espace de préparation"}>
            <PreparationProgress offer={o} lang={lang}/>
            <nav aria-label={ar?"أقسام إعداد العرض":"Sections de préparation"} className="flex flex-wrap gap-2">
              {([
                ["overview","Avancement","التقدّم"],["papers","Pièces administratives","الوثائق الإدارية"],
                ["technical","Proposition technique","العرض التقني"],["price","Proposition financière","العرض المالي"],
                ["review","Contrôle final","المراجعة النهائية"],["submission","Suivi du dépôt","تتبّع الإيداع"],
              ] as const).map(([key,fr,arabic])=><ActionLink key={key} href={preparationHref(o,key)} tone={key==="overview"?"primary":"secondary"}>{ar?arabic:fr}</ActionLink>)}
            </nav>
          </Card>}
          {o.official_title && o.card_title && o.official_title !== o.card_title && <details className={styles.officialTitle}>
            <summary>{ar ? "عنوان الإعلان الرسمي" : "Intitulé de l’avis officiel"}</summary>
            <p dir="auto">{o.official_title}</p>
          </details>}
          <BidMargin key={o.id} offer={o} lang={lang} onNote={line=>{
            setDraftNote(prev=>[prev ?? o.note,line].filter(Boolean).join("\n"));
            setNotice("");
            document.getElementById("decision-note")?.focus();
          }}/>
          {a.score_note && <p className="text-sm text-muted">{a.score_note}</p>}
        </section>
        </div>
        <div hidden={visibleSection!=="analyse"}>
          <section id="analyse" className="min-w-0 space-y-4" aria-label={t("tabAnalysis")}>
            <ReviewPlan detail={detail} lang={lang} overview/>
          {decisions.length > 0 && (
            <div className="grid gap-3 xl:grid-cols-2">
              {decisions.map((item, index) => <ActionCard reference={o.id} key={index} item={item} lang={lang} />)}
            </div>
          )}
          </section>
        </div>

        {companySession && <div hidden={visibleSection!=="eligibilite"}><TenderEligibility offer={o} lang={lang}/></div>}
        {showSubmission && <div hidden={visibleSection!=="depot"}>
          <SubmissionPlan key={o.id} offer={o} actions={actions} lang={lang}/>
          {companySession&&<div className="mt-3"><ActionLink href={preparationHref(o,"submission")}>{ar?"تتبّع الإيداع":"Ouvrir le suivi du dépôt"}</ActionLink></div>}
        </div>}

        <div>
            {o.multi_lot && (
              <div hidden={visibleSection!=="lots"}><section id="lots"><OpportunityLots reference={o.id} lots={o.lots ?? []} lang={lang} /></section></div>
            )}

            <div hidden={visibleSection!=="exigences"}><section id="exigences" className="space-y-3">
              <h2 className={sectionTitle}>{t("requirementsTitle")}</h2>
              {requirements.length > 0 ? (
                <div className="premium-surface-flat divide-y divide-line/80">
                  {requirements.map((item, index) => (
                    <details key={index}>
                      <summary className="cursor-pointer px-4 py-3 text-sm font-semibold text-ink hover:bg-paper/60">
                        {item.title}{item.lot != null && <span className="ms-2 font-normal">{ar ? "الحصة" : "Lot"} {item.lot}</span>}
                        <span className="ms-2 inline-block text-xs font-normal text-muted">{sourceCaption(item, lang)}</span>
                      </summary>
                      <div className="px-4 pb-3"><ActionCard reference={o.id} item={item} lang={lang} expanded /></div>
                    </details>
                  ))}
                </div>
              ) : (
                <StateMessage title={t("requirementsEmpty")}/>
              )}
            </section></div>

              {!!a.evidence?.length && (
                <details className="premium-surface-flat">
                  <summary className="cursor-pointer px-5 py-4 text-sm font-bold text-greenbrand">{t("evidenceTitle")}</summary>
                  <ul className="divide-y divide-line/80 border-t border-line/80 px-5">
                    {a.evidence.map((item, index) => (
                      <li className="py-3 text-sm" key={index}>
                        <p>{item.constat}</p>
                        <p className="mt-1 text-xs text-muted">
                          {item.reference && /\.pdf$/i.test(item.reference) ? <a className="text-greenbrand underline" href={sourceHref(o.id, item.reference, item.pages)}>
                            {[item.reference, item.article, item.pages && t("page") + " " + item.pages].filter(Boolean).join(" · ")}
                          </a> : item.reference}
                        </p>
                      </li>
                    ))}
                  </ul>
                </details>
              )}

            <div hidden={visibleSection!=="documents"}><section id="documents" className="space-y-4">
              <h2 className={sectionTitle}>{t("docsTitle")}</h2>
              {documents.length > 0 ? (
                <ul className="premium-surface-flat divide-y divide-line/80">
                  {documents.map((doc, index) => (
                    <li key={index}>
                      {/\.(pdf|docx|xlsx)$/i.test(doc.filename) ? <a className="block break-words p-4 text-sm font-semibold text-greenbrand underline" href={sourceHref(o.id, doc.filename)}>
                        {doc.filename}
                      </a> : <button type="button" disabled={!!busy} onClick={() => void download("zip")} className="p-4 text-sm text-greenbrand underline">
                        {doc.filename} · {t("zipButton")}
                      </button>}
                    </li>
                  ))}
                </ul>
              ) : (
                <StateMessage title={t("docsEmpty")}/>
              )}
              {sections.length > 0 && (
                <details className="premium-surface-flat">
                  <summary className="cursor-pointer px-5 py-4 text-sm font-bold text-greenbrand">{t("sectionsTitle")}</summary>
                  <ul className="divide-y divide-line/80 border-t border-line/80 px-5">
                    {sections.map((sec, index) => (
                      <li key={index} className="py-3">
                        <p className="text-sm font-semibold">{sec.titre || sec.numero || t("article")}</p>
                        <p className="text-xs text-muted"><a className="text-greenbrand underline" href={sourceHref(o.id, sec.filename, sec.pages)}>{sec.filename}{sec.pages ? ` · ${sec.pages}` : ""}</a></p>
                        <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-ink/80">{sec.texte}</p>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </section></div>

          <aside hidden={visibleSection!=="decision"} aria-label={t("actionsTitle")} className="space-y-4 mt-4">
            <section className="premium-surface p-5">
              <h2 className="premium-title text-xl font-semibold">{lang==="ar"?"متابعة القرار":"Suivi de la décision"}</h2>
              <label htmlFor="decision-note" className="mt-4 block text-sm font-semibold">{lang==="ar"?"ملاحظة الفريق":"Note de l’équipe"}</label>
              <textarea id="decision-note" rows={3} className="decision-note" value={draftNote ?? o.note} disabled={saving}
                onChange={e=>{setDraftNote(e.target.value);setNotice("");}}
                placeholder={lang==="ar"?"المسؤول والخطوة المتفق عليها…":"Responsable et prochaine étape convenue…"}/>
              <button type="button" className="evidence-anchor" disabled={saving || draftNote===null || draftNote.trim()===o.note}
                onClick={()=>void saveDecisionNote()}>{lang==="ar"?"حفظ الملاحظة":"Enregistrer la note"}</button>
              {notice && <p role="status" className="text-xs text-greenbrand">{notice}</p>}
              <div className="mt-5 grid gap-2.5">
                <button type="button" className={secondary} disabled={!!busy} onClick={() => void download("pdf")}>
                  {busy === "pdf" ? t("preparing") : t("pdfButton")}
                </button>
              </div>


              {downloadError?.kind === "pdf" && <p role="alert" className="premium-alert mt-4">{downloadError.text}</p>}
              {saveError === "note" && <p role="alert" className="premium-alert mt-4">{t("saveFail")}</p>}

              {o.url && (
                <a href={o.url} target="_blank" rel="noreferrer" className="mt-5 block text-center text-xs font-semibold text-greenbrand underline underline-offset-4">
                  {t("official")}
                </a>
              )}
            </section>
          </aside>
        </div>
        {confirmRemove && <ConfirmDialog title={ar ? "إزالة هذه الفرصة من ملفاتي؟" : "Retirer cette opportunité de Mes dossiers ?"}
          confirm={ar ? "إزالة" : "Retirer"} cancel={ar ? "إلغاء" : "Annuler"}
          onClose={() => setConfirmRemove(false)} onConfirm={() => { setConfirmRemove(false); void toggleSaved(); }}/>}
    </CompanyPage>
  );
}
