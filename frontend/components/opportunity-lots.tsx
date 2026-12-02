import type { Lang, OpportunityLot } from "@/lib/types";
import { formatMoney, sourceHref, verdictLabels } from "@/lib/tender-presentation";

const text = {
  fr: {
    title: "Analyse par lot", lot: "Lot", pending: "À confirmer", match: "Match",
    outside: "Hors secteur",
    verify: "À vérifier", quantities: "quantités", checklist: "pièces à remettre",
    estimate_mad: "Estimation", guarantee_mad: "Caution provisoire", execution: "Exécution",
    above: "Hors budget", below: "En dessous du budget cible",
    capacity_unknown: "Capacité de caution à confirmer", caution_above: "Caution au-dessus du plafond déclaré",
    not_required: "Non exigée", conflict: "Sources contradictoires", page: "p.", serviceOrder: "ordre de service",
    factors: "Facteurs du Match", secteur: "Secteur", region: "Zone", capacite: "Budget cible",
    caution: "Caution", delai: "Exécution", qualifications: "Qualifications", historique: "Historique",
  },
  ar: {
    title: "التحليل حسب الحصة", lot: "الحصة", pending: "في انتظار التحقق", match: "المطابقة",
    outside: "خارج القطاع", go: "يمكن التحضير", study: "قيد الدراسة", nogo: "غير مناسب",
    verify: "في انتظار التحقق", quantities: "الكميات", checklist: "الوثائق المطلوبة",
    estimate_mad: "التقدير المالي", guarantee_mad: "الضمان المؤقت", execution: "مدة التنفيذ",
    above: "فوق الميزانية المستهدفة", below: "أقل من الميزانية المستهدفة",
    capacity_unknown: "القدرة على تقديم الضمان غير مؤكدة", caution_above: "الضمان يتجاوز السقف المصرح به",
    not_required: "غير مطلوب", conflict: "تعارض في المصادر", page: "ص.", serviceOrder: "أمر الخدمة",
    factors: "عوامل المطابقة", secteur: "القطاع", region: "المنطقة", capacite: "الميزانية المستهدفة",
    caution: "الضمان", delai: "التنفيذ", qualifications: "التأهيلات", historique: "السجل",
  },
};

export default function OpportunityLots({ lots, reference, lang = "fr" }: { lots: OpportunityLot[]; reference: string; lang?: Lang }) {
  const t = text[lang];
  return (
    <section className="space-y-3">
      <h2 className="font-display text-lg font-bold">{t.title}</h2>
      {lots.length === 0 && <p className="text-sm text-muted">{t.pending}</p>}
      <div className="grid gap-3 md:grid-cols-2">
        {[...lots].sort((a, b) => Number(a.sector_status === "outside_sector") - Number(b.sector_status === "outside_sector")).map((lot) => {
          const outside = lot.sector_status === "outside_sector";
          const fields = [
            ["estimate_mad", lot.estimate_mad == null ? t.pending : formatMoney(lot.estimate_mad, lang)],
            ["guarantee_mad", lot.guarantee_mad == null ? t.pending : lot.guarantee_mad === 0
              ? t.not_required : formatMoney(lot.guarantee_mad, lang)],
            ["execution", lot.execution ? [
              lot.execution.label,
              lot.execution.starts_from,
            ].filter(Boolean).join(" · ") : t.pending],
          ] as const;
          return (
            <article key={lot.number} className={`min-w-0 space-y-3 rounded-xl border border-line p-4 ${outside ? "bg-paper text-muted" : "bg-white"}`}>
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-xs font-semibold text-greenbrand">{t.lot} {lot.number}</p>
                  <h3 className="mt-1 text-sm font-semibold text-ink">{lot.title || t.pending}</h3>
                </div>
                <p className="shrink-0 rounded-full bg-greenbg px-2 py-1 text-xs font-semibold text-greenbrand">
                  {outside ? t.outside : lot.match_score == null || !lot.verdict ? t.pending : t.match + " " + lot.match_score + "/100"}
                </p>
              </div>
              {lot.verdict && <p className="text-sm text-ink">
                <strong>{verdictLabels[lang][lot.verdict]}</strong>{lot.decision_reason && <> · {lot.decision_reason}</>}
              </p>}
              {lot.qualification_source && <p className="text-xs text-muted">{t.qualifications} · <a className="text-greenbrand underline"
                href={sourceHref(reference, lot.qualification_source.filename, lot.qualification_source.pages)}>
                {[lot.qualification_source.filename, lot.qualification_source.article, lot.qualification_source.pages && t.page + " " + lot.qualification_source.pages].filter(Boolean).join(" · ")}
              </a></p>}
              {!!lot.evidence_gaps?.length && <p className="text-xs font-semibold text-amberbrand">
                {t.verify} · {lot.evidence_gaps.map((field) => t[field]).join(" · ")}
              </p>}
              <dl className="space-y-2 text-sm">
                {fields.map(([key, value]) => {
                  const source = lot.sources?.[key]?.[0];
                  return (
                    <div key={key} className="border-t border-line/70 pt-2">
                      <dt className="text-xs text-muted">{t[key]}</dt>
                      <dd className="font-medium">{lot.conflicts?.includes(key) ? t.conflict : value}</dd>
                      {source && <dd className="break-words text-xs text-muted">
                        {source.document && <a className="text-greenbrand underline" href={sourceHref(reference, source.document, source.page)}>
                        {source.document}{source.page ? " · " + t.page + " " + source.page : ""}
                        {source.article ? " · art. " + source.article : ""}
                        </a>}
                      </dd>}
                    </div>
                  );
                })}
              </dl>
              {lot.budget_status === "above" || lot.budget_status === "below"
                ? <p className="text-xs font-semibold text-amberbrand">{t[lot.budget_status]}</p> : null}
              {lot.guarantee_status === "capacity_unknown" &&
                <p className="text-xs text-muted">{t.capacity_unknown}</p>}
              {lot.guarantee_status === "above" && <p className="text-xs font-semibold text-amberbrand">{t.caution_above}</p>}
              {lot.factors && Object.keys(lot.factors).length > 0 && (
                <details className="text-xs text-muted">
                  <summary className="cursor-pointer font-medium">{t.factors}</summary>
                  <ul className="mt-1 space-y-1">
                    {(["secteur", "region", "capacite", "caution", "delai", "qualifications", "historique"] as const)
                      .map(key => typeof lot.factors?.[key] === "number" &&
                        <li key={key}>{t[key]} · {String(lot.factors[key])}</li>)}
                  </ul>
                </details>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
}
