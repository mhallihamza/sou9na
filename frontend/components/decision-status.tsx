import { useSyncExternalStore } from "react";
import { deadlineCountdown, formatDeadline } from "@/lib/tender-presentation";
import type { Lang, Opportunity } from "@/lib/types";

type State = "ok" | "unknown" | "outside";
const copy = {
  fr: { budget: "Budget", guarantee: "Caution", qualification: "Qualifications", ok: "OK", unknown: "À vérifier", outside: "Hors cible",
    technical: "Dossier technique · Note requise", references: "Références · Attestations à réunir", missing: "Exigences non couvertes", profile: "Profil à compléter", document: "Exigences non établies" },
  ar: { budget: "الميزانية", guarantee: "الضمان", qualification: "المؤهلات", ok: "مطابق", unknown: "للتحقق", outside: "خارج النطاق",
    technical: "الملف التقني · مذكرة مطلوبة", references: "المراجع · شهادات مطلوبة", missing: "متطلبات غير مستوفاة", profile: "الملف يحتاج إلى استكمال", document: "المتطلبات غير محددة" },
};

const clockListeners = new Set<() => void>();
let clockTimer: ReturnType<typeof setInterval> | undefined;
const getMinute = () => Math.floor(Date.now() / 60_000) * 60_000;
const getServerMinute = () => 0;

function subscribeClock(listener: () => void) {
  clockListeners.add(listener);
  clockTimer ??= setInterval(() => clockListeners.forEach(fn => fn()), 15_000);
  return () => {
    clockListeners.delete(listener);
    if (clockListeners.size === 0) {
      clearInterval(clockTimer);
      clockTimer = undefined;
    }
  };
}

export function DecisionStatuses({ offer, lang }: { offer: Opportunity; lang: Lang }) {
  const review = offer.review;
  const text = copy[lang];
  const budget = review?.budget_status ?? offer.budget_status;
  const guarantee = review?.guarantee_status ?? offer.guarantee_status;
  const qualification = review?.qualification_status;
  const entries: [string, State, string?][] = [
    [text.budget, budget === "within" ? "ok" : budget === "above" || budget === "below" ? "outside" : "unknown"],
    [text.guarantee, guarantee === "within" || guarantee === "not_required" ? "ok" : guarantee === "above" ? "outside" : "unknown"],
    [text.qualification, qualification === "covered" ? "ok" : qualification === "missing" ? "outside" : "unknown",
      qualification === "technical_required" ? text.technical : qualification === "references_required" ? text.references
        : qualification === "missing" ? `${text.qualification} · ${text.missing}`
        : qualification === "profile_unknown" ? `${text.qualification} · ${text.profile}`
          : qualification === "document_unknown" ? `${text.qualification} · ${text.document}` : undefined],
  ];
  return <ul className="decision-statuses">{entries.map(([label, state, detail]) => (
    <li key={label} data-state={state}><span aria-hidden="true">{state === "ok" ? "✓" : state === "outside" ? "×" : "?"}</span> {detail ?? `${label} · ${text[state]}`}</li>
  ))}</ul>;
}

export function TenderDeadline({ offer, lang }: { offer: Opportunity; lang: Lang }) {
  const now = useSyncExternalStore(subscribeClock, getMinute, getServerMinute);
  const countdown = now ? deadlineCountdown(offer.deadline, offer.deadline_time, lang, now) : null;
  return <div className="tender-deadline">
    <bdi>{formatDeadline(offer.deadline, offer.deadline_time, lang)}</bdi>
    {countdown && <span className="deadline-pill" data-tone={countdown.tone}>{countdown.label}</span>}
  </div>;
}
