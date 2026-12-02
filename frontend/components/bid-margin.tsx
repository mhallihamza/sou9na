"use client";

import { useState } from "react";
import { formatMoney } from "@/lib/tender-presentation";
import type { Lang, Opportunity } from "@/lib/types";

type Inputs = { price: string; cost: string; target: string };
const empty: Inputs = {price:"",cost:"",target:""};

function decimal(raw: string) {
  const value = raw.trim().replace(/[ \u00a0\u202f]/g,"").replace(/[٠-٩]/g,c=>String(c.charCodeAt(0)-1632)).replace(/[٫,]/,".");
  return /^\d+(?:\.\d{1,2})?$/.test(value) && Number.isSafeInteger(Math.round(Number(value)*100)) ? Number(value) : null;
}

export default function BidMargin({offer,lang,onNote}: {offer:Opportunity;lang:Lang;onNote:(line:string)=>void}) {
  const ar=lang==="ar";
  const [lot,setLot]=useState(String(offer.best_lot ?? offer.lots?.[0]?.number ?? ""));
  const [scenarios,setScenarios]=useState<Record<string,Inputs>>({});
  const fields=scenarios[lot] ?? empty;
  const price=decimal(fields.price),cost=decimal(fields.cost),target=decimal(fields.target);
  const valid=price!=null && price>0 && cost!=null;
  const goalValid=target!=null && target<100;
  const profit=valid ? price-cost : null;
  const rate=profit!=null && price ? 100*profit/price : null;
  const percent=(value:number)=>new Intl.NumberFormat(ar?"ar-MA":"fr-MA",{maximumFractionDigits:2}).format(value)+" %";
  const minimum=goalValid && cost!=null ? Math.ceil((Math.round(cost*100)*10000)/(10000-Math.round(target*100)))/100 : null;
  const scope=offer.multi_lot && lot ? (ar?"الحصة ":"Lot ")+lot+" · " : "";
  const malformed=(fields.price.trim()!=="" && (price==null || price<=0)) || (fields.cost.trim()!=="" && cost==null) || (fields.target.trim()!=="" && !goalValid);
  const result=valid && !malformed && profit!=null && rate!=null;
  function change(key:keyof Inputs,value:string) {setScenarios(prev=>({...prev,[lot]:{...(prev[lot] ?? empty),[key]:value}}));}
  return <details className="margin-tool"><summary>{ar?"محاكاة هامش العرض":"Simuler la marge de l’offre"}</summary>
    <p>{ar?"أدخل سعر البيع وتكلفتك الكاملة دون الضريبة، بما فيها التوريد والتنفيذ والنقل.":"Saisissez votre prix de vente et votre coût complet hors taxes, achats, exécution et livraison compris."}</p>
    {offer.multi_lot && !!offer.lots?.length && <label>{ar?"الحصة":"Lot"} <select value={lot} onChange={e=>setLot(e.target.value)}>{offer.lots.map(l=><option key={l.number} value={String(l.number)}>{ar?"الحصة ":"Lot "}{l.number} · {l.title}</option>)}</select></label>}
    <div className="margin-inputs">{([["price",ar?"سعر العرض دون الضريبة (درهم)":"Prix proposé HT (MAD)"],["cost",ar?"التكلفة الكاملة دون الضريبة (درهم)":"Coût complet HT (MAD)"],["target",ar?"الهامش المستهدف (%) · اختياري":"Marge cible (%) · facultatif"]] as const).map(([key,label])=>
      <label key={key}>{label}<input inputMode="decimal" value={fields[key]} onChange={e=>change(key,e.target.value)} /></label>)}</div>
    {malformed && <p role="alert">{ar?"تحقق من الأرقام. يجب أن يكون السعر موجبًا والهامش المستهدف أقل من 100٪.":"Vérifiez les valeurs. Le prix doit être positif et la marge cible inférieure à 100 %."}</p>}
    {result && <div className="margin-result" aria-live="polite"><strong>{ar?"هامش العرض":"Marge sur le prix proposé"} · {formatMoney(profit,lang)} ({percent(rate)})</strong>
      {minimum!=null && <span>{ar?"أدنى سعر لتحقيق الهامش":"Prix HT minimum pour la cible"} · {formatMoney(minimum,lang)}</span>}
      <button type="button" className="evidence-anchor" onClick={()=>onNote(scope+(ar?"محاكاة دون الضريبة":"Simulation HT")+" · "+(ar?"السعر ":"prix ")+formatMoney(price,lang)+" · "+(ar?"التكلفة ":"coût ")+formatMoney(cost,lang)+" · "+(ar?"الهامش ":"marge ")+formatMoney(profit,lang)+" ("+percent(rate)+")"+(minimum!=null?" · "+(ar?"السعر الأدنى ":"prix plancher ")+formatMoney(minimum,lang):""))}>{ar?"إضافة إلى ملاحظة الفريق":"Ajouter à la note de l’équipe"}</button>
    </div>}
  </details>;
}
