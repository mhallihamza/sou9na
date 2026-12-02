import Link from "next/link";
import type { ReactNode } from "react";
import { DashboardIcon, type DashboardIconName } from "@/app/dashboard/dashboard-icon";
import { ActionLink, Badge, Card, DataTable, Notice, PageHeader, StateMessage } from "@/components/cap-ui";
import { formatDate, formatDeadline, opportunityHref } from "@/lib/tender-presentation";
import type { Lang, Opportunity } from "@/lib/types";
import styles from "./dashboard-overview.module.css";
import { submissionStatusLabel, type SubmissionStatus } from "@/components/submission-tracking";

export type PreparationOverview = {
  room_count: number;
  document_attention_count: number;
  rooms: Array<{ reference: string; lot: number; title: string; submission_date: string | null;
    readiness: "ready" | "draft"; reviewed: number; requirements: number; blockers: number; }>;
  documents: Array<{ id: string; title: string; status: string; expiry_date: string | null }>;
  upcoming_tasks: Array<{ reference: string; lot: number; title: string; due_date: string }>;
  pending_quotes?: number;
  outcomes?: {reference:string;lot:number;status:SubmissionStatus;submitted_on?:string}[];
};

function roomHref(reference: string, lot: number) {
  return `/preparation?reference=${encodeURIComponent(reference)}&lot=${lot}`;
}

export default function DashboardOverview({ lang, company, recommendations, relevantCount, closings, closingCount, summary, summaryState }: {
  lang: Lang; company: string; recommendations: ReactNode[]; relevantCount: number;
  closings: Opportunity[]; closingCount: number; summary: PreparationOverview | null;
  summaryState: "loading" | "unavailable" | "disabled" | "ready";
}) {
  const ar = lang === "ar";
  const tr = (fr: string, arabic: string) => ar ? arabic : fr;
  const statusLabels: Record<string, string> = {
    expiring: tr("Expire bientôt", "تنتهي قريبًا"), expired: tr("Expirée", "منتهية"),
    quarantined: tr("En quarantaine", "قيد الحجر"), unknown: tr("Validité à renseigner", "الصلاحية غير معروفة"),
  };
  const rooms = summary?.rooms ?? [];
  const blocked = rooms.filter(room => room.blockers > 0);
  const nearDeadlines = [
    ...closings.map(offer => ({
      key: offer.id, date: offer.deadline, title: offer.card_title || offer.title[lang],
      reference: offer.source_ref, href: opportunityHref(offer.id), time: offer.deadline_time,
      category: tr("Dépôt", "الإيداع"),
    })),
    ...(summary?.upcoming_tasks ?? []).map((task, index) => ({
      key: `task:${index}`, date: task.due_date, title: task.title, reference: task.reference,
      href: roomHref(task.reference, task.lot), time: null, category: tr("Préparation", "التحضير"),
    })),
  ].sort((a, b) => a.date.localeCompare(b.date) || (a.time || "").localeCompare(b.time || "")).slice(0, 5);
  const dashboardLink = tr("Voir toutes les opportunités", "عرض جميع الفرص");
  const metrics: Array<[string, number | null, DashboardIconName, string, string]> = [
    [tr("Opportunités pertinentes", "الفرص المناسبة"), relevantCount, "search", "/offres", tr("Dans votre sélection ouverte", "ضمن الفرص المفتوحة")],
    [tr("Dossiers actifs", "الملفات النشطة"), summary?.room_count ?? null, "folder", "#recent-dossiers", tr("Espaces de préparation ouverts", "مساحات التحضير المفتوحة")],
    [tr("Documents à contrôler", "وثائق للمراجعة"), summary?.document_attention_count ?? null, "shield", "#important-alerts", tr("Validité ou contrôle à traiter", "صلاحية أو تحقق مطلوب")],
    [tr("Échéances sous 7 jours", "آجال خلال ٧ أيام"), closingCount, "clock", "#upcoming-deadlines", tr("Dépôts d’offres", "إيداع العروض")],
  ];
  return <div className={styles.overview}>
    <PageHeader id="dashboard-title" title={tr("Tableau de bord", "لوحة التحكم")} icon={<DashboardIcon name="grid"/>}
      action={<ActionLink tone="primary" href="/offres">{tr("Explorer les opportunités", "استكشف الفرص")}</ActionLink>}>
      <p><bdi>{company}</bdi></p>
    </PageHeader>
    <section className={styles.metrics} aria-label={tr("Indicateurs de votre entreprise", "مؤشرات شركتك")}>
      {metrics.map(([label, count, icon, href, hint]) => <Link key={label} href={href}>
        <span className={styles.metricIcon}><DashboardIcon name={icon}/></span>
        <span>{label}</span><strong>{count ?? "—"}</strong><small>{count == null ? tr("Données de préparation", "بيانات التحضير") : hint}</small>
      </Link>)}
    </section>
    <div className={styles.columns}>
      <Card id="recommended" title={tr("Opportunités recommandées", "الفرص المقترحة")}
        action={<Link className={styles.link} href="/offres">{dashboardLink}</Link>}>
        {recommendations.length ? <div className={styles.recommendations}>{recommendations}</div>
          : <StateMessage title={tr("Aucune recommandation pour le moment", "لا توجد توصيات حاليًا")}>
            {tr("Consultez les opportunités analysées ou affinez votre profil entreprise.", "اعرض الفرص المحللة أو حسّن ملف شركتك.")}
          </StateMessage>}
      </Card>
      <div className={styles.side}>
        <Card id="upcoming-deadlines" title={tr("Prochaines échéances", "الآجال القادمة")}>
          {nearDeadlines.length ? <ul className={styles.timeline}>
            {nearDeadlines.map(task => <li key={task.key}><Link href={task.href}>
              <strong dir="auto">{task.title}</strong><small><bdi>{task.reference}</bdi> · {task.category}</small>
              <time dateTime={task.date}>{formatDeadline(task.date, task.time, lang)}</time>
            </Link></li>)}
          </ul> : <StateMessage title={tr("Aucune échéance à venir", "لا توجد آجال قادمة")}/>}
        </Card>
        <Card id="important-alerts" title={tr("Alertes importantes", "تنبيهات مهمة")}>
          {summaryState === "loading" ? <StateMessage state="loading" title={tr("Chargement de la préparation…", "جارٍ تحميل بيانات التحضير…")}/>
            : summaryState === "unavailable" ? <Notice tone="error">{tr("Les alertes de préparation sont temporairement indisponibles.", "تنبيهات التحضير غير متاحة مؤقتًا.")}</Notice>
            : summaryState === "disabled" ? <StateMessage title={tr("La préparation est indisponible pour ce compte.", "التحضير غير متاح لهذا الحساب.")}/>
            : summary && (summary.documents.length || blocked.length) ? <ul className={styles.alerts}>
              {summary.documents.map(doc => <li key={doc.id}><Link href="/preparation?view=vault">
                <strong dir="auto">{doc.title}</strong><small>{statusLabels[doc.status] || doc.status}
                  {doc.expiry_date && ` · ${formatDate(doc.expiry_date, lang)}`}</small>
              </Link></li>)}
              {blocked.slice(0, 3).map(room => <li key={`${room.reference}:${room.lot}`}><Link href={roomHref(room.reference, room.lot)}>
                <strong><bdi>{room.reference}</bdi>{room.lot > 0 && ` · ${tr("Lot", "الحصة")} ${room.lot}`}</strong>
                <small>{room.blockers} {tr(room.blockers === 1 ? "point bloquant" : "points bloquants", "نقاط مانعة")}</small>
              </Link></li>)}
            </ul> : <StateMessage title={tr("Aucune alerte sur vos documents et dossiers récents", "لا توجد تنبيهات على وثائقك وملفاتك الأخيرة")}/>}
        </Card>
        {summary?.pending_quotes ? <Card title={tr("Devis attendus","عروض الأسعار المنتظرة")}>
          <p className="text-sm">{summary.pending_quotes} {tr("demandes envoyées sans devis enregistré","طلب مُرسل دون عرض سعر مسجّل")}</p>
        </Card> : null}
      </div>
    </div>
    {!!summary?.outcomes?.length && <Card title={tr("Suivi des dépôts","متابعة الإيداعات")}>
      <ul className={styles.timeline}>{summary.outcomes.map(row=><li key={`${row.reference}:${row.lot}`}><Link href={roomHref(row.reference,row.lot)+"&section=submission"}>
        <strong><bdi>{row.reference}</bdi>{row.lot>0 && ` · ${tr("Lot","الحصة")} ${row.lot}`}</strong>
        <small>{submissionStatusLabel(row.status,lang)}{row.submitted_on&&` · ${formatDate(row.submitted_on,lang)}`}</small>
      </Link></li>)}</ul>
    </Card>}
    <Card id="recent-dossiers" title={tr("Dossiers récents", "الملفات الأخيرة")}
      action={<Link className={styles.link} href="/dashboard?section=dossiers">{tr("Tous mes dossiers", "جميع ملفاتي")}</Link>}>
      {rooms.length ? <DataTable caption={tr("Dossiers récents", "الملفات الأخيرة")}
        columns={ar ? ["المرجع", "الحصة", "الوثائق المراجَعة", "الإيداع", "الحالة", "الإجراء"]
          : ["Référence et marché", "Lot", "Pièces contrôlées", "Échéance", "Statut", "Action"]}>
        {rooms.map(room => <tr key={`${room.reference}:${room.lot}`}>
          <td><strong><bdi>{room.reference}</bdi></strong><small className={styles.roomTitle} dir="auto">{room.title}</small></td>
          <td>{room.lot > 0 ? room.lot : tr("Unique", "وحيدة")}</td>
          <td>{room.requirements > 0 ? <span className={styles.progress}>
            <progress aria-label={tr("Pièces contrôlées", "الوثائق المراجَعة")} value={room.reviewed} max={room.requirements}/>
            <bdi>{room.reviewed}/{room.requirements}</bdi></span> : "—"}</td>
          <td>{room.submission_date ? formatDate(room.submission_date, lang) : "—"}</td>
          <td><Badge tone={room.readiness === "ready" ? "success" : room.blockers ? "warning" : "neutral"}>
            {room.readiness === "ready" ? tr("Prêt à exporter", "جاهز للتصدير") : tr("En préparation", "قيد التحضير")}
          </Badge></td>
          <td><Link className={styles.link} href={roomHref(room.reference, room.lot)} aria-label={`${tr("Ouvrir", "فتح")} ${room.reference}`}>{tr("Ouvrir", "فتح")}</Link></td>
        </tr>)}
      </DataTable> : <StateMessage state={summaryState === "loading" ? "loading" : "empty"}
        title={summaryState === "ready" ? tr("Aucun dossier de préparation ouvert", "لا توجد ملفات تحضير مفتوحة")
          : summaryState === "loading" ? tr("Chargement des dossiers…", "جارٍ تحميل الملفات…") : tr("Données de préparation indisponibles", "بيانات التحضير غير متاحة")}>
        {summaryState === "ready" && tr("Ouvrez une opportunité pour commencer la préparation d’un lot.", "افتح فرصة لبدء تحضير إحدى الحصص.")}
      </StateMessage>}
    </Card>
  </div>;
}
