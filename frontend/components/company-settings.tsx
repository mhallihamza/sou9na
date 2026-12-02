"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { clearAuth } from "@/app/lib";
import { DashboardIcon } from "@/app/dashboard/dashboard-icon";
import { ActionLink, Button, Card, Input, PageHeader, StateMessage } from "@/components/cap-ui";
import { api } from "@/lib/api";
import type { CompanyProfile, Lang } from "@/lib/types";
import styles from "./company-settings.module.css";

type Translate = (fr:string, ar:string)=>string;
const settings = "/dashboard?section=settings";

function useAccount() {
  const [profile,setProfile] = useState<CompanyProfile>();
  const [failed,setFailed] = useState(false);
  const [attempt,setAttempt] = useState(0);
  useEffect(()=>{
    let active = true;
    api.profile().then(value=>{ if(active) setProfile(value); }).catch(()=>{ if(active) setFailed(true); });
    return ()=>{ active=false; };
  },[attempt]);
  const retry = ()=>{setFailed(false);setAttempt(value=>value+1);};
  return {profile,setProfile,failed,retry};
}

export function WorkspaceMetrics({items}:{items:{label:string;value:number}[]}) {
  return <div className={styles.metrics}>{items.map(({label,value})=><div className={styles.metric} key={label}><strong>{value}</strong><span>{label}</span></div>)}</div>;
}

function AccountLoading({failed,retry,t}:{failed:boolean;retry:()=>void;t:Translate}) {
  return failed ? <StateMessage state="error" title={t("Impossible de charger les coordonnées", "تعذّر تحميل بيانات الاتصال")}>
    <Button onClick={retry}>{t("Réessayer", "إعادة المحاولة")}</Button>
  </StateMessage> : <StateMessage state="loading" title={t("Chargement des coordonnées…", "جارٍ تحميل بيانات الاتصال…")}/>;
}

export function DigestDelivery({lang}:{lang:Lang}) {
  const t:Translate = (fr,ar)=>lang==="ar"?ar:fr;
  const account = useAccount();
  return <Card title={t("Canaux de réception", "قنوات الاستلام")} icon={<DashboardIcon name="bell"/>}>
    {account.profile ? <DeliveryForm profile={account.profile} t={t}/> : <AccountLoading {...account} t={t}/>}
  </Card>;
}

function DeliveryForm({profile,t}:{profile:CompanyProfile;t:Translate}) {
  const [saved,setSaved] = useState({channel_email:!!profile.channel_email && !!profile.email,channel_whatsapp:!!profile.channel_whatsapp && !!profile.phone});
  const [channels,setChannels] = useState(saved);
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState("");
  const [error,setError] = useState(false);
  const dirty=channels.channel_email!==saved.channel_email || channels.channel_whatsapp!==saved.channel_whatsapp;
  async function save(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setMessage(""); setError(false);
    try {
      setSaved(await api.updateDigestChannels(channels));
      setMessage(t("Préférences enregistrées.", "تم حفظ التفضيلات."));
    } catch (err) { setError(true); setMessage((err as Error).message); }
    finally { setBusy(false); }
  }
  return <form onSubmit={save}>
    <p className="text-sm text-muted">{t("La synthèse reste disponible ici. Ajoutez les canaux où vous souhaitez la recevoir.", "يبقى الملخص متاحًا هنا. اختر القنوات التي تريد استلامه عبرها.")}</p>
    {([
      ["channel_email","E-mail","البريد الإلكتروني",profile.email],
      ["channel_whatsapp","WhatsApp","WhatsApp",profile.phone],
    ] as const).map(([key,fr,ar,value])=><label key={key} className={styles.channel}>
      <span className={styles.channelText}><strong>{t(fr,ar)}</strong><bdi className="text-sm text-muted">{value || t("Coordonnée manquante", "بيانات الاتصال غير مدخلة")}</bdi></span>
      <input type="checkbox" checked={channels[key]} disabled={!value || busy} onChange={event=>setChannels({...channels,[key]:event.target.checked})}/>
    </label>)}
    <div className={`${styles.inlineActions} mt-4`}>
      <Button tone="primary" type="submit" disabled={!dirty || busy}>{busy?t("Enregistrement…", "جارٍ الحفظ…"):t("Enregistrer les canaux", "احفظ القنوات")}</Button>
      <Link className="text-sm font-semibold underline" href={settings}>{t("Modifier mes coordonnées", "عدّل بيانات الاتصال")}</Link>
    </div>
    {message && <p className={error?"mt-2 text-sm text-red-800":"mt-2 text-sm text-muted"} role={error?"alert":"status"}>{message}</p>}
  </form>;
}

export default function CompanySettings({lang}:{lang:Lang}) {
  const t:Translate = (fr,ar)=>lang==="ar"?ar:fr;
  const account=useAccount();
  return <section className={styles.stack}>
    <PageHeader title={t("Paramètres du compte", "إعدادات الحساب")} icon={<DashboardIcon name="building"/>}>
      <p>{t("Gérez vos identifiants de connexion et vos coordonnées de réception.", "أدر بيانات الدخول وبيانات الاتصال لاستلام الملخصات.")}</p>
    </PageHeader>
    {account.profile?<AccountForms profile={account.profile} reload={async()=>account.setProfile(await api.profile())} lang={lang} t={t}/>:<AccountLoading {...account} t={t}/>}
  </section>;
}

function AccountForms({profile,reload,lang,t}:{profile:CompanyProfile;reload:()=>Promise<void>;lang:Lang;t:Translate}) {
  const [pending,setPending]=useState("");
  const [busy,setBusy]=useState("");
  const [feedback,setFeedback]=useState<{area:string;text:string;error:boolean}>();
  const currentPassword=<label className={styles.field}>{t("Mot de passe actuel", "كلمة المرور الحالية")}<Input name="current" type="password" autoComplete="current-password" required maxLength={256}/></label>;
  const signIn=()=>{clearAuth();window.location.assign("/login?account_updated=1");};
  async function submit(event:FormEvent<HTMLFormElement>,area:string,action:(form:FormData)=>Promise<void>) {
    event.preventDefault();
    const form=event.currentTarget;
    setBusy(area);setFeedback(undefined);
    try {await action(new FormData(form));form.reset();}
    catch(err){setFeedback({area,text:(err as Error).message,error:true});}
    finally{setBusy("");}
  }
  const value=(form:FormData,key:string)=>String(form.get(key)??"");
  const status=(area:string)=>feedback?.area===area?<p className={feedback.error?"text-sm text-red-800":"text-sm text-muted"} role={feedback.error?"alert":"status"}>{feedback.text}</p>:null;
  return <div className={styles.layout}>
    <div className={styles.stack}>
      <Card title={t("Adresse de connexion", "البريد الإلكتروني للدخول")}>
        <p className="text-sm text-muted">{t("Adresse actuelle", "العنوان الحالي")} · <bdi>{profile.email || "—"}</bdi></p>
        <form className={styles.form} onSubmit={event=>void submit(event,"email",async form=>{
          const result=await api.requestAccountEmail({email:value(form,"email"),current_password:value(form,"current"),language:lang});
          setPending(result.email);setFeedback({area:"email",text:t("Code envoyé. Il expire dans 10 minutes.", "أُرسل الرمز. صلاحيته عشر دقائق."),error:false});
        })}>
          <label className={styles.field}>{t("Nouvelle adresse e-mail", "البريد الإلكتروني الجديد")}<Input name="email" type="email" dir="ltr" autoComplete="email" required maxLength={254}/></label>
          {currentPassword}
          <div><Button type="submit" disabled={!!busy}>{t("Envoyer un code de confirmation", "أرسل رمز التأكيد")}</Button></div>
        </form>
        {pending && <form className={styles.form} key={pending} onSubmit={event=>void submit(event,"email",async form=>{await api.confirmAccountEmail(value(form,"code"));signIn();})}>
          <p className="text-sm text-muted">{t("Destination du code", "عنوان استلام الرمز")} · <bdi>{pending}</bdi></p>
          <label className={styles.field}>{t("Code à 6 chiffres", "الرمز المكوّن من ستة أرقام")}<Input name="code" dir="ltr" inputMode="numeric" pattern="[0-9]{6}" maxLength={6} autoComplete="one-time-code" required/></label>
          <div><Button type="submit" disabled={!!busy}>{t("Confirmer la nouvelle adresse", "أكّد العنوان الجديد")}</Button></div>
        </form>}
        <div className="mt-3">{status("email")}</div>
      </Card>
      <Card title={t("Numéro de téléphone", "رقم الهاتف")}>
        <p className="text-sm text-muted">{t("Après un changement de numéro, réactivez WhatsApp dans vos canaux de réception.", "بعد تغيير الرقم، فعّل واتساب مجددًا من قنوات الاستلام.")}</p>
        <form key={profile.phone} className={styles.form} onSubmit={event=>void submit(event,"phone",async form=>{
          await api.accountCredentials({phone:value(form,"phone"),current_password:value(form,"current")});
          await reload();setFeedback({area:"phone",text:t("Numéro enregistré.", "تم حفظ الرقم."),error:false});
        })}>
          <label className={styles.field}>{t("Téléphone avec indicatif", "الهاتف مع رمز البلد")}<Input name="phone" type="tel" dir="ltr" defaultValue={profile.phone??""} autoComplete="tel" placeholder="+212 6…" maxLength={40}/></label>
          {currentPassword}
          <div><Button type="submit" disabled={!!busy}>{t("Enregistrer le numéro", "احفظ الرقم")}</Button></div>
          {status("phone")}
        </form>
      </Card>
    </div>
    <div className={styles.stack}>
      <Card title={t("Sécurité du compte", "أمان الحساب")} icon={<DashboardIcon name="shield"/>}>
        <p className="text-sm text-muted">{t("Les sessions précédentes seront fermées après un changement de mot de passe ou d’adresse de connexion.", "تُغلق الجلسات السابقة بعد تغيير كلمة المرور أو عنوان الدخول.")}</p>
        <form className={styles.form} onSubmit={event=>void submit(event,"password",async form=>{
          if(value(form,"password")!==value(form,"confirm")) throw new Error(t("Les deux mots de passe diffèrent.", "كلمتا المرور غير متطابقتين."));
          await api.accountCredentials({new_password:value(form,"password"),current_password:value(form,"current")});signIn();
        })}>
          {currentPassword}
          <label className={styles.field}>{t("Nouveau mot de passe · 12 caractères minimum", "كلمة مرور جديدة من 12 حرفًا على الأقل")}<Input name="password" type="password" autoComplete="new-password" minLength={12} maxLength={256} required/></label>
          <label className={styles.field}>{t("Confirmer le mot de passe", "أكّد كلمة المرور")}<Input name="confirm" type="password" autoComplete="new-password" minLength={12} maxLength={256} required/></label>
          <div><Button type="submit" disabled={!!busy}>{t("Changer le mot de passe", "غيّر كلمة المرور")}</Button></div>
          {status("password")}
        </form>
      </Card>
      <Card title={t("Préférences de veille", "تفضيلات المتابعة")}>
        <ActionLink href="/dashboard?section=alerts">{t("Choisir les canaux de synthèse", "اختر قنوات الملخص")}</ActionLink>
      </Card>
    </div>
  </div>;
}
