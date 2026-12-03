"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { opportunityHref, sourceHref } from "@/lib/tender-presentation";
import type { ChatResponse, Lang } from "@/lib/types";

type Message = {
  role: "user" | "assistant";
  texte: string;
  citation?: ChatResponse["citation"];
  citations?: ChatResponse["citations"];
  opportunities?: ChatResponse["donnees"]["opportunities"];
  hitl?: boolean;
  preparation?: { url: string; label: string };
};

const SUGGESTIONS: Record<Lang, string[]> = {
  fr: [
    "Quels sont mes risques prioritaires ?",
    "Montre mes meilleures opportunités",
    "Comment améliorer mes chances sur ce lot ?",
    "Fais-moi la synthèse du jour",
  ],
  ar: [
    "ما أبرز المخاطر؟",
    "أرني أفضل الفرص",
    "كيف أزيد فرصي في هذه الحصة؟",
    "لخص لي اليوم",
  ],
};

const LABELS: Record<Lang, Record<string, string>> = {
  fr: {
    title: "Concierge CapMarchés",
    subtitle: "Analyse des lots et sources du DCE",
    placeholder: "Posez votre question…",
    send: "Envoyer",
    thinking: "Analyse en cours…",
    hitl: "Décision humaine requise",
    source: "Source",
    error: "Le concierge est momentanément indisponible.",
    open: "Ouvrir le concierge",
    close: "Fermer le concierge",
    intro:
      "Bonjour. Je peux vous expliquer les risques d'un dossier, le classement des offres, la synthèse du jour ou l'état des preuves documentaires.",
  },
  ar: {
    title: "مساعد CapMarchés",
    subtitle: "تحليل الحصص ومصادر ملف المناقصة",
    placeholder: "اطرح سؤالك…",
    send: "إرسال",
    thinking: "جارٍ التحليل…",
    hitl: "يستدعي قراراً بشرياً",
    source: "المصدر",
    error: "المساعد غير متاح حالياً.",
    open: "فتح المساعد",
    close: "إغلاق المساعد",
    intro:
      "مرحباً. يمكنني شرح مخاطر ملف، ترتيب الفرص، ملخص اليوم أو حالة الوثائق.",
  },
};

export default function ChatPanel({
  lang = "fr",
  companyId,
}: {
  lang?: Lang;
  companyId?: string;
}) {
  const t = LABELS[lang];
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>([
    { role: "assistant", texte: t.intro },
  ]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const finRef = useRef<HTMLDivElement | null>(null);
  const lastTender = useRef<{reference:string; lot?:number} | undefined>(undefined);

  useEffect(() => {
    finRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  async function envoyer(texte: string) {
    const question = texte.trim();
    if (!question || busy) return;
    setMessages((prev) => [...prev, { role: "user", texte: question }]);
    setInput("");
    setBusy(true);
    try {
      const query = new URLSearchParams(window.location.search);
      const pageReference = query.get("reference");
      const pageLot = query.get("lot");
      const previous = lastTender.current;
      const context = pageReference
        ? {reference:pageReference,lot:pageLot && /^\d{1,3}$/.test(pageLot) ? Number(pageLot)
          : previous?.reference===pageReference ? previous.lot : undefined}
        : previous;
      const reponse = await api.chat(question, companyId, undefined, {...context,language:lang});
      if (reponse.donnees?.reference) lastTender.current = {
        reference:reponse.donnees.reference, lot:reponse.donnees.lot,
      };
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          texte: reponse.texte,
          citation: reponse.citation,
          citations: reponse.citations,
          opportunities: reponse.donnees?.opportunities,
          hitl: reponse.hitl,
          preparation: typeof reponse.donnees?.preparation_url === "string" && reponse.donnees.preparation_url.startsWith("/preparation?")
            && typeof reponse.donnees.preparation_label === "string"
            ? {url:reponse.donnees.preparation_url,label:reponse.donnees.preparation_label} : undefined,
        },
      ]);
    } catch {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", texte: t.error },
      ]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="concierge-widget" dir={lang === "ar" ? "rtl" : "ltr"}>
      {open && (
        <section
          dir={lang === "ar" ? "rtl" : "ltr"}
          className="concierge-panel flex h-[min(70dvh,620px)] w-[min(92vw,420px)] flex-col overflow-hidden rounded-lg border border-line bg-white shadow-2xl"
          aria-label={t.title}
        >
          <header className="flex items-center gap-3 border-b border-line bg-ink px-4 py-3 text-white">
            <span className="grid h-9 w-9 place-items-center rounded-full bg-greenbrand text-sm font-bold">
              S
            </span>
            <div className="min-w-0 flex-1">
              <div className="text-sm font-bold leading-none">{t.title}</div>
              <div className="mt-1 text-[10px] text-white/60">{t.subtitle}</div>
            </div>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded border border-white/30 px-2 py-1 text-xs hover:bg-white/10"
              aria-label={t.close}
            >
              ✕
            </button>
          </header>

          <div className="flex-1 space-y-3 overflow-y-auto bg-paper px-3 py-4">
            {messages.map((m, i) => (
              <div
                key={i}
                className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}
              >
                <div
                  className={`max-w-[88%] whitespace-pre-line rounded-lg px-3 py-2 text-xs leading-relaxed shadow-sm ${
                    m.role === "user"
                      ? "bg-greenbrand text-white"
                      : "border border-line bg-white text-ink"
                  }`}
                >
                  {m.texte}
                  {m.preparation && <a className="mt-2 inline-flex min-h-11 items-center rounded border border-line px-2 font-bold text-greenbrand"
                    href={m.preparation.url}>{m.preparation.label}</a>}
                  {m.hitl && (
                    <div className="mt-2 inline-block rounded bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800">
                      ⚠ {t.hitl}
                    </div>
                  )}
                  {m.citation?.constat && (
                    <div className="mt-2 border-t border-line pt-2 text-[10px] text-muted">
                      <strong>{t.source} :</strong> {m.citation.constat}
                      {m.citation.article ? ` — ${m.citation.article}` : ""}
                      {m.citation.pages ? ` (${m.citation.pages})` : ""}
                    </div>
                  )}
                  {!!m.citations?.length && <ol aria-label={t.source} className="mt-2 space-y-2 border-t border-line pt-2 text-[11px]">
                    {m.citations.map((source,index)=><li key={index}>
                      <a href={sourceHref(source.reference,source.filename,source.pages)} target="_blank" rel="noreferrer"
                        className="font-semibold text-greenbrand underline" dir="auto">
                        [{index+1}] {source.filename} {source.article ? `· ${source.article} ` : ""}· p. {source.pages}
                      </a>
                      {source.excerpt && <details className="mt-1 text-muted">
                        <summary>{lang==="ar"?"المقتطف الرسمي":"Extrait officiel"}</summary>
                        <p dir="auto">{source.excerpt}</p>
                      </details>}
                    </li>)}
                  </ol>}
                  {!!m.opportunities?.length && <ul className="mt-2 flex flex-wrap gap-2 border-t border-line pt-2">
                    {m.opportunities.map(offer=><li key={`${offer.reference}:${offer.lot ?? 0}`}>
                      <a className="font-semibold text-greenbrand underline" href={opportunityHref(offer.reference)}>
                        {offer.label}{offer.lot ? ` · ${lang==="ar"?"الحصة":"lot"} ${offer.lot}` : ""}
                      </a>
                    </li>)}
                  </ul>}
                </div>
              </div>
            ))}
            {busy && (
              <div className="text-[11px] italic text-muted">{t.thinking}</div>
            )}
            <div ref={finRef} />
          </div>

          <div className="border-t border-line bg-white px-3 py-3">
            <div className="mb-2 flex flex-wrap gap-1">
              {SUGGESTIONS[lang].map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => envoyer(s)}
                  disabled={busy}
                  className="rounded-full border border-line px-2 py-1 text-[10px] text-muted hover:border-greenbrand hover:text-greenbrand disabled:opacity-50"
                >
                  {s}
                </button>
              ))}
            </div>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                envoyer(input);
              }}
              className="flex gap-2"
            >
              <input
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder={t.placeholder}
                className="min-w-0 flex-1 rounded border border-line px-3 py-2 text-xs outline-none focus:border-greenbrand"
                aria-label={t.placeholder}
              />
              <button
                type="submit"
                disabled={busy || !input.trim()}
                className="rounded bg-greenbrand px-3 py-2 text-xs font-bold text-white hover:bg-[#18553f] disabled:opacity-50"
              >
                {t.send}
              </button>
            </form>
          </div>
        </section>
      )}

      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="concierge-trigger flex items-center gap-2 rounded-full bg-greenbrand px-4 py-3 text-xs font-bold text-white shadow-xl transition hover:bg-[#18553f]"
        aria-label={open ? t.close : t.open}
        aria-expanded={open}
      >
        <span className="text-base" aria-hidden="true">{open ? "×" : "✦"}</span>
        <span className="concierge-caption">{open ? t.close : t.title}</span>
      </button>
    </div>
  );
}
