"""Read-only preparation intents for the existing Concierge."""
from urllib.parse import urlencode
import re
from unicodedata import normalize

from app import db
from bidprep_api import enabled, entitled, room_data, tenant


def preparation_reply(message, company_id):
    if not enabled() or not company_id:
        return None
    ar = bool(re.search(r"[\u0600-\u06ff]", message))
    normalized = "".join(letter for letter in normalize("NFKD", message.casefold())
                         if not "\u0300" <= letter <= "\u036f")
    if re.search(r"\b(signe|signez|depose|deposez|soumettez)\b|وقّع|وقّعي|أودع", normalized):
        return {"texte": "تتولى الشركة التوقيع والإيداع بنفسها." if ar else
                "L’entreprise signe et dépose elle-même son offre.", "intention": "preparation", "hitl": False}
    want_quote = bool(re.search(r"demande de prix|demande.*devis|طلب.*أسعار", normalized))
    if not want_quote and not re.search(r"liste des pieces|que manque|qu.est.ce qui manque|prepar.{0,10}(?:offre|lot)|قائمة الوثائق|ما الذي ينقص|تحضير", normalized):
        return None
    company = db.get_company(str(company_id))
    if not company or company.get("status") != "active" or not entitled(company):
        return None
    cid = company["id"]
    with tenant(cid) as conn:
        wanted = re.search(r"\b(?:lot|الحصة)\s*(\d{1,3})\b", normalized)
        lot = int(wanted[1]) if wanted else None
        rows = conn.execute("""SELECT f.reference, t.reference_officielle
            FROM public.favoris f JOIN public.tenders t ON t.reference=f.reference
            WHERE f.company_id=%s AND (strpos(lower(%s),lower(f.reference))>0
              OR (length(t.reference_officielle)>2 AND strpos(lower(%s),lower(t.reference_officielle))>0))
            LIMIT 2""", (str(cid), message, message)).fetchall()
        if len(rows) != 1:
            return {"texte": "حدد مرجع مناقصة تتابعها في ملفاتي." if ar else
                    "Indiquez la référence d’une consultation suivie dans Mes dossiers.", "intention": "preparation", "hitl": False}
        reference = rows[0]["reference"]
        room = conn.execute("""SELECT id FROM bidprep.preparation_rooms WHERE company_id=%s AND reference=%s
                              AND (%s::integer IS NULL OR lot=%s) ORDER BY updated_at DESC LIMIT 2""",
                            (cid,reference,lot,lot)).fetchall()
        if len(room) == 1 and not want_quote:
            data = room_data(conn,cid,room[0]["id"])
            blockers = sum(issue["severity"] == "blocker" for issue in data["audit"])
            prose = f"{blockers} نقطة مانعة في مراجعة التحضير." if ar else f"{blockers} point(s) bloquant(s) dans le contrôle de préparation."
        else:
            prose = "افتح مساحة التحضير لمراجعة الطلب قبل تنفيذه." if ar else "Ouvrez la salle pour examiner la demande avant toute action."
        params = {"reference":reference}
        if lot is not None:
            params["lot"] = lot
        if want_quote:
            params["section"] = "devis"
        return {"texte":prose,"intention":"preparation","hitl":True,"donnees":{
            "preparation_url":"/preparation?"+urlencode(params),
            "preparation_label":"مراجعة التحضير" if ar else "Examiner la préparation",
        }}
