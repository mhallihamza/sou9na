"use client";

import { useId, useState } from "react";
import { sourceHref } from "@/lib/tender-presentation";
import type { Lang, OpportunityAction } from "@/lib/types";

type EvidenceSource = Partial<OpportunityAction["source"]>;

export function citedExcerpt(actions: OpportunityAction[], source: EvidenceSource) {
  return actions.find(item => item.status === "document" && item.source.filename === source.filename
    && item.source.article === source.article && String(item.source.pages) === String(source.pages))?.action;
}

export default function SourceReference({ source, reference, lang, excerpt, className = "evidence-anchor" }: {
  source: EvidenceSource; reference: string; lang: Lang; excerpt?: string; className?: string;
}) {
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  if (!source.filename) return null;
  const ar = lang === "ar";
  const caption = [source.filename, source.article, source.pages && `p. ${source.pages}`].filter(Boolean).join(" · ");
  const text = excerpt?.trim().replace(/\s+/g, " ");
  const sample = text && text.length > 360 ? text.slice(0, 360).replace(/\s+\S*$/, "") + "…" : text;
  return <span className="source-reference" data-expanded={expanded} onKeyDown={event => {
    if (expanded && event.key === "Escape") { event.preventDefault(); event.stopPropagation(); setExpanded(false); }
  }}>
    <a className={className} href={sourceHref(reference, source.filename, source.pages)} aria-describedby={id}>
      <bdi dir="ltr">{caption}</bdi> <span aria-hidden="true">↗</span>
    </a>
    <button className="source-reference-info" type="button" aria-label={ar ? "معاينة المصدر" : "Aperçu de la référence"}
      aria-expanded={expanded} aria-controls={id} onClick={() => setExpanded(value => !value)}>ⓘ</button>
    <span id={id} role="tooltip" className="source-reference-preview">
      <strong>{ar ? "معاينة المصدر" : "Aperçu de la référence"}</strong>
      <bdi dir="ltr">{caption}</bdi>
      {sample && <span dir="auto">{sample}</span>}
      <small>{ar ? "افتح المرجع لقراءة الصفحة وتنزيل الوثيقة الأصلية." : "Ouvrez la référence pour lire la page et télécharger l’original."}</small>
    </span>
  </span>;
}
