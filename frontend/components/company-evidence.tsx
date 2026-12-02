"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/tender-presentation";
import { preparation, preparationDownload } from "@/lib/preparation";
import type { CompanyDocument, CompanyDocumentType, Lang } from "@/lib/types";

const categories: Record<CompanyDocumentType, Record<Lang, string>> = {
  cnss: { fr: "Attestation de régularité CNSS", ar: "شهادة الوضعية لدى الصندوق الوطني للضمان الاجتماعي" },
  fiscal: { fr: "Attestation de régularité fiscale", ar: "شهادة الوضعية الجبائية" },
  rc: { fr: "Extrait du registre du commerce", ar: "مستخرج من السجل التجاري" },
  ice: { fr: "Justificatif ICE", ar: "وثيقة المعرّف الموحد للمقاولة" },
  qualification: { fr: "Qualification, classification ou agrément", ar: "شهادة التأهيل أو التصنيف أو الاعتماد" },
  certification: { fr: "Certification ou autorisation fabricant", ar: "شهادة مطابقة أو ترخيص من المُصنّع" },
  reference: { fr: "Attestation de référence d’un client", ar: "شهادة مرجعية من عميل" },
  authority: { fr: "Pouvoir de signature", ar: "تفويض التوقيع" },
  financial: { fr: "Justificatif de capacité financière", ar: "إثبات القدرة المالية" },
  insurance: { fr: "Attestation d’assurance", ar: "شهادة التأمين" },
  other: { fr: "Autre justificatif", ar: "وثيقة أخرى" },
};
const core = ["cnss", "fiscal", "rc"] as const;
const vaultUrl = "/preparation?view=vault";
const control = "mt-1 min-h-11 w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink";
const action = "inline-flex min-h-11 items-center rounded-lg px-3 py-2 text-xs font-bold hover:bg-paper focus-visible:outline focus-visible:outline-greenbrand disabled:opacity-50";
const primary = "inline-flex min-h-11 items-center rounded-lg bg-greenbrand px-4 text-sm font-bold text-white disabled:opacity-50";

type VaultSummary = {
  id: string; version_id: string; sha256: string; title: string; filename: string;
  document_type: string; status: string; scan_status: string; expiry_date?: string | null;
};
type VaultType = { code: string; label_fr: string; label_ar: string };

async function listVault() {
  const documents: VaultSummary[] = [];
  const size = 100;
  let types: VaultType[] = [];
  for (let offset = 0; ; offset += size) {
    const page = await preparation<{ documents: VaultSummary[]; types: VaultType[] }>(`/vault?size=${size}&offset=${offset}`);
    if (offset === 0) types = page.types;
    documents.push(...page.documents);
    if (page.documents.length < size) return { documents, types };
  }
}

function readFile(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1]);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

export default function CompanyEvidence({ lang, vaultEnabled }: { lang: Lang; vaultEnabled: boolean }) {
  const tr = (fr: string, ar: string) => lang === "ar" ? ar : fr;
  const [profile, setProfile] = useState<CompanyDocument[]>([]);
  const [vault, setVault] = useState<VaultSummary[]>([]);
  const [vaultTypes, setVaultTypes] = useState<VaultType[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [revision, setRevision] = useState(0);
  const [editor, setEditor] = useState<"new" | CompanyDocument | null>(null);
  const [category, setCategory] = useState<CompanyDocumentType>("other");
  const [saveInVault, setSaveInVault] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const editing = editor && editor !== "new" ? editor : null;

  useEffect(() => {
    let current = true;
    setLoading(true);
    setLoadError(false);
    Promise.allSettled([
      api.profileDocuments(),
      vaultEnabled ? listVault() : Promise.resolve({documents: [], types: []}),
    ]).then(([profileResult, vaultResult]) => {
      if (!current) return;
      if (profileResult.status === "fulfilled") setProfile(profileResult.value);
      if (vaultResult.status === "fulfilled") {
        setVault(vaultResult.value.documents);
        setVaultTypes(vaultResult.value.types);
      }
      setLoadError(profileResult.status === "rejected" || vaultResult.status === "rejected");
      setLoading(false);
    });
    return () => { current = false; };
  }, [revision, vaultEnabled]);

  const today = new Intl.DateTimeFormat("sv-SE", { timeZone: "Africa/Casablanca" }).format(new Date());
  const vaultByHash = new Map<string, VaultSummary>();
  for (const item of vault) {
    const hash = item.sha256 || item.id;
    const existing = vaultByHash.get(hash);
    if (!existing || (item.scan_status === "clean" && existing.scan_status !== "clean")) vaultByHash.set(hash, item);
  }
  const vaultItems = Array.from(vaultByHash.values());
  const profileItems = profile.filter(item => !vaultByHash.has(item.sha256));
  const profileStatus = (item: CompanyDocument) => {
    if (item.expires_on && item.expires_on < today) return "expired";
    return item.issued_on && item.issued_on <= today && item.expires_on ? "valid" : "unknown";
  };
  const vaultState: Record<string, string> = {
    valid: tr("Valide selon les dates saisies", "سارية حسب التواريخ المدخلة"),
    expiring: tr("Expiration proche", "تنتهي صلاحيتها قريبًا"),
    expired: tr("Expirée selon les dates saisies", "منتهية حسب التواريخ المدخلة"),
    quarantined: tr("Contrôle du fichier en attente", "في انتظار فحص الملف"),
    unknown: tr("Validité à déterminer", "الصلاحية غير محددة"),
  };
  const hasValid = (type: CompanyDocumentType) => vaultItems.some(item=>item.document_type===type && ["valid","expiring"].includes(item.status))
    || profileItems.some(item=>item.document_type===type && profileStatus(item)==="valid");
  const covered = core.filter(hasValid).length;

  function openEditor(value: "new" | CompanyDocument, type: CompanyDocumentType) {
    setEditor(value);setCategory(type);setSaveInVault(false);setError("");setNotice("");
  }

  async function run(work: ()=>Promise<void>) {
    if (busy) return;
    setBusy(true);setError("");setNotice("");
    try { await work(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : tr("Action indisponible.","الإجراء غير متاح.")); }
    finally { setBusy(false); }
  }

  async function save(form: FormData) {
    const issued = String(form.get("issued") || "") || null;
    const expires = String(form.get("expires") || "") || null;
    if (issued && expires && expires < issued) throw new Error(tr("L’expiration précède la date d’émission.","الانتهاء يسبق تاريخ الإصدار."));
    const details = { document_type: category, issued_on: issued, expires_on: expires };
    if (editing) {
      await api.updateProfileDocument(editing.sha256, details);
    } else {
      const file = form.get("file");
      const limit = saveInVault ? 6_291_456 : 2_097_152;
      if (!(file instanceof File) || !/\.pdf$/i.test(file.name) || file.size < 1 || file.size > limit || file.name.length > 140) {
        throw new Error(tr(`Sélectionnez un PDF de ${saveInVault ? 6 : 2} Mio maximum.`, `اختر ملف PDF لا يتجاوز ${saveInVault ? 6 : 2} ميبيبايت.`));
      }
      const content_base64 = await readFile(file);
      if (vaultEnabled && saveInVault) {
        await preparation("/vault","POST",{
          document_type: category,title:file.name,filename:file.name,content_base64,
          issue_date:issued,expiry_date:expires,
        });
      } else {
        await api.uploadProfileDocument({...details,filename:file.name,content_base64});
      }
    }
    setEditor(null);setRevision(value=>value+1);
    setNotice(tr("Pièce enregistrée.", "تم حفظ الوثيقة."));
  }

  return <section id="company-evidence" aria-labelledby="company-evidence-heading" className="scroll-mt-24 rounded-2xl border border-line bg-white p-4 shadow-sm sm:p-6">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h3 id="company-evidence-heading" className="font-display text-xl font-bold text-ink">{tr("Pièces justificatives","الوثائق الداعمة")}</h3>
        <p className="mt-1 text-sm text-muted">{tr("Ajoutez une pièce au profil et choisissez si elle doit être réutilisable dans vos offres.","أضف الوثيقة إلى الملف الشخصي واختر إن أردت استخدامها في عروضك.")}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={primary} disabled={busy} onClick={()=>openEditor("new","other")}>{tr("Ajouter une pièce","إضافة وثيقة")}</button>
        {vaultEnabled&&<Link href={vaultUrl} className={action}>{tr("Ouvrir le coffre-fort","فتح الخزنة")}</Link>}
      </div>
    </div>
    {!loading&&<p className="mt-4 text-xs font-bold text-muted">{tr(`${covered}/3 justificatifs de base à jour selon les dates saisies`, `${covered} من 3 وثائق أساسية سارية حسب التواريخ المدخلة`)}</p>}
    <div className="mt-2 grid gap-2 sm:grid-cols-3">
      {core.map(type=>{
        const inVault = vaultItems.some(item=>item.document_type===type);
        const inProfile = profileItems.some(item=>item.document_type===type);
        return <button type="button" key={type} className="min-w-0 rounded-xl border border-line bg-paper/40 p-3 text-start hover:border-greenbrand" onClick={()=>openEditor("new",type)}>
          <span className="block text-sm font-bold">{categories[type][lang]}</span>
          <span className="mt-1 block text-xs text-muted">{inVault ? tr("Dans le coffre-fort","في الخزنة") : inProfile ? tr("Dans le profil","في الملف الشخصي") : tr("À déposer","في انتظار الإيداع")}</span>
        </button>;
      })}
    </div>

    {editor&&<form key={editing?.sha256 ?? "new"} className="mt-4 rounded-xl border border-line p-4" onSubmit={event=>{
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      void run(()=>save(form));
    }}>
      <h4 className="text-sm font-bold">{editing ? tr("Modifier la pièce","تعديل الوثيقة") : tr("Déposer une pièce","رفع وثيقة")}</h4>
      <fieldset disabled={busy} className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="text-xs font-bold">{tr("Catégorie","فئة الوثيقة")}
          <select className={control} value={category} onChange={event=>setCategory(event.target.value as CompanyDocumentType)}>
            {(Object.keys(categories) as CompanyDocumentType[]).map(type=><option key={type} value={type}>{categories[type][lang]}</option>)}
          </select>
        </label>
        {!editing&&<label className="text-xs font-bold">{tr("Fichier PDF","ملف PDF")}<input className={control} name="file" type="file" accept=".pdf,application/pdf" required/></label>}
        <label className="text-xs font-bold">{tr("Date d’émission (facultative)","تاريخ الإصدار (اختياري)")}<input className={control} name="issued" type="date" defaultValue={editing?.issued_on ?? ""}/></label>
        <label className="text-xs font-bold">{tr("Date d’expiration (facultative)","تاريخ الانتهاء (اختياري)")}<input className={control} name="expires" type="date" defaultValue={editing?.expires_on ?? ""}/></label>
        {!editing&&vaultEnabled&&<label className="flex items-start gap-2 text-sm sm:col-span-2">
          <input className="mt-1" type="checkbox" checked={saveInVault} onChange={event=>setSaveInVault(event.target.checked)}/>
          <span>{tr("Enregistrer aussi dans le coffre-fort pour mes offres","احفظها أيضًا في الخزنة لاستخدامها في عروضي")}</span>
        </label>}
      </fieldset>
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="submit" disabled={busy} className={primary}>{tr("Enregistrer","حفظ")}</button>
        <button type="button" disabled={busy} className={action} onClick={()=>setEditor(null)}>{tr("Annuler","إلغاء")}</button>
      </div>
    </form>}

    <div aria-live="polite" className="mt-3 text-sm">
      {notice&&<p className="text-greenbrand">{notice}</p>}
      {error&&<p role="alert" className="text-red-800">{error}</p>}
    </div>
    {loading&&<p role="status" className="mt-3 text-sm text-muted">{tr("Chargement des pièces…","جارٍ تحميل الوثائق…")}</p>}
    {loadError&&<p role="alert" className="mt-3 text-sm text-red-800">{tr("Certaines pièces sont indisponibles.","بعض الوثائق غير متاحة.")} <button type="button" className={action} onClick={()=>setRevision(value=>value+1)}>{tr("Réessayer","إعادة المحاولة")}</button></p>}
    {!loading&&!loadError&&vaultItems.length===0&&profileItems.length===0&&<p className="mt-3 text-sm text-muted">{tr("Aucune pièce déposée.","لم تُرفع أي وثيقة.")}</p>}
    <ul className="mt-2 divide-y divide-line">
      {vaultItems.map(item=><li key={item.id} className="flex flex-wrap items-center gap-x-4 py-3">
        <div className="min-w-0 flex-1 basis-56">
          <p className="break-words text-sm font-bold" dir="auto">{item.title}</p>
          <p className="text-xs text-muted">{tr("Coffre-fort","الخزنة")} · {vaultTypes.find(type=>type.code===item.document_type)?.[lang==="fr"?"label_fr":"label_ar"] ?? item.document_type}</p>
          <p className="text-xs text-muted">{vaultState[item.status] ?? vaultState.unknown}{item.expiry_date&&<> · {formatDate(item.expiry_date,lang)}</>}</p>
        </div>
        {item.scan_status==="clean"&&<button type="button" disabled={busy} className={action+" text-greenbrand"} onClick={()=>void run(()=>preparationDownload(`/vault/versions/${item.version_id}/download`,item.filename))}>{tr("Télécharger","تنزيل")}</button>}
      </li>)}
      {profileItems.map(item=><li key={item.sha256} className="flex flex-wrap items-center gap-x-4 py-3">
        <div className="min-w-0 flex-1 basis-56">
          <p className="break-words text-sm font-bold" dir="auto">{item.filename}</p>
          <p className="text-xs text-muted">{tr("Profil","الملف الشخصي")} · {categories[item.document_type]?.[lang] ?? categories.other[lang]}</p>
          <p className="text-xs text-muted">{vaultState[profileStatus(item)]}{item.expires_on&&<> · {formatDate(item.expires_on,lang)}</>}</p>
        </div>
        {vaultEnabled&&<button type="button" disabled={busy} className={action+" text-greenbrand"} onClick={()=>void run(async()=>{
          await preparation(`/vault/import-profile/${item.sha256}`,"POST");
          setRevision(value=>value+1);setNotice(tr("Pièce disponible dans le coffre-fort.","الوثيقة متاحة في الخزنة."));
        })}>{tr("Enregistrer dans le coffre-fort","حفظ في الخزنة")}</button>}
        <button type="button" disabled={busy} className={action} onClick={()=>void run(()=>api.downloadProfileDocument(item))}>{tr("Télécharger","تنزيل")}</button>
        <button type="button" disabled={busy} className={action} onClick={()=>openEditor(item,item.document_type)}>{tr("Modifier","تعديل")}</button>
        <button type="button" disabled={busy} className={action+" text-red-800"} onClick={()=>{
          if (window.confirm(tr(`Retirer « ${item.filename} » ?`, `حذف «${item.filename}»؟`))) void run(async()=>{
            await api.deleteProfileDocument(item.sha256);
            setRevision(value=>value+1);
          });
        }}>{tr("Retirer","حذف")}</button>
      </li>)}
    </ul>
  </section>;
}
