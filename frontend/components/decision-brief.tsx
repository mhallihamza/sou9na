import { decisionAmounts, formatDate, formatMoney, tenderDecision, verdictLabels } from "@/lib/tender-presentation";
import { DecisionStatuses, TenderDeadline } from "./decision-status";
import SourceReference, { citedExcerpt } from "./source-reference";
import styles from "./tender-workspace.module.css";
import type { Lang, Opportunity, OpportunityDetail, ReviewFocus } from "@/lib/types";

const tasks: Record<ReviewFocus, Record<Lang, string>> = {
  lot_scope: { fr: "Délimiter les lots qui correspondent à votre activité", ar: "حدّد الحصص المرتبطة بنشاط الشركة" },
  guarantee_limit: { fr: "Obtenir un accord de garantie avant d’engager des frais", ar: "احصل على موافقة الضمان قبل تحمّل مصاريف التحضير" },
  blocking: { fr: "Isoler le point bloquant avant d’engager l’équipe", ar: "حدّد المانع قبل تكليف الفريق بالتحضير" },
  budget_limit: { fr: "Chiffrer les postes avant d’autoriser un dépassement", ar: "احسب تكلفة البنود قبل الموافقة على تجاوز الميزانية المستهدفة" },
  guarantee_document: { fr: "Établir le montant de la caution dans l’avis", ar: "استخرج مبلغ الضمان المؤقت من الإعلان" },
  guarantee_profile: { fr: "Renseigner le plafond de garantie de l’entreprise", ar: "أدخل سقف الضمان الذي تستطيع الشركة توفيره" },
  qualifications: { fr: "Rapprocher les justificatifs de l’entreprise des conditions du RC", ar: "طابق إثباتات الشركة مع شروط نظام الاستشارة" },
  technical_proof: { fr: "Préparer la note sur les moyens humains et techniques", ar: "حضّر مذكرة الوسائل البشرية والتقنية" },
  quantities: { fr: "Relever les quantités du bordereau avant de demander les prix", ar: "استخرج كميات جدول الأثمان قبل طلب عروض المورّدين" },
  checklist: { fr: "Établir la liste des pièces à déposer à partir du règlement", ar: "حدّد وثائق الإيداع المطلوبة في نظام الاستشارة" },
  prepare: { fr: "Préparer le chiffrage et réunir les justificatifs de dépôt", ar: "حضّر العرض المالي واجمع وثائق الإيداع" },
  costing: { fr: "Chiffrer le coût de revient et la marge avant de déposer", ar: "احسب التكلفة والهامش قبل اتخاذ قرار الإيداع" },
};

export function nextTask(o: Opportunity, lang: Lang) {
  const { state } = tenderDecision(o);
  if (state === "outside") {
    return lang === "ar" ? "ركّز على الصفقات التي تناسب قطاعك" : "Concentrez-vous sur les marchés de votre secteur";
  }
  if (o.review?.focus === "technical_proof" && o.review.qualification_status === "references_required") {
    return lang === "ar" ? "اجمع شهادات صفقات مماثلة تستوفي الحد المنشور" : "Réunir les attestations de références au seuil publié";
  }
  const focus = o.review?.focus;
  if (focus) return tasks[focus][lang];
  if (state === "pending") {
    return lang === "ar" ? "راجع شروط المشاركة في الملف الرسمي" : "Examiner les conditions de participation dans le dossier officiel";
  }
  return tasks[state === "go" ? "prepare" : state === "nogo" ? "blocking" : "costing"][lang];
}

export default function DecisionBrief({ offer: o, lang, analysis, overview = false }: {
  offer: Opportunity; lang: Lang; analysis?: OpportunityDetail["analysis"]; overview?: boolean;
}) {
  const ar = lang === "ar";
  const money = (value: number | null | undefined) => <bdi dir="ltr">{formatMoney(value)}</bdi>;
  const { estimate, guarantee, exempt } = decisionAmounts(o);
  const source = analysis?.priority_source;
  const review = o.review;
  const scope = o.best_lot == null ? "" : (ar ? " · الحصة " : " · Lot ") + o.best_lot;
  const { state, score } = tenderDecision(o);
  const reason = state === "outside" ? (ar ? "الحصص المحدّدة لا تطابق نشاط الشركة." : "Les lots identifiés ne correspondent pas à l’activité de votre entreprise.")
    : o.decision_reason || o.reasons[0];
  const confidence = {faible: ar ? "منخفضة" : "faible", moyen: ar ? "متوسطة" : "moyenne", eleve: ar ? "مرتفعة" : "élevée"}[o.confidence];
  return <div className={`decision-brief ${styles.brief} ${overview ? styles.briefOverview : ""}`}>
    <section className="review-lead">
      <div className="review-line"><span className="review-label">{ar ? "قرار CapMarchés" : "Décision CapMarchés"}{scope}</span>
        {score != null && <span className="review-match">{ar ? "المطابقة" : "Match"} <bdi>{score}/100</bdi></span>}</div>
      <h2><span className={styles.verdictDot} data-state={state} aria-hidden="true"/>{verdictLabels[lang][state]}</h2>
      {reason && <p dir="auto">{reason}</p>}
      <DecisionStatuses offer={o} lang={lang}/>
      <small>{ar ? "الثقة في التحليل" : "Confiance de l’analyse"} · {confidence}{review?.calculated_at && <> · {ar?"حُسب في":"Calculé le"} {formatDate(review.calculated_at, lang)}</>}</small>
    </section>
    <dl className="review-figures">
      <div><dt>{ar ? "التقدير الرسمي" : "Estimation"}{scope}</dt><dd>{estimate == null ? (ar ? "غير محدّد" : "Non établie") : money(estimate)}</dd>
      {review?.budget_max != null && <small>{ar ? "الحد الأعلى المستهدف" : "Cible maximale"} · {money(review.budget_max)}</small>}</div>
      <div><dt>{ar ? "الضمان المؤقت" : "Caution provisoire"}{scope}</dt><dd>{exempt ? (ar ? "غير مطلوب" : "Non exigée") : guarantee == null ? (ar ? "غير محدّد" : "Non établie") : money(guarantee)}</dd>
      {review?.guarantee_limit != null && <small>{ar ? "سقف ضمان الشركة" : "Plafond de garantie"} · {money(review.guarantee_limit)}</small>}</div>
      <div><dt>{ar ? "آخر أجل للإيداع" : "Clôture du dépôt"}</dt><dd><TenderDeadline offer={o} lang={lang}/></dd></div>
    </dl>
    <section className="review-next"><span className="review-label">{ar ? "الخطوة التالية" : "Prochaine action"}</span>
      <h3>{nextTask(o,lang)}</h3>
      {review?.focus === "guarantee_profile" && <div>
        <p className={styles.nextHint}>{ar ? "استخدم خانة الحد الأقصى للضمان المؤقت في قسم القدرة المالية." : "Utilisez le champ « Caution provisoire maximale » dans la capacité financière."}</p>
        <a href="/dashboard?section=profile" className="review-secondary">{ar ? "فتح ملف الشركة" : "Ouvrir le profil entreprise"}</a>
      </div>}
      {source?.filename && <SourceReference source={source} reference={o.id} lang={lang}
        excerpt={citedExcerpt(analysis?.actions ?? [], source)}/>}
    </section>
  </div>;
}
