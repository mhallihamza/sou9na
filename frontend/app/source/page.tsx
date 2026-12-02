"use client";

import { useEffect, useState } from "react";
import CompanyPage from "@/components/company-page";
import { ActionLink, PageHeader } from "@/components/cap-ui";
import { DashboardIcon } from "@/app/dashboard/dashboard-icon";
import styles from "@/components/tender-workspace.module.css";
import { loginHref } from "@/lib/session-destination";
import { api } from "@/lib/api";
import { opportunityHref } from "@/lib/tender-presentation";
import { getAuth } from "../lib";

export default function SourcePage() {
  const [file, setFile] = useState({ reference: "", filename: "", page: "" });
  const [url, setUrl] = useState("");
  const [pdf, setPdf] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [ar, setAr] = useState(false);
  const [company, setCompany] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const session = getAuth();
    if (!session) {
      window.location.replace(loginHref(window.location.pathname, window.location.search));
      return;
    }
    setCompany(session.role === "entreprise");
    const arabic = localStorage.getItem("sou9na-lang") === "ar";
    setAr(arabic);
    document.documentElement.dir = arabic ? "rtl" : "ltr";
    document.documentElement.lang = arabic ? "ar" : "fr";
    const query = new URLSearchParams(window.location.search);
    const reference = query.get("reference") || "";
    const filename = query.get("filename") || "";
    const page = query.get("page") || "";
    setFile({ reference, filename, page });
    setError("");
    setUrl("");
    if (!reference || !filename) {
      setError(arabic ? "مرجع الوثيقة غير مكتمل." : "Référence de pièce incomplète.");
      return;
    }
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort("timeout"), 18_000);
    let active = true;
    let objectUrl = "";
    api.sourceFile(reference, filename, controller.signal).then((blob) => {
      if (!active) return;
      const isPdf = blob.type === "application/pdf";
      if (!isPdf && !blob.type.startsWith("application/vnd.openxmlformats-officedocument.")) throw new Error("Invalid document");
      setPdf(isPdf);
      objectUrl = URL.createObjectURL(blob);
      setUrl(objectUrl + (/^[1-9]\d*$/.test(page) ? "#page=" + page : ""));
    }).catch(() => {
      if (!active) return;
      setError(controller.signal.reason === "timeout"
        ? (arabic ? "استغرق استرجاع الوثيقة وقتًا أطول من المتوقع." : "La récupération de la pièce prend plus de temps que prévu.")
        : (arabic ? "تعذّر فتح هذه الوثيقة حاليًا." : "Cette pièce n’a pas pu être ouverte."));
    }).finally(() => window.clearTimeout(timeout));
    return () => { active = false; window.clearTimeout(timeout); controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [attempt]);

  async function archive() {
    setBusy(true);
    try { await api.downloadArchive(file.reference); }
    catch { setError(ar ? "تعذّر تحميل الملف الرسمي حاليًا." : "Le téléchargement du dossier a échoué."); }
    finally { setBusy(false); }
  }
  function toggleLanguage() {
    const next = ar ? "fr" : "ar";
    localStorage.setItem("sou9na-lang", next);
    document.documentElement.lang = next;
    document.documentElement.dir = next === "ar" ? "rtl" : "ltr";
    setAr(!ar);
    if (error) setAttempt(value => value + 1);
  }

  const label = ar ? "وثيقة الصفقة" : "Pièce du dossier";
  return <CompanyPage section="offers" label={label} company={company} lang={ar ? "ar" : "fr"} onLanguage={toggleLanguage}>
    <PageHeader title={<bdi>{file.filename || label}</bdi>} icon={<DashboardIcon name="folder"/>} action={<>
        {url && <a className={styles.download} download={file.filename} href={url}>{ar ? "تحميل الوثيقة" : "Télécharger la pièce"}</a>}
        <ActionLink href={file.reference ? opportunityHref(file.reference) : "/offres"}>{ar ? "العودة إلى الملف" : "Retour au dossier"}</ActionLink>
      </>}>
      {file.reference && <p><bdi>{file.reference.replace(/^portal:/, "")}</bdi>{file.page && <> · {ar ? "ص." : "p."} {file.page}</>}</p>}
    </PageHeader>
    {url && pdf ? <iframe src={url} title={file.filename} className="source-preview" /> : url ?
      <p className="source-message">{ar ? "الوثيقة الأصلية جاهزة للتحميل." : "La pièce originale est prête à télécharger."}</p> :
      <section className="source-message">
        <p role={error ? "alert" : "status"}>{error || (ar ? "جارٍ استرجاع الوثيقة…" : "Récupération de la pièce…")}</p>
        {!error && <div className="source-progress" aria-hidden="true"><span/></div>}
        {error && file.reference && file.filename && <div className="source-recovery">
          <button className="review-primary" type="button" onClick={() => setAttempt(value => value + 1)}>{ar ? "إعادة المحاولة" : "Réessayer"}</button>
          <button className="review-secondary" type="button" disabled={busy} onClick={archive}>
            {busy ? (ar ? "جارٍ التحميل…" : "Téléchargement…") : (ar ? "تحميل الملف الرسمي (ZIP)" : "Télécharger le dossier officiel (ZIP)")}
          </button>
        </div>}
      </section>}
  </CompanyPage>;
}
