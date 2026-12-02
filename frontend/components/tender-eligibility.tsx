"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { formatDate, formatDeadline, formatMoney } from "@/lib/tender-presentation";
import type { Lang, Opportunity } from "@/lib/types";
import type { AnalysisResult, AnalysisReview, AnalysisSource, EvidenceVersion, TenderAssessment, TenderRequirement } from "@/lib/tender-analysis";
import { Badge, Button, Notice, Select, StateMessage } from "@/components/cap-ui";
import SourceReference from "@/components/source-reference";
import styles from "./tender-eligibility.module.css";

type Translate = (fr: string, ar: string) => string;

function citation(source: AnalysisSource, reference: string, lang: Lang) {
  return <SourceReference source={source} reference={reference} lang={lang} excerpt={source.excerpt || undefined}/>;
}

function ReviewForm({ item, versions, t, busy, onSave }: {
  item: TenderRequirement; versions: EvidenceVersion[]; t: Translate; busy: boolean;
  onSave: (review: AnalysisReview) => void;
}) {
  const available = versions.filter(version => !item.document_type || item.document_type === version.document_type
    || (item.document_type==="qualification" && version.document_type==="certification"));
  const [referenceRows,setReferenceRows] = useState(() => Math.max(1,item.review?.reference_proofs?.length ?? 1));
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const reference_proofs = Array.from({length:referenceRows},(_,index)=>({
      version_id:String(form.get(`proof-${index}`) || ""), amount_mad:String(form.get(`amount-${index}`) || ""),
      public_issuer:form.has(`public-${index}`),
    })).filter(proof=>proof.version_id);
    onSave({correction:String(form.get("correction") || "").trim() || null,
      evidence_version:String(form.get("version") || "") || null,
      verified_source:form.has("verified_source"), checked_evidence:form.has("checked_evidence"),reference_proofs});
  }
  return <details className={styles.review}>
    <summary>{t("Relire ou corriger cette exigence", "مراجعة هذا الشرط أو تصحيحه")}</summary>
    <form onSubmit={submit} className={styles.form}>
      <label><input type="checkbox" name="verified_source" defaultChecked={item.review?.verified_source}/>
        {t("J’ai relu le passage officiel", "راجعت المقتطف الرسمي")}</label>
      <label>{t("Correction ou précision de votre équipe", "تصحيح أو توضيح من فريقك")}
        <textarea name="correction" maxLength={650} rows={2} defaultValue={item.review?.correction || ""}/>
      </label>
      {item.reference_threshold ? <fieldset className={styles.proofs}>
        <legend>{t("Attestations contrôlées","الشهادات المُراجَعة")}</legend>
        {Array.from({length:referenceRows},(_,index)=>{
          const proof=item.review?.reference_proofs?.[index];
          return <div key={index}>
            <label>{t("Version du coffre","نسخة من الخزنة")}
              <Select name={`proof-${index}`} defaultValue={proof?.version_id || ""}>
                <option value="">{t("Sélectionner une attestation","اختر شهادة")}</option>
                {available.map(entry=><option key={entry.version_id} value={entry.version_id}>{entry.title}</option>)}
              </Select>
            </label>
            <label>{t("Montant attesté (MAD)","المبلغ في الشهادة (درهم)")}
              <input name={`amount-${index}`} type="number" min="0" step="0.01" defaultValue={proof?.amount_mad}/>
            </label>
            {item.reference_threshold?.public_issuer && <label><input type="checkbox" name={`public-${index}`} defaultChecked={proof?.public_issuer}/>
              {t("Émetteur public contrôlé","تم التحقق من الجهة العمومية")}</label>}
          </div>;
        })}
        <Button disabled={busy || referenceRows>=12} onClick={()=>setReferenceRows(count=>count+1)}>{t("Ajouter une attestation","إضافة شهادة")}</Button>
      </fieldset> : <label>{t("Version justificative dans le coffre", "نسخة الإثبات في الخزنة")}
        <Select name="version" defaultValue={available.some(row=>row.version_id===item.review?.evidence_version) ? item.review?.evidence_version || "" : ""}>
          <option value="">{t("Sélectionner une pièce", "اختر وثيقة")}</option>
          {available.map(row=><option key={row.version_id} value={row.version_id}>{row.title}</option>)}
        </Select>
      </label>}
      <label><input type="checkbox" name="checked_evidence" defaultChecked={item.review?.checked_evidence}/>
        {t("Mon équipe a contrôlé les versions et leur conformité à cette exigence", "تحقّق فريقي من النسخ ومدى استيفائها لهذا الشرط")}</label>
      <Button tone="primary" type="submit" disabled={busy}>{t("Enregistrer la revue", "حفظ المراجعة")}</Button>
    </form>
  </details>;
}

function RequirementRow({ item, result, t, lang, busy, onReview }: {
  item: TenderRequirement; result: TenderAssessment; t: Translate; lang: Lang; busy: boolean;
  onReview: (key: string, review: AnalysisReview) => void;
}) {
  const statuses = {
    satisfied: t("Satisfaite", "مستوفى"), not_satisfied:t("Non satisfaite","غير مستوفى"),
    missing:t("Informations manquantes","معلومات ناقصة"), verify:t("À vérifier","يحتاج إلى تحقق"),
    not_applicable:t("Sans objet","غير منطبق"),
  };
  return <article className={styles.requirement} id={`requirement-${item.key}`}>
    <header><h4 dir="auto">{item.description}</h4>
      {item.status && <Badge tone={item.status==="satisfied" ? "success" : item.status==="not_satisfied"||item.status==="verify" ? "warning" : "neutral"}>{statuses[item.status]}</Badge>}
    </header>
    <p className={styles.meta}>{!item.status ? t("Information publiée","معلومة منشورة") : item.stage === "award" ? t("Attributaire pressenti","المتعهد المقترح")
      : item.mandatory === true ? t("Exigence obligatoire","شرط إلزامي") : item.mandatory === false ? t("Dispense explicite","إعفاء صريح")
        : t("Vérifier la portée du passage","تحديد نطاق النص")}
      {item.review?.verified_source && ` · ${t("Source relue par votre équipe","راجع الفريق المصدر")}`}
      {item.confidence==="limited" && ` · ${t("Page non établie","الصفحة غير محددة")}`}</p>
    <blockquote dir="auto">{item.original}</blockquote>
    {citation(item.source,result.tender.reference,lang)}
    {item.reference_threshold && <p>{t("Nombre minimal d’attestations","الحد الأدنى للشهادات")} <bdi>{item.reference_threshold.minimum_count}</bdi>
      {t(" · seuil individuel"," · الحد لكل شهادة")} <bdi>{item.reference_threshold.estimate_percent} %</bdi>
      {item.reference_minimum_mad && <> · <bdi>{formatMoney(Number(item.reference_minimum_mad),lang)}</bdi></>}
      {item.references_matched != null && <> · <bdi>{item.references_matched}/{item.reference_threshold.minimum_count}</bdi> {t("contrôlées au seuil","مراجَعة وتبلغ الحد")}</>}</p>}
    {item.profile_signal && <p className={styles.meta}>{t("Le profil comporte une déclaration à rapprocher de la clause et du justificatif.","يتضمن الملف تصريحًا يحتاج إلى المطابقة مع الشرط والإثبات.")}
      {!!item.matching_profile_codes?.length && <> <bdi>{item.matching_profile_codes.join(", ")}</bdi></>}</p>}
    {!!item.evidence?.length && <ul className={styles.evidence}>
      {item.evidence.map(doc=><li key={doc.version_id}><bdi>{doc.title}</bdi>{doc.expiry_date && <> · <bdi>{formatDate(doc.expiry_date,lang)}</bdi></>}
        {doc.validity==="expired" && <> · {t("Expirée à la date de contrôle","منتهية في تاريخ التحقق")}</>}
        {doc.validity==="quarantined" && <> · {t("En quarantaine","قيد الحجر")}</>}
      </li>)}
    </ul>}
    {item.review?.correction && <p className={styles.correction}>{t("Note de votre équipe","ملاحظة فريقك")} <bdi>{item.review.correction}</bdi></p>}
    {item.status && item.status!=="not_applicable" && <ReviewForm item={item} versions={result.vault_evidence} t={t} busy={busy} onSave={value=>onReview(item.key,value)}/>}
  </article>;
}

function riskDetails(risk: TenderAssessment["risks"][number], lang: Lang, t: Translate) {
  const values = risk.value && risk.limit ? `${formatMoney(Number(risk.value),lang)} / ${formatMoney(Number(risk.limit),lang)}` : "";
  const copy: Record<string,[string,string,string]> = {
    mandatory_unresolved:[t("Exigence obligatoire à documenter","شرط إلزامي يحتاج إلى إثبات"),t("Le dossier peut être jugé incomplet.","قد يُعتبر الملف ناقصًا."),t("Réunissez et contrôlez le justificatif demandé.","اجمع الإثبات المطلوب وتحقق منه.")],
    expired_document:[t("Justificatif contrôlé expiré","الإثبات المُراجَع منتهٍ"),t("La version reliée ne couvre pas la date du contrôle.","النسخة المرتبطة لا تغطي تاريخ التحقق."),t("Obtenez une version valide et reliez-la à l’exigence.","احصل على نسخة سارية واربطها بالشرط.")],
    guarantee_limit:[t("Caution au-delà du plafond déclaré","الضمان يتجاوز الحد المصرح به"),t("La garantie peut être difficile à constituer.","قد يصعب توفير الضمان."),t("Obtenez une confirmation de capacité auprès de votre banque.","أكد القدرة على توفير الضمان مع البنك.")],
    budget_limit:[t("Estimation au-delà du budget cible","التقدير يتجاوز الميزانية المستهدفة"),t("Le marché dépasse votre cible financière déclarée.","الصفقة تتجاوز هدفك المالي المصرح به."),t("Revoyez la marge, le financement et la décision de répondre.","راجع الهامش والتمويل وقرار المشاركة.")],
    references_shortfall:[t("Références contrôlées insuffisantes","الشهادات المُراجَعة غير كافية"),t("Les attestations contrôlées ne couvrent pas le nombre et le seuil publiés.","الشهادات المُراجَعة لا تغطي العدد والحد المنشورين."),t("Ajoutez et contrôlez les attestations qui répondent à la clause.","أضف وتحقق من الشهادات التي تستوفي الشرط.")],
    contradiction:[t("Informations contradictoires","معلومات متعارضة"),t("La règle applicable reste incertaine.","الشرط الواجب تطبيقه غير محسوم."),t("Comparez les sources et les rectificatifs officiels.","قارن المصادر والإعلانات التعديلية الرسمية.")],
    unclear_source:[t("Passage à clarifier","مقتطف يحتاج إلى توضيح"),t("L’extraction ne permet pas de conclure.","الاستخراج غير كافٍ للوصول إلى نتيجة."),t("Relisez la pièce ou demandez une clarification officielle.","راجع الوثيقة أو اطلب توضيحًا رسميًا.")],
    deadline:[t("Échéance proche ou dépassée","أجل قريب أو منقضٍ"),t("Le temps utile pour réunir les preuves est limité.","وقت تجهيز الوثائق محدود."),t("Vérifiez l’heure officielle et priorisez les pièces bloquantes.","تحقق من الساعة الرسمية وابدأ بالوثائق المانعة.")],
    coverage:[t("Couverture documentaire incomplète","التغطية الوثائقية غير مكتملة"),t("Des exigences peuvent manquer à l’analyse.","قد تغيب بعض الشروط عن التحليل."),t("Ouvrez les pièces illisibles ou manquantes du DCE.","افتح الوثائق غير المقروءة أو الناقصة في الملف.")],
  };
  return {copy:copy[risk.code] ?? copy.unclear_source, values};
}

export default function TenderEligibility({ offer, lang }: { offer: Opportunity; lang: Lang }) {
  const lots = offer.lots ?? [];
  const lot = lots.some(row=>row.number===offer.best_lot) ? offer.best_lot! : lots[0]?.number ?? 0;
  const [selected,setSelected] = useState(lot);
  const section = useRef<HTMLElement>(null);
  const ar = lang === "ar";
  const t:Translate = (fr,arabic) => ar ? arabic : fr;
  useEffect(() => {
    if (window.location.hash === "#eligibilite") {
      const frame = window.requestAnimationFrame(()=>section.current?.scrollIntoView());
      return ()=>window.cancelAnimationFrame(frame);
    }
  },[offer.id]);
  return <section ref={section} className={styles.panel} id="eligibilite" aria-labelledby="eligibility-title">
    <header className={styles.header}><div>
      <h2 id="eligibility-title">{t("Analyse d’éligibilité","تحليل الأهلية")}</h2>
      <p>{t("Comparez les conditions publiées aux justificatifs de votre entreprise.","قارن الشروط المنشورة بإثباتات شركتك.")}</p>
    </div>
    {lots.length > 1 && <label>{t("Lot analysé","الحصة المُحلّلة")}
      <Select value={selected} onChange={e=>setSelected(Number(e.target.value))}>
        {lots.map(row=><option key={row.number} value={row.number}>{t("Lot","الحصة")} {row.number}{row.title ? " · "+row.title : ""}</option>)}
      </Select></label>}
    </header>
    <LotAnalysis key={`${offer.id}:${selected}`} reference={offer.id} lot={selected} lang={lang}/>
  </section>;
}

function LotAnalysis({ reference, lot, lang }: { reference: string; lot: number; lang: Lang }) {
  const [result,setResult] = useState<AnalysisResult | null>(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [ai,setAI] = useState(false);
  const t:Translate = (fr,ar) => lang === "ar" ? ar : fr;
  useEffect(() => {
    const controller = new AbortController();
    api.tenderAnalysis(reference,lot,controller.signal).then(setResult).catch(() => {
      if (!controller.signal.aborted) {
        setResult({analysis:null,stale:false});
        setError("load");
      }
    });
    return ()=>controller.abort();
  },[reference,lot]);
  async function command(operation: ()=>Promise<AnalysisResult>) {
    setBusy(true); setError("");
    try { setResult(await operation()); }
    catch { setError("write"); }
    finally { setBusy(false); }
  }
  const analysis=result?.analysis;
  const states = {
    eligible:t("Éligible selon les preuves contrôlées","مؤهل وفق الإثباتات المُراجَعة"),
    potentially_eligible:t("Potentiellement éligible","مؤهل مبدئيًا"),
    not_eligible:t("Non éligible selon les preuves contrôlées","غير مؤهل وفق الإثباتات المُراجَعة"),
  };
  const categories = {
    eligibility:t("Conditions de participation","شروط المشاركة"), administrative:t("Pièces administratives","الوثائق الإدارية"),
    technical:t("Exigences techniques","المتطلبات التقنية"), financial:t("Exigences financières","المتطلبات المالية"),
    submission:t("Modalités de dépôt","إجراءات الإيداع"), evaluation:t("Critères d’évaluation","معايير التقييم"),
    disqualification:t("Conditions de rejet","شروط الرفض"),
  };
  const [showAllRisks,setShowAllRisks] = useState(false);
  return <>
    <div className={styles.toolbar}>
      <Button tone="primary" disabled={busy || !result} onClick={()=>void command(()=>api.runTenderAnalysis(reference,lot,ai,lang))}>
        {busy ? t("Analyse en cours…","التحليل جارٍ…") : analysis || result?.stale ? t("Relancer l’analyse","إعادة التحليل") : t("Analyser les pièces","تحليل الوثائق")}
      </Button>
      <label><input type="checkbox" checked={ai} onChange={e=>setAI(e.target.checked)}/>
        {t("Avec relecture IA des extraits officiels","مع مراجعة مقتطفات رسمية بالذكاء الاصطناعي")}</label>
    </div>
    {error && <Notice tone="error">{t("L’analyse n’a pas pu être chargée ou enregistrée. Relancez l’analyse pour actualiser les preuves.","تعذّر تحميل التحليل أو حفظه. أعد التحليل لتحديث الإثباتات.")}</Notice>}
    {!result && <StateMessage state="loading" title={t("Chargement de l’analyse…","تحميل التحليل…")}/>}
    {result?.stale && <Notice>{t("Le dossier, les justificatifs ou le profil ont changé. Relancez l’analyse.","تغيّر الملف أو الإثباتات أو البيانات. أعد تشغيل التحليل.")}</Notice>}
    {result && !analysis && !result.stale && !error && <StateMessage title={t("Aucune analyse pour ce lot","لا يوجد تحليل لهذه الحصة")}>
      {t("Lancez la comparaison à partir des pièces officielles disponibles.","ابدأ المقارنة باستخدام الوثائق الرسمية المتاحة.")}
    </StateMessage>}
    {analysis && <>
      <div className={styles.verdict}>
        <div><Badge tone={analysis.eligibility==="eligible"?"success":"warning"}>{states[analysis.eligibility]}</Badge>
          <p>{t("Analyse indicative à valider à partir des documents officiels.","تحليل إرشادي يجب تأكيده بالوثائق الرسمية.")}</p>
          <small><bdi>{formatDate(analysis.created_at,lang)}</bdi>{lot ? ` · ${t("Lot","الحصة")} ${lot}` : ""}</small>
        </div>
        <dl>{(["satisfied","not_satisfied","missing","verify"] as const).map((state,i)=><div key={state}>
          <dt>{[t("Satisfaites","مستوفاة"),t("Non satisfaites","غير مستوفاة"),t("Manquantes","ناقصة"),t("À vérifier","للمراجعة")][i]}</dt>
          <dd>{analysis.requirements.filter(item=>item.status===state).length}</dd>
        </div>)}</dl>
      </div>
      <dl className={styles.dates}>
        {analysis.tender.deadline && <div><dt>{t("Dépôt","الإيداع")}</dt><dd><bdi>{formatDeadline(analysis.tender.deadline,analysis.tender.deadline_time,lang)}</bdi></dd></div>}
        {analysis.tender.opening && <div><dt>{t("Ouverture des plis","فتح الأظرفة")}</dt><dd><bdi>{formatDeadline(...analysis.tender.opening.split("T").slice(0,2) as [string,string],lang)}</bdi>
          {analysis.tender.opening_source && citation(analysis.tender.opening_source,reference,lang)}</dd></div>}
      </dl>
      {!!analysis.risks.length && <section className={styles.risks}>
        <h3>{t("Risques et prochaines actions","المخاطر والخطوات التالية")}</h3>
        <ul>{(showAllRisks ? analysis.risks : analysis.risks.slice(0,5)).map((risk,index)=>{
          const {copy:[title,impact,action],values} = riskDetails(risk,lang,t);
          return <li key={index}><Badge tone="warning">{risk.severity==="critical" ? t("Critique","حرج") : t("Élevé","مرتفع")}</Badge>
            <strong>{title}</strong>{risk.description && <span dir="auto">{risk.description}</span>}{values && <bdi>{values}</bdi>}
            {risk.date && <bdi>{formatDate(risk.date,lang)}</bdi>}
            <p>{impact} {action}</p>
            {risk.source && citation(risk.source,reference,lang)}
            {risk.requirement_key && <a href={`#requirement-${risk.requirement_key}`}>{t("Voir l’exigence","عرض الشرط")}</a>}
          </li>;
        })}</ul>
        {analysis.risks.length>5 && <Button aria-expanded={showAllRisks} onClick={()=>setShowAllRisks(value=>!value)}>
          {showAllRisks ? t("Réduire la liste","تقليص القائمة") : t(`Voir les ${analysis.risks.length} risques`,`عرض المخاطر ${analysis.risks.length}`)}
        </Button>}
      </section>}
      {Object.entries(categories).map(([key,label])=>{
        const items=[...analysis.requirements,...analysis.informational].filter(item=>item.category===key);
        return items.length ? <details key={key} className={styles.group}><summary>{label} · {items.length}</summary>
          {items.map(item=><RequirementRow key={item.key} item={item} result={analysis} lang={lang} t={t} busy={busy}
            onReview={(key,review)=>void command(()=>api.reviewTenderRequirement(reference,lot,analysis.source_revision,key,review))}/>)}
        </details> : null;
      })}
      {analysis.ai.status!=="not_requested" && <section className={styles.group}>
        <h3>{t("Observations IA à vérifier","ملاحظات الذكاء الاصطناعي للمراجعة")}</h3>
        {analysis.ai.findings.length ? analysis.ai.findings.map((item,index)=><article key={index} className={styles.requirement}>
          <p dir="auto">{item.action}</p><blockquote dir="auto">{item.quote}</blockquote>{citation(item.source,reference,lang)}
        </article>) : <p>{analysis.ai.status==="reviewed" ? t("Aucune observation retenue.","لم تُعتمد أي ملاحظة.") : t("Relecture IA indisponible pour ces pièces.","مراجعة الذكاء الاصطناعي غير متاحة لهذه الوثائق.")}</p>}
      </section>}
      <details className={styles.group}><summary>{t("Pièces officielles analysées","الوثائق الرسمية المُحلّلة")}</summary>
        <ul>{analysis.tender.documents.map((doc,index)=><li key={index}>{citation(doc,reference,lang)}
          {!doc.readable && <> · {t("Texte indisponible","النص غير متاح")}</>}
          {doc.readable && !doc.has_pages && <> · {t("Repères de page indisponibles","أرقام الصفحات غير متاحة")}</>}</li>)}</ul>
      </details>
      <Link href="/preparation?view=vault" className="evidence-anchor">{t("Ouvrir le coffre-fort documentaire","فتح خزنة الوثائق")}</Link>
    </>}
  </>;
}
