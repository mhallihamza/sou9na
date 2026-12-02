import type { Lang, OpportunityAction } from "@/lib/types";

export function isDelayPenalty(item: OpportunityAction) {
  return item.status === "document" && item.title.startsWith("Pénalités de retard");
}

export default function PenaltySummary({ item, lang }: { item: OpportunityAction; lang: Lang }) {
  const p = item.penalty;
  const ar = lang === "ar";
  const format = (value: number) => new Intl.NumberFormat(lang).format(value);
  const rate = p?.daily_rate != null && p.daily_unit ? `${format(p.daily_rate)} ${p.daily_unit}` : null;
  const cap = p?.cap_percent != null ? `${format(p.cap_percent)} %` : null;
  return <div className="penalty-summary">
    {(rate || cap) && <dl className="penalty-facts">
      {rate && <div><dt>{p?.calendar_days ? (ar ? "لكل يوم تقويمي" : "Par jour calendaire") : (ar ? "لكل يوم تأخير" : "Par jour de retard")}</dt><dd><bdi>{rate}</bdi></dd></div>}
      {cap && <div><dt>{ar ? "السقف التراكمي" : "Plafond cumulé"}</dt><dd><bdi>{cap}</bdi></dd></div>}
    </dl>}
    {p?.contract_amount && <p>{ar ? "تُحسب الغرامة اليومية على مبلغ الصفقة." : "Le taux journalier s’applique au montant du marché."}</p>}
    {!rate && !cap && <p>{ar ? "النسبة والسقف غير محسومين في النص المستخرج. افتح البند." : "Le taux et le plafond restent à confirmer dans la clause."}</p>}
    {p?.global_delay_only && <p>{ar ? "يُطبّق عند تأثير التأخير على الأجل الإجمالي للصفقة." : "La pénalité s’applique si le retard affecte le délai global du marché."}</p>}
    {p?.termination_at_cap && <p>{ar ? "عند بلوغ السقف، يمكن للجهة المختصة فسخ الصفقة." : "Au plafond, l’autorité compétente peut résilier le marché."}</p>}
    <p><strong>{ar ? "قبل الإيداع" : "Avant de déposer"}</strong> · {ar ? "أكّد مهلة المورّد وقارنها بالأجل التعاقدي." : "Confirmez le délai fournisseur et comparez-le au calendrier contractuel."}</p>
  </div>;
}
