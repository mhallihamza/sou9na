"use client";

import { useEffect, useState } from "react";
import { ActionLink, Badge, Button, Card, Input, Select, StateMessage } from "@/components/cap-ui";
import SubmissionPlan, { hasSubmissionPlan } from "@/components/submission-plan";
import { preparation, preparationDownload } from "@/lib/preparation";
import { formatDate, opportunityHref } from "@/lib/tender-presentation";
import type { Lang, Opportunity, OpportunityAction } from "@/lib/types";

const statusLabels = {
  preparing: ["En préparation", "قيد التحضير"],
  submitted: ["Déposé", "تم الإيداع"],
  under_evaluation: ["En cours d’évaluation", "قيد التقييم"],
  awarded: ["Attribué", "تم الفوز"],
  not_awarded: ["Non attribué à l’entreprise", "لم تفز الشركة"],
  cancelled: ["Annulé", "ملغى"],
  archived: ["Archivé", "مؤرشف"],
} as const;
export type SubmissionStatus = keyof typeof statusLabels;
export function submissionStatusLabel(status:SubmissionStatus, lang:Lang) {
  return statusLabels[status][lang==="ar"?1:0];
}
type Event = { revision:number; status:SubmissionStatus; submitted_on?:string; external_reference?:string;
  note?:string; evidence_version_id?:string; evidence_filename?:string; created_at:string };
type Tracking = {available:boolean; history:Event[]};
type Receipt = {version_id:string; title:string; document_type:string; scan_status:string};

export default function SubmissionTracking({ room, offer, actions, lang, receipts, ready }: {
  room:string; offer:Opportunity; actions:OpportunityAction[]; lang:Lang; receipts:Receipt[]; ready:boolean;
}) {
  const tr=(fr:string,ar:string)=>lang==="ar"?ar:fr;
  const uri="/rooms/"+room+"/submission";
  const [data,setData]=useState<Tracking>();
  const [failure,setFailure]=useState("");
  const [notice,setNotice]=useState("");
  const [attempt,setAttempt]=useState(0);
  const [busy,setBusy]=useState(false);
  const latest=data?.history[0];
  useEffect(()=>{
    let active=true;
    void preparation<Tracking>(uri).then(result=>{if(active)setData(result);})
      .catch(()=>{if(active)setFailure("load");});
    return()=>{active=false;};
  },[uri,attempt]);
  const position=latest?.status ?? "preparing";
  return <div className="space-y-4">
    <Card title={tr("Suivre le dépôt","تتبّع الإيداع")}
      action={<Badge tone={ready||position==="submitted"||position==="awarded"?"success":"neutral"}>
        {!latest&&ready?tr("Prêt pour la vérification finale","جاهز للمراجعة النهائية"):submissionStatusLabel(position,lang)}
      </Badge>}>
      <p className="text-sm text-muted">{tr("Déposez l’offre sur le portail officiel, puis consignez ici la date, le reçu et le résultat de la consultation.",
        "أودع العرض على البوابة الرسمية، ثم سجّل هنا التاريخ والوصل ونتيجة المناقصة.")}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <ActionLink href={opportunityHref(offer.id)+"#depot"}>{tr("Voir le plan officiel","عرض خطة الإيداع")}</ActionLink>
        {offer.url && /^https?:\/\//i.test(offer.url) && <a className="review-secondary" href={offer.url} rel="noreferrer" target="_blank">{tr("Consulter l’avis sur le portail","عرض الإعلان على البوابة")}</a>}
      </div>
    </Card>
    {hasSubmissionPlan(offer,actions) && <details className="rounded-xl border border-line bg-white p-3">
      <summary className="cursor-pointer font-semibold">{tr("Pièces et étapes avant dépôt","الوثائق ومراحل ما قبل الإيداع")}</summary>
      <SubmissionPlan offer={offer} actions={actions} lang={lang} fixedLot={offer.best_lot ?? undefined}/>
    </details>}
    {!data && !failure && <StateMessage state="loading" title={tr("Chargement du suivi…","جارٍ تحميل التتبّع…")}/>}
    {failure && <StateMessage state="error" title={tr("Le suivi n’a pas pu être chargé ou enregistré.","تعذّر تحميل التتبّع أو حفظه.")}>
      <Button onClick={()=>{setFailure("");setData(undefined);setAttempt(n=>n+1);}}>{tr("Recharger le suivi","أعد تحميل التتبّع")}</Button>
    </StateMessage>}
    {notice&&<p className="text-sm text-greenbrand" role="status">{notice}</p>}
    {data && !data.available && <StateMessage title={tr("Le suivi du dépôt reste à activer.","ميزة تتبّع الإيداع تنتظر التفعيل.")}/>}
    {data?.available && <>
      <Card title={tr("Mettre à jour le suivi","تحديث التتبّع")}>
        <form key={latest?.revision??0} className="grid gap-3 sm:grid-cols-2" onSubmit={event=>{
          event.preventDefault();
          const form=new FormData(event.currentTarget);
          const value=(key:string)=>String(form.get(key)||"").trim()||null;
          setBusy(true);setNotice("");setFailure("");
          void preparation<Tracking>(uri,"POST",{revision:latest?.revision??0,status:value("status"),submitted_on:value("date"),
            external_reference:value("reference"),evidence_version_id:value("receipt"),note:value("note")})
            .then(result=>{setData(result);setNotice(tr("Suivi enregistré.","تم حفظ التتبّع."));})
            .catch(()=>setFailure("save")).finally(()=>setBusy(false));
        }}>
          <label className="text-sm font-semibold">{tr("État déclaré","الحالة المصرّح بها")}
            <Select name="status" defaultValue={position}>{Object.keys(statusLabels).map(status=><option value={status} key={status}>
              {submissionStatusLabel(status as SubmissionStatus,lang)}</option>)}</Select></label>
          <label className="text-sm font-semibold">{tr("Date de dépôt déclarée","تاريخ الإيداع المصرّح به")}
            <Input type="date" name="date" defaultValue={latest?.submitted_on ?? ""}/></label>
          <label className="text-sm font-semibold">{tr("Référence du dépôt","مرجع الإيداع")}
            <Input name="reference" maxLength={160} defaultValue={latest?.external_reference ?? ""}/></label>
          <label className="text-sm font-semibold">{tr("Reçu dans le coffre-fort","وصل الإيداع في الخزنة")}
            <Select name="receipt" defaultValue={latest?.evidence_version_id ?? ""}>
              <option value="">{tr("Aucun reçu associé","لا يوجد وصل مرتبط")}</option>
              {latest?.evidence_version_id && !receipts.some(doc=>doc.version_id===latest.evidence_version_id) &&
                <option value={latest.evidence_version_id}>{latest.evidence_filename}</option>}
              {receipts.filter(doc=>doc.document_type==="submission_receipt"&&doc.scan_status==="clean").map(doc=><option key={doc.version_id} value={doc.version_id}>{doc.title}</option>)}
            </Select></label>
          <label className="text-sm font-semibold sm:col-span-2">{tr("Note interne","ملاحظة داخلية")}
            <Input name="note" maxLength={800} defaultValue={latest?.note ?? ""}/></label>
          <div className="flex flex-wrap gap-2 sm:col-span-2">
            <Button type="submit" tone="primary" disabled={busy}>{tr("Enregistrer l’état déclaré","احفظ الحالة المصرّح بها")}</Button>
            <ActionLink href="/preparation?view=vault&type=submission_receipt">{tr("Ajouter un reçu au coffre","أضف وصلاً إلى الخزنة")}</ActionLink>
          </div>
        </form>
      </Card>
      <Card title={tr("Historique du dossier","سجل الملف")}>
        {!data.history.length ? <StateMessage title={tr("Aucun événement enregistré","لا توجد أحداث مسجّلة")}/> :
          <ol className="divide-y divide-line">{data.history.map(item=><li key={item.revision} className="py-3 space-y-1">
            <div className="flex flex-wrap justify-between gap-2"><strong>{submissionStatusLabel(item.status,lang)}</strong>
              <bdi className="text-sm text-muted">{formatDate(item.created_at.slice(0,10),lang)}</bdi></div>
            {item.submitted_on && <p className="text-sm">{tr("Date déclarée","التاريخ المصرّح به")} · <bdi>{formatDate(item.submitted_on,lang)}</bdi></p>}
            {item.external_reference&&<p className="text-sm"><bdi>{item.external_reference}</bdi></p>}
            {item.note&&<p className="text-sm" dir="auto">{item.note}</p>}
            {item.evidence_version_id&&<Button disabled={busy} onClick={()=>{
              setBusy(true);
              void preparationDownload("/vault/versions/"+item.evidence_version_id+"/download",item.evidence_filename||"recu.pdf")
                .catch(()=>setFailure("download")).finally(()=>setBusy(false));
            }}>{tr("Télécharger le reçu","نزّل الوصل")}</Button>}
          </li>)}</ol>}
      </Card>
    </>}
  </div>;
}
