import type { Lang, Opportunity } from "./types";

export { verdictLabels } from "./tender-i18n";

export function opportunityHref(reference: string): string {
  return `/offres?reference=${encodeURIComponent(reference)}`;
}

export function tenderDecision(offer: Opportunity) {
  if (offer.lots?.length && offer.lots.every(lot => lot.sector_status === "outside_sector")) {
    return { state: "outside", score: null } as const;
  }
  if ((offer.multi_lot && offer.best_lot == null) || offer.match_score == null) {
    return { state: "pending", score: null } as const;
  }
  return { state: offer.verdict, score: offer.match_score };
}

export function sourceHref(reference: string, filename: string, pages?: string | number | null) {
  const params = new URLSearchParams({ reference, filename });
  const page = String(pages ?? "").match(/^(?:p(?:ages?)?\.?\s*)?([1-9]\d*)\b/i);
  if (page) params.set("page", page[1]);
  return "/source?" + params;
}

const regions: Record<string, string> = {
  "beni-mellal-khenifra": "Béni Mellal-Khénifra",
  "casa-settat": "Casablanca-Settat",
  "casablanca-settat": "Casablanca-Settat",
  "dakhla-oued-ed-dahab": "Dakhla-Oued Ed-Dahab",
  "draa-tafilalet": "Drâa-Tafilalet",
  "fes-meknes": "Fès-Meknès",
  "guelmim-oued-noun": "Guelmim-Oued Noun",
  "laayoune-sakia-el-hamra": "Laâyoune-Sakia El Hamra",
  "marrakech-safi": "Marrakech-Safi",
  oriental: "L’Oriental",
  "rabat-sale-kenitra": "Rabat-Salé-Kénitra",
  "souss-massa": "Souss-Massa",
  "tanger-tetouan-al-hoceima": "Tanger-Tétouan-Al Hoceïma",
  "tanger-tetouan-alhoceima": "Tanger-Tétouan-Al Hoceïma",
};

export function formatRegion(value: string): string {
  const label = value.trim();
  const key = label.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[\s_]+/g, "-");
  return regions[key] ?? label;
}

const dates = {
  fr: new Intl.DateTimeFormat("fr-MA", { day: "numeric", month: "short", year: "numeric", timeZone: "Africa/Casablanca" }),
  ar: new Intl.DateTimeFormat("ar-MA", { day: "numeric", month: "short", year: "numeric", timeZone: "Africa/Casablanca" }),
};

export function formatDate(value: string | null | undefined, lang: Lang): string {
  if (!value) return "—";
  const date = new Date(/^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T12:00:00Z` : value);
  return Number.isNaN(date.getTime()) ? value : dates[lang].format(date);
}

export function formatDeadline(value: string | null | undefined, time: string | null | undefined, lang: Lang) {
  return value ? [formatDate(value, lang), time?.slice(0, 5)].filter(Boolean).join(" · ") : "—";
}

export function formatMoney(value: number | null | undefined, _lang?: Lang): string {
  if (value == null || !Number.isFinite(value)) return "—";
  const [whole, fraction] = value.toFixed(2).split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, "\u202f");
  const decimals = fraction.replace(/0+$/, "");
  return grouped + (decimals ? "," + decimals : "") + "\u00a0MAD";
}

const casablancaClock = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Africa/Casablanca", timeZoneName: "longOffset",
});

export function deadlineTimestamp(day?: string | null, time?: string | null): number {
  if (!day || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return Infinity;
  const clock = time && /^\d{2}:\d{2}/.test(time) ? time.slice(0, 5) + ":00" : "23:59:59";
  const wall = Date.parse(`${day}T${clock}Z`);
  if (!Number.isFinite(wall)) return Infinity;
  const offsetAt = (instant: number) => {
    const zone = casablancaClock.formatToParts(instant).find(p => p.type === "timeZoneName")?.value;
    const match = zone?.match(/GMT([+-])(\d{2}):(\d{2})/);
    return match ? (match[1] === "-" ? -1 : 1) * (Number(match[2]) * 60 + Number(match[3])) * 60000 : 0;
  };
  return wall - offsetAt(wall - offsetAt(wall));
}

export function deadlineCountdown(day: string, time: string | null | undefined, lang: Lang, now = Date.now()) {
  const remaining = deadlineTimestamp(day, time) - now;
  if (!Number.isFinite(remaining)) return null;
  if (remaining <= 0) return { tone: "expired", label: lang === "ar" ? "انتهى الأجل" : "Clôturée" };
  const hours = remaining / 3600000;
  const days = Math.ceil(hours / 24);
  const label = hours < 24
    ? (lang === "ar" ? `أقل من 24 ساعة` : "Moins de 24 h")
    : (lang === "ar" ? `خلال ${days} أيام` : `Dans ${days} jours`);
  return { tone: hours < 48 ? "critical" : hours < 168 ? "soon" : "normal", label };
}

type TenderAmounts = Pick<Opportunity, "multi_lot" | "best_lot" | "lots" | "amount" | "guarantee" | "guarantee_status">;

function knownEstimate(value: number | null | undefined) {
  return value != null && Number.isFinite(value) && value > 0 ? value : null;
}

export function decisionAmounts(offer: TenderAmounts) {
  const lot = offer.multi_lot ? offer.lots?.find((item) => item.number === offer.best_lot) : undefined;
  if (offer.multi_lot) {
    return { estimate: knownEstimate(lot?.estimate_mad), guarantee: lot?.guarantee_mad, exempt: lot?.guarantee_status === "not_required" || lot?.guarantee_mad === 0 };
  }
  return {
    estimate: knownEstimate(offer.amount),
    guarantee: offer.guarantee === 0 && offer.guarantee_status !== "not_required" ? null : offer.guarantee,
    exempt: offer.guarantee_status === "not_required",
  };
}
