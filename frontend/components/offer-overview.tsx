import SourceReference from "./source-reference";
import styles from "./tender-workspace.module.css";
import type { Lang, Opportunity, OpportunityAction } from "@/lib/types";

const scheduleLine = /^\d+\.\s+(.+?)\s+×\s+\S/;

export default function OfferOverview({ offer, actions, lang }: {
  offer: Opportunity;
  actions: OpportunityAction[];
  lang: Lang;
}) {
  const ar = lang === "ar";
  const selected = offer.multi_lot ? offer.best_lot : null;
  const lot = offer.lots?.find(item => item.number === selected);
  const scope = (lot?.title || offer.title[lang] || offer.card_title)?.trim().replace(/[\s.;]+$/, "");
  const subject = scope && scope.length > 144 ? scope.slice(0, 144).replace(/\s+\S*$/, "") + "…" : scope;
  const schedule = actions.filter(action => action.category === "quantities"
    && (!offer.multi_lot || (selected != null && action.lot === selected)))
    .map(action => ({
      action,
      examples: action.action.split(" • ").flatMap(line => {
        const row = scheduleLine.exec(line);
        return row && row[1].length <= 85 ? [row[1]] : [];
      }).slice(0, 2),
    })).find(item => item.examples.length > 0);
  if (!subject) return null;

  return <section className={styles.overview} aria-labelledby="offer-overview-title">
    <h2 id="offer-overview-title" className="text-sm font-bold text-greenbrand">
      {ar ? "ما المطلوب في هذه الصفقة؟" : "L’offre en bref"}
    </h2>
    <p className="mt-1 text-sm leading-relaxed text-ink">
      {lot?.title && <strong className="me-2 font-semibold">{ar ? `الحصة ${lot.number}` : `Lot ${lot.number}`} ·</strong>}
      <bdi dir="auto">{subject}{subject.endsWith("…") ? "" : "."}</bdi>
    </p>
    {schedule && <p className="mt-1 text-sm leading-relaxed text-muted">
      {ar ? "من نطاق العمل" : "Prestations prévues, entre autres"} · {schedule.examples.map((example, index) => (
        <span key={index}>{index > 0 && " · "}<bdi dir="auto">{example}</bdi></span>
      ))}
    </p>}
    {schedule?.action.source.filename && <SourceReference source={schedule.action.source} reference={offer.id} lang={lang} excerpt={schedule.action.action}/>}
  </section>;
}
