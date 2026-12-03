"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import BrandLoader from "@/app/brand-loader";
import { getAuth } from "@/app/lib";
import CompanyPage from "@/components/company-page";
import SubmissionTracking from "@/components/submission-tracking";
import { WorkspaceMetrics } from "@/components/company-settings";
import { ActionLink, Badge, Card, DataTable, PageHeader, StateMessage } from "@/components/cap-ui";
import { DashboardIcon } from "@/app/dashboard/dashboard-icon";
import flow from "./preparation.module.css";
import { loginHref } from "@/lib/session-destination";
import { Suspense, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { preparation, preparationDownload, preparationPdfPreview } from "@/lib/preparation";
import { formatDate, formatDeadline, formatMoney, opportunityHref, sourceHref } from "@/lib/tender-presentation";
import { api } from "@/lib/api";
import type { Lang, Opportunity, OpportunityAction } from "@/lib/types";

type Locator = { filename?: string; article?: string; pages?: string; initial_stage?: string; check?: string;
  envelope?:string;
  document_type?: string; category?: string; mandatory?: boolean | null; exempt?: boolean; area?: string; section?: string;
  official_quantity?: string; official_designation?: string; guidance?:boolean; condition?:string; applicable?:boolean|null; applicability_origin?: "profile"; admin_document?: string;
  reference_threshold?: { minimum_count:number; estimate_percent:number } };
type VaultDoc = { id: string; version_id: string; title: string; filename: string; status: string; document_type: string;
  issuer?: string | null; issue_date?: string | null; expiry_date?: string | null; expiry_not_applicable?: boolean;
  notes?: string | null; scan_status: string; scan_reason?: string | null };
type Vault = { types: { code: string; label_fr: string; label_ar: string }[]; documents: VaultDoc[] };
type Item = { id: string; title: string; requirement: string; source: Locator; stage: string; assignee?: string; due_date?: string; comments?: string; document_version_id?: string; confirmation?: string; document_status: string;
  filename?: string; issue_date?: string; expiry_date?: string; expiry_not_applicable?: boolean; section_approved?: boolean; reference_versions?: string[] };
type Line = { id: string; number: string; designation: string; quantity: string | null; unit: string | null; unit_price: string | null; unit_cost: string | null; vat: string | null; technical_version_id?: string; technical_reviewed?: boolean; source?:Locator; line_ht?: string | null };
type Proposal = { section:string; content:string; revision:number; approved_at?:string };
type Issue = { code: string; severity: string; message: string; source?: Locator; item_id?:string; area?:string; section?:string };
type Step = "overview" | "papers" | "technical" | "price" | "review" | "submission";
type Draft = { id: string; version: number; text_content: string; missing: string[]; approved_at?: string; official_filename?: string; document_kind?:string; provenance: Record<string, unknown> };
type Supplier = { id: string; name: string; contact_id?: string; email?: string; phone?: string; opted_out_at?: string;
  city?:string; categories?:string[]; terms?:string; notes?:string; rating?:number };
type SupplierInteraction = { rfq_id:string; reference:string; lot:number; response_due:string; received:number };
type SupplierCandidate = { name: string; city: string; evidence: string; source_url: string; source_title: string };
type ReviewResult = { readable_sections: number; missing_fields: string[]; validity?: string; ai_status: string;
  findings: { locator: string; quote: string; action: string }[] };
type Room = {
  room: { id: string; reference: string; lot: number; title: string; readiness: string; scope_reviewed: boolean; opening_date?: string; opening_source?: Locator; analysis_revision?:string };
  items: Item[]; lines: Line[]; drafts: Draft[]; rfqs: { id: string; state: string; response_due: string }[];
  assumptions: Record<string, string | null>; estimate: string | null;
  pricing: { ht: string; vat: string; ttc: string; profit: string | null; margin: string | null; complete: boolean };
  audit: Issue[];
  progress?: { completed:number; total:number };
  workspace_enabled?: boolean;
  sections?: Proposal[];
};
type Rfq = {
  rfq: { id: string; state: string; response_due: string };
  lines: { price_line_id: string; snapshot: Line }[];
  recipients: { contact_id: string; state: string; name: string; terms?:string; email_link?: string; whatsapp_link?: string }[];
  quotes: { id: string; price_line_id: string; contact_id: string; unit_cost: string; currency: string; lowest: boolean; expired: boolean;
    conformity: string; confirmed_at?: string; expires_on?: string; lead_days?: number; warranty?: string; brand?: string }[];
  comparison?: { id:string;contact_id:string;currency:string;total_ht:string;lead_days:number|null;expires_on:string;warranty?:string }[];
  text: string;
};
type Preference = { enabled: boolean; language: Lang; quiet_start?: string; quiet_end?: string; email_enabled?: boolean; whatsapp_enabled?: boolean };
type Notification = { id: string; kind: string; seen_at?: string; payload: { events: { ref: string; due: string; remaining: number }[] } };
type Command = (work: () => Promise<unknown>, showConfirmation?: boolean) => void;
type T = (fr: string, ar: string) => string;

function issueStep(issue:Issue):Step {
  if (["pricing","technical_sheet"].includes(issue.code)) return "price";
  if (issue.area==="technical"||issue.code==="proposal_section") return "technical";
  return ["piece","stage","scope","authority","guarantee","reference_evidence"].includes(issue.code)?"papers":"review";
}

function issueLabel(issue:Issue,t:T) {
  const labels:Record<string,string> = {
    scope:"قارن نطاق الحصة وقائمة الوثائق مع الملف الرسمي", stage:"حدّد مرحلة تقديم هذه الوثيقة",
    piece:"أرفق الوثيقة أو راجع صلاحيتها", proposal_section:"حرّر القسم وراجعه",
    pricing:"استكمل الكميات والأسعار ونسب الضريبة", technical_sheet:"أرفق البطاقة التقنية وراجعها",
    closed:"المناقصة مغلقة", deadline:"راجع أجل الإيداع", opening:"تاريخ فتح الأظرفة غير مؤكد",
    guarantee:"أرفق إثبات الضمان الخاص بهذه الحصة", authority:"أرفق إثبات صلاحية التوقيع",
    reference_evidence:"راجع المراجع المهنية المطلوبة في تحليل العرض",
  };
  if (!labels[issue.code]) return issue.message;
  const title=issue.item_id ? issue.message.split(" · ")[0] : "";
  return t(issue.message, title ? `${labels[issue.code]} · ${title}` : labels[issue.code]);
}

const workspaceSteps = [
  ["overview", "Vue d’ensemble", "نظرة عامة"],
  ["papers", "Dossier administratif", "الملف الإداري"],
  ["technical", "Proposition technique", "العرض التقني"],
  ["price", "Proposition financière", "العرض المالي"],
  ["review", "Contrôle final", "المراجعة النهائية"],
  ["submission", "Suivi du dépôt", "تتبّع الإيداع"],
] as const;

const fieldClass = "min-h-11 w-full min-w-0 rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink";
const actionClass = "inline-flex min-h-11 items-center justify-center rounded-lg bg-greenbrand px-4 py-2 text-sm font-bold text-white disabled:opacity-50";
const linkClass = "inline-flex min-h-11 items-center rounded-lg border border-line px-3 text-sm font-bold text-greenbrand";
const panel = "space-y-3 rounded-xl border border-line bg-white p-4 sm:p-5";
const grid = "grid min-w-0 gap-3 sm:grid-cols-2";
const dash = "—";
const flat = (form: FormData, key: string) => String(form.get(key) ?? "").trim();
const optional = (form: FormData, key: string) => flat(form, key) || null;
const money = (value: string | null, ar: boolean) => {
  if (value == null) return dash;
  const [integer, cents] = value.split(".");
  const group = new Intl.NumberFormat(ar ? "ar-MA" : "fr-MA").format(BigInt(integer));
  return `${group}${cents && /[1-9]/.test(cents) ? "," + cents : ""} MAD`;
};

function Field({ label, name, type = "text", value, required = false, long = false }: {
  label: string; name: string; type?: string; value?: string | null; required?: boolean; long?: boolean;
}) {
  return <label className="block min-w-0 space-y-1 text-xs font-bold text-ink">{label}
    {long ? <textarea className={fieldClass} rows={3} name={name} defaultValue={value ?? ""} required={required}/>
      : <input className={fieldClass} name={name} defaultValue={value ?? ""} required={required} type={type}
          inputMode={type === "number" ? "decimal" : undefined} step={type === "number" ? "any" : undefined}
          dir={["email","tel","date","time","number"].includes(type) ? "ltr" : "auto"}/>}
  </label>;
}

function Form({ children, submit, onSubmit, submitText, feedback }: {
  children: ReactNode; onSubmit(form: FormData): void; submit?: boolean; submitText: string; feedback?: ReactNode;
}) {
  function handle(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSubmit(new FormData(event.currentTarget));
  }
  return <form onSubmit={handle} className="space-y-3">
    <fieldset className={grid} disabled={submit}>{children}</fieldset>
    <div className="flex flex-wrap items-center gap-3"><button className={actionClass} type="submit" disabled={submit}>{submitText}</button>{feedback}</div>
  </form>;
}

function Cite({ reference, source }: { reference: string; source?: Locator }) {
  if (!source?.filename) return null;
  return <a className={linkClass} href={sourceHref(reference, source.filename, source.pages)}>
    <bdi dir="ltr">{[source.filename, source.article, source.pages && "p. " + source.pages].filter(Boolean).join(" · ")}</bdi>
  </a>;
}

function encode(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(reader.error);
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1]);
    reader.readAsDataURL(file);
  });
}

function ReviewFindings({ result, t }: {result:ReviewResult;t:T}) {
  const validity:Record<string,string> = {
    valid:t("Valide d’après les dates saisies","سارية حسب التواريخ المدخلة"),
    expiring:t("Expiration proche","تنتهي صلاحيتها قريبًا"), expired:t("Échue d’après les dates saisies","منتهية حسب التواريخ المدخلة"),
    unknown:t("Validité à déterminer","الصلاحية غير محددة"),
  };
  return <div role="status" className={flow.attachHelp}>
    <div className="space-y-2">
      <p>{result.readable_sections ? t(result.readable_sections===1 ? "1 passage lisible" : `${result.readable_sections} passages lisibles`,
        result.readable_sections===1 ? "مقطع واحد قابل للقراءة" : `${result.readable_sections} مقاطع قابلة للقراءة`)
        : t("Aucun texte exploitable. Pour un scan, contrôlez la pièce originale.","لا يوجد نص قابل للقراءة. راجع أصل الوثيقة الممسوحة.")}</p>
      {result.validity&&<p>{validity[result.validity] ?? result.validity}</p>}
      {!!result.missing_fields.length&&<p>{t("Champs à compléter","حقول يجب إكمالها")} · {result.missing_fields.join(", ")}</p>}
      {result.ai_status==="unavailable"&&<p>{t("Le contrôle local est disponible. La revue IA a échoué ou est indisponible.","الفحص المحلي متاح. تعذّرت المراجعة بالذكاء الاصطناعي.")}</p>}
      {result.ai_status==="reviewed"&&result.findings.length===0&&<p>{t("Aucune observation sourcée dans les passages lus.","لم تظهر ملاحظات موثّقة في المقاطع المقروءة.")}</p>}
      {!!result.findings.length&&<ul className="space-y-2">{result.findings.map((finding,index)=><li key={index}>
        <strong dir="auto">{finding.action}</strong>
        <p dir="auto"><bdi>{finding.locator}</bdi> · « {finding.quote} »</p>
      </li>)}</ul>}
    </div>
  </div>;
}

function DocumentReview({ path, t, lang, ai }: {path:string;t:T;lang:Lang;ai:boolean}) {
  const [result,setResult]=useState<ReviewResult|null>(null);
  const [pending,setPending]=useState(false);
  const [error,setError]=useState("");
  function check(useAi:boolean) {
    if (useAi&&!window.confirm(t("Autorisez-vous l’envoi d’extraits de cette pièce au fournisseur IA pour la relire ?","هل تسمح بإرسال مقتطفات من هذه الوثيقة إلى مزوّد الذكاء الاصطناعي لمراجعتها؟"))) return;
    setPending(true);setError("");
    void preparation<ReviewResult>(path,"POST",{use_ai:useAi,language:lang})
      .then(setResult).catch(error=>setError(error.message)).finally(()=>setPending(false));
  }
  return <div className="space-y-2">
    <div className="flex flex-wrap gap-2">
      <button type="button" className={linkClass} disabled={pending} onClick={()=>check(false)}>{t("Contrôler le document","افحص الوثيقة")}</button>
      {ai&&<button type="button" className={linkClass} disabled={pending} onClick={()=>check(true)}>{t("Relire avec l’IA","راجع بالذكاء الاصطناعي")}</button>}
    </div>
    {pending&&<p className={flow.hint} role="status">{t("Lecture du document…","جارٍ قراءة الوثيقة…")}</p>}
    {error&&<p role="alert" className="text-sm text-red-800">{error}</p>}
    {result&&<ReviewFindings result={result} t={t}/>}
  </div>;
}

function VaultDateFields({doc,t}: {doc?:VaultDoc;t:T}) {
  const [issue,setIssue]=useState(doc?.issue_date ?? "");
  const [expiry,setExpiry]=useState(doc?.expiry_date ?? "");
  const [noExpiry,setNoExpiry]=useState(!!doc?.expiry_not_applicable);
  const today=new Intl.DateTimeFormat("sv-SE",{timeZone:"Africa/Casablanca",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());
  const datesChanged=!doc||issue!==(doc.issue_date??"")||expiry!==(doc.expiry_date??"")||noExpiry!==!!doc.expiry_not_applicable;
  const issueError=datesChanged&&issue>today?t("La date d’émission ne peut pas être dans le futur.","لا يمكن أن يكون تاريخ الإصدار في المستقبل."):"";
  const expiryError=datesChanged&&!noExpiry&&issue&&expiry&&expiry<issue?t("La date d’expiration doit être égale ou postérieure à la date d’émission.","يجب ألا يسبق تاريخ انتهاء الصلاحية تاريخ الإصدار."):"";
  return <>
    <label className="block space-y-1 text-xs font-bold">{t("Date d’émission (facultative)","تاريخ الإصدار (اختياري)")}
      <input className={fieldClass} name="issue_date" type="date" dir="ltr" value={issue} max={datesChanged?today:undefined} aria-invalid={!!issueError} onChange={event=>setIssue(event.target.value)}/>
      {issueError&&<span className="block text-red-800" role="alert">{issueError}</span>}
    </label>
    <label className="block space-y-1 text-xs font-bold">{t("Date d’expiration (facultative)","تاريخ انتهاء الصلاحية (اختياري)")}
      <input className={fieldClass} name="expiry_date" type="date" dir="ltr" value={noExpiry?"":expiry} min={datesChanged&&issue?issue:undefined} disabled={noExpiry} aria-invalid={!!expiryError} onChange={event=>setExpiry(event.target.value)}/>
      {expiryError&&<span className="block text-red-800" role="alert">{expiryError}</span>}
    </label>
    <label className="flex min-h-11 items-center gap-2 text-sm sm:col-span-2"><input name="no_expiry" type="checkbox" checked={noExpiry} onChange={event=>setNoExpiry(event.target.checked)}/>{t("Le document indique une validité sans échéance","تنص الوثيقة على صلاحية بلا أجل")}</label>
    <p className={flow.hint+" sm:col-span-2"}>{t("Reprenez les dates inscrites sur la pièce. Si aucune échéance n’est indiquée, laissez la date vide et la case décochée.","أدخل التواريخ المدونة على الوثيقة. إذا لم تذكر تاريخ انتهاء، اترك الحقل فارغًا والخانة غير محددة.")}</p>
  </>;
}

function DocumentMetadataForm({doc,t,run,busy,onClose}: {doc:VaultDoc;t:T;run:Command;busy:boolean;onClose:()=>void}) {
  return <div className={flow.attachHelp}>
    <div>
      <h3 className="mb-2 font-bold">{t("Modifier les informations","تعديل بيانات الوثيقة")}</h3>
      <Form submit={busy} submitText={t("Enregistrer les modifications","احفظ التعديلات")} onSubmit={form=>run(async()=>{
        const values={
          title:flat(form,"title"),issuer:optional(form,"issuer"),
          issue_date:optional(form,"issue_date"),expiry_date:optional(form,"expiry_date"),
          expiry_not_applicable:form.has("no_expiry"),notes:optional(form,"notes"),
        };
        const changes=Object.fromEntries(Object.entries(values).filter(([key,value])=>
          value!==(key==="expiry_not_applicable" ? !!doc.expiry_not_applicable : doc[key as keyof typeof values]??null)));
        if (Object.keys(changes).length) await preparation(`/vault/${doc.id}`,"PATCH",{version_id:doc.version_id,...changes});
        onClose();
      })}>
        <Field name="title" label={t("Intitulé","عنوان الوثيقة")} value={doc.title} required/>
        <Field name="issuer" label={t("Émetteur","الجهة المصدرة")} value={doc.issuer}/>
        <VaultDateFields doc={doc} t={t}/>
        <div className="sm:col-span-2"><Field name="notes" label={t("Notes","ملاحظات")} value={doc.notes} long/></div>
        <p className={flow.hint+" sm:col-span-2"}>{t("Un changement de date demande de vérifier à nouveau la pièce dans les dossiers qui l’utilisent.","تعديل التاريخ يستلزم مراجعة الوثيقة مجددًا في ملفات العروض التي تستخدمها.")}</p>
      </Form>
      <button type="button" className={linkClass+" mt-2"} disabled={busy} onClick={onClose}>{t("Annuler","إلغاء")}</button>
    </div>
  </div>;
}

function VaultPreview({ document, t }: {document:VaultDoc;t:T}) {
  const [requested,setRequested]=useState(false);
  const [url,setUrl]=useState("");
  const [failed,setFailed]=useState(false);
  useEffect(()=>{
    if(!requested)return;
    let pending=true;
    let blob="";
    void preparationPdfPreview(document.version_id).then(link=>{
      if(!pending){URL.revokeObjectURL(link);return;}
      blob=link;setUrl(link);
    }).catch(()=>{if(pending)setFailed(true);});
    return()=>{pending=false;if(blob)URL.revokeObjectURL(blob);};
  },[requested,document.version_id]);
  if (document.scan_status!=="clean" || !document.filename.toLowerCase().endsWith(".pdf")) return null;
  return <div className="space-y-2">
    <button type="button" className={linkClass} aria-expanded={requested} onClick={()=>{
      setUrl("");setFailed(false);setRequested(!requested);
    }}>{requested?t("Fermer l’aperçu","أغلق المعاينة"):t("Aperçu PDF","معاينة PDF")}</button>
    {requested && (failed ? <p role="alert">{t("Aperçu indisponible. Réessayez ou téléchargez le fichier.","المعاينة غير متاحة. أعد المحاولة أو نزّل الملف.")}</p>
      : url ? <iframe title={document.title} src={url} className="h-96 w-full rounded-lg border border-line"/> :
      <p role="status">{t("Ouverture de l’aperçu…","جارٍ فتح المعاينة…")}</p>)}
  </div>;
}

function quarantineReason(reason: string | null | undefined, t: T) {
  switch (reason) {
    case "scanner_unavailable":
      return t("Le scanner de sécurité est indisponible. Réessayez plus tard.", "ماسح الأمان غير متاح. أعد المحاولة لاحقًا.");
    case "scanner_timeout":
      return t("Le contrôle de sécurité a dépassé le délai prévu. Relancez-le.", "انتهت مهلة الفحص الأمني. أعد تشغيله.");
    case "scan_unconfirmed":
      return t("Le scanner n’a pas pu confirmer que le fichier est sûr. Relancez le contrôle.", "لم يؤكد الماسح سلامة الملف. أعد الفحص.");
    case "threat_detected":
      return t("Le scanner a détecté une menace. Utilisez une autre copie du document.", "اكتشف الماسح تهديدًا. استخدم نسخة أخرى من الوثيقة.");
    default:
      return t("Le motif du précédent contrôle n’est pas enregistré. Relancez le contrôle pour obtenir un résultat.", "سبب الفحص السابق غير مسجّل. أعد الفحص للحصول على نتيجة.");
  }
}

function VaultView({ data, t, lang, ai, run, busy, requestedType, embedded=false }: { data: Vault; t: T; lang:Lang;ai:boolean;run: Command; busy: boolean; requestedType?: string; embedded?:boolean }) {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [type, setType] = useState("");
  const [cards, setCards] = useState(false);
  const uploadPanel = useRef<HTMLDetailsElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [replacement, setReplacement] = useState<VaultDoc | null>(null);
  const [editing,setEditing]=useState<VaultDoc|null>(null);
  const [history, setHistory] = useState<{ documentId:string; entries:({ id: string; version: number; filename: string } & Pick<VaultDoc,"scan_status"|"scan_reason">)[] }>();
  const [scanPending, setScanPending] = useState("");
  const [scanAnnouncement, setScanAnnouncement] = useState<{id: string; message: string}>();
  const [uploadReview,setUploadReview]=useState<ReviewResult|null>(null);
  const [duplicate,setDuplicate]=useState(false);
  const statuses: Record<string, string> = {
    valid: t("✓ Valide", "✓ صالحة"), expiring: t("! Expire bientôt", "! تنتهي قريبًا"), expired: t("× Expiré", "× منتهية"),
    unknown: t("? Validité inconnue", "? الصلاحية غير محددة"), quarantined: t("! En quarantaine", "! في الحجر"),
  };
  const filtered = data.documents.filter(doc=>doc.id===editing?.id ||
    ((!status||doc.status===status)&&(!type||doc.document_type===type)
      && `${doc.title} ${doc.filename}`.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())));
  function scanAction(versionId: string, reason?: string | null) {
    return <div className="flex flex-wrap items-center gap-2">
      <p className={flow.hint}>{quarantineReason(reason,t)}</p>
      <button type="button" className={linkClass} disabled={busy || !!scanPending}
        onClick={()=>run(async()=>{
          setScanAnnouncement(undefined);
          setScanPending(versionId);
          try {
            const result=await preparation<Pick<VaultDoc,"scan_status"|"scan_reason">>(`/vault/versions/${versionId}/rescan`,"POST");
            setHistory(current=>current && {...current,entries:current.entries.map(entry=>entry.id===versionId ? {...entry,...result} : entry)});
            setScanAnnouncement({id:versionId,message:result.scan_status==="clean"
              ? t("Contrôle de sécurité réussi. Cette version est disponible.", "اجتازت النسخة الفحص الأمني وأصبحت متاحة.")
              : quarantineReason(result.scan_reason,t)});
          } finally {
            setScanPending("");
          }
        },false)}>
        {scanPending===versionId ? t("Contrôle en cours…","الفحص جارٍ…") : t("Relancer le contrôle de sécurité","إعادة الفحص الأمني")}
      </button>
    </div>;
  }
  return <>
    {!embedded && <WorkspaceMetrics items={[
      {label:t("Documents classés","وثائق مصنّفة"),value:data.documents.length},
      {label:t("Valides","صالحة"),value:data.documents.filter(doc=>doc.status==="valid").length},
      {label:t("À renouveler","تحتاج إلى تجديد"),value:data.documents.filter(doc=>doc.status==="expiring"||doc.status==="expired").length},
      {label:t("À contrôler","تحتاج إلى فحص"),value:data.documents.filter(doc=>doc.status==="unknown"||doc.status==="quarantined").length},
    ]}/>}
    <div className={embedded ? flow.libraryEmbedded : flow.libraryWorkspace}>
    <details ref={uploadPanel} className={`${flow.workspaceDisclosure} ${flow.libraryTool}`} open={(!!requestedType || !data.documents.length || !!replacement) || undefined}>
      <summary>{replacement ? t("Nouvelle version", "إصدار جديد") : t("Ajouter une pièce", "إضافة وثيقة")}</summary>
      <p className="text-sm text-muted">{t("PDF, DOCX, XLSX, PNG ou JPEG · 6 Mio maximum. Les pièces à contrôler restent en quarantaine.",
        "ملف PDF أو DOCX أو XLSX أو PNG أو JPEG حتى 6 ميبيبايت. تبقى الوثائق في الحجر إلى حين الفحص.")}</p>
      {embedded && <p className={flow.hint}>{t("Après l’ajout, revenez à la liste des pièces pour associer ce fichier à son exigence.", "بعد الرفع، ارجع إلى قائمة الوثائق واربط الملف بالبند المناسب.")}</p>}
      <Form submit={busy} submitText={t("Déposer la pièce", "إيداع الوثيقة")} onSubmit={form => run(async () => {
        if (!file || file.size > 6 * 1024 * 1024) throw new Error(t("Choisissez un fichier de 6 Mio maximum.", "اختر ملفًا لا يتجاوز 6 ميبيبايت."));
        const uploaded=await preparation<{review?:ReviewResult;already_present?:boolean}>("/vault", "POST", {
          document_type: flat(form,"document_type"), title: flat(form,"title"), issuer: optional(form,"issuer"),
          issue_date: optional(form,"issue_date"), expiry_date: optional(form,"expiry_date"), notes: optional(form,"notes"),
          expiry_not_applicable: form.has("no_expiry"), document_id: replacement?.id ?? null,
          filename:file.name, content_base64:await encode(file),
        });
        setUploadReview(uploaded.review ?? null);
        setDuplicate(uploaded.already_present===true);
        setFile(null); setReplacement(null);
      })}>
        <label className="block space-y-1 text-xs font-bold">{t("Type", "النوع")}<select key={replacement?.id ?? requestedType ?? "new"} name="document_type" className={fieldClass} defaultValue={replacement?.document_type ?? requestedType} required>
          {data.types.map(item=><option key={item.code} value={item.code}>{t(item.label_fr,item.label_ar)}</option>)}
        </select></label>
        <Field key={`title:${replacement?.id ?? "new"}`} label={t("Intitulé", "العنوان")} name="title" value={replacement?.title} required/>
        <Field label={t("Émetteur (facultatif)", "الجهة المصدرة (اختياري)")} name="issuer"/>
        <VaultDateFields key={`dates:${replacement?.id ?? "new"}`} t={t}/>
        <details className={flow.disclosure+" sm:col-span-2"}><summary>{t("Ajouter une note (facultatif)","إضافة ملاحظة (اختياري)")}</summary>
          <Field label={t("Notes", "ملاحظات")} name="notes" long/>
        </details>
        <div className="space-y-2 rounded-lg border border-dashed border-line p-3" onDragOver={event=>event.preventDefault()}
          onDrop={event=>{event.preventDefault(); setFile(event.dataTransfer.files[0] ?? null);}}>
          <label className="block space-y-1 text-xs font-bold">{t("Déposez ou choisissez un fichier","أفلت الملف أو اختره")}
            <input className={fieldClass} type="file" accept=".pdf,.docx,.xlsx,.png,.jpg,.jpeg" onChange={event=>setFile(event.target.files?.[0] ?? null)}/></label>
          <label className="block space-y-1 text-xs font-bold">{t("Photo depuis le téléphone","التقاط صورة بالهاتف")}
            <input className={fieldClass} type="file" accept="image/png,image/jpeg" capture="environment" onChange={event=>setFile(event.target.files?.[0] ?? null)}/></label>
          <p aria-live="polite" className="break-all text-sm">{file?.name}</p>
        </div>
      </Form>
      {uploadReview&&<ReviewFindings result={uploadReview} t={t}/>}
      {duplicate&&<p role="status" className={flow.hint}>{t("Ce fichier est déjà dans le coffre-fort.","هذا الملف موجود بالفعل في الخزنة.")}</p>}
      {replacement && <button className={linkClass} onClick={()=>setReplacement(null)}>{t("Annuler la nouvelle version","إلغاء الإصدار الجديد")}</button>}
    </details>
    <Card id="company-vault" title={t("Documents de l’entreprise","وثائق الشركة")} icon={<DashboardIcon name="shield"/>} action={<Badge>{data.documents.length}</Badge>}>
      <div className={flow.libraryFilters}>
        <input value={search} onChange={event=>setSearch(event.target.value)} className={fieldClass} aria-label={t("Rechercher","بحث")} placeholder={t("Rechercher une pièce","ابحث عن وثيقة")}/>
        <select value={status} onChange={event=>setStatus(event.target.value)} className={fieldClass} aria-label={t("État","الحالة")}>
          <option value="">{t("Tous les états","جميع الحالات")}</option>{Object.entries(statuses).map(([key,label])=><option value={key} key={key}>{label}</option>)}</select>
        <select value={type} onChange={event=>setType(event.target.value)} className={fieldClass} aria-label={t("Type de pièce","نوع الوثيقة")}>
          <option value="">{t("Tous les types","جميع الأنواع")}</option>{data.types.map(item=><option value={item.code} key={item.code}>{t(item.label_fr,item.label_ar)}</option>)}</select>
        <button className={linkClass} onClick={()=>setCards(value=>!value)}>{cards?t("Vue liste","عرض قائمة"):t("Vue grille","عرض شبكة")}</button>
      </div>
      {!data.documents.length && <StateMessage title={t("Votre coffre est vide","خزنتك فارغة")}>{t("Déposez votre première pièce pour la réutiliser dans vos dossiers.","أودع وثيقتك الأولى لإعادة استخدامها في ملفاتك.")}</StateMessage>}
      {data.documents.length>0&&!filtered.length&&<p className={flow.hint}>{t("Aucune pièce ne correspond aux filtres.","لا توجد وثائق تطابق المرشحات.")}</p>}
      <ul className={cards ? grid : "space-y-2"}>{filtered.map(doc=>
        <li key={doc.id} className={flow.libraryRow}>
          <div className={flow.librarySummary}>
            <div><p className="font-bold" dir="auto">{doc.title}</p>
              <p className={flow.hint}>{data.types.find(item=>item.code===doc.document_type)?.[lang==="ar"?"label_ar":"label_fr"]}
                {doc.expiry_date && <> · <bdi>{formatDate(doc.expiry_date,lang)}</bdi></>}</p></div>
            <Badge tone={doc.status==="valid"?"success":doc.status==="unknown"?"neutral":"warning"}>{statuses[doc.status] ?? doc.status}</Badge>
            {doc.scan_status==="clean"&&<button className={linkClass} onClick={()=>run(()=>preparationDownload(`/vault/versions/${doc.version_id}/download`,doc.filename))}>{t("Télécharger","تنزيل")}</button>}
          </div>
          {doc.scan_status==="quarantined"&&scanAction(doc.version_id,doc.scan_reason)}
          {scanAnnouncement?.id===doc.version_id&&<p role="status" className={flow.hint}>{scanAnnouncement.message}</p>}
          <details className={flow.disclosure}>
            <summary>{t("Gérer la pièce","إدارة الوثيقة")}</summary>
            <div className="flex flex-wrap gap-2">
            <button type="button" className={linkClass} aria-expanded={editing?.id===doc.id} onClick={()=>setEditing(editing?.id===doc.id?null:doc)}>{t("Modifier les informations","تعديل بيانات الوثيقة")}</button>
            <button className={linkClass} onClick={()=>run(async()=>setHistory({documentId:doc.id,entries:await preparation(`/vault/${doc.id}/versions`)}))}>{t("Versions","الإصدارات")}</button>
            <button className={linkClass} onClick={()=>{setReplacement(doc); if(uploadPanel.current){uploadPanel.current.open=true;uploadPanel.current.scrollIntoView({block:"start"});}}}>{t("Remplacer","استبدال")}</button>
            <button className={linkClass+" !text-red-800"} onClick={()=>{if(window.confirm(t("Supprimer cette pièce et ses versions ?","حذف هذه الوثيقة وإصداراتها؟")))run(()=>preparation(`/vault/${doc.id}`,"DELETE"));}}>{t("Supprimer","حذف")}</button>
          </div>
          {editing?.id===doc.id&&<DocumentMetadataForm key={`metadata:${editing.version_id}`} doc={editing} t={t} run={run} busy={busy} onClose={()=>setEditing(null)}/>}
          {doc.scan_status==="clean"&&<DocumentReview path={`/vault/versions/${doc.version_id}/review`} t={t} lang={lang} ai={ai}/>}
          <VaultPreview key={doc.version_id} document={doc} t={t}/>
          {history?.documentId===doc.id&&<ul className="space-y-2" aria-label={t("Versions de la pièce","إصدارات الوثيقة")}>{history.entries.map(version=><li key={version.id}>
        <bdi dir="auto">v{version.version} · {version.filename}</bdi>{" "}
        {version.scan_status==="clean"?<button className={linkClass} onClick={()=>run(()=>preparationDownload(`/vault/versions/${version.id}/download`,version.filename))}>{t("Télécharger","تنزيل")}</button>:statuses.quarantined}
        {version.id!==doc.version_id&&version.scan_status==="quarantined"&&scanAction(version.id,version.scan_reason)}
        {version.id!==doc.version_id&&scanAnnouncement?.id===version.id&&<p role="status" className={flow.hint}>{scanAnnouncement.message}</p>}
      </li>)}</ul>}
          </details>
        </li>)}</ul>
    </Card>
    </div>
  </>;
}

function SuppliersView({ suppliers, t, run, busy, lang }: { suppliers: Supplier[]; t:T; run:Command; busy:boolean;lang:Lang }) {
  const [search,setSearch]=useState("");
  const [category,setCategory]=useState("");
  const [editing,setEditing]=useState<string>();
  const [history,setHistory]=useState<{id:string;rows:SupplierInteraction[]}>();
  const categories=Array.from(new Set(suppliers.flatMap(supplier=>supplier.categories ?? []))).sort();
  const matches=suppliers.filter(supplier=>(!category || supplier.categories?.includes(category)) &&
    [supplier.name,supplier.city,supplier.email,supplier.phone].join(" ").toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));
  return <>
    <WorkspaceMetrics items={[
      {label:t("Fournisseurs enregistrés","المورّدون المسجّلون"),value:suppliers.length},
      {label:t("Catégories couvertes","الفئات المتاحة"),value:categories.length},
      {label:t("Contacts e-mail disponibles","جهات اتصال ببريد إلكتروني"),value:suppliers.filter(supplier=>supplier.email&&!supplier.opted_out_at).length},
    ]}/>
    <div className={flow.libraryWorkspace}>
    <div className={flow.libraryTool}>
    <details className={flow.workspaceDisclosure}><summary>{t("Ajouter un fournisseur","إضافة مورّد")}</summary>
      <Form submit={busy} submitText={t("Enregistrer","حفظ")} onSubmit={form=>run(()=>preparation("/suppliers","POST",{
        name:flat(form,"name"), city:optional(form,"city"), email:optional(form,"email"), phone:optional(form,"phone"),
        purpose_note:optional(form,"purpose"), terms:optional(form,"terms"), whatsapp_opt_in:form.has("whatsapp"),
        categories:flat(form,"categories").split(",").map(value=>value.trim()).filter(Boolean),
        notes:optional(form,"notes"),rating:optional(form,"rating")===null?null:Number(flat(form,"rating")),
      }))}>
        <Field label={t("Raison sociale","الاسم التجاري")} name="name" required/><Field label={t("Ville","المدينة")} name="city"/>
        <Field label={t("Adresse électronique","البريد الإلكتروني")} name="email" type="email"/><Field label={t("Téléphone +212…","الهاتف +212…")} name="phone" type="tel"/>
        <Field label={t("Motif de conservation du contact","سبب الاحتفاظ ببيانات الاتصال")} name="purpose"/>
        <Field label={t("Conditions de paiement et livraison","شروط الدفع والتسليم")} name="terms" long/>
        <Field label={t("Catégories, séparées par des virgules","الفئات مفصولة بفواصل")} name="categories"/>
        <Field label={t("Évaluation interne (1 à 5)","التقييم الداخلي (من 1 إلى 5)")} name="rating" type="number"/>
        <Field label={t("Notes internes","ملاحظات داخلية")} name="notes" long/>
        <label className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" name="whatsapp"/>{t("Consentement WhatsApp obtenu","تم الحصول على موافقة واتساب")}</label>
      </Form>
    </details>
    <details className={flow.workspaceDisclosure}><summary>{t("Importer un CSV","استيراد ملف CSV")}</summary>
      <Form submit={busy} submitText={t("Importer","استيراد")} onSubmit={form=>run(async()=>{
        const file=form.get("csv");
        if(!(file instanceof File) || !file.size || file.size>80000) throw new Error(t("Choisissez un CSV de 80 Ko maximum.","اختر ملف CSV بحجم لا يتجاوز 80 كيلوبايت."));
        await preparation("/suppliers/import","POST",{csv:await file.text()});
      })}><label className="block space-y-1 text-xs font-bold">{t("Colonnes","الأعمدة")} <bdi dir="ltr">name, city, email, phone, purpose_note</bdi><input name="csv" type="file" accept=".csv" required className={fieldClass}/></label></Form>
    </details>
    </div>
    <Card id="supplier-directory" title={t("Annuaire des fournisseurs","دليل المورّدين")} icon={<DashboardIcon name="users"/>} action={<Badge>{suppliers.length}</Badge>}>
      <div className={flow.libraryFilters}>
      {suppliers.length>0&&<input type="search" className={fieldClass} value={search} onChange={event=>setSearch(event.target.value)}
        aria-label={t("Rechercher un fournisseur","ابحث عن مورّد")} placeholder={t("Nom, e-mail ou téléphone","الاسم أو البريد أو الهاتف")}/>}
      {!!categories.length&&<select className={fieldClass} aria-label={t("Catégorie","الفئة")} value={category} onChange={event=>setCategory(event.target.value)}>
        <option value="">{t("Toutes les catégories","كل الفئات")}</option>{categories.map(value=><option key={value}>{value}</option>)}
      </select>}
      </div>
      {!matches.length&&<StateMessage title={suppliers.length?t("Aucun résultat","لا توجد نتائج"):t("Votre annuaire est vide","دليل المورّدين فارغ")}>
        {suppliers.length?t("Essayez un autre nom, e-mail ou numéro.","جرّب اسمًا أو بريدًا أو رقمًا آخر."):
          t("Ajoutez un contact ou importez votre liste pour préparer vos demandes de devis.","أضف جهة اتصال أو استورد قائمتك لتحضير طلبات عروض الأسعار.")}
      </StateMessage>}
      <ul className="space-y-2">{matches.map(supplier=><li key={supplier.id} className={flow.libraryRow}>
        <div className={flow.librarySummary}><div><strong dir="auto">{supplier.name}</strong>
          <p className={flow.hint}><bdi>{[supplier.city,supplier.email,supplier.phone].filter(Boolean).join(" · ") || dash}</bdi></p>
          <div className="flex flex-wrap gap-1 mt-1">{supplier.categories?.map(label=><Badge key={label}>{label}</Badge>)}</div></div>
          {supplier.opted_out_at&&<Badge tone="warning">{t("Contact désinscrit","تم إيقاف التواصل")}</Badge>}
        </div>
        <details className={flow.disclosure}><summary>{t("Gérer le contact","إدارة جهة الاتصال")}</summary><div className="flex flex-wrap gap-2">
          <button type="button" className={linkClass} onClick={()=>setEditing(editing===supplier.id?undefined:supplier.id)}>{t("Modifier la fiche","عدّل الملف")}</button>
          <button type="button" className={linkClass} onClick={()=>run(async()=>setHistory({id:supplier.id,rows:await preparation(`/suppliers/${supplier.id}/interactions`)}),false)}>{t("Historique des demandes","سجل الطلبات")}</button>
          {supplier.contact_id&&!supplier.opted_out_at&&<button className={linkClass} onClick={()=>run(()=>preparation(`/suppliers/${supplier.id}/opt-out`,"POST"))}>{t("Désinscrire","إيقاف التواصل")}</button>}
          <button className={linkClass} onClick={()=>{if(window.confirm(t("Supprimer ce fournisseur et ses contacts ?","حذف المورّد وبياناته؟")))run(()=>preparation(`/suppliers/${supplier.id}`,"DELETE"));}}>{t("Supprimer","حذف")}</button>
        </div>
        {editing===supplier.id&&<Form submit={busy} submitText={t("Enregistrer la fiche","احفظ الملف")} onSubmit={form=>run(async()=>{
          await preparation(`/suppliers/${supplier.id}`,"PATCH",{name:flat(form,"name"),city:optional(form,"city"),
            categories:flat(form,"categories").split(",").map(value=>value.trim()).filter(Boolean),terms:optional(form,"terms"),
            notes:optional(form,"notes"),rating:optional(form,"rating")===null?null:Number(flat(form,"rating"))});
          setEditing(undefined);
        })}>
          <Field label={t("Raison sociale","الاسم التجاري")} name="name" value={supplier.name} required/>
          <Field label={t("Ville","المدينة")} name="city" value={supplier.city}/>
          <Field label={t("Catégories","الفئات")} name="categories" value={supplier.categories?.join(", ")}/>
          <Field label={t("Évaluation interne","التقييم الداخلي")} name="rating" type="number" value={supplier.rating?.toString()}/>
          <Field label={t("Conditions commerciales","الشروط التجارية")} name="terms" value={supplier.terms} long/>
          <Field label={t("Notes internes","ملاحظات داخلية")} name="notes" value={supplier.notes} long/>
        </Form>}
        {history?.id===supplier.id&&<div className="my-2">{history.rows.length?<ul className="divide-y divide-line">{history.rows.map(row=><li key={row.rfq_id} className="py-2 text-sm">
          <Link className="underline" href={`/preparation?${new URLSearchParams({reference:row.reference,lot:String(row.lot),section:"devis",rfq:row.rfq_id})}`}><bdi>{row.reference}</bdi></Link>
          {" · "}{formatDate(row.response_due,lang)}{" · "}{row.received} {t("devis reçus","عروض أسعار مستلمة")}
        </li>)}</ul>:<p className={flow.hint}>{t("Aucune demande enregistrée pour ce fournisseur.","لا توجد طلبات مسجّلة لهذا المورّد.")}</p>}</div>}
        </details>
      </li>)}</ul>
    </Card>
    </div>
  </>;
}

function itemState(item:Item,data:Room) {
  if (item.source.exempt) return "na";
  if (item.stage==="unclassified") return "review";
  if (item.document_status==="expired") return "expired";
  if (item.section_approved || item.reference_versions?.length || item.confirmation==="reviewed" &&
    (["valid","expiring"].includes(item.document_status) || item.source.category==="submission" && item.comments)
    || item.source.check==="line_technical" && data.lines.length && !data.audit.some(issue=>issue.code==="technical_sheet")) return "complete";
  if (item.document_version_id || item.source.check==="line_technical" || item.source.section || item.source.reference_threshold) return "review";
  return "missing";
}

const itemStates:Record<string,[string,string]> = {
  complete:["Contrôlé","تمت المراجعة"], missing:["À fournir","مطلوب"], expired:["Expiré","منتهية الصلاحية"],
  review:["À vérifier","تحتاج مراجعة"], na:["Non applicable","غير منطبق"],
};

function itemReviewReason(item:Item,t:T) {
  if (item.stage==="unclassified" || !item.document_version_id) return null;
  if (item.document_status==="quarantined") return t("Contrôle de sécurité en attente","بانتظار الفحص الأمني");
  if (item.confirmation==="to_sign") return t("À signer","تحتاج إلى توقيع");
  if (item.document_status==="unknown") {
    if (!item.issue_date) return t("Date d’émission à renseigner","تاريخ الإصدار مطلوب");
    if (!item.expiry_date&&!item.expiry_not_applicable) return t("Échéance à préciser","يجب تحديد مدة الصلاحية");
    return t("Dates à contrôler","التواريخ تحتاج إلى مراجعة");
  }
  return null;
}
const groups = [
  ["identity","Identification de l’entreprise","تعريف الشركة",["rc","ice","if","patente","identity"]],
  ["legal","Pièces juridiques et administratives","الوثائق القانونية والإدارية",["authority","statutes","insurance"]],
  ["certificates","Fiscalité et CNSS","الضرائب والضمان الاجتماعي",["fiscal","cnss"]],
  ["qualification","Qualifications professionnelles","التأهيلات المهنية",["qualification","certification"]],
  ["references","Références professionnelles","المراجع المهنية",["reference"]],
  ["guarantee","Caution provisoire","الضمان المؤقت",["guarantee"]],
  ["declaration","Déclarations et formulaires","التصريحات والنماذج",["declaration","commitment","honor"]],
  ["other","Autres exigences du DCE","متطلبات أخرى من الملف الرسمي",[]],
] as const;

function itemGroup(item:Item) {
  const kind=item.source.document_type ?? item.source.check ?? "";
  return groups.find(([, , , types])=>(types as readonly string[]).includes(kind))?.[0] ?? "other";
}

type ProofReview = {
  ai_status:string; amount_source?:Locator;
  facts:{ field:string;value:string;locator:string;quote:string }[];
  checks:{ field:string;state:"consistent"|"mismatch"|"unknown"|"multiple";expected:string|null;observed:string|null }[];
};

function ProofComparison({path,version,reference,t,lang,kind}: {path:string;version:string;reference:string;t:T;lang:Lang;kind?:string}) {
  const [pending,setPending]=useState(false);
  const [result,setResult]=useState<ProofReview>();
  const [error,setError]=useState("");
  const fields:Record<string,string>={issue_date:t("Date d’émission","تاريخ الإصدار"),expiry_date:t("Date d’expiration","تاريخ الانتهاء"),
    valid_on:t("Échéance par rapport au dépôt","الصلاحية عند الإيداع"),unclassified_date:t("Date dont le rôle reste à confirmer","تاريخ يحتاج إلى تحديد نوعه"),
    reference:t("Référence de la consultation","مرجع المناقصة"),lot:t("Numéro du lot","رقم الحصة"),amount:t("Montant de la caution","مبلغ الضمان"),specimen:t("Modèle ou pièce non émise","نموذج أو وثيقة غير صادرة")};
  const labels={consistent:t("Valeurs cohérentes","القيم متوافقة"),mismatch:t("Écart détecté","رُصد اختلاف"),unknown:t("À confirmer","يحتاج إلى تأكيد"),multiple:t("Plusieurs valeurs repérées","رُصدت عدة قيم")};
  const display=(value:string)=>value==="no_expiry"?t("Sans échéance","بلا أجل"):value;
  const signatory=kind==="signer"||kind==="delegation";
  const uncertainDates=result?.checks.filter(check=>signatory&&check.state==="unknown"&&
    ["issue_date","expiry_date","valid_on"].includes(check.field)) ?? [];
  async function check() {
    setPending(true);setError("");setResult(undefined);
    try { setResult(await preparation<ProofReview>(path,"POST",{version_id:version,language:lang})); }
    catch (failure) { setError(failure instanceof Error?failure.message:t("Contrôle indisponible.","الفحص غير متاح.")); }
    finally { setPending(false); }
  }
  return <div className="space-y-2">
    <button type="button" className={linkClass} disabled={pending} onClick={()=>void check()}>{pending?t("Comparaison en cours…","جارٍ فحص المطابقة…"):t("Comparer la pièce avec l’exigence (IA)","قارن الوثيقة مع المتطلب بالذكاء الاصطناعي")}</button>
    {!result&&<p className={flow.hint}>{t("La comparaison s’appuie sur les passages lisibles du document.","تعتمد المقارنة على المقاطع المقروءة من الوثيقة.")}</p>}
    {error&&<p role="alert" className="text-sm text-red-800">{error}</p>}
    {result&&<section aria-label={t("Comparaison de la pièce","مقارنة الوثيقة")} className="space-y-2 rounded-lg border border-line bg-white p-3">
      <p role="status" className="text-sm font-semibold">{result.ai_status==="local_findings"?t("Points à corriger","نقاط تحتاج إلى تصحيح"):
        result.ai_status==="reviewed"?t("Résultat de la comparaison","نتيجة المقارنة"):
        result.ai_status==="no_readable_text"?t("Le texte n’a pas pu être lu. Ouvrez la pièce pour la vérifier.","تعذّرت قراءة النص. افتح الوثيقة لمراجعتها."):
          t("L’IA est indisponible. Vérifiez la pièce avec la source officielle.","الذكاء الاصطناعي غير متاح. راجع الوثيقة مع المصدر الرسمي.")}</p>
      <ul className="divide-y divide-line">{result.checks.filter(check=>!uncertainDates.includes(check)).map(check=><li key={check.field} className="space-y-1 py-2 text-sm">
        {check.field==="signatory_document_kind"?<>
          <strong>{t("Pièce dans la mauvaise rubrique","الوثيقة في الخانة الخطأ")}</strong>
          <p>{check.expected==="signer"
            ?t("Joignez l’extrait des statuts ou le procès-verbal qui établit les pouvoirs du signataire. L’acte de délégation a sa propre rubrique.",
              "أرفق مقتطفًا من النظام الأساسي أو محضرًا يثبت صلاحية الموقّع. وثيقة التفويض لها خانة خاصة.")
            :t("Joignez l’acte qui transmet le pouvoir de signer au délégataire.",
              "أرفق الوثيقة التي تفوّض صلاحية التوقيع.")}{check.observed&&<> · <bdi>{check.observed}</bdi></>}</p>
        </>:<>
        <div className="flex flex-wrap items-center gap-2"><strong>{fields[check.field]}</strong>
          <Badge tone={check.state==="consistent"?"success":check.state==="unknown"?"neutral":"warning"}>{labels[check.state]}</Badge></div>
        {check.expected&&<p>{["issue_date","expiry_date"].includes(check.field)?t("Saisi dans le coffre","مدخل في الخزنة"):t("Dossier officiel","الملف الرسمي")} <bdi>{display(check.expected)}{check.field==="amount"?" MAD":""}</bdi></p>}
        {check.observed&&<p>{t("Repéré dans la pièce","رُصد في الوثيقة")} <bdi>{display(check.observed)}{check.field==="amount"?" MAD":""}</bdi></p>}
        {check.field==="amount"&&result.amount_source?.filename&&<Cite reference={reference} source={result.amount_source}/>}
        {check.field==="specimen"&&<p>{t("Ce fichier est un modèle de test. Pour un dépôt réel, joignez une pièce établie et signée selon le règlement de consultation.","هذا نموذج اختبار. للإيداع الفعلي، أرفق وثيقة محرّرة وموقّعة وفق دفتر الاستشارة.")}</p>}
        {result.facts.filter(fact=>fact.field===check.field).map((fact,index)=><blockquote key={index} className={flow.hint} dir="auto"><bdi>{fact.locator}</bdi> · {fact.quote}</blockquote>)}
        </>}
      </li>)}</ul>
      {uncertainDates.length>0&&<p className={flow.hint}>{t("Dates à contrôler dans la pièce et le coffre. Renseignez la date de signature, puis l’échéance si elle est prévue.",
        "راجع التواريخ في الوثيقة والخزنة. أدخل تاريخ التوقيع، ثم تاريخ الانتهاء إذا كان محددًا.")}</p>}
      {result.facts.filter(fact=>fact.field==="unclassified_date").map((fact,index)=><p key={index} className={flow.hint}>{fields.unclassified_date} · <bdi>{fact.value} · {fact.locator} · {fact.quote}</bdi></p>)}
      {result.facts.filter(fact=>fact.field==="requirement_evidence").map((fact,index)=><p key={index} className={flow.hint}>{t("Passage à comparer avec l’exigence","مقطع للمقارنة مع المتطلب")} · <bdi>{fact.locator} · {fact.quote}</bdi></p>)}
    </section>}
  </div>;
}

function VaultSelector({ item, docs, t, room, lang }: {item:Item;docs:VaultDoc[];t:T;room:Room["room"];lang:Lang}) {
  const [search,setSearch]=useState("");
  const [selected,setSelected]=useState(item.document_version_id ?? "");
  const chosen=docs.find(doc=>doc.version_id===selected);
  const shown=docs.filter(doc=>doc.version_id===selected || (doc.title+" "+doc.filename).toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));
  return <div className="min-w-0 space-y-2">
    <label className="block text-xs font-bold">{t("Rechercher dans le coffre-fort","ابحث في الخزنة")}
      <input type="search" className={fieldClass} value={search} onChange={event=>setSearch(event.target.value)}/>
    </label>
    <label className="block text-xs font-bold">{t("Choisir une pièce du coffre","اختر وثيقة من الخزنة")}
      <select name="doc" className={fieldClass} value={selected} onChange={event=>{
        setSelected(event.target.value);
        const confirmation=event.currentTarget.form?.elements.namedItem("confirmation");
        if(confirmation instanceof HTMLSelectElement) confirmation.value="";
      }}>
        <option value="">{t("Aucune pièce sélectionnée","لم تُحدّد وثيقة")}</option>
        {selected&&!shown.some(doc=>doc.version_id===selected)&&<option value={selected}>{item.filename ?? selected}</option>}
        {shown.map(doc=><option key={doc.id} value={doc.version_id}>{doc.title} · {doc.expiry_date ?? doc.filename}</option>)}
      </select>
    </label>
    {search && !shown.length && <p className={flow.hint}>{t("Aucun fichier ne correspond à cette recherche.","لا توجد وثيقة مطابقة للبحث.")}</p>}
    {chosen?.expiry_date && <p className={flow.hint}>
      {t("Expiration déclarée","انتهاء الصلاحية المصرح به")} · <bdi>{chosen.expiry_date}</bdi>
    </p>}
    {chosen&&<ProofComparison key={chosen.version_id} version={chosen.version_id} lang={lang} t={t} reference={room.reference} kind={item.source.admin_document}
      path={`/rooms/${room.id}/items/${item.id}/document-review`}/>}
  </div>;
}

function Checklist({ data, vault, t, lang, run, busy, onPricing, onUpload, area="administrative", selected, onSelect }: {
  data: Room; vault: Vault; t: T; lang:Lang; run: Command; busy: boolean; onPricing: () => void; onUpload: (type?: string) => void;
  area?:string; selected?:string; onSelect:(id?:string)=>void;
}) {
  const uri=`/rooms/${data.room.id}`;
  const reviewNeeded=data.audit.some(issue=>issue.code==="scope" && issue.severity==="blocker");
  const [query,setQuery]=useState("");
  const [statusFilter,setStatusFilter]=useState("");
  const [savedItem,setSavedItem]=useState<{id:string;message:string;error?:boolean}>();
  const scoped=data.items.filter(item=>!item.source.section && (item.source.area ?? (item.source.envelope==="technique" ? "technical" : "administrative"))===area);
  const guidance=scoped.filter(item=>item.source.guidance);
  const conditional=scoped.filter(item=>item.source.condition&&!item.source.exempt&&!item.source.guidance&&item.source.applicability_origin!=="profile");
  const candidateItems=scoped.filter(item=>!item.source.guidance && (!item.source.condition || item.source.applicable===true));
  const conditions:Record<string,[string,string,string]>={
    delegated:[t("Mode de signature","طريقة التوقيع"),t("Signature directe","توقيع مباشر"),t("Signature par délégation","توقيع بالتفويض")],
    group:[t("Mode de candidature","طريقة الترشح"),t("Candidature individuelle","ترشح منفرد"),t("Candidature en groupement","ترشح ضمن تجمع")],
    represented:[t("Qualité du signataire","صفة الموقّع"),t("Signe pour son propre compte","يوقّع باسمه"),t("Signe au nom du candidat","يوقّع نيابة عن المترشح")],
    registered:[t("Immatriculation au registre du commerce","التسجيل في السجل التجاري"),t("Hors obligation d’immatriculation","غير ملزم بالتسجيل"),t("Soumis à l’immatriculation","ملزم بالتسجيل")],
  };
  const filtered=candidateItems.filter(item=>(!statusFilter || itemState(item,data)===statusFilter)
    && (item.title+" "+item.requirement).toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
  const forSubmission=filtered.filter(item=>item.stage!=="after_selection");
  const afterSelection=filtered.filter(item=>item.stage==="after_selection");
  const renderItem=(item:Item)=>{
    const byArticle=item.source.check==="line_technical";
    const state=itemState(item,data);
    const reviewReason=state==="review"?itemReviewReason(item,t):null;
    const requiredType=item.source.document_type ?? (["authority","guarantee"].includes(item.source.check ?? "") ? item.source.check : undefined);
    const compatible=vault.documents.filter(doc=>doc.scan_status==="clean" && (!requiredType || doc.document_type===requiredType
      || ["qualification","certification"].includes(requiredType) && ["qualification","certification"].includes(doc.document_type)));
    const procedure=item.source.category==="submission" && !requiredType;
    const threshold=item.source.reference_threshold;
    return <div key={item.id} className={flow.requirementRow}>
      <button type="button" className={flow.requirementButton} aria-expanded={selected===item.id} aria-controls={`proof-${item.id}`}
        onClick={()=>{setSavedItem(undefined);onSelect(selected===item.id?undefined:item.id);}}>
        <span><strong dir="auto">{item.title}</strong><small>
          {item.stage==="after_selection" ? t("Après sélection","بعد الاختيار") : state==="na" ? t("Dispense citée","إعفاء موثّق")
            : item.source.mandatory===null ? t("Applicabilité à confirmer","تحقق من الانطباق")
            : item.source.mandatory===false ? t("Facultatif","اختياري") : t("Obligatoire","إلزامي")}
          {item.filename && <> · <bdi>{item.filename}</bdi></>}{item.expiry_date && <> · <bdi>{item.expiry_date}</bdi></>}
          {item.source.filename&&<> · <bdi>{item.source.filename}{item.source.pages ? ` · p. ${item.source.pages}` : ""}</bdi></>}
        </small></span>
        <span className={flow.tag} data-tone={state==="complete"||state==="na"?"ready":state==="expired"?"error":"attention"}>{reviewReason ?? t(...itemStates[state])}</span>
      </button>
      <div id={`proof-${item.id}`} className={flow.proofPanel} hidden={selected!==item.id}>
      {selected===item.id && <>
      <h4 className="text-xs font-semibold">{t("Extrait du dossier officiel","مقتطف من الملف الرسمي")}</h4>
      <p dir="auto" className="my-2 whitespace-pre-line text-sm">{item.requirement}</p>
      <Cite reference={data.room.reference} source={item.source}/>
      {reviewReason&&<p className={flow.hint}>{reviewReason}. {item.document_status==="unknown"&&item.confirmation!=="to_sign"&&
        <Link href="/preparation?view=vault" className={linkClass}>{t("Modifier les dates dans le coffre-fort","عدّل التواريخ في الخزنة")}</Link>}</p>}
      {state==="na" ? null : threshold ? <div className="my-3 space-y-2">
        <p>{t(`Seuil publié · ${threshold.minimum_count} attestations, chacune à ${threshold.estimate_percent} % de l’estimation du lot.`,
          `الحد المنشور · ${threshold.minimum_count} شهادات، كل واحدة بنسبة ${threshold.estimate_percent}٪ من تقدير الحصة.`)}</p>
        <Link className={linkClass} href={opportunityHref(data.room.reference)+"#eligibilite"}>{t("Vérifier les références dans l’analyse de l’offre","راجع المراجع في تحليل العرض")}</Link>
      </div> : byArticle ? <p className="my-3"><button type="button" className={linkClass} onClick={onPricing}>{t("Joindre une fiche par article dans le chiffrage","أرفق بطاقة لكل بند في التسعير")}</button></p>
        : <div className="my-3 space-y-3">
          <div className={flow.attachHelp}>
            <div>
              <strong>{item.source.check==="guarantee" ? t("Joindre le récépissé de cette consultation","أرفق إيصال ضمان هذه المناقصة")
                : t("Associer un justificatif","اربط الوثيقة الداعمة")}</strong>
              <p>{item.source.check==="guarantee" ? t("Prenez le justificatif émis pour ce marché ou ce lot. Vérifiez sa référence et le montant affiché sur la pièce.","استعمل الإثبات الصادر لهذه المناقصة أو الحصة. راجع المرجع والمبلغ الظاهرين في الوثيقة.")
                : item.source.admin_document==="signer" ? t("Joignez la pièce qui établit les pouvoirs du signataire, par exemple un extrait des statuts ou le procès-verbal de sa nomination.",
                  "أرفق الوثيقة التي تثبت صلاحية الموقّع، مثل مقتطف من النظام الأساسي أو محضر تعيينه.")
                : item.source.admin_document==="delegation" ? t("Joignez l’acte qui autorise le délégataire à signer l’offre pour cette consultation.",
                  "أرفق الوثيقة التي تمنح المفوَّض حق توقيع العرض لهذه المناقصة.")
                : !compatible.length ? t("Aucun justificatif contrôlé ne correspond dans votre coffre.","لا توجد وثيقة مطابقة اجتازت الفحص في الخزنة.") : null}</p>
            </div>
            <button type="button" className={linkClass} onClick={()=>onUpload(requiredType)}>{t("Ajouter au coffre","أضف إلى الخزنة")}</button>
          </div>
          <Form submit={busy} submitText={t("Enregistrer cette pièce","حفظ هذه الوثيقة")} feedback={savedItem?.id===item.id&&<span role={savedItem.error?"alert":"status"} className={`text-sm font-semibold ${savedItem.error?"text-red-800":"text-greenbrand"}`}>{savedItem.message}</span>}
            onSubmit={form=>run(async()=>{
              setSavedItem(undefined);
              const document=optional(form,"doc");
              const confirmation=optional(form,"confirmation");
              try {
                await preparation(`${uri}/items/${item.id}`,"PATCH",{
                  assignee:optional(form,"assignee"),due_date:optional(form,"due"),comments:optional(form,"comments"),
                  document_version_id:document,stage:flat(form,"stage")||item.stage,confirmation,
                });
              } catch (failure) {
                setSavedItem({id:item.id,error:true,message:failure instanceof Error?failure.message:t("Enregistrement impossible.","تعذّر الحفظ.")});
                return;
              }
              const message=document?(confirmation==="reviewed"?t("Pièce enregistrée et marquée comme vérifiée par votre entreprise.","حُفظت الوثيقة وسجلت شركتك مراجعتها."):
                t("Pièce associée au dossier. La vérification reste à faire.","رُبطت الوثيقة بالملف وما زالت تحتاج إلى مراجعة.")):
                t("Exigence mise à jour.","تم تحديث المتطلب.");
              setSavedItem({id:item.id,message});
            },false)}>
          {item.source.initial_stage==="unclassified" && <label className="space-y-1 text-xs font-bold">{t("Quand fournir cette pièce ?","متى تُقدّم هذه الوثيقة؟")}
            <select name="stage" className={fieldClass} defaultValue={item.stage}>
              <option value="unclassified">{t("À établir d’après le DCE","حدّده من الملف الرسمي")}</option>
              <option value="submission">{t("Au dépôt","عند الإيداع")}</option>
              <option value="after_selection">{t("Après sélection","بعد الاختيار")}</option>
            </select>
          </label>}
          {(compatible.length>0 || !!item.document_version_id)&&<VaultSelector item={item} docs={compatible} t={t} room={data.room} lang={lang}/>}
          {(procedure || compatible.length>0 || !!item.document_version_id)&&<label className="space-y-1 text-xs font-bold">{t("La pièce ou la consigne a-t-elle été vérifiée ?","هل راجعت الوثيقة أو التعليمات؟")}
            <select name="confirmation" className={fieldClass} defaultValue={item.confirmation??""}>
              <option value="">{t("À contrôler","للمراجعة")}</option>
              <option value="to_sign">{t("À signer","للتوقيع")}</option>
              <option value="reviewed">{t("Pièce vérifiée par l’entreprise","وثيقة راجعتها الشركة")}</option>
            </select>
          </label>}
          <details className={flow.disclosure+" sm:col-span-2"} open={procedure || undefined}>
            <summary>{t("Ajouter un responsable, une date ou une note","أضف مسؤولًا أو تاريخًا أو ملاحظة")}</summary>
            <div className={grid}>
              <Field label={t("Responsable","المسؤول")} name="assignee" value={item.assignee}/>
              <Field label={t("Échéance interne","الأجل الداخلي")} name="due" type="date" value={item.due_date}/>
              <Field label={procedure?t("Notez comment la consigne est respectée","دوّن كيف تم الالتزام بالتعليمات"):t("Commentaire","تعليق")} name="comments" value={item.comments} long/>
            </div>
          </details>
        </Form></div>}
      </>}
      </div>
    </div>;
  };
  return <section className={panel}>
    <h2 className={flow.sectionTitle}>{area==="technical"?t("Justificatifs techniques","الوثائق التقنية"):t("Dossier administratif","الملف الإداري")}</h2>
    {conditional.length>0&&<details className={flow.disclosure}
      open={conditional.some(item=>item.id===selected&&item.source.applicable==null)||undefined}>
      <summary>{t("Configuration du dépôt","إعدادات الإيداع")}</summary>
      <p className={flow.hint}>{t("Précisez les choix propres à cette candidature. La liste des pièces s’adapte automatiquement.",
        "حدّد الخيارات الخاصة بهذا الترشح. تتحدّث قائمة الوثائق تلقائيًا.")}</p>
      <div className={grid}>{conditional.filter((item,index)=>!conditions[item.source.condition??""] ||
        conditional.findIndex(row=>row.source.condition===item.source.condition)===index).map(item=>{
        const setting=conditions[item.source.condition??""];
        const [label,negative,positive]=setting ?? [item.title,t("Sans objet","غير منطبق"),t("Pièce requise","وثيقة مطلوبة")];
        return <div key={item.id} className="space-y-1">
          <label className="block text-xs font-bold">{label}
            <select className={fieldClass} disabled={busy} value={item.source.applicable==null?"":String(item.source.applicable)}
              onChange={event=>{
                const applicable=event.target.value==="true";
                run(()=>preparation(`${uri}/items/${item.id}/applicability`,"PUT",{applicable}),false);
              }}>
              <option value="" disabled>{t("À préciser","يُحدّد حسب الترشح")}</option>
              <option value="false">{negative}</option>
              <option value="true">{positive}</option>
            </select>
          </label>
          {!setting&&<p className={flow.hint}>{item.requirement}</p>}
          <Cite reference={data.room.reference} source={item.source}/>
        </div>;
      })}</div>
    </details>}
    {guidance.length>0&&<details className={flow.disclosure}>
      <summary>{t("Instructions du dossier officiel","تعليمات الملف الرسمي")}</summary>
      {guidance.map(item=><div key={item.id} className="space-y-1 border-b border-line py-2">
        <strong>{item.title}</strong><p dir="auto" className="text-sm">{item.requirement}</p>
        <Cite reference={data.room.reference} source={item.source}/>
        {item.source.envelope==="financier"&&<button type="button" className={linkClass} onClick={onPricing}>{t("Ouvrir la proposition financière","افتح العرض المالي")}</button>}
      </div>)}
    </details>}
    <div className={grid}>
      <label className="text-xs font-bold">{t("Rechercher une exigence","ابحث عن متطلب")}<input className={fieldClass} type="search" value={query} onChange={event=>setQuery(event.target.value)}/></label>
      <label className="text-xs font-bold">{t("Filtrer par état","تصفية حسب الحالة")}<select className={fieldClass} value={statusFilter} onChange={event=>setStatusFilter(event.target.value)}>
        <option value="">{t("Tous les états","كل الحالات")}</option>{Object.entries(itemStates).map(([key,labels])=><option key={key} value={key}>{t(...labels)}</option>)}
      </select></label>
    </div>
    {!filtered.length&&<p className={flow.hint}>{candidateItems.length?t("Aucune exigence ne correspond aux filtres.","لا يوجد متطلب مطابق للفلاتر.")
      : t("Aucune exigence classée dans cette rubrique. Comparez la liste avec le dossier officiel.","لم تُصنّف متطلبات في هذه الخانة. قارن القائمة بالملف الرسمي.")}</p>}
    {groups.map(([key,fr,ar])=>{
      const items=forSubmission.filter(item=>itemGroup(item)===key);
      return items.length>0 && <section className={flow.requirementGroup} key={key}><h3>{t(fr,ar)} <span>{items.length}</span></h3>{items.map(renderItem)}</section>;
    })}
    {afterSelection.length>0&&<details className={flow.disclosure}>
      <summary>{t("Pièces demandées après sélection","وثائق تُطلب بعد الاختيار")} · {afterSelection.length}</summary>
      <div className="space-y-2">{afterSelection.map(renderItem)}</div>
    </details>}
    {area==="administrative"&&<button className={linkClass} type="button" disabled={!data.items.length||busy||!reviewNeeded} onClick={()=>{
      if(window.confirm(t("Confirmez-vous avoir comparé cette liste au DCE ?","هل تؤكد مقارنة هذه القائمة بالملف الرسمي؟")))run(()=>preparation(`${uri}/review-scope`,"POST"));
    }}>{data.room.scope_reviewed?t("Liste comparée au DCE","تمت مقارنة القائمة"):t("Confirmer la comparaison avec le DCE","تأكيد المقارنة بالملف الرسمي")}</button>}
  </section>;
}

const memoFieldNames = ["team","equipment","methodology","planning","quality","references"] as const;

function MemoWritingHelper({ path,t,lang }: {path:string;t:T;lang:Lang}) {
  const [pending,setPending]=useState(false);
  const [error,setError]=useState("");
  const [suggestions,setSuggestions]=useState<Record<string,string>>({});
  return <div className="space-y-2 sm:col-span-2">
    <button type="button" disabled={pending} className={linkClass} onClick={event=>{
      const form=event.currentTarget.form;
      if (!form) return;
      const current=new FormData(form);
      const sections=Object.fromEntries(memoFieldNames.map(name=>[name,flat(current,name)]).filter(([,value])=>value));
      if (Object.keys(sections).length===0) {
        setError(t("Décrivez d’abord vos moyens ou votre méthode.","صِف الوسائل أو المنهجية أولًا."));
        return;
      }
      if (!window.confirm(t("Envoyer les descriptions saisies au fournisseur IA pour proposer une reformulation ?","هل تسمح بإرسال الأوصاف المدخلة إلى مزوّد الذكاء الاصطناعي لاقتراح صياغة؟"))) return;
      setPending(true);setError("");setSuggestions({});
      void preparation<{sections:Record<string,string>}>(path,"POST",{sections,language:lang})
        .then(result=>setSuggestions(result.sections)).catch(error=>setError(error.message)).finally(()=>setPending(false));
    }}>{pending ? t("Reformulation en cours…","جارٍ اقتراح الصياغة…") : t("Proposer une reformulation","اقترح صياغة")}</button>
    {error&&<p role="alert" className="text-sm text-red-800">{error}</p>}
    {Object.keys(suggestions).length>0&&<div className={flow.attachHelp}>
      <div className="space-y-2">
        {memoFieldNames.filter(name=>suggestions[name]).map(name=><p key={name} dir="auto">{suggestions[name]}</p>)}
        <button type="button" className={linkClass} onClick={event=>{
          const form=event.currentTarget.form;
          for (const name of memoFieldNames) {
            const field=form?.elements.namedItem(name);
            if (suggestions[name]&&field instanceof HTMLTextAreaElement) field.value=suggestions[name];
          }
          setSuggestions({});
        }}>{t("Appliquer les propositions","طبّق الاقتراحات")}</button>
      </div>
    </div>}
  </div>;
}

function Drafts({ data,t,lang,ai,run,busy,area }: {data:Room;t:T;lang:Lang;ai:boolean;run:Command;busy:boolean;area?:string}) {
  const uri=`/rooms/${data.room.id}/drafts`;
  const formUri=`/rooms/${data.room.id}/official-forms`;
  const [changes,setChanges]=useState<unknown>(null);
  const [models,setModels]=useState<{filename:string;supported:boolean}[]>([]);
  const [loaded,setLoaded]=useState(false);
  useEffect(()=>{
    let active=true;
    void preparation<typeof models>(formUri).then(list=>{if(active){setModels(list);setLoaded(true);}})
      .catch(()=>{if(active)setLoaded(false);});
    return()=>{active=false;};
  },[formUri]);
  const memo=area!=="administrative" ? data.items.find(item=>item.title==="Note sur les moyens humains et techniques") : undefined;
  const drafts=data.drafts.filter(draft=>area==="technical" ? draft.document_kind==="technical_memo" : draft.document_kind!=="technical_memo");
  const canIdentify=area!=="technical" && loaded && models.length===0 && data.items.length>0;
  return <section className={panel}>
    <h2 className="font-bold">{t("Préparer un document Word","حضّر وثيقة Word")}</h2>
    <p className={flow.hint}>{t("Téléchargez le brouillon, complétez les champs signalés dans Word, puis ajoutez la version relue à la liste des pièces.", "نزّل المسودة، وأكمل الحقول المشار إليها في Word، ثم أضف النسخة المراجَعة إلى قائمة الوثائق.")}</p>
    {area!=="technical" && loaded && !models.some(model=>model.supported) && <p className={flow.hint}>
      {t("Aucun modèle Word compatible identifié. Les originaux du dossier restent accessibles depuis le dossier complet.",
         "لم يُعثر على نموذج Word متوافق. يمكنك فتح النماذج الأصلية من الملف الكامل.")}
    </p>}
    {area!=="technical" && models.length>0&&<div className="space-y-3 rounded-lg border border-line bg-paper p-3">
      <h3 className="font-bold">{t("Modèles officiels du DCE","النماذج الرسمية لملف المناقصة")}</h3>
      <details className={flow.disclosure}><summary>{t("Consulter les modèles originaux","عرض النماذج الأصلية")}</summary>
        <ul className="space-y-1">{models.map(model=><li key={model.filename}><Cite reference={data.room.reference} source={model}/></li>)}</ul>
      </details>
      {data.items.length>0&&models.some(model=>model.supported)&&<Form submit={busy} submitText={t("Préremplir le modèle officiel","تعبئة النموذج الرسمي مبدئيًا")} onSubmit={form=>run(()=>preparation(formUri,"POST",{
        item_id:flat(form,"item"),filename:flat(form,"filename"),individual_company:form.has("individual"),
      }))}>
        <label className="space-y-1 text-xs font-bold">{t("Modèle à préremplir","النموذج المراد تعبئته")}<select name="filename" className={fieldClass}>
          {models.filter(model=>model.supported).map(model=><option key={model.filename} value={model.filename}>{model.filename}</option>)}
        </select></label>
        <label className="space-y-1 text-xs font-bold">{t("Pièce de la checklist associée","الوثيقة المرتبطة من القائمة")}<select name="item" className={fieldClass} required defaultValue="">
          <option value="" disabled>{t("Sélectionnez l’exigence citée dans le DCE","اختر المتطلب المذكور في الملف الرسمي")}</option>
          {data.items.map(item=><option key={item.id} value={item.id}>{item.title}</option>)}
        </select></label>
        <label className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" name="individual" required/>
          {t("La société soumissionne seule, en tant que personne morale.","تترشح الشركة منفردة بصفتها شخصًا اعتباريًا.")}</label>
      </Form>}
    </div>}
    {memo&&<details className={flow.disclosure}>
      <summary>{t("Rédiger la note sur les moyens","إعداد مذكرة الوسائل")}</summary>
      <Form submit={busy} submitText={t("Générer le brouillon","إنشاء المسودة")} onSubmit={form=>run(()=>preparation(uri,"POST",{
        item_id:memo.id,kind:"technical_memo",team:optional(form,"team"),equipment:optional(form,"equipment"),
        methodology:optional(form,"methodology"),planning:optional(form,"planning"),
        quality:optional(form,"quality"),references:optional(form,"references"),
      }))}>
        <Field name="team" label={t("Équipe, rôles et disponibilité","الفريق والأدوار والتوافر")} long required/>
        <Field name="equipment" label={t("Matériel, quantités et disponibilité","المعدات والكميات والتوافر")} long required/>
        <details className={flow.disclosure+" sm:col-span-2"}>
          <summary>{t("Décrire l’exécution et joindre les références","صف التنفيذ وأضف المراجع")}</summary>
          <div className={grid}>
            <Field name="methodology" label={t("Organisation et méthode","التنظيم والمنهجية")} long/>
            <Field name="planning" label={t("Étapes et délais","المراحل والآجال")} long/>
            <Field name="quality" label={t("Contrôles et réception","الفحوص والتسليم")} long/>
            <Field name="references" label={t("Références vérifiables et annexes","مراجع وملحقات قابلة للتحقق")} long/>
          </div>
        </details>
        {ai&&<MemoWritingHelper path={uri+"/rewrite"} t={t} lang={lang}/>}
      </Form>
    </details>}
    {canIdentify&&<details className={flow.disclosure}>
      <summary>{t("Créer une fiche d’identité","إنشاء بطاقة تعريف الشركة")}</summary>
      <Form submit={busy} submitText={t("Créer le brouillon d’identité","إنشاء مسودة بطاقة التعريف")} onSubmit={form=>run(()=>preparation(uri,"POST",{
        item_id:flat(form,"item"),kind:"company_identification",
      }))}>
        <label className="space-y-1 text-xs font-bold">{t("Exigence associée","المتطلب المرتبط")}
          <select name="item" className={fieldClass}>{data.items.map(item=><option key={item.id} value={item.id}>{item.title}</option>)}</select>
        </label>
      </Form>
    </details>}
    {drafts.length>0&&<h3 className="text-sm font-bold">{t("Brouillons enregistrés","المسودات المحفوظة")}</h3>}
    {drafts.map(draft=><details key={draft.id} className="rounded-lg border border-line p-3">
      <summary className="min-h-11 cursor-pointer font-semibold">{t("Version","الإصدار")} <bdi dir="ltr">{draft.version}</bdi> · {draft.approved_at?t("Vérifiée, non signée","مراجَعة وغير موقّعة"):t("Brouillon","مسودة")}{draft.official_filename&&<bdi className="ms-2 break-all" dir="ltr">{draft.official_filename}</bdi>}</summary>
      <div className="space-y-2 whitespace-pre-line break-words text-sm" dir="auto">
        {draft.text_content.split("\n").map((line,index)=>line.startsWith("# ") || line.startsWith("## ")
          ? <p className="mt-3 font-bold" key={index}>{line.slice(line.indexOf(" ")+1)}</p>
          : line && <p key={index}>{line}</p>)}
      </div>
      {draft.missing.length>0&&<ul className="list-inside list-disc text-sm text-muted">{draft.missing.map(value=><li key={value} dir="auto">{value}</li>)}</ul>}
      <details><summary className="min-h-11 cursor-pointer text-sm">{t("Provenance","مصادر البيانات")}</summary><pre className="whitespace-pre-wrap break-all text-xs" dir="auto">{JSON.stringify(draft.provenance,null,2)}</pre></details>
      <div className="flex flex-wrap gap-2">
        {(draft.official_filename?["docx"]:["docx","pdf"]).map(format=><button className={linkClass} key={format} onClick={()=>run(()=>preparationDownload(`${uri}/${draft.id}/download?format=${format}`,draft.official_filename?`brouillon-${draft.official_filename}`:`brouillon.${format}`))}>{format.toUpperCase()}</button>)}
        <button className={linkClass} onClick={()=>run(async()=>setChanges(await preparation(`${uri}/${draft.id}/diff`)))}>{t("Comparer les versions","مقارنة الإصدارات")}</button>
        {!draft.approved_at&&<button className={linkClass} disabled={busy||!!draft.missing.length} onClick={()=>{if(window.confirm(t("Approuver cette version non signée ?","الموافقة على هذه النسخة غير الموقعة؟")))run(()=>preparation(`${uri}/${draft.id}/approve`,"POST"));}}>{t("Approuver après revue","اعتماد بعد المراجعة")}</button>}
      </div>
      <DocumentReview path={`${uri}/${draft.id}/review`} t={t} lang={lang} ai={ai}/>
    </details>)}
    {changes!==null&&<pre className="whitespace-pre-wrap break-all text-xs" dir="auto">{JSON.stringify(changes,null,2)}</pre>}
  </section>;
}

function SpreadsheetSuggestions({ path,importPath,vault,t,run,busy }: {path:string;importPath?:string;vault:Vault;t:T;run:Command;busy:boolean}) {
  const [preview,setPreview]=useState<{rows:Record<string,string>[];source:{filename:string;version_id:string}}|null>(null);
  const spreadsheets=vault.documents.filter(doc=>doc.scan_status==="clean"&&
    (doc.filename.toLowerCase().endsWith(".xlsx")||(!importPath&&doc.filename.toLowerCase().endsWith(".pdf"))));
  if(!spreadsheets.length) return null;
  return <details className="rounded-lg border border-line p-3">
    <summary className="min-h-11 cursor-pointer font-semibold">{importPath?t("Lire les valeurs d’un classeur","قراءة القيم من ملف Excel"):t("Lire un devis Excel ou PDF","قراءة عرض سعر بصيغة Excel أو PDF")}</summary>
    <Form submit={busy} submitText={t("Afficher les suggestions","عرض القيم المقترحة")} onSubmit={form=>run(async()=>{
      setPreview(await preparation(path,"POST",{version_id:flat(form,"source")}));
    })}>
      <label className="block space-y-1 text-xs font-bold">{t("Fichier contrôlé dans le coffre","ملف مفحوص في الخزنة")}<select name="source" className={fieldClass} required>
        {spreadsheets.map(doc=><option key={doc.id} value={doc.version_id}>{doc.title}</option>)}
      </select></label>
    </Form>
    {preview && <div className="space-y-2 pt-3">
      <p className="text-sm">{t("Vérifiez les valeurs puis reportez-les dans le formulaire.","تحقق من القيم ثم انقلها إلى الاستمارة.")} <bdi dir="ltr">{preview.source.filename}</bdi></p>
      {!preview.rows.length&&<p className="text-sm">{t("Aucune ligne lisible. Saisissez les valeurs depuis la pièce.","لم تُقرأ أي بنود. أدخل القيم من الوثيقة.")}</p>}
      <form onSubmit={event=>{
        event.preventDefault();
        if(!importPath) return;
        const form=new FormData(event.currentTarget);
        run(()=>preparation(importPath,"POST",{version_id:preview.source.version_id,articles:form.getAll("articles")}));
      }}>
        <ul className="max-h-64 divide-y divide-line overflow-auto">{preview.rows.map((item,index)=><li className="break-words py-2 text-sm" key={index} dir="auto">
          <label className="flex min-h-11 items-center gap-2">
            {importPath&&/^[0-9A-Za-z_-]{1,20}$/.test(item.Article)&&<input type="checkbox" name="articles" value={item.Article}/>}
            {Object.entries(item).map(([key,value])=>`${key} · ${value || dash}`).join(" | ")}
          </label>
        </li>)}</ul>
        {importPath&&<button type="submit" className={actionClass} disabled={busy}>{t("Importer les lignes vérifiées","استيراد البنود بعد التحقق")}</button>}
      </form>
    </div>}
  </details>;
}

const proposalSections = [
  ["understanding","Compréhension du marché","فهم موضوع الصفقة","Périmètre, livrables et contraintes.","النطاق والتسليمات والقيود."],
  ["methodology","Méthodologie","المنهجية","Étapes, responsables et contrôles.","المراحل والمسؤولون ونقاط المراجعة."],
  ["technical","Approche technique","المقاربة التقنية","Moyens humains et techniques affectés, méthode, livrables et fiches justificatives.","الموارد البشرية والتقنية المخصصة والمنهجية والمخرجات والوثائق الداعمة."],
  ["planning","Programme d’exécution","برنامج التنفيذ","Phases, dépendances et délais confirmés.","المراحل والاعتماديات والآجال المؤكدة."],
  ["team","Moyens humains","الموارد البشرية","Fonctions, disponibilité et expérience documentée.","الأدوار والتوفر والخبرة الموثقة."],
  ["equipment","Matériel et moyens techniques","المعدات والوسائل التقنية","Matériel qui sera mobilisé et preuve de disponibilité.","المعدات المخصصة وإثبات توفرها."],
  ["quality","Assurance qualité","ضمان الجودة","Contrôles prévus et critères de réception.","الفحوص المقررة ومعايير الاستلام."],
  ["safety","Santé et sécurité","الصحة والسلامة","Risques identifiés, prévention et responsabilité.","المخاطر وتدابير الوقاية والمسؤوليات."],
  ["references","Références professionnelles","المراجع المهنية","Expériences attestées et lien avec le marché.","الخبرات الموثقة وصلتها بالصفقة."],
  ["other","Autres exigences du marché","متطلبات خاصة أخرى","Précisez l’exigence et citez sa source.","حدّد المتطلب واستشهد بمصدره."],
] as const;

function ProposalEditor({data,t,lang,run,busy,ai,section,onSection,onDirty}: {
  data:Room;t:T;lang:Lang;run:Command;busy:boolean;ai:boolean;section?:string;onSection:(key:string)=>void;onDirty:(dirty:boolean)=>void;
}) {
  const current=proposalSections.find(([key])=>key===section) ?? proposalSections[data.items.some(item=>item.source.section==="technical") ? 2 : 0];
  if (!data.workspace_enabled) return <section className={panel}>
    <h2 className={flow.sectionTitle}>{t("Proposition technique","العرض التقني")}</h2>
    <p className={flow.hint}>{t("L’éditeur de sections sera disponible après l’activation du nouveau schéma. Les modèles Word restent disponibles.","يصبح محرر الأقسام متاحًا بعد تفعيل المخطط الجديد. تظل نماذج Word متاحة.")}</p>
  </section>;
  return <section className={panel}>
    <div className={flow.stepHeading}><div><h2>{t("Proposition technique","العرض التقني")}</h2>
      <p>{t("Rédigez une section à la fois. Appuyez chaque engagement sur un justificatif ou une information confirmée.","حرّر قسمًا واحدًا في كل مرة، واسند كل التزام إلى وثيقة أو معلومة مؤكدة.")}</p></div></div>
    <div className={flow.proposalGrid}>
      <nav className={flow.proposalNav} aria-label={t("Sections de la proposition","أقسام العرض")}>
        {proposalSections.map(([key,fr,ar])=>{
          const saved=data.sections?.find(row=>row.section===key);
          const required=data.items.some(item=>item.source.section===key && item.source.mandatory!==false);
          return <button key={key} type="button" aria-current={key===current[0]?"true":undefined} onClick={()=>onSection(key)}>
            <strong>{t(fr,ar)}</strong><small>{saved?.approved_at?t("Validée","معتمدة"):saved?t("Brouillon","مسودة"):required?t("À rédiger · DCE","للتحرير · حسب الملف"):t("Au besoin","عند الحاجة")}</small>
          </button>;
        })}
      </nav>
      <ProposalText key={current[0]} {...{ data,t,lang,run,busy,ai,onDirty }} section={current}/>
    </div>
  </section>;
}

function ProposalText({data,t,lang,run,busy,ai,section,onDirty}: {
  data:Room;t:T;lang:Lang;run:Command;busy:boolean;ai:boolean;section:typeof proposalSections[number];onDirty:(dirty:boolean)=>void;
}) {
  const [key,fr,ar,needFr,needAr]=section;
  const saved=data.sections?.find(row=>row.section===key);
  const [edited,setEdited]=useState<string|null>(null);
  const [showOutline,setShowOutline]=useState(false);
  const [suggestion,setSuggestion]=useState("");
  const [evidence,setEvidence]=useState<{text:string;claims:string[];sources:Locator[];linked_proofs:{title:string;filename:string;source:Locator}[]}>();
  const value=edited ?? saved?.content ?? "";
  const changed=value.trim()!==(saved?.content ?? "");
  const items=data.items.filter(item=>item.source.section===key);
  const uri=`/rooms/${data.room.id}/proposal/${key}`;
  function save(approve:boolean) {
    run(async()=>{
      await preparation(uri,"PUT",{content:value,revision:saved?.revision ?? 0,approve});
      onDirty(false);
    });
  }
  return <div className={flow.proposalBody}>
    <h3 className={flow.sectionTitle}>{t(fr,ar)}</h3>
    <p className={flow.hint}>{t("Informations à réunir","المعلومات المطلوبة")} · {t(needFr,needAr)}</p>
    {items.length>0 ? <details className={flow.disclosure}><summary>{t("Exigences citées dans le DCE","متطلبات مذكورة في الملف")} · {items.length}</summary>
      <ul className="space-y-2">{items.map(item=><li className="text-sm" key={item.id}>
        <strong>{item.title}</strong><p dir="auto">{item.requirement}</p><Cite reference={data.room.reference} source={item.source}/>
      </li>)}</ul></details> : <p className={flow.hint}>{t("Aucune clause n’a été associée automatiquement à cette section.","لم يُربط أي بند بهذا القسم تلقائيًا.")}</p>}
    <div className="flex flex-wrap gap-2">
      <button className={linkClass} type="button" aria-expanded={showOutline} onClick={()=>setShowOutline(!showOutline)}>{t("Voir un plan de rédaction","اعرض خطة التحرير")}</button>
      {ai&&<button className={linkClass} type="button" disabled={busy||!value.trim()||value.length>2500} onClick={()=>run(async()=>{
        const result=await preparation<{content:string}>(`${uri}/rewrite`,"POST",{content:value,language:lang});
        setSuggestion(result.content);
      },false)}>{t("Suggérer une reformulation","اقترح إعادة صياغة")}</button>}
      <button className={linkClass} type="button" disabled={busy||!value.trim()} onClick={()=>run(async()=>{
        const findings=await preparation<Omit<NonNullable<typeof evidence>,"text">>(`${uri}/evidence-check`,"POST",{content:value,revision:saved?.revision??0});
        setEvidence({...findings,text:value});
      },false)}>{t("Repérer les affirmations à étayer","حدّد الادعاءات التي تحتاج إلى إثبات")}</button>
    </div>
    {!ai&&<p className={flow.hint}>{t("La reformulation IA est indisponible. Vous pouvez utiliser le plan et contrôler les justificatifs.",
      "إعادة الصياغة بالذكاء الاصطناعي غير متاحة. يمكنك استخدام الخطة ومراجعة الإثباتات.")}</p>}
    {suggestion&&<Card title={t("Suggestion de rédaction à relire","اقتراح صياغة للمراجعة")}>
      <p dir="auto" className="whitespace-pre-wrap text-sm">{suggestion}</p>
      <button type="button" className={linkClass} onClick={()=>{setEdited(suggestion);setSuggestion("");onDirty(true);}}>{t("Utiliser dans le brouillon","استخدم في المسودة")}</button>
    </Card>}
    {evidence?.text===value&&<Card title={t("Justificatifs et points à étayer","الإثباتات والنقاط التي تحتاج توثيقًا")}>
      {evidence.claims.length>0?<ul className="list-disc ps-5 text-sm">{evidence.claims.map((claim,index)=><li key={index} dir="auto">{claim}</li>)}</ul>:
        <p className={flow.hint}>{t("Aucune affirmation chiffrée ou de qualification repérée par ce contrôle.","لم يرصد هذا الفحص أي ادعاء رقمي أو متعلق بالتأهيل.")}</p>}
      {evidence.sources.map((source,index)=><Cite key={index} reference={data.room.reference} source={source}/>)}
      {evidence.linked_proofs.length>0&&<ul className="text-sm">{evidence.linked_proofs.map((proof,index)=><li key={index} dir="auto">{proof.title} · <bdi>{proof.filename}</bdi></li>)}</ul>}
      <p className={flow.hint}>{t("Vérifiez que chaque justificatif soutient précisément l’engagement annoncé.","تأكد من أن كل وثيقة تثبت الالتزام المذكور تحديدًا.")}</p>
    </Card>}
    {showOutline&&<div className={flow.attachHelp}><ol className="list-decimal ps-5">
      {items.map(item=><li key={item.id}>{t("Répondre à l’exigence","أجب عن المتطلب")} · {item.title}</li>)}
      <li>{t(needFr,needAr)}</li>
      <li>{t("Indiquer le justificatif ou le responsable qui confirme chaque engagement.","اذكر الوثيقة أو الشخص الذي يؤكد كل التزام.")}</li>
    </ol></div>}
    <label className="block text-xs font-bold">{t("Texte de la proposition","نص العرض")}
      <textarea className={fieldClass+" min-h-56"} dir="auto" value={value} maxLength={12000} disabled={busy}
        onChange={event=>{setEdited(event.target.value);onDirty(event.target.value.trim()!==(saved?.content ?? ""));}}/>
    </label>
    <p className={flow.hint} role="status">{changed?t("Modifications à enregistrer","تعديلات تنتظر الحفظ"):saved?.approved_at?t("Version relue par l’entreprise","نسخة راجعتها الشركة"):saved?t("Brouillon enregistré","المسودة محفوظة"):t("Section à rédiger","قسم ينتظر التحرير")}</p>
    <div className="flex flex-wrap gap-2">
      <button type="button" className={actionClass} disabled={busy||!changed||!value.trim()} onClick={()=>save(false)}>{t("Enregistrer le brouillon","حفظ المسودة")}</button>
      <button type="button" className={linkClass} disabled={busy||changed||!saved||!!saved.approved_at} onClick={()=>{
        if(window.confirm(t("Avez-vous vérifié les engagements et leurs justificatifs ?","هل راجعت الالتزامات ووثائقها الداعمة؟")))save(true);
      }}>{t("Approuver après relecture","اعتماد بعد المراجعة")}</button>
    </div>
  </div>;
}

function Pricing({ data,vault,t,run,busy }: {data:Room;vault:Vault;t:T;run:Command;busy:boolean}) {
  const uri=`/rooms/${data.room.id}/pricing`;
  const [number,setNumber]=useState(data.lines[0]?.number ?? "");
  const line=data.lines.find(row=>row.number===number);
  return <>
    <section className={panel}><h2 className="font-bold">{t("Totaux de votre offre","تسعير الحصة")}</h2>
      <dl className={grid}>{([["Estimation publiée","التقدير المنشور",data.estimate],["Prix HT","السعر دون الضريبة",data.pricing.ht],
        ["TVA","الضريبة",data.pricing.vat],["Prix TTC","السعر شامل الضريبة",data.pricing.ttc],["Bénéfice brut","الربح الإجمالي",data.pricing.profit]] as const).map(([fr,ar,value])=>
        <div key={fr} className="rounded-lg bg-paper p-3"><dt className="text-xs">{t(fr,ar)}</dt><dd className="font-bold"><bdi dir="ltr">{money(value,t("fr","ar")==="ar")}</bdi></dd></div>
      )}<div className="rounded-lg bg-paper p-3"><dt className="text-xs">{t("Marge sur prix de vente","الهامش على سعر البيع")}</dt><dd><bdi dir="ltr">{data.pricing.margin==null?dash:`${data.pricing.margin} %`}</bdi></dd></div></dl>
      {!data.pricing.complete&&<p className="text-sm" role="status">{t("Totaux provisoires. Certaines quantités, prix ou taux manquent.","المجاميع مؤقتة. بعض الكميات والأسعار أو النسب ناقصة.")}</p>}
      {data.lines.length>0&&<div className={flow.tableScroll} tabIndex={0} aria-label={t("Bordereau de travail","جدول أثمان العمل")}>
        <table className={flow.priceTable}><thead><tr>{([
          ["N°","الرقم"],["Désignation","الوصف"],["Unité","الوحدة"],["Quantité","الكمية"],["Prix unitaire HT","سعر الوحدة دون الضريبة"],["TVA","الضريبة"],["Total HT","المجموع دون الضريبة"],
        ] as const).map(([fr,ar])=><th key={fr} scope="col">{t(fr,ar)}</th>)}</tr></thead>
        <tbody>{data.lines.map(row=><tr key={row.id} data-active={row.number===number}>
          <th scope="row"><button type="button" className="underline" aria-label={t(`Modifier l’article ${row.number}`,`عدّل البند ${row.number}`)} onClick={()=>setNumber(row.number)}>{row.number}</button></th>
          <td dir="auto">{row.designation}</td><td>{row.unit||dash}</td><td>{row.quantity??dash}</td>
          <td><bdi>{money(row.unit_price,t("fr","ar")==="ar")}</bdi></td><td>{row.vat===null?dash:`${row.vat} %`}</td>
          <td><bdi>{money(row.line_ht??null,t("fr","ar")==="ar")}</bdi></td>
        </tr>)}</tbody></table>
      </div>}
      {line?.source?.filename&&<p className={flow.hint}>{t("Bordereau d’origine","جدول الأثمان الأصلي")} · <Cite reference={data.room.reference} source={line.source}/>
        {line.source.official_quantity && <> · {t("Quantité publiée","الكمية المنشورة")} <bdi>{line.source.official_quantity}</bdi></>}
      </p>}
      <label className="block max-w-xl space-y-1 text-xs font-bold">
        {t("Quel article voulez-vous chiffrer ?","أي بند تريد تسعيره؟")}
        <select className={fieldClass} value={number} onChange={event=>setNumber(event.target.value)}>
          {data.lines.map(row=><option key={row.id} value={row.number}>{row.number} · {row.designation}</option>)}
          <option value="">{t("Ajouter un article du bordereau","إضافة بند من جدول الأثمان")}</option>
        </select>
      </label>
      <Form key={line?.id??"new"} submit={busy} submitText={t("Enregistrer la ligne","حفظ السطر")} onSubmit={form=>run(()=>preparation(`${uri}/lines`,"PUT",{
        number:flat(form,"number"),designation:flat(form,"description"),quantity:optional(form,"quantity"),unit:optional(form,"unit"),
        unit_cost:optional(form,"cost"),unit_price:optional(form,"price"),vat:optional(form,"vat"),
        technical_version_id:optional(form,"technical"),technical_reviewed:form.has("technical_reviewed"),
      }))}>
        <Field label={t("N° article","رقم البند")} name="number" value={line?.number} required/>
        <Field label={t("Désignation","الوصف")} name="description" value={line?.designation} required/>
        <Field label={t("Quantité · à établir si inconnue","الكمية · تحتاج تحديدًا إن كانت مجهولة")} name="quantity" type="number" value={line?.quantity} required/>
        <Field label={t("Unité","الوحدة")} name="unit" value={line?.unit}/>
        <Field label={t("Prix unitaire HT MAD","سعر الوحدة دون الضريبة بالدرهم")} name="price" type="number" value={line?.unit_price} required/>
        <Field label={t("TVA applicable (%) · à confirmer","الضريبة المطبقة (%) · للتأكيد")} name="vat" type="number" value={line?.vat} required/>
        <details className={flow.disclosure+" sm:col-span-2"}>
          <summary>{t("Fiche technique et coût interne","البطاقة التقنية والتكلفة الداخلية")}</summary>
          <div className={grid}>
          <Field label={t("Coût unitaire MAD","تكلفة الوحدة بالدرهم")} name="cost" type="number" value={line?.unit_cost}/>
          <label className="space-y-1 text-xs font-bold">{t("Fiche technique de l’article","البطاقة التقنية للبند")}<select name="technical" className={fieldClass} defaultValue={line?.technical_version_id??""}>
          <option value="">{dash}</option>{vault.documents.filter(doc=>doc.document_type==="technical").map(doc=><option key={doc.id} value={doc.version_id}>{doc.title}</option>)}
        </select></label>
        <label className="flex min-h-11 items-center gap-2 text-sm"><input name="technical_reviewed" type="checkbox" defaultChecked={line?.technical_reviewed}/>
          {t("Fiche comparée aux prescriptions","تمت مقارنة البطاقة بالمواصفات")}</label>
          </div>
        </details>
      </Form>
      {data.audit.some(issue=>issue.code==="technical_sheet")&&<p className={flow.hint}>{t("Le dossier demande une fiche technique par article. Ouvrez « Fiche technique et coût interne » pour la joindre au bon article.", "يطلب الملف بطاقة تقنية لكل بند. افتح «البطاقة التقنية والتكلفة الداخلية» لإرفاقها بالبند المناسب.")}</p>}
      <button className={linkClass} disabled={!data.pricing.complete||busy} onClick={()=>run(()=>preparationDownload(`${uri}/export`,"chiffrage.zip",true))}>{t("Exporter le chiffrage Excel et PDF","تصدير التسعير بصيغتي Excel وPDF")}</button>
      <SpreadsheetSuggestions path={`${uri}/preview-xlsx`} importPath={`${uri}/import-xlsx`} vault={vault} t={t} run={run} busy={busy}/>
    </section>
    <details className={flow.disclosure}><summary>{t("Ajuster les coûts et la marge","ضبط التكاليف والهامش")}</summary>
      <Form submit={busy} submitText={t("Enregistrer les hypothèses","حفظ الافتراضات")} onSubmit={form=>run(()=>preparation(`${uri}/assumptions`,"PUT",{
        transport:optional(form,"transport"),warranty:optional(form,"warranty"),finance:optional(form,"finance"),contingency:optional(form,"contingency"),
        minimum_margin:optional(form,"minimum_margin"),
      }))}>
        {([["transport","Transport (MAD)","النقل (درهم)"],["warranty","Garantie (MAD)","الضمان (درهم)"],
          ["finance","Financement (MAD)","التمويل (درهم)"],["contingency","Imprévus (MAD)","الطوارئ (درهم)"],
          ["minimum_margin","Marge minimale (%)","الحد الأدنى للهامش (%)"]] as const).map(([name,fr,ar])=>
          <Field key={name} name={name} label={t(fr,ar)} type="number" value={data.assumptions[name]}/>)}
      </Form>
    </details>
  </>;
}

function SupplierDiscovery({ t, lang, enabled, onSupplierAdded }: {t:T;lang:Lang;enabled:boolean;onSupplierAdded:()=>Promise<void>}) {
  const [candidates,setCandidates]=useState<SupplierCandidate[]|null>(null);
  const [adding,setAdding]=useState<SupplierCandidate|null>(null);
  const [added,setAdded]=useState<string[]>([]);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  return <div className="space-y-3">
    {!enabled ? <p className={flow.hint}>{t("La recherche web n’a pas encore été configurée.","لم تُفعّل خدمة البحث على الويب بعد.")}</p>
      : <Form submit={busy} submitText={t("Rechercher des fournisseurs","ابحث عن موردين")} onSubmit={form=>{
        setError("");setCandidates(null);setBusy(true);
        void preparation<SupplierCandidate[]>("/suppliers/discover","POST",{
          category:flat(form,"category"),city:flat(form,"city"),language:lang,
        }).then(setCandidates).catch(error=>setError(error.message)).finally(()=>setBusy(false));
      }}>
        <label className="block space-y-1 text-xs font-bold">{t("Produit ou prestation","المنتج أو الخدمة")}
          <input name="category" className={fieldClass} minLength={3} maxLength={100} placeholder={t("Ex. commutateurs réseau","مثال: مبدّلات الشبكة")} required/>
        </label>
        <label className="block space-y-1 text-xs font-bold">{t("Ville","المدينة")}
          <select className={fieldClass} name="city">
            {["Casablanca","Rabat","Tanger","Marrakech","Agadir","Fès","Meknès","Oujda"].map(city=><option key={city}>{city}</option>)}
          </select>
        </label>
        <p className={flow.hint+" sm:col-span-2"}>{t("Seuls le produit ou la prestation et la ville sont transmis pour la recherche. Utilisez une description publique du besoin.","يُرسل وصف المنتج أو الخدمة والمدينة فقط لغرض البحث. استعمل وصفًا عامًا للاحتياج.")}</p>
      </Form>}
    {busy&&<p role="status" className={flow.hint}>{t("Recherche des sites fournisseurs…","جارٍ البحث عن مواقع المورّدين…")}</p>}
    {error&&<p role="alert" className="text-sm text-red-800">{error}</p>}
    {candidates?.length===0&&<p role="status" className={flow.hint}>{t("Aucune piste suffisamment documentée pour cette recherche.","لم تظهر نتائج موثّقة بما يكفي لهذا البحث.")}</p>}
    {!!candidates?.length&&<>
      <p className={flow.hint}>{t("Consultez les sources, puis ajoutez les contacts que vous retenez dans votre répertoire.","راجع المصادر ثم أضف جهات الاتصال التي تختارها إلى مورّديك.")}</p>
      <ul className={flow.supplierCandidates}>{candidates.map(candidate=><li key={candidate.source_url}>
        <strong dir="auto">{candidate.name}</strong>
        <p dir="auto">{candidate.evidence}</p>
        <a href={candidate.source_url} target="_blank" rel="noopener noreferrer" className="text-sm font-semibold text-greenbrand underline" dir="auto">{candidate.source_title} ↗</a>
        <button type="button" className={linkClass} disabled={added.includes(candidate.source_url)} onClick={()=>setAdding(candidate)}>
          {added.includes(candidate.source_url) ? t("Ajouté au répertoire","أُضيف إلى الدليل") : t("Retenir ce fournisseur","اختر هذا المورّد")}
        </button>
      </li>)}</ul>
      {adding&&<div className={panel}>
        <h3 className="font-bold" dir="auto">{adding.name}</h3>
        <Form submit={busy} submitText={t("Ajouter le contact vérifié","أضف جهة الاتصال التي تحققت منها")} onSubmit={form=>{
          const candidate=adding;
          setError("");setBusy(true);
          void preparation("/suppliers","POST",{
            name:candidate.name,city:candidate.city,email:flat(form,"email"),notes:candidate.source_url.slice(0,700),
            purpose_note:t("Demande de prix pour une consultation","طلب أسعار لمناقصة"),
          }).then(async()=>{setAdded(current=>[...current,candidate.source_url]);setAdding(null);await onSupplierAdded();})
            .catch(error=>setError(error.message)).finally(()=>setBusy(false));
        }}>
          <Field name="email" label={t("E-mail professionnel vérifié sur le site","بريد مهني تحققت منه على الموقع")} type="email" required/>
        </Form>
      </div>}
    </>}
  </div>;
}

function Rfqs({ data,suppliers,vault,t,lang,run,busy,mail,discovery,onSupplierAdded,requestedRfq }: {data:Room;suppliers:Supplier[];vault:Vault;t:T;lang:Lang;run:Command;busy:boolean;mail:boolean;discovery:boolean;onSupplierAdded:()=>Promise<void>;requestedRfq?:string|null}) {
  const [selected,setSelected]=useState<Rfq | null>(null);
  const [supplierMode,setSupplierMode]=useState<"directory"|"web">("directory");
  const [contact,setContact]=useState("");
  const [importResult,setImportResult]=useState<{imported:number;unmatched:number}|null>(null);
  const requestedId=data.rfqs.find(row=>row.id===requestedRfq)?.id;
  useEffect(()=>{
    if(!requestedId)return;
    let active=true;
    void preparation<Rfq>(`/rfqs/${requestedId}`).then(value=>{if(active)setSelected(value);}).catch(()=>{});
    return()=>{active=false;};
  },[requestedId]);
  const quoteFiles=vault.documents.filter(doc=>doc.scan_status==="clean"&&/\.(xlsx|pdf)$/i.test(doc.filename));
  const uri=selected?`/rfqs/${selected.rfq.id}`:"";
  const delivery:Record<string,string>={
    prepared:t("Préparé","مُحضَّر"),dispatching:t("Envoi en cours","جارٍ الإرسال"),sent:t("Envoyé","أُرسل"),
    ambiguous:t("Statut à vérifier","الحالة تحتاج تحققًا"),blocked:t("Envoi bloqué","الإرسال متوقف"),
  };
  async function reload() { if(uri) setSelected(await preparation<Rfq>(uri)); }
  const recipients=suppliers.filter(s=>s.contact_id&&!s.opted_out_at);
  const pendingRecipients=selected?.recipients.filter(r=>r.state==="prepared" && r.email_link) ?? [];
  return <section className={panel}><h2 className="font-bold">{t("Demandes de prix et devis","طلبات الأسعار وعروض المورّدين")}</h2>
    <div className={flow.subNav} role="group" aria-label={t("Origine des fournisseurs","مصدر الموردين")}>
      <button type="button" aria-pressed={supplierMode==="directory"} onClick={()=>setSupplierMode("directory")}>{t("Mes fournisseurs","مورّدو شركتي")}</button>
      <button type="button" aria-pressed={supplierMode==="web"} onClick={()=>setSupplierMode("web")}>{t("Chercher sur le web","ابحث على الويب")}</button>
    </div>
    {supplierMode==="web" ? <SupplierDiscovery t={t} lang={lang} enabled={discovery} onSupplierAdded={onSupplierAdded}/>
      : recipients.length===0 ? <div className={flow.attachHelp}>
        <p>{t("Ajoutez un fournisseur avec un contact pour préparer votre première demande de prix.","أضف مورّدًا وبيانات الاتصال به لإعداد أول طلب سعر.")}</p>
        <Link className={linkClass} href="/preparation?view=suppliers">{t("Ouvrir le répertoire fournisseurs","افتح دليل الموردين")}</Link>
      </div>
      : <Form submit={busy} submitText={t("Préparer une demande de prix","تحضير طلب أسعار")} onSubmit={form=>run(async()=>{
      const result=await preparation<{id:string}>(`/rooms/${data.room.id}/rfqs`,"POST",{
        contact_ids:form.getAll("contact"),line_ids:form.getAll("line"),response_due:flat(form,"due"),language:lang,
      });
      setSelected(await preparation<Rfq>(`/rfqs/${result.id}`));
    })}>
      <fieldset className="min-w-0 rounded border border-line p-2"><legend className="text-xs font-bold">{t("Fournisseurs","المورّدون")}</legend>
        {recipients.map(s=><label className="flex min-h-11 items-center gap-2 text-sm" key={s.id}><input type="checkbox" name="contact" value={s.contact_id}/>{s.name}</label>)}
      </fieldset>
      <fieldset className="min-w-0 rounded border border-line p-2"><legend className="text-xs font-bold">{t("Lignes du bordereau","بنود جدول الأسعار")}</legend>
        {data.lines.map(line=><label className="flex min-h-11 items-center gap-2 text-sm" key={line.id}><input type="checkbox" name="line" value={line.id} disabled={line.quantity==null}/><span dir="auto">{line.number} · {line.designation}</span></label>)}
      </fieldset>
      <Field label={t("Date de réponse","تاريخ الرد")} name="due" type="date" required/>
    </Form>}
    <div className="flex flex-wrap gap-2">{data.rfqs.map(row=><button className={linkClass} key={row.id} onClick={()=>run(async()=>setSelected(await preparation<Rfq>(`/rfqs/${row.id}`)))}>
      <bdi dir="ltr">{row.response_due}</bdi> · {row.state==="approved"?t("Approuvée","معتمدة"):t("Brouillon","مسودة")}
    </button>)}</div>
    {selected&&<>
      <p className="whitespace-pre-line break-words text-sm" dir="auto">{selected.text}</p>
      {selected.rfq.state==="approved"&&quoteFiles.length>0&&<details className={flow.disclosure}>
        <summary>{t("Importer les lignes d’un devis reçu","استورد بنود عرض السعر المستلم")}</summary>
        <p className={flow.hint}>{t("CapMarchés rapproche les numéros d’articles et lit les prix HT. Confirmez ensuite le prix et la conformité des lignes importées.","تطابق CapMarchés أرقام البنود وتقرأ الأسعار دون الضريبة. أكّد بعد ذلك السعر ومطابقة البنود المستوردة.")}</p>
        <Form submit={busy} submitText={t("Importer pour vérification","استورد للمراجعة")} onSubmit={form=>run(async()=>{
          const result=await preparation<{imported:number;unmatched:number}>(`${uri}/quotes/import`,"POST",{
            version_id:flat(form,"quote_file"),contact_id:flat(form,"quote_supplier"),currency:flat(form,"quote_currency").toUpperCase(),
            expires_on:optional(form,"quote_expiry"),lead_days:optional(form,"quote_lead")===null?null:Number(flat(form,"quote_lead")),
          });
          setImportResult(result);await reload();
        })}>
          <label className="space-y-1 text-xs font-bold">{t("Devis dans le coffre","عرض السعر في الخزنة")}<select name="quote_file" className={fieldClass} required>
            {quoteFiles.map(doc=><option key={doc.id} value={doc.version_id}>{doc.title}</option>)}
          </select></label>
          <label className="space-y-1 text-xs font-bold">{t("Fournisseur du devis","مورّد عرض السعر")}<select name="quote_supplier" className={fieldClass} required>
            {selected.recipients.map(recipient=><option key={recipient.contact_id} value={recipient.contact_id}>{recipient.name}</option>)}
          </select></label>
          <Field label={t("Devise","العملة")} name="quote_currency" value="MAD" required/>
          <Field label={t("Valable jusqu’au","صالح إلى")} name="quote_expiry" type="date"/>
          <Field label={t("Délai en jours","الأجل بالأيام")} name="quote_lead" type="number"/>
        </Form>
        {importResult&&<p className={flow.hint} role="status">{t(`${importResult.imported} lignes à vérifier · ${importResult.unmatched} ignorées`,
          `${importResult.imported} بنود للمراجعة · ${importResult.unmatched} لم تُستورد`)}</p>}
      </details>}
      <div className="flex flex-wrap gap-2">
        {selected.rfq.state!=="approved"&&<button className={actionClass} disabled={busy} onClick={()=>{if(window.confirm(t("Approuver la demande et ses destinataires ?","اعتماد الطلب والمستلمين؟")))run(async()=>setSelected(await preparation<Rfq>(`${uri}/approve`,"POST")));}}>{t("Approuver la demande","اعتماد الطلب")}</button>}
        <button className={linkClass} onClick={()=>run(()=>preparationDownload(`${uri}/export`,"demande-de-prix.zip",true))}>{t("Exporter la demande","تصدير الطلب")}</button>
        {mail&&pendingRecipients.length>1&&<button type="button" className={actionClass} disabled={busy} onClick={()=>{
          if (!window.confirm(t(`Envoyer la demande approuvée par e-mail à ${pendingRecipients.length} destinataires ?`,
            `إرسال طلب السعر المعتمد إلى ${pendingRecipients.length} جهات اتصال بالبريد؟`))) return;
          run(async()=>{
            let failed=false;
            for (const target of pendingRecipients) {
              try { await preparation(`${uri}/recipients/${target.contact_id}/send`,"POST",undefined,true); }
              catch { failed=true; }
            }
            await reload();
            if (failed) throw new Error(t("Certains envois ont échoué. Consultez le statut de chaque destinataire.","تعذّر بعض الإرسال. راجع حالة كل مستلم."));
          });
        }}>{t("Envoyer aux destinataires approuvés","أرسل إلى المستلمين المعتمدين")}</button>}
      </div>
      <ul className="divide-y divide-line">{selected.recipients.map(r=><li key={r.contact_id} className="space-y-2 py-3">
        <strong>{r.name}</strong> <span className="text-xs" dir="auto">{delivery[r.state]??r.state}</span>
        {selected.lines.some(line=>!selected.quotes.some(q=>q.contact_id===r.contact_id&&q.price_line_id===line.price_line_id))&&
          <details><summary className="min-h-11 cursor-pointer text-sm">{t("! Lignes sans réponse","! بنود بلا رد")}</summary>
            <ul className="space-y-1 text-sm">{selected.lines.filter(line=>!selected.quotes.some(q=>q.contact_id===r.contact_id&&q.price_line_id===line.price_line_id))
              .map(line=><li key={line.price_line_id} dir="auto">{line.snapshot.number} · {line.snapshot.designation}</li>)}</ul></details>}
        <div className="flex flex-wrap gap-2">
          {r.email_link&&<a className={linkClass} href={r.email_link}>{t("Préparer dans ma messagerie","فتح المسودة في البريد")}</a>}
          {r.whatsapp_link&&<a className={linkClass} href={r.whatsapp_link} target="_blank" rel="noreferrer">WhatsApp ↗</a>}
          {mail&&r.email_link&&r.state==="prepared"&&<button className={linkClass} disabled={busy} onClick={()=>{if(window.confirm(t("Envoyer par e-mail à ce fournisseur ?","إرسال الطلب إلى هذا المورّد بالبريد؟")))run(async()=>{
              await preparation(`${uri}/recipients/${r.contact_id}/send`,"POST",undefined,true); await reload();
            });}}>{t("Envoyer via CapMarchés","الإرسال عبر CapMarchés")}</button>}
        </div>
      </li>)}</ul>
      {selected.rfq.state==="approved"&&<Form submit={busy} submitText={t("Ajouter une ligne de devis","إضافة سطر من عرض سعر")} onSubmit={form=>run(async()=>{
        await preparation(`${uri}/quotes`,"POST",{contact_id:contact,currency:flat(form,"currency").toUpperCase(),expires_on:optional(form,"valid"),
          lead_days:optional(form,"days")===null?null:Number(flat(form,"days")),warranty:optional(form,"warranty"),
          document_version_id:optional(form,"source"),
          lines:[{line_id:flat(form,"line"),unit_cost:flat(form,"cost"),brand:optional(form,"brand"),
            page:optional(form,"page")===null?null:Number(flat(form,"page")),notes:optional(form,"notes"),
            conformity:flat(form,"conformity"),confirmed:form.has("confirmed")}],});
        await reload();
      })}>
        <label className="space-y-1 text-xs font-bold">{t("Fournisseur","المورّد")}<select className={fieldClass} required value={contact} onChange={event=>setContact(event.target.value)}>
          <option value="">{dash}</option>{selected.recipients.map(r=><option key={r.contact_id} value={r.contact_id}>{r.name}</option>)}
        </select></label>
        <label className="space-y-1 text-xs font-bold">{t("Ligne","البند")}<select className={fieldClass} name="line" required>
          {selected.lines.map(line=><option key={line.price_line_id} value={line.price_line_id}>{line.snapshot.number} · {line.snapshot.designation}</option>)}
        </select></label>
        <Field label={t("Prix unitaire HT","السعر الوحدوي دون الضريبة")} name="cost" type="number" required/>
        <Field label={t("Devise (ex. MAD)","العملة (مثلاً MAD)")} name="currency" required/>
        <Field label={t("Valable jusqu’au","صالح إلى")} name="valid" type="date"/>
        <Field label={t("Délai (jours)","أجل التسليم (أيام)")} name="days" type="number"/>
        <Field label={t("Garantie","الضمان")} name="warranty"/>
        <Field label={t("Marque ou modèle","العلامة أو الطراز")} name="brand"/>
        <label className="space-y-1 text-xs font-bold">{t("Pièce source du devis","الوثيقة المصدر لعرض السعر")}<select name="source" className={fieldClass}>
          <option value="">{t("Saisie manuelle","إدخال يدوي")}</option>{vault.documents.map(doc=><option key={doc.id} value={doc.version_id}>{doc.title}</option>)}
        </select></label>
        <Field label={t("Page de la pièce source","صفحة المصدر")} name="page" type="number"/>
        <Field label={t("Note de conformité","ملاحظة المطابقة")} name="notes" long/>
        <label className="space-y-1 text-xs font-bold">{t("Conformité","المطابقة")}<select name="conformity" className={fieldClass}>
          <option value="unknown">{t("À établir","تحتاج تحديدًا")}</option><option value="conforming">{t("Conforme","مطابق")}</option><option value="nonconforming">{t("Non conforme","غير مطابق")}</option>
        </select></label>
        <label className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" name="confirmed"/>{t("J’ai vérifié cette ligne","راجعت هذا السطر")}</label>
      </Form>}
      {!!selected.comparison?.length&&<section className={flow.attachHelp}>
        <div className="space-y-2">
          <h3 className="font-bold">{t("Devis complets et confirmés","عروض أسعار مكتملة ومؤكدة")}</h3>
          <p>{t("Tri par devise, total hors taxe et délai. Les prix restent à vérifier avec le devis source.","الترتيب حسب العملة والإجمالي دون الضريبة وأجل التسليم. راجع الأسعار في عرض السعر الأصلي.")}</p>
          <DataTable caption={t("Devis complets et confirmés","عروض أسعار مكتملة ومؤكدة")}
            columns={[t("Fournisseur","المورّد"),t("Total HT","الإجمالي دون الضريبة"),t("Délai","الأجل"),t("Validité","الصلاحية"),t("Garantie","الضمان"),t("Conditions fournisseur","شروط المورّد")]}>
            {selected.comparison.map(row=>{
              const recipient=selected.recipients.find(contact=>contact.contact_id===row.contact_id);
              return <tr key={row.id}>
                <td>{recipient?.name ?? dash}</td><td><bdi>{row.total_ht} {row.currency}</bdi></td>
                <td>{row.lead_days==null?dash:`${row.lead_days} ${t("jours","يوم")}`}</td>
                <td><bdi>{formatDate(row.expires_on,lang)}</bdi></td><td>{row.warranty||dash}</td><td>{recipient?.terms||dash}</td>
              </tr>;
            })}
          </DataTable>
        </div>
      </section>}
      {selected.quotes.length>0&&<div className="overflow-x-auto"><table className="w-full min-w-[35rem] text-start text-sm">
        <caption className="py-2 text-start font-bold">{t("Comparaison des réponses","مقارنة عروض المورّدين")}</caption>
        <thead><tr>{[t("Fournisseur","المورّد"),t("Article","البند"),t("Prix","السعر"),t("Contrôle","المراجعة")].map(label=><th className="px-2 text-start" key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{selected.quotes.map(q=><tr key={q.id+q.price_line_id} className="border-t border-line">
          <td className="p-2">{selected.recipients.find(r=>r.contact_id===q.contact_id)?.name??dash}</td>
          <td className="p-2">{selected.lines.find(l=>l.price_line_id===q.price_line_id)?.snapshot.designation??dash}</td>
          <td className="p-2"><bdi dir="ltr">{q.unit_cost} {q.currency}</bdi></td>
          <td className="p-2">{q.expired?t("! Expiré","! منتهٍ"):q.lowest?t("✓ Plus bas confirmé","✓ الأدنى المؤكد"):q.conformity==="nonconforming"?t("× Non conforme","× غير مطابق"):t("À comparer","للمقارنة")}
            <p className="text-xs text-muted">{q.expires_on?<bdi dir="ltr">{q.expires_on}</bdi>:t("Validité à préciser","الصلاحية تحتاج تحديدًا")}</p>
            {[q.brand,q.lead_days!=null?`${q.lead_days} ${t("jours","يوم")}`:null,q.warranty].filter(Boolean).length>0&&
              <p className="text-xs text-muted" dir="auto">{[q.brand,q.lead_days!=null?`${q.lead_days} ${t("jours","يوم")}`:null,q.warranty].filter(Boolean).join(" · ")}</p>}
            {(!q.confirmed_at||q.conformity==="unknown")&&<button className={linkClass} disabled={busy} onClick={()=>{
              if(!window.confirm(t("Avez-vous comparé le prix et la conformité de cette ligne avec le devis ?","هل قارنت السعر والمطابقة مع عرض السعر؟"))) return;
              run(async()=>{await preparation(`${uri}/quotes/${q.id}/lines/${q.price_line_id}/confirm`,"POST",{conformity:"conforming"});await reload();});
            }}>{t("Confirmer prix et conformité","أكّد السعر والمطابقة")}</button>}
            {q.confirmed_at && q.expires_on && !q.expired && q.currency==="MAD" && q.conformity==="conforming" &&
              <button className={linkClass} onClick={()=>run(()=>preparation(`${uri}/quotes/${q.id}/lines/${q.price_line_id}/use-cost`,"POST"))}>{t("Utiliser ce coût","استخدام هذه التكلفة")}</button>}
          </td>
        </tr>)}</tbody>
      </table></div>}
    </>}
  </section>;
}

function AlertsView({ list,prefs,t,run,busy }: {list:Notification[];prefs:Record<string,Preference>;t:T;run:Command;busy:boolean}) {
  const labels:Record<string,string>={deadline:t("Date de remise","أجل الإيداع"),expiry:t("Expiration d’une pièce","انتهاء وثيقة"),
    blockers:t("Points bloquants","نقاط مانعة"),rfq_due:t("Réponse fournisseur","رد المورّد"),quote_expiry:t("Expiration d’un devis","انتهاء عرض السعر")};
  const unread=list.filter(note=>!note.seen_at).length;
  const [unreadOnly,setUnreadOnly]=useState(false);
  const visible=unreadOnly?list.filter(note=>!note.seen_at):list;
  return <>
    <WorkspaceMetrics items={[
      {label:t("Rappels non lus","تذكيرات غير مقروءة"),value:unread},
      {label:t("Rappels reçus","التذكيرات المستلمة"),value:list.length},
      {label:t("Types activés","أنواع التذكيرات المفعّلة"),value:Object.values(prefs).filter(pref=>pref.enabled).length},
    ]}/>
    <div className={flow.reminderGrid}>
    <Card id="reminder-inbox" title={t("Notifications","التنبيهات")} icon={<DashboardIcon name="bell"/>}
      action={unread>0 && <Badge tone="warning">{unread} {t("non lues","غير مقروءة")}</Badge>}>
      {list.length>0&&<label className="mb-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={unreadOnly} onChange={event=>setUnreadOnly(event.target.checked)}/>{t("Afficher les rappels non lus","عرض التذكيرات غير المقروءة")}</label>}
      {visible.length===0&&<StateMessage title={unreadOnly?t("Vous êtes à jour","قرأت جميع التذكيرات"):t("Aucun rappel pour le moment","لا توجد تذكيرات حاليًا")}>
        <ActionLink href="/dashboard?section=dossiers">{t("Voir mes dossiers","عرض ملفاتي")}</ActionLink>
      </StateMessage>}
      {visible.map(note=><article key={note.id} className="rounded-lg border border-line p-3">
        <h3 className="font-bold">{note.seen_at?"✓":"•"} {labels[note.kind]??note.kind}</h3>
        <ul>{note.payload.events.map((event,index)=><li key={event.ref+index} className="text-sm"><bdi dir="ltr">{event.ref} · {event.due}</bdi></li>)}</ul>
        {!note.seen_at&&<button className={linkClass} onClick={()=>run(()=>preparation(`/notifications/${note.id}/seen`,"PUT"))}>{t("Marquer comme lue","وضع علامة مقروء")}</button>}
      </article>)}
    </Card>
    <Card id="reminder-preferences" title={t("Préférences de rappels","تفضيلات التذكيرات")} icon={<DashboardIcon name="clock"/>}>
      <p className="mb-3 text-sm text-muted">{t("Choisissez les rappels de vos dossiers. Pour recevoir une copie, activez d’abord le canal correspondant.","اختر تذكيرات ملفاتك. لتلقّي نسخة، فعّل أولاً القناة المناسبة.")} {" "}
        <Link className="font-semibold underline" href="/dashboard?section=alerts">{t("Gérer les canaux","إدارة القنوات")}</Link></p>
      {Object.entries(prefs).map(([kind,pref])=><details key={kind} className={flow.preferenceRow}><summary>
        <strong>{labels[kind]??kind}</strong>
        <Badge tone={pref.enabled?"success":"neutral"}>{pref.enabled?t("Activé","مفعّل"):t("Désactivé","متوقف")}</Badge>
      </summary>
        <Form submit={busy} submitText={t("Enregistrer","حفظ")} onSubmit={form=>run(()=>preparation(`/preferences/${kind}`,"PUT",{
          enabled:form.has("enabled"),language:flat(form,"lang"),quiet_start:optional(form,"start"),quiet_end:optional(form,"end"),
          email_enabled:form.has("email"),whatsapp_enabled:form.has("whatsapp"),
        }))}>
          <label className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" name="enabled" defaultChecked={pref.enabled}/>{t("Rappels dans CapMarchés","تنبيهات داخل CapMarchés")}</label>
          <label className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" name="email" defaultChecked={pref.email_enabled}/>{t("Copie par e-mail","نسخة بالبريد")}</label>
          <label className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" name="whatsapp" defaultChecked={pref.whatsapp_enabled}/>{t("Copie par WhatsApp","نسخة عبر واتساب")}</label>
          <label className="space-y-1 text-xs font-bold">{t("Langue","اللغة")}<select className={fieldClass} name="lang" defaultValue={pref.language}><option value="fr">Français</option><option value="ar">العربية</option></select></label>
          <Field name="start" type="time" label={t("Début des heures calmes","بداية وقت الهدوء")} value={pref.quiet_start}/>
          <Field name="end" type="time" label={t("Fin des heures calmes","نهاية وقت الهدوء")} value={pref.quiet_end}/>
        </Form>
      </details>)}
    </Card>
  </div></>;
}

export default function PreparationPage() {
  return <Suspense fallback={<BrandLoader label="Ouverture de l’espace…"/>}><PreparationRoute/></Suspense>;
}

function PreparationRoute() {
  const query = useSearchParams();
  const reference = query.get("reference") ?? "";
  return <PreparationWorkspace key={reference} reference={reference} requestedView={query.get("view")} requestedLot={query.get("lot") ?? ""} requestedSection={query.get("section")} requestedType={query.get("type")} requestedRfq={query.get("rfq")}/>;
}

function PreparationWorkspace({reference, requestedView, requestedLot, requestedSection, requestedType, requestedRfq}: {
  reference: string; requestedView: string | null; requestedLot: string; requestedSection: string | null; requestedType: string | null; requestedRfq: string | null;
}) {
  const [lang,setLang]=useState<Lang>("fr");
  const [company,setCompany]=useState(false);
  const t:T=(fr,ar)=>lang==="ar"?ar:fr;
  const view=requestedView === "vault" || requestedView === "suppliers" || requestedView === "alerts" ? requestedView : "room";
  const lot=requestedLot;
  const [offer,setOffer]=useState<Opportunity|null>(null);
  const [offerActions,setOfferActions]=useState<OpportunityAction[]>([]);
  const [companyId,setCompanyId]=useState("");
  const [companyName,setCompanyName]=useState("");
  const [offerFailed,setOfferFailed]=useState(false);
  const [room,setRoom]=useState<Room|null>(null);
  const [lookup,setLookup]=useState<{key:string; failed:boolean}>();
  const [lookupAttempt,setLookupAttempt]=useState(0);
  const [vault,setVault]=useState<Vault>({types:[],documents:[]});
  const [suppliers,setSuppliers]=useState<Supplier[]>([]);
  const [notifications,setNotifications]=useState<Notification[]>([]);
  const [prefs,setPrefs]=useState<Record<string,Preference>>({});
  const [available,setAvailable]=useState<boolean|null>(null);
  const [mail,setMail]=useState(false);
  const [discovery,setDiscovery]=useState(false);
  const [documentAi,setDocumentAi]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [step,setStep]=useState<Step>("overview");
  const [pieceMode,setPieceMode]=useState<"checklist" | "models" | "vault">("checklist");
  const [uploadType,setUploadType]=useState<string>();
  const [selectedRequirement,setSelectedRequirement]=useState<string>();
  const [proposalSection,setProposalSection]=useState<string>();
  const [proposalDirty,setProposalDirty]=useState(false);
  const stepPanel=useRef<HTMLDivElement>(null);
  const [notice,setNotice]=useState("");
  const [loadedView,setLoadedView]=useState<{view:string; failed:boolean}>();
  const [viewAttempt,setViewAttempt]=useState(0);

  useEffect(()=>{
    setStep(requestedSection === "devis" ? "price" : workspaceSteps.find(([key])=>key===requestedSection)?.[0] ?? "overview");
    setPieceMode("checklist");
    setProposalDirty(false);setProposalSection(undefined);setSelectedRequirement(undefined);
  }, [requestedLot, requestedSection]);

  useEffect(()=>{
    if (!proposalDirty) return;
    const prevent=(event:BeforeUnloadEvent)=>{event.preventDefault();event.returnValue="";};
    window.addEventListener("beforeunload",prevent);
    return()=>window.removeEventListener("beforeunload",prevent);
  },[proposalDirty]);

  useEffect(()=>{
    const auth = getAuth();
    if (!auth) {
      window.location.replace(loginHref(window.location.pathname, window.location.search));
      return;
    }
    setCompany(auth.role === "entreprise");
    const language:Lang=localStorage.getItem("sou9na-lang")==="ar"?"ar":"fr";
    setLang(language);
    document.documentElement.dir=language==="ar"?"rtl":"ltr";
    document.documentElement.lang=language;
    let current=true;
    void preparation<{enabled:boolean;rfq_email:boolean;supplier_discovery?:boolean;document_ai?:boolean}>("/capabilities").then(capability=>{
      if(!current) return;
      setAvailable(capability.enabled); setMail(capability.rfq_email);
      setDiscovery(capability.supplier_discovery===true);
      setDocumentAi(capability.document_ai===true);
    }).catch(e=>{if(current){setAvailable(previous=>previous??false);setError(e.message);}});
    if (reference) void api.opportunityDetail(reference).then(detail=>{
      if (current) { setOffer(detail.opportunity); setOfferActions(detail.analysis?.actions ?? []); setCompanyId(detail.company.company_id); setCompanyName(detail.company.nom); }
    }).catch(e=>{
      if (current) { setOfferFailed(true); setError(e.message); }
    });
    return()=>{current=false;};
  },[reference]);

  useEffect(()=>{
    if (!available) return;
    let current=true;
    const load=<Value,>(promise:Promise<Value>, apply:(value:Value)=>void)=>{
      void promise.then(value=>{if(current) apply(value);}).catch(error=>{
        if(current) setError(error.message);
      });
    };
    if (view==="room") {
      if (reference && step!=="review") load(preparation<Vault>("/vault"),setVault);
      if (reference && step==="price") load(preparation<Supplier[]>("/suppliers"),setSuppliers);
    } else {
      setLoadedView(undefined);
      const request = view==="vault" ? preparation<Vault>("/vault").then(value=>{if(current) setVault(value);})
        : view==="suppliers" ? preparation<Supplier[]>("/suppliers").then(value=>{if(current) setSuppliers(value);})
        : Promise.all([preparation<Notification[]>("/notifications"),preparation<Record<string,Preference>>("/preferences")])
          .then(([value,settings])=>{if(current) {setNotifications(value);setPrefs(settings);}});
      void request.then(()=>{if(current) setLoadedView({view,failed:false});})
        .catch(()=>{if(current) setLoadedView({view,failed:true});});
    }
    return()=>{current=false;};
  },[available,view,reference,step,viewAttempt]);

  const selectedLot=offer?.lots?.find(item=>String(item.number)===lot);
  const roomKey=offer && (!offer.multi_lot || selectedLot)
    ? new URLSearchParams({reference:offer.id, lot:offer.multi_lot ? lot : "0"}).toString() : "";
  useEffect(()=>{
    if (!roomKey || !available || view!=="room") return;
    let current=true;
    preparation<Room|null>(`/rooms?${roomKey}`).then(result=>{
      if (!current) return;
      setRoom(result);
      setLookup({key:roomKey,failed:false});
    }).catch(()=>{
      if (current) setLookup({key:roomKey,failed:true});
    });
    return()=>{current=false;};
  },[available, roomKey, lookupAttempt, view, requestedSection]);

  const run:Command=(command,showConfirmation=true)=>{
    if(busy) return;
    setBusy(true);setError("");setNotice("");
    void command().then(async()=>{
      if(view==="vault" || step==="papers" && pieceMode==="vault") setVault(await preparation<Vault>("/vault"));
      if(view==="suppliers") setSuppliers(await preparation<Supplier[]>("/suppliers"));
      if(view==="alerts") {
        const [alerts, settings]=await Promise.all([preparation<Notification[]>("/notifications"),preparation<Record<string,Preference>>("/preferences")]);
        setNotifications(alerts);setPrefs(settings);
      }
      if(room) setRoom(await preparation<Room>(`/rooms/${room.room.id}`));
      if (showConfirmation) setNotice(t("Action terminée.","تم تنفيذ الإجراء."));
    }).catch(e=>{
      setError(e instanceof Error?e.message:t("Action indisponible.","الإجراء غير متاح."));
      requestAnimationFrame(()=>document.getElementById("preparation-error")?.scrollIntoView({block:"center"}));
    })
      .finally(()=>setBusy(false));
  };
  const tasks=([
    ["checklist", "Liste des pièces", "قائمة الوثائق"],
    ["models", "Modèles Word", "نماذج Word"],
    ["vault", "Ajouter une pièce", "إضافة وثيقة"],
  ] as const);
  const roomUri=room?`/rooms/${room.room.id}`:"";
  const title=view==="vault"?t("Coffre-fort","خزنة الوثائق"):view==="suppliers"?t("Fournisseurs","المورّدون"):view==="alerts"?t("Rappels de dossier","تذكيرات الملفات"):t("Préparer l’offre","تحضير العرض");
  const preparationView=view==="vault" || view==="suppliers" || view==="alerts" ? view : undefined;
  const checking=!!roomKey && lookup?.key!==roomKey;
  const lookupFailed=lookup?.key===roomKey && lookup?.failed;
  const activeRoom=room && lookup?.key===roomKey && !lookup.failed ? room : null;
  const blockers=activeRoom?.audit.filter(issue=>issue.severity==="blocker") ?? [];
  const warnings=activeRoom?.audit.filter(issue=>issue.severity!=="blocker") ?? [];
  const ready=activeRoom?.room.readiness==="ready" && blockers.length===0;
  const documentBlocker=blockers.find(issue=>issueStep(issue)==="papers");
  const priceBlocker=blockers.find(issue=>issueStep(issue)==="price");
  const technicalBlocker=blockers.find(issue=>issueStep(issue)==="technical");
  const deadlineBlocker=blockers.find(issue=>["deadline","closed"].includes(issue.code));
  const nextStep=deadlineBlocker ? "review" : documentBlocker ? "papers" : technicalBlocker ? "technical" : priceBlocker ? "price" : "review";
  const nextTask=deadlineBlocker ? t("Consulter le contrôle de la date limite","راجع حالة أجل الإيداع")
    : documentBlocker?.code==="scope" ? t("Confirmer la liste des pièces du DCE","أكّد قائمة الوثائق في ملف المناقصة")
    : documentBlocker ? t("Compléter les justificatifs du dépôt","استكمل وثائق الإيداع")
    : technicalBlocker ? t("Compléter les éléments de la proposition technique","استكمل العرض التقني")
    : priceBlocker ? t("Compléter le bordereau et ses justificatifs","استكمل جدول الأثمان ووثائقه")
    : ready ? t("Télécharger le dossier à signer","نزّل الملف للتوقيع")
    : t("Contrôler le dossier avant l’export","راجع الملف قبل التصدير");
  function discardProposal() {
    return !proposalDirty || window.confirm(t("Quitter la section et perdre les modifications non enregistrées ?","مغادرة القسم وإلغاء التعديلات غير المحفوظة؟"));
  }
  const onStep=(next:Step,issue?:Issue)=>{
    if ((next!==step || issue?.section && issue.section!==proposalSection) && !discardProposal()) return;
    if(next!==step) setProposalDirty(false);
    setStep(next);
    if (next==="papers") setPieceMode("checklist");
    setSelectedRequirement(issue?.item_id);
    if(issue?.section) setProposalSection(issue.section);
    stepPanel.current?.focus({preventScroll:true});
    if ((stepPanel.current?.getBoundingClientRect().top ?? 0)<100) stepPanel.current?.scrollIntoView({block:"start"});
  };
  const stepStatus={
    overview:t("Priorités et avancement","الأولويات والتقدم"),
    papers:documentBlocker ? t("À traiter","تحتاج معالجة") : t("Contrôlées","تمت المراجعة"),
    technical:technicalBlocker ? t("À traiter","يحتاج معالجة") : t("Rédaction et preuves","التحرير والإثباتات"),
    price:priceBlocker ? t("À compléter","يحتاج استكمالًا") : t("Complet","مكتمل"),
    review:ready ? t("ZIP disponible","ملف ZIP متاح") : blockers.length ? t("Export bloqué","التصدير معلّق") : t("À approuver","بانتظار الاعتماد"),
    submission:t("Reçu et résultat","الوصل والنتيجة"),
  };

  function openRoom() {
    if (!offer || !companyId || !roomKey || checking || lookupFailed) return;
    run(async()=>{
      if (!offer.saved) {
        await api.save(companyId,offer.id,true);
        setOffer(current=>current ? {...current,saved:true} : current);
      }
      const opened=await preparation<Room>("/rooms","POST",{reference:offer.id,lot:offer.multi_lot?Number(lot):null});
      setRoom(opened);
    },false);
  }

  const loadingLabel=available===null?t("Ouverture de l’espace…","جارٍ فتح مساحة العمل…")
    : available && view==="room" && reference && !offer && !offerFailed?t("Chargement de la consultation…","جارٍ تحميل المناقصة…")
    : available && view==="room" && checking?t("Ouverture du dossier de préparation…","جارٍ فتح ملف التحضير…")
    : available && view!=="room" && loadedView?.view!==view?t("Chargement des données…","جارٍ تحميل البيانات…"):null;
  return <CompanyPage lang={lang} section="preparation" label={title} company={company} companyId={companyId} companyName={companyName} loading={!!loadingLabel} preparationView={preparationView}
    onLanguage={()=>{
      const next=lang==="fr"?"ar":"fr";
      setLang(next);
      document.documentElement.dir=next==="ar"?"rtl":"ltr";
      document.documentElement.lang=next;
      localStorage.setItem("sou9na-lang",next);
    }}>
    {loadingLabel ? <BrandLoader compact label={loadingLabel}/> : <div className={flow.canvas}>
      {offer && view==="room" ? <header className={flow.tenderHeader}>
        <div className={flow.headerBar}>
          <span>{title}<span aria-hidden="true" className={flow.separator}>/</span><bdi dir="ltr">{offer.source_ref}</bdi></span>
          <Link className={flow.dossierLink} href={opportunityHref(offer.id)}>{t("Dossier complet","الملف الكامل")} <span aria-hidden="true">↗</span></Link>
        </div>
        <PageHeader embedded title={<bdi>{offer.title[lang] || offer.card_title}</bdi>}>
          {offer.buyer[lang]&&<p dir="auto">{offer.buyer[lang]}</p>}
        </PageHeader>
        <dl className={flow.facts} data-multi={!!offer.multi_lot}>
          <div><dt>{t("Date limite de dépôt","آخر أجل للإيداع")}</dt><dd>{offer.deadline ? formatDeadline(offer.deadline,offer.deadline_time,lang) : t("Non établie","غير مؤكّد")}</dd></div>
          <div><dt>{t("Estimation de l’acheteur","تقدير صاحب الصفقة")}</dt><dd>
            {offer.multi_lot && !selectedLot ? t("Sélectionnez un lot","اختر حصة")
              : (offer.multi_lot ? selectedLot?.estimate_mad : offer.amount) == null
                ? t("Non établie","غير مؤكّد") : formatMoney(offer.multi_lot ? selectedLot?.estimate_mad : offer.amount,lang)}
          </dd></div>
          {offer.multi_lot&&<div><dt><label htmlFor="preparation-lot">{t("Quel lot voulez-vous préparer ?","أي حصة تريد تحضيرها؟")}</label></dt>
            <dd><select id="preparation-lot" disabled={busy} className={flow.lotSelect} value={selectedLot ? lot : ""} onChange={event=>{
              if(!discardProposal()) return;
              const url=new URL(window.location.href);
              if (event.target.value) url.searchParams.set("lot",event.target.value);
              else url.searchParams.delete("lot");
              window.history.replaceState(null,"",url);
              setError("");setNotice("");
            }}>
              <option value="">{t("Sélectionner un lot","اختر حصة")}</option>
              {offer.lots?.map(item=><option key={item.number} value={item.number}>{item.number} · {item.title}</option>)}
            </select></dd>
          </div>}
        </dl>
      </header> : <PageHeader title={title} icon={<DashboardIcon name={view==="vault"?"shield":view==="suppliers"?"users":view==="alerts"?"clock":"folder"}/>}
        action={view==="vault" && available && <ActionLink href="/dashboard?section=profile#company-evidence">{t("Voir dans le profil entreprise","عرض الوثائق في ملف الشركة")}</ActionLink>}>
          {view==="vault" && <p>{t("Retrouvez vos justificatifs et leurs dates de validité.","اعثر على وثائقك الداعمة وتواريخ صلاحيتها.")}</p>}
          {view==="suppliers" && <p>{t("Gérez les contacts de votre entreprise pour vos demandes de devis.","أدر جهات اتصال شركتك لطلبات عروض الأسعار.")}</p>}
          {view==="alerts" && <p>{t("Suivez les échéances de dépôt et la validité de vos justificatifs.","تابع آجال الإيداع وصلاحية وثائقك الداعمة.")}</p>}
      </PageHeader>}
      {error&&<p id="preparation-error" className={panel+" text-red-800"} role="alert">{error}</p>}
      {notice&&<p className="text-sm text-greenbrand" role="status">{notice}</p>}
      {available===false&&<p className={panel}>{t("Assistant indisponible pour cette session.","المساعد غير متاح في هذه الجلسة.")}</p>}
      {available && view!=="room" && loadedView?.view===view && loadedView.failed &&
        <StateMessage state="error" title={t("Cette rubrique est indisponible.","هذه الخانة غير متاحة.")}>
          <button type="button" className={linkClass} onClick={()=>setViewAttempt(count=>count+1)}>{t("Réessayer","إعادة المحاولة")}</button>
        </StateMessage>}
      {available&&view==="vault"&&loadedView?.view===view&&!loadedView.failed&&<>
        <VaultView data={vault} t={t} lang={lang} ai={documentAi} run={run} busy={busy}
          requestedType={requestedType && vault.types.some(type=>type.code===requestedType) ? requestedType : undefined}/>
      </>}
      {available&&view==="suppliers"&&loadedView?.view===view&&!loadedView.failed&&<SuppliersView suppliers={suppliers} t={t} run={run} busy={busy} lang={lang}/>}
      {available&&view==="alerts"&&loadedView?.view===view&&!loadedView.failed&&<AlertsView list={notifications} prefs={prefs} t={t} run={run} busy={busy}/>}
      {available&&view==="room"&&!reference&&<section className={panel}>
        <h2 className="font-bold">{t("Choisissez le marché à préparer", "اختر الصفقة المراد تحضيرها")}</h2>
        <Link className={actionClass} href="/offres">{t("Voir les offres", "عرض الفرص")}</Link>
      </section>}
      {available&&view==="room"&&reference&&!offer&&offerFailed&&<section className={panel}>
        <Link className={linkClass} href="/offres">{t("Retour aux offres","العودة إلى العروض")}</Link>
      </section>}
      {available&&view==="room"&&offer&&!activeRoom&&<section className={flow.start}>
        <div>
          <h2>{lookupFailed ? t("Dossier temporairement inaccessible","الملف غير متاح مؤقتًا")
            : checking ? t("Recherche de votre dossier…","جارٍ البحث عن ملفك…")
            : !roomKey ? t("Choisissez le lot à préparer","اختر الحصة التي تريد تحضيرها")
            : t("Dossier à créer","ملف جديد")}</h2>
          {!checking&&<p>{lookupFailed ? t("Réessayez pour reprendre la préparation enregistrée.","أعد المحاولة لاستئناف التحضير المحفوظ.")
            : !roomKey ? t("Chaque lot a ses propres pièces, quantités et prix.","لكل حصة وثائقها وكمياتها وأسعارها.")
            : t("La préparation commence par les pièces à joindre au dépôt, avec leurs références dans le DCE.","يبدأ التحضير بالوثائق الواجب إرفاقها، مع الإحالات إلى ملف المناقصة.")}</p>}
        </div>
        {lookupFailed ? <button className={linkClass} type="button" onClick={()=>{setLookup(undefined);setLookupAttempt(value=>value+1);}}>{t("Réessayer","إعادة المحاولة")}</button>
          : !checking&&roomKey&&<button className={actionClass} type="button" disabled={busy} onClick={openRoom}>
            {busy ? t("Ouverture du dossier…","جارٍ فتح الملف…") : t("Démarrer la préparation","ابدأ التحضير")}
          </button>}
      </section>}
      {available&&view==="room"&&activeRoom&&<>
        <div className={flow.workArea}>
        <nav className={flow.stepNav} aria-label={t("Étapes de préparation","مراحل التحضير")}>
          {workspaceSteps.map(([key,fr,ar])=><button type="button" key={key} aria-current={step===key?"step":undefined} aria-label={t(fr,ar)} onClick={()=>onStep(key)}>
            <span><strong>{t(fr,ar)}</strong><small>{stepStatus[key]}</small></span>
          </button>)}
        </nav>
        <div className={flow.stepPanel} ref={stepPanel} tabIndex={-1}>
        {step==="overview"&&<>
          <section className={flow.overview} aria-labelledby="prep-overview">
            <div className={flow.overviewHeader}>
              <div><p>{t("Votre dossier de réponse","ملف عرضك")}</p><h2 id="prep-overview">{t("Vue d’ensemble","نظرة عامة")}</h2></div>
              <span className={flow.tag} data-tone={ready?"ready":"attention"}>{ready?t("Prêt pour la vérification finale","جاهز للمراجعة النهائية"):t("Préparation en cours","التحضير جارٍ")}</span>
            </div>
            <dl className={flow.progressCards}>
              <div><dt>{t("Exigences obligatoires traitées","المتطلبات الإلزامية المعالجة")}</dt><dd>{activeRoom.progress?.total?<bdi>{activeRoom.progress.completed} / {activeRoom.progress.total}</bdi>:dash}</dd></div>
              <div><dt>{t("Exigences obligatoires restantes","المتطلبات الإلزامية المتبقية")}</dt><dd>{activeRoom.progress?.total?activeRoom.progress.total-activeRoom.progress.completed:dash}</dd></div>
              <div><dt>{t("Points bloquants","النقاط المانعة")}</dt><dd>{blockers.length}</dd></div>
            </dl>
            {!activeRoom.progress?.total&&<p className={flow.hint}>{t("La couverture des exigences obligatoires doit encore être établie.","لم يتأكد نطاق المتطلبات الإلزامية بعد.")}</p>}
            <div className={flow.nextPriority}>
              <div><span>{t("Prochaine action","الخطوة التالية")}</span><strong>{nextTask}</strong></div>
              <button className={actionClass} type="button" onClick={()=>onStep(nextStep,deadlineBlocker??documentBlocker??technicalBlocker??priceBlocker)}>{t("Ouvrir l’étape","افتح المرحلة")}</button>
            </div>
          </section>
          {!!blockers.length&&<section className={panel}>
            <h3 className={flow.sectionTitle}>{t("Points à traiter en priorité","أولويات المعالجة")}</h3>
            <ul className={flow.blockerList}>{blockers.slice(0,3).map((issue,index)=><li key={issue.code+index}>
              <button className={flow.issueLink} type="button" onClick={()=>onStep(issueStep(issue),issue)}>{issueLabel(issue,t)}</button>
            </li>)}</ul>
            {blockers.length>3&&<button className={linkClass} type="button" onClick={()=>onStep("review")}>{t("Voir tous les points","اعرض جميع النقاط")}</button>}
          </section>}
        </>}
        {step==="papers"&&<>
          <div className={flow.subNav} role="group" aria-label={t("Documents de l’offre","وثائق العرض")}>
            {tasks.map(([key,fr,ar])=><button type="button" key={key} aria-pressed={pieceMode===key} onClick={()=>{setUploadType(undefined);setPieceMode(key);}}>{t(fr,ar)}</button>)}
          </div>
          {pieceMode==="checklist"&&<Checklist data={activeRoom} vault={vault} t={t} lang={lang} run={run} busy={busy} onPricing={()=>onStep("price")}
            selected={selectedRequirement} onSelect={setSelectedRequirement}
            onUpload={type=>{setUploadType(type);setPieceMode("vault");stepPanel.current?.focus();}}/>}
          {pieceMode==="models"&&<Drafts data={activeRoom} t={t} lang={lang} ai={documentAi} run={run} busy={busy} area="administrative"/>}
          {pieceMode==="vault"&&<VaultView data={vault} t={t} lang={lang} ai={documentAi} run={run} busy={busy} requestedType={uploadType} embedded/>}
          <div className={flow.nextActions}>
            {activeRoom.workspace_enabled&&<button type="button" className={linkClass} disabled={busy} onClick={()=>run(()=>preparation(`${roomUri}/requirements/sync`,"POST"))}>{t("Actualiser les exigences du DCE","حدّث متطلبات الملف الرسمي")}</button>}
            <button type="button" className={actionClass} onClick={()=>onStep("technical")}>{t("Passer à la proposition technique","انتقل إلى العرض التقني")}</button>
          </div>
        </>}
        {step==="technical"&&<>
          <ProposalEditor key={activeRoom.room.id} data={activeRoom} t={t} lang={lang} ai={documentAi} run={run} busy={busy} section={proposalSection}
            onDirty={setProposalDirty} onSection={key=>{if(key!==proposalSection&&discardProposal()){setProposalSection(key);setProposalDirty(false);}}}/>
          <details className={flow.disclosure} open={!!selectedRequirement || undefined}>
            <summary>{t("Justificatifs et pièces techniques","الإثباتات والوثائق التقنية")}</summary>
            <Checklist area="technical" data={activeRoom} vault={vault} t={t} lang={lang} run={run} busy={busy} onPricing={()=>onStep("price")}
              selected={selectedRequirement} onSelect={setSelectedRequirement}
              onUpload={type=>{if(!discardProposal())return;setProposalDirty(false);setUploadType(type);setStep("papers");setPieceMode("vault");}}/>
          </details>
          {(!activeRoom.workspace_enabled || activeRoom.drafts.some(draft=>draft.document_kind==="technical_memo"))&&<details className={flow.disclosure}><summary>{t("Notes techniques Word","مذكرات تقنية بصيغة Word")}</summary>
            <Drafts data={activeRoom} t={t} lang={lang} ai={documentAi} run={run} busy={busy} area="technical"/>
          </details>}
        </>}
        {step==="price"&&<>
          <section className={panel}><div className={flow.stepHeading}><div><h2>{t("Compléter votre bordereau","أكمل جدول الأثمان")}</h2>
            <p>{t("Pour chaque article, indiquez la quantité, le prix unitaire hors taxe et la TVA applicable.", "لكل بند، أدخل الكمية وسعر الوحدة دون الضريبة ونسبة الضريبة المطبقة.")}</p></div></div></section>
          <Pricing data={activeRoom} vault={vault} t={t} run={run} busy={busy}/>
          <details className={flow.disclosure} open={requestedSection==="devis" ? true : undefined}>
            <summary>{t("Outils de prix · devis fournisseurs","أدوات التسعير · عروض المورّدين")}</summary>
            <Rfqs data={activeRoom} suppliers={suppliers} vault={vault} t={t} lang={lang} run={run} busy={busy} mail={mail} discovery={discovery} requestedRfq={requestedRfq}
              onSupplierAdded={async()=>setSuppliers(await preparation<Supplier[]>("/suppliers"))}/>
          </details>
          <div className={flow.nextActions}>
            <button type="button" className={linkClass} onClick={()=>onStep("technical")}>{t("Retour à la proposition technique","العودة إلى العرض التقني")}</button>
            <button type="button" className={actionClass} onClick={()=>onStep("review")}>{t("Vérifier le dossier","مراجعة الملف")}</button>
          </div>
        </>}
        {step==="review"&&<section className={panel}>
          <div className={flow.stepHeading}><div><h2>{t("Vérifier avant l’export","راجع الملف قبل التصدير")}</h2>
            <p>{t("Traitez les points bloquants, puis exportez le ZIP à relire et signer.", "عالج النقاط المانعة، ثم صدّر الملف لمراجعته وتوقيعه.")}</p></div></div>
          <p className={flow.hint} role="status">{blockers.length?t(`${blockers.length} point(s) bloquent l’export.`,`${blockers.length} من النقاط تمنع التصدير.`)
            : ready?t("Prêt pour la vérification finale","جاهز للمراجعة النهائية"):t("Contrôles disponibles satisfaits · en attente de votre approbation","الفحوص المتاحة مكتملة · في انتظار اعتمادك")}</p>
          {([
            ["papers","Dossier administratif","الملف الإداري"],
            ["technical","Proposition technique","العرض التقني"],
            ["price","Validation financière","التحقق المالي"],
            ["evidence","Justificatifs","الوثائق الداعمة"],
            ["review","Échéances et autres contrôles","المواعيد والفحوص الأخرى"],
          ] as const).map(([key,fr,ar])=>{
            const issues=blockers.filter(issue=>{
              const area=["reference_evidence","technical_sheet","piece","authority","guarantee"].includes(issue.code)?"evidence":issueStep(issue);
              return area===key;
            });
            return <details key={key} className={flow.disclosure} open={issues.length>0 || undefined}>
              <summary>{t(fr,ar)} · {issues.length?t(`${issues.length} à traiter`,`${issues.length} للمعالجة`):t("Aucun point bloquant relevé","لم تُرصد نقاط مانعة")}</summary>
              {issues.length>0&&<ul className={flow.blockerList}>{issues.map((issue,index)=><li key={issue.code+index}>
                {issueStep(issue)==="review"?<p dir="auto">{issueLabel(issue,t)}</p>:<button className={flow.issueLink} type="button" onClick={()=>onStep(issueStep(issue),issue)}>{issueLabel(issue,t)}</button>}
                <div><Cite reference={reference} source={issue.source}/></div>
              </li>)}</ul>}
            </details>;
          })}
          {warnings.map((issue,index)=><p key={issue.code+index} dir="auto" className={flow.hint}>{issueLabel(issue,t)}</p>)}
          <details className={flow.disclosure}>
            <summary>{t("Renseigner la date d’ouverture publiée","إدخال تاريخ فتح الأظرفة المنشور")}
              {activeRoom.room.opening_date&&<bdi dir="ltr"> · {activeRoom.room.opening_date}</bdi>}</summary>
            <Cite reference={activeRoom.room.reference} source={activeRoom.room.opening_source}/>
            <Form submit={busy} submitText={t("Confirmer la date citée","تأكيد التاريخ الموثّق")} onSubmit={form=>run(()=>preparation(`${roomUri}/opening`,"PUT",{
              opening_date:flat(form,"opening"),filename:flat(form,"filename"),page:optional(form,"page")===null?null:Number(flat(form,"page")),article:optional(form,"article"),
            }))}>
              <Field name="opening" type="date" label={t("Date d’ouverture","تاريخ الفتح")} value={activeRoom.room.opening_date} required/>
              <Field name="filename" label={t("Nom de la pièce citée","اسم الوثيقة المصدر")} value={activeRoom.room.opening_source?.filename} required/>
              <Field name="page" type="number" label={t("Page","الصفحة")} value={activeRoom.room.opening_source?.pages?String(activeRoom.room.opening_source.pages):null}/>
              <Field name="article" label={t("Article","المادة")} value={activeRoom.room.opening_source?.article}/>
            </Form>
          </details>
          <div className={flow.nextActions}>
            {ready ? <button type="button" className={actionClass} disabled={busy} onClick={()=>run(()=>preparationDownload(`${roomUri}/export`,"dossier-a-verifier.zip",true))}>
              {t("Télécharger le ZIP","تنزيل ملف ZIP")}
            </button> : <button type="button" className={actionClass} disabled={busy||blockers.length>0} onClick={()=>{
              if(window.confirm(t("Approuver la préparation du dossier ?","اعتماد جاهزية الملف؟")))run(()=>preparation(`${roomUri}/approve`,"POST"));
            }}>{t("Approuver la préparation","اعتماد التحضير")}</button>}
          </div>
          <p className={flow.hint}>{t("Le ZIP contient les pièces et le chiffrage. La signature et le dépôt sont effectués par votre entreprise.", "يضم ZIP الوثائق والتسعير. تتولى الشركة توقيع العرض وإيداعه.")}</p>
        </section>}
        {step==="submission" && offer && <SubmissionTracking key={activeRoom.room.id} room={activeRoom.room.id}
          offer={{...offer,best_lot:activeRoom.room.lot || offer.best_lot}} actions={offerActions} lang={lang} receipts={vault.documents} ready={ready}/>}
        </div>
        </div>
      </>}
    </div>}
  </CompanyPage>;
}
