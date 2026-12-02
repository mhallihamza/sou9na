import { useState } from "react";
import { formatDate, formatDeadline, formatMoney } from "@/lib/tender-presentation";
import type { Lang, Opportunity, OpportunityAction } from "@/lib/types";
import SourceReference from "@/components/source-reference";
import styles from "@/components/submission-plan.module.css";

export function hasSubmissionPlan(offer: Opportunity, actions: OpportunityAction[]) {
  return Boolean(offer.deadline || actions.some(item =>
    item.reference_requirement || item.technical_delivery || item.electronic_submission));
}

export default function SubmissionPlan({ offer, actions, lang, fixedLot }: {
  offer: Opportunity;
  actions: OpportunityAction[];
  lang: Lang;
  fixedLot?: number;
}) {
  const ar = lang === "ar";
  const lots = offer.lots || [];
  const [selected, setSelected] = useState<number>();
  const lot = lots.find(item => item.number === (fixedLot ?? selected ?? offer.best_lot)) ?? lots[0];
  const scoped = actions.filter(item => item.lot == null || item.lot === lot?.number);
  const references = scoped.filter(item => item.reference_requirement)
    .sort((a, b) => Number(b.lot != null) - Number(a.lot != null));
  const physical = scoped.find(item => item.category === "technical_delivery" && item.technical_delivery)
    ?? scoped.find(item => item.technical_delivery);
  const notice = scoped.find(item => item.delivery_notice);
  const online = scoped.find(item => item.electronic_submission && item.source.article)
    ?? scoped.find(item => item.electronic_submission);
  const published = actions.find(item => item.status === "published" && !item.category);
  const delivery = physical?.technical_delivery;
  const threshold = references[0]?.reference_requirement;
  const estimate = lot?.estimate_mad ?? (offer.multi_lot ? null : offer.amount);
  const minimum = threshold && estimate != null && estimate > 0 ? estimate * threshold.estimate_percent / 100 : null;
  const quantityRows = scoped.filter(item => item.category === "quantities");
  const completeQuantities = quantityRows.length > 0 && quantityRows.every(item => item.article_count != null)
    && !scoped.some(item => item.category === "quantity_conflict")
    && !(lot?.evidence_gaps ?? offer.evidence_gaps)?.includes("quantities");
  const count = completeQuantities ? quantityRows.reduce((total, item) => total + (item.article_count ?? 0), 0) : 0;
  const cite = (item: OpportunityAction) => (
    <SourceReference reference={offer.id} source={item.source} lang={lang} excerpt={item.excerpt || item.action}/>
  );
  const hasAddendum = actions.some(item => item.status === "verify" && item.title.startsWith("Portée du rectificatif"));
  const plannedDate = !hasAddendum && notice?.delivery_notice?.planning_date;
  const date = formatDeadline(offer.deadline, offer.deadline_time, lang);

  return <section id="depot" className={styles.plan} aria-labelledby="submission-plan-title">
    <header className={styles.heading}>
      <div>
        <h2 id="submission-plan-title">{ar ? "خطوات إيداع العرض" : "Plan de dépôt"}</h2>
        <p>{ar ? "ما الذي يجب تحضيره، وأين ومتى يتم تسليمه." : "Pièces à réunir, modalités de remise et échéance."}</p>
      </div>
      {lots.length > 1 && fixedLot === undefined && <label className={styles.lot}>
        {ar ? "الحصة" : "Lot"}
        <select value={lot?.number} onChange={event => setSelected(Number(event.target.value))}>
          {lots.map(item => <option value={item.number} key={item.number}>{item.number}{item.title ? ` — ${item.title}` : ""}</option>)}
        </select>
      </label>}
    </header>
    {hasAddendum && <p className={styles.caution}>{ar
      ? "يوجد إعلان تعديلي. راجع أثره على الوثائق والمواعيد في قسم المتطلبات."
      : "Un rectificatif peut modifier les pièces ou les dates. Consultez son périmètre dans les exigences du dossier."}</p>}
    <ol className={styles.steps}>
      {threshold && <li>
        <h3>{ar ? "جمع شهادات المراجع" : "Réunir les attestations de référence"}</h3>
        <p>{ar ? `جهّز ما لا يقل عن ${threshold.minimum_count} شهادات عن أعمال مماثلة`
          : `Réunissez au moins ${threshold.minimum_count} attestations pour des prestations similaires`}
          {threshold.public_issuer ? (ar ? " صادرة عن جهات عمومية." : ", délivrées par des organismes publics.") : "."}</p>
        <p>{minimum != null
          ? <><strong><bdi>{formatMoney(minimum, lang)}</bdi></strong> {ar ? "على الأقل لكل شهادة" : "minimum par attestation"} {ar ? `(${threshold.estimate_percent}٪ من التقدير المنشور).` : `(${threshold.estimate_percent} % de l’estimation publiée).`}</>
          : ar ? `الحد الأدنى لكل شهادة هو ${threshold.estimate_percent}٪ من التقدير المنشور.`
            : `Chaque attestation doit atteindre ${threshold.estimate_percent} % de l’estimation publiée.`}</p>
        {threshold.details_required && <p>{ar
          ? "تأكد من ذكر طبيعة الأعمال ومبلغها وسنة إنجازها واسم الموقّع وصفته وتقييمه."
          : "Chaque attestation doit préciser la nature, le montant, l’année de réalisation, ainsi que le nom, la qualité et l’appréciation du signataire."}</p>}
        {cite(references[0])}
      </li>}
      {physical && delivery && <li>
        <h3>{ar ? "تسليم الوثائق التقنية" : "Remettre la documentation technique"}</h3>
        {delivery.per_article && <p>{ar
          ? (count ? `حضّر كتالوجًا أو بطاقة تقنية لكل بند من البنود الـ${count}.` : "حضّر وثيقة تقنية لكل بند في الحصة.")
          : (count ? `Préparez un catalogue ou une fiche technique pour chacun des ${count} articles.` : "Préparez la documentation technique pour chaque article du lot.")}</p>}
        {delivery.sealed && <p>{ar
          ? <>ضع الوثائق في <strong>ظرف تقني مغلق ومختوم</strong> يحمل عبارة <bdi>Documentation technique</bdi>.</>
          : <>Placez les pièces dans une <strong>enveloppe technique séparée, fermée et cachetée</strong>, portant la mention « Documentation technique ».</>}
          {delivery.marking_details && (ar ? " اكتب اسم الشركة وعنوانها وموضوع الصفقة وتاريخ الجلسة وساعتها."
            : " Indiquez le nom et l’adresse de l’entreprise, l’objet du marché ainsi que la date et l’heure d’ouverture.")}</p>}
        {delivery.office && <div className={styles.handoff}>
          <strong>{ar ? "التسليم إلى المكتب" : "Remise au bureau"}</strong>
          <p>{notice?.delivery_notice?.office_address || (ar ? "إلى المكتب المحدد في الإعلان." : "Au bureau indiqué dans l’avis.")}
            {delivery.office_receipt && (ar ? " اطلب وصلًا عند التسليم." : " Demandez un récépissé.")}</p>
          {delivery.prior_working_day && <p>{ar ? "آخر أجل هو يوم العمل السابق لفتح الأظرفة." : "Au plus tard le jour ouvrable précédant l’ouverture des plis."}
            {plannedDate && <> <strong>{ar ? "خطّط للتسليم يوم" : "Prévoyez le"} <bdi>{formatDate(plannedDate, lang)}</bdi></strong> {ar ? "وفق أيام عمل المكتب." : "selon le calendrier ouvrable du bureau."}</>}</p>}
        </div>}
        {delivery.at_opening && <p><strong>{ar ? (delivery.office ? "أو أثناء الجلسة" : "أثناء الجلسة") : (delivery.office ? "Ou en séance" : "En séance")}</strong>
          {ar ? " سلّم الظرف لرئيس لجنة طلب العروض." : " Remettez la documentation au président de la commission d’appel d’offres."}</p>}
        <div className={styles.sources}>{cite(physical)}{notice && notice !== physical && cite(notice)}</div>
      </li>}
      {(offer.deadline || online) && <li>
        <h3>{online ? (ar ? "إيداع العرض الإلكتروني" : "Déposer l’offre en ligne")
          : (ar ? "أجل الإيداع المنشور" : "Date limite de dépôt")}</h3>
        {offer.deadline && <p><strong><bdi>{date}</bdi></strong>{offer.deadline_time && (ar ? " بتوقيت المغرب" : " · heure du Maroc")}</p>}
        {online && <p>{ar ? "أودع العرض عبر بوابة الصفقات العمومية ضمن الأجل المنشور."
          : "Déposez votre offre sur le Portail marocain des marchés publics avant la clôture."}
          {online.electronic_submission?.signature && (ar ? " وقّع إلكترونيًا بالشهادة المطلوبة." : " Signez avec votre certificat électronique.")}
          {online.electronic_submission?.receipt && (ar ? " احتفظ بوصل الإيداع الإلكتروني." : " Conservez l’accusé de réception électronique.")}</p>}
        <div className={styles.sources}>
          {online && cite(online)}
          {published?.source.url && <a href={published.source.url} target="_blank" rel="noreferrer" className="evidence-anchor">{ar ? "الإعلان الرسمي" : "Avis officiel"} ↗</a>}
        </div>
      </li>}
    </ol>
  </section>;
}
