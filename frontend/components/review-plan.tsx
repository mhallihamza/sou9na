import type { Lang, OpportunityAction, OpportunityDetail } from "@/lib/types";
import PenaltySummary, { isDelayPenalty } from "./penalty-summary";
import SourceReference, { citedExcerpt } from "./source-reference";
import styles from "./tender-workspace.module.css";

const copy = {
  fr: {
    risks: "Risques et clauses", checks: "À vérifier avant dépôt", steps: "Plan de préparation",
    emptyPlan: "Les passages analysés ne font ressortir aucun risque ni action spécifique. Consultez les exigences et les pièces du dossier officiel.",
    more: "Afficher les autres éléments", note: "Point issu de l’analyse",
    quantities: "Articles et quantités",
  },
  ar: {
    risks: "المخاطر والبنود", checks: "للتحقق قبل الإيداع", steps: "خطة التحضير",
    emptyPlan: "لم تُظهر المقاطع المحلّلة مخاطر أو إجراءات محددة. راجع المتطلبات والوثائق الرسمية.",
    more: "عرض العناصر الأخرى", note: "نقطة من التحليل",
    quantities: "البنود والكميات",
  },
};

function Action({ item, reference, lang, excerpt }: { item: OpportunityAction; reference: string; lang: Lang; excerpt?: string }) {
  const penalty = isDelayPenalty(item);
  return <li className="plan-item">
    <div><strong dir="auto">{penalty && lang === "ar" ? "غرامات التأخير" : item.title}</strong>
      {penalty ? <PenaltySummary item={item} lang={lang}/> : item.category === "quantities"
        ? <ul className="mt-1 space-y-1">{item.action.split(" • ").map(line => <li key={line} dir="auto">{line}</li>)}</ul>
        : <p dir="auto">{item.action}</p>}</div>
    <SourceReference source={item.source} reference={reference} lang={lang} excerpt={excerpt}/>
  </li>;
}

export default function ReviewPlan({ detail, lang, overview = false }: { detail: OpportunityDetail; lang: Lang; overview?: boolean }) {
  const t = copy[lang];
  const actions = detail.analysis.actions ?? [];
  const offer = detail.opportunity;
  const seen = new Set<string>();
  const unique = actions.filter(item => {
    if (offer.multi_lot && item.lot != null && item.lot !== offer.best_lot) return false;
    const key = [item.status, item.title, item.action, item.source.filename, item.source.article, item.source.pages].join("\n");
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  const risks = unique.filter(item => item.status === "risk" || isDelayPenalty(item));
  const checks = unique.filter(item => item.status === "verify");
  const quantities = unique.filter(item => item.category === "quantities");
  const covered = new Set([offer.decision_reason, ...actions.map(item => item.action)]);
  const points: OpportunityAction[] = Array.from(new Set(detail.analysis.points_to_verify ?? []))
    .filter(point => !covered.has(point))
    .map(point => ({ status: "verify", title: t.note, action: point, source: { reference: detail.opportunity.source_ref } }));
  const groups = [
    { title: t.risks, items: risks, tone: "risk", icon: "!" },
    { title: t.checks, items: [...checks, ...points], tone: "check", icon: "?" },
    { title: t.steps, items: unique.filter(item => item.status === "recommendation"), tone: "step", icon: "✓" },
    { title: t.quantities, items: quantities, tone: "quantities", icon: "≡" },
  ].filter(group => group.items.length);
  const render = (items: OpportunityAction[]) => items.map((item, index) =>
    <Action key={index} item={item} reference={detail.opportunity.id} lang={lang}
      excerpt={item.excerpt ?? (item.status === "document" ? item.action : citedExcerpt(actions, item.source))}/>);

  if (!groups.length) return <section className="plan-panel"><p className="plan-empty">{t.emptyPlan}</p></section>;
  return <div className={`review-plan ${styles.plan} ${overview && groups.length > 1 ? styles.planOverview : ""}`}>
    {groups.map(({ title, items, tone, icon }) => overview && tone === "quantities" ?
      <details key={tone} className={`plan-panel ${styles.quantityDetails}`} data-tone={tone}>
        <summary>{title}</summary><ol>{render(items)}</ol>
      </details> : <section key={tone} data-tone={tone} className="plan-panel">
      <header className="plan-heading"><span aria-hidden="true">{icon}</span><h2>{title}</h2><b>{items.length}</b></header>
      <ol>{render(items.slice(0, 2))}</ol>
      {items.length > 2 && <details><summary>{t.more} ({items.length - 2})</summary><ol start={3}>{render(items.slice(2))}</ol></details>}
    </section>)}
  </div>;
}
