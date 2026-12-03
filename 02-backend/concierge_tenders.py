"""Company-scoped opportunity decisions and retrieval of official tender evidence."""

import re
from unicodedata import combining, normalize
from urllib.parse import urlencode

from bidprep_rules import document_status, effective_applicability
from currency import format_mad
from tender_analysis import _money

_REFERENCE = re.compile(r"(?<!\w)([a-z\d][a-z\d._-]{0,30}/[a-z\d]+(?:/[a-z\d]+)*)(?!\w)", re.I)
_LOT = re.compile(r"\b(?:lot|الحصة|الحصه|حصة)\s*(?:n[°ºo]?\s*)?([1-9]\d{0,2})\b", re.I)
_RANK = re.compile(r"meilleur|top\b|recommande.{0,15}(?:offres|marches)|best (?:opportunit|tender|bid)|أفضل|افضل|أنسب")
_RISK = re.compile(r"risqu|penalit|risk|delay|مخاطر|خطر|غرام|تأخير")
_PLAN = re.compile(r"chance|amelior|conseil|gagner|win\b|improve|recommand|prepar|نصائح|تحسين|فرصي|ازيد|فرص.{0,12}الفوز|تحضير|ترفع")
_EXPLAIN = re.compile(r"expliqu|explain|que signifie|why|اشرح|فسر|معنى|لماذا")
_SCOPE = re.compile(r"lot|march[eé]|appel d.offre|tender|bid\b|cps|\brc\b|caution|catalog|الحص|المناقصة|الضمان|الوثائق", re.I)
_TOPICS = (
    (re.compile(r"penalit|غرام"), "penalites retard pénalité résiliation"),
    (re.compile(r"catalog|prospectus|ك[تا]تالوج|عينات"), "catalogues documentation prospectus technique dépôt"),
    (re.compile(r"attestat|reference|référence|مراجع|شهاد"), "attestations références prestations similaires"),
    (re.compile(r"caution|garantie|guarantee|الضمان"), "cautionnement provisoire caution estimation montant"),
    (re.compile(r"delai|deadline|execution|livraison|livrer|اجل|موعد|مدة"), "délai exécution heure dépôt remise"),
    (re.compile(r"prix|budget|estimation|montant|سعر|تقدير"), "prix bordereau estimation montant financière"),
)
_CATALOGUE = _TOPICS[1][0]
_AWARD = re.compile(r"attributaire pressenti|apres selection|concurrent auquel.{0,60}attribuer|"
                    r"attestations? (?:de regularite )?fiscales?|regularite fiscale|situation fiscale|cnss|"
                    r"registre (?:du|de) commerce|الخزينة|الضريب|الضمان الاجتماعي|السجل التجاري")
_VERDICTS = {"go": ("À préparer", "جاهزة للتحضير"), "study": ("À étudier", "تحتاج إلى دراسة"),
             "nogo": ("À écarter", "يُستبعد")}


def _text(source):
    return " ".join(str(source or "").split())


def folded(text):
    return "".join(char for char in normalize("NFKD",text.casefold()) if not combining(char))


def _source(reference, item):
    source = item.get("source") or {}
    pages = re.sub(r"^(?:p(?:ages?)?\.?\s*)", "", str(source.get("pages") or ""), flags=re.I)
    if not source.get("filename") or not re.search(r"[1-9]\d*", pages):
        return None
    article = source.get("article")
    if article and str(article).isdigit():
        article = f"Article {article}"
    return {"reference": reference, "filename": source["filename"], "pages": pages,
            "article": article, "excerpt": _text(source.get("excerpt") or item.get("excerpt"))[:340]}


def _reference_row(conn, scope, value):
    return conn.execute("""SELECT t.reference,t.reference_officielle,
        (t.statut='ouvert' AND t.date_remise >= (now() AT TIME ZONE 'Africa/Casablanca')::date
         AND (t.heure_remise IS NULL OR t.date_remise+t.heure_remise > now() AT TIME ZONE 'Africa/Casablanca')) AS open,
        t.date_remise,t.heure_remise
        FROM public.tenders t
        WHERE (lower(t.reference)=lower(%s) OR lower(t.reference_officielle)=lower(%s))
          AND EXISTS(SELECT 1 FROM public.scores s WHERE s.company_id=%s AND s.reference=t.reference)
        ORDER BY (lower(t.reference)=lower(%s)) DESC,t.reference LIMIT 2""",
        (value,value,scope,value)).fetchall()


def _retrieve(conn, scope, reference, lot, question, official_requirements):
    terms = re.findall(r"[^\W\d_]{4,}", question)[:18]
    expanded = [terms for pattern, terms in _TOPICS if pattern.search(question)]
    if _RISK.search(question):
        expanded.append("pénalités délai livraison rejet caution documentation technique")
    if _PLAN.search(question):
        expanded.append("attestations références similaires catalogue bordereau moyens techniques")
    words = re.findall(r"[^\W\d_]{4,}", " ".join(expanded + terms))[:35]
    query = " OR ".join(dict.fromkeys(words))
    if not query:
        return []
    rows = conn.execute("""WITH search AS (SELECT websearch_to_tsquery('simple',%s) AS query)
        SELECT d.filename,s.numero AS article,s.pages_section AS pages,s.titre AS title,
               left(s.texte,1600) AS excerpt
        FROM public.cps_sections s JOIN public.tender_documents d ON d.id=s.document_id CROSS JOIN search
        WHERE d.reference=%s AND s.pages_section ~ '[1-9]'
          AND EXISTS(SELECT 1 FROM public.scores m WHERE m.company_id=%s AND m.reference=d.reference)
          AND to_tsvector('simple',coalesce(s.titre,'') || ' ' || left(s.texte,8000)) @@ search.query
        ORDER BY ts_rank(to_tsvector('simple',coalesce(s.titre,'') || ' ' || left(s.texte,8000)),search.query) DESC,
                 (d.doc_type='ADDITIF') DESC,d.id DESC,s.section_no LIMIT 18""", (query,reference,scope)).fetchall()
    entries = [item for item in official_requirements if item.get("lot") in (None,lot)]
    for row in rows:
        # A shared clause is usable. Clauses mentioning any other lot need the structured, lot-specific extraction.
        lot_markers = {int(value) for value in _LOT.findall(f"{row['title'] or ''} {row['excerpt']}")}
        if lot_markers - {lot}:
            continue
        # Some legacy sections number list items. Only a legal heading identifies an article.
        article = re.match(r"\s*Article\s+(\d+[\w.-]*)",row["title"] or "",re.I)
        entries.append({"source": {**row,"article":article[1] if article else None},
                        "description": row["title"]})
    keys = set(words)
    return sorted(entries, key=lambda item: -len(keys & set(re.findall(
        r"[^\W\d_]{4,}", folded(" ".join(str(value or "") for value in (
            item.get("description"), (item.get("source") or {}).get("excerpt"),
        ))),
    ))))


def _ranking(scope, date, ar):
    from fastapi import HTTPException
    from dashboard_api import _detail_opportunite, dashboard

    choices = []
    for offer in dashboard(company_id=scope, date=date, limit=None, scope=scope)["opportunities"]:
        lots = offer["lots"] if offer["multi_lot"] else [offer]
        for lot in lots:
            if (lot.get("verdict") not in {"go", "study"} or lot.get("match_score") is None
                or lot.get("sector_status") == "outside_sector"):
                continue
            choices.append({"reference":offer["id"], "label":offer["source_ref"], "lot":lot.get("number"),
                            "title":lot.get("title") if offer["multi_lot"] else offer["card_title"],
                            "score":lot["match_score"], "verdict":lot["verdict"],
                            "deadline":offer["deadline"], "time":offer["deadline_time"],
                            "reason":lot.get("decision_reason"),
                            "over_limit":lot.get("budget_status")=="above" or lot.get("guarantee_status")=="above"})
    choices.sort(key=lambda item: (item["over_limit"], item["verdict"]!="go", -item["score"], item["deadline"], item["time"] or "23:59",
                                   item["reference"], item["lot"] or 0))
    choices = choices[:3]
    if not choices:
        return _response("Aucune offre ouverte et classée pour votre profil à cette date." if not ar else
                         "لا توجد فرص مفتوحة ومصنّفة لملفكم في هذا التاريخ.")
    lines = ["أفضل الحصص المفتوحة لشركتكم" if ar else "Meilleures opportunités ouvertes pour votre entreprise"]
    citations = []
    for i, item in enumerate(choices, 1):
        lot = f" · {'الحصة' if ar else 'lot'} {item['lot']}" if item["lot"] else ""
        end = " ".join(value for value in (item["deadline"], item["time"]) if value)
        marker = ""
        reason = folded(item["reason"] or "")
        category = ("technical_references" if "attestation" in reason and "similaire" in reason else
                    "technical_proof" if "moyens humains" in reason else None)
        evidence = None
        if category:
            try:
                details = _detail_opportunite(item["reference"],scope)
                evidence = next((action for action in details["analysis"]["actions"]
                                 if action.get("category")==category and action.get("lot") in (None,item["lot"])),None)
            except HTTPException as error:
                if error.status_code!=404:
                    raise
        if source := _source(item["reference"],evidence or {}):
            citations.append(source)
            marker = f" [{len(citations)}]"
        lines.append(f"{i}. {item['label']}{lot} · {item['score']}/100 · {_VERDICTS[item['verdict']][ar]}\n"
                     f"{item['title']} · {end}\n{item['reason'] or ''}{marker}".rstrip())
    return _response("\n\n".join(lines), citations, opportunities=choices)


def _response(text, citations=(), *, hitl=False, **data):
    return {"texte": text, "citation": None, "citations": list(citations), "hitl": hitl,
            "donnees": {"source": "concierge_db_rag", **data}}


def _preparation(conn, company, reference, lot, date):
    rows = conn.execute("""SELECT i.title,i.source,i.confirmation,
           CASE WHEN d.deleted_at IS NULL THEN v.scan_status END AS scan_status,
           v.issue_date,v.expiry_date,v.expiry_not_applicable
        FROM bidprep.preparation_rooms r JOIN bidprep.preparation_items i
          ON i.company_id=r.company_id AND i.room_id=r.id
        LEFT JOIN bidprep.document_versions v ON v.company_id=i.company_id AND v.id=i.document_version_id
        LEFT JOIN bidprep.company_documents d ON d.company_id=v.company_id AND d.id=v.document_id
        WHERE r.company_id=%s AND r.reference=%s AND r.lot=%s AND i.stage='submission'
          AND i.source->>'retired' IS DISTINCT FROM 'true' AND i.source->>'guidance' IS DISTINCT FROM 'true'
          AND i.source ? 'admin_document' ORDER BY i.title""", (company["id"],reference,lot)).fetchall()
    pending = []
    for row in rows:
        source = effective_applicability(row["source"], company)
        if (source.get("exempt") or source.get("mandatory") is False or source.get("applicable") is False
            or source.get("condition") and source.get("applicable") is not True):
            continue
        if row["confirmation"]!="reviewed" or document_status(row,date) not in {"valid","expiring"}:
            pending.append({**row, "source":source})
    return sorted(pending,key=lambda item: bool(item["scan_status"]))


def _generation_evidence(reference, entries, *, strategy=False):
    evidence = []
    seen = set()
    for item in entries:
        if not item or not (source := _source(reference,item)):
            continue
        excerpt = _text((item.get("source") or {}).get("excerpt") or item.get("excerpt"))
        if not excerpt and (item.get("penalty") or item.get("category")=="technical_delivery_notice"):
            # These document actions retain the portal text and its page locator.
            excerpt = _text(item.get("action"))
        if strategy and (item.get("stage") in {"award","after_selection"} or
                         _AWARD.search(folded(f"{item.get('description') or ''} {excerpt}"))):
            continue
        key = (source["filename"],source["pages"],excerpt[:180])
        if len(excerpt)<30 or key in seen:
            continue
        evidence.append({**source,"excerpt":excerpt[:1100]})
        seen.add(key)
        if len(evidence)==12:
            break
    return evidence


def _describe(row, reference, lot, facts, assessment, detail, sections, preparation, question, ar):
    citations = []

    def cite(item, *, exact_excerpt=False):
        source = _source(reference, item or {})
        if source is None:
            return ""
        key = (source["filename"],source["article"],str(source["pages"]))
        for i, old in enumerate(citations, 1):
            if key == (old["filename"],old["article"],str(old["pages"])):
                if exact_excerpt and old["excerpt"] and old["excerpt"]!=source["excerpt"]:
                    continue
                if not old["excerpt"] and source["excerpt"]:
                    old["excerpt"] = source["excerpt"]
                return f" [{i}]"
        citations.append(source)
        return f" [{len(citations)}]"

    actions = (detail or {}).get("analysis", {}).get("actions", [])
    actions = [action for action in actions if action.get("lot") in (None,lot)]
    offer = (detail or {}).get("opportunity", {})
    selected = next((entry for entry in facts["lots"] if entry["number"]==lot), facts.get("single_finance", {}))
    decision = next((entry for entry in offer.get("lots", []) if entry["number"]==lot), {}) if lot else offer
    catalogue_question = _CATALOGUE.search(question) and not (_RISK.search(question) or _PLAN.search(question))

    def action(category=None, title=None):
        return next((item for item in actions if (title is None or item["title"]==title)
                     and (category is None or item.get("category")==category)), None)

    def term_source(field):
        return next((item for item in facts["requirements"] if item.get("field")==field
                     and item.get("lot") in (None,lot)), None)

    def print_line(fr, arabic, source=None):
        lines.append("• " + (arabic if ar else fr) + cite(source))

    label = row["reference_officielle"] or reference
    lines = [f"{label}" + (f" · {'الحصة' if ar else 'lot'} {lot}" if lot else "")]
    if decision.get("match_score") is not None and decision.get("verdict"):
        lines[0] += f" · Match {decision['match_score']}/100 · {_VERDICTS[decision['verdict']][ar]}"
    if not row["open"]:
        print_line("La date limite est passée ou le statut ne permet pas le dépôt.",
                   "أُغلق الإيداع أو أن حالة المناقصة لا تسمح به حاليًا.")
    travel = action("technical_delivery_notice")
    if row["date_remise"]:
        deadline = f"{row['date_remise']}" + (f" · {str(row['heure_remise'])[:5]}" if row["heure_remise"] else "")
        print_line(f"Clôture du dépôt : {deadline} (heure du Maroc).",
                   f"آخر أجل للإيداع {deadline} بتوقيت المغرب.",
                   travel)
    for field, fr, arabic in (("estimate_mad","Estimation de l’acheteur","تقدير صاحب الصفقة"),
                              ("guarantee_mad","Caution provisoire","الضمان المؤقت")):
        if catalogue_question:
            break
        value = _money(selected.get(field))
        conflict = field in (selected.get("conflicts") or ())
        source = term_source(field)
        if value is not None and not conflict and source and _source(reference,source):
            amount = format_mad(value)
            print_line(f"{fr} : {amount}.", f"{arabic} {amount}.", source)
        elif conflict or (_RISK.search(question) and field=="guarantee_mad"):
            print_line(f"{fr} : montant à établir dans la dernière version du DCE.",
                       f"{arabic} يحتاج إلى تأكيد في أحدث نسخة من الملف الرسمي.",source)
    for risk in assessment["risks"]:
        if risk["code"] in {"guarantee_limit","budget_limit"}:
            limit = format_mad(_money(risk["limit"]))
            label_fr, label_ar = (("La caution dépasse votre plafond", "الضمان يتجاوز السقف المصرّح به")
                                  if risk["code"]=="guarantee_limit" else
                                  ("L’estimation dépasse votre budget cible", "التقدير يتجاوز ميزانيتكم المستهدفة"))
            print_line(f"{label_fr} ({limit}).",f"{label_ar} ({limit}).",risk)

    penalties = action(title="Pénalités de retard prévues par le dossier")
    if not catalogue_question and penalties and (clause := penalties.get("penalty")) and clause.get("daily_rate") is not None:
        unit = clause.get("daily_unit") or ""
        rate = f"{_money(clause['daily_rate']):g} {unit}"
        cap = clause.get("cap_percent")
        fr = f"Retard affectant le délai global : {rate} par jour"
        ar_rate = f"إذا أثّر التأخير على الأجل الإجمالي، تبلغ الغرامة {rate} يوميًا"
        print_line(fr + (f", plafond {cap:g} %." if cap is not None else "."),
                   ar_rate + (f"، والسقف {cap:g}٪." if cap is not None else "."), penalties)
    if travel:
        notice = travel.get("delivery_notice") or {}
        modes = travel.get("technical_delivery") or {}
        address = re.sub(r"^Au bureau du ", "", notice.get("office_address") or "", flags=re.I)
        day = notice.get("planning_date") if modes.get("prior_working_day") else None
        fr = "La documentation technique se remet séparément"
        arabic = "الوثائق التقنية تُسلّم بشكل منفصل"
        if modes.get("sealed"):
            fr += ", sous enveloppe fermée et cachetée"
            arabic += " في ظرف مغلق ومختوم"
        if address and day:
            fr += f", le {day} au {address}"
            arabic += f"، يوم {day} لدى {address}"
            if modes.get("office_receipt"):
                fr += ", contre récépissé"
                arabic += " مقابل وصل"
        if modes.get("at_opening"):
            fr += " ou au président de la commission pendant la séance"
            arabic += " أو لرئيس اللجنة أثناء الجلسة"
        print_line(fr+".",arabic+".",travel)
    thresholds = [item for item in assessment["requirements"] if item.get("reference_threshold")]
    if thresholds and not catalogue_question:
        item = thresholds[0]
        rule = item["reference_threshold"]
        minimum = _money(item.get("reference_minimum_mad"))
        amount = f" ({format_mad(minimum)} par attestation)" if minimum is not None else ""
        ar_amount = f" ({format_mad(minimum)} لكل شهادة)" if minimum is not None else ""
        print_line(f"Références techniques : réunir {rule['minimum_count']} attestations de prestations similaires, "
                   f"chacune à {rule['estimate_percent']} % de l’estimation{amount}.",
                   f"اجمع {rule['minimum_count']} شهادات مرجعية لأعمال مماثلة، تبلغ كل واحدة "
                   f"{rule['estimate_percent']}٪ من تقدير الحصة{ar_amount}.",item)
    if row["open"] and preparation and not catalogue_question:
        pending = preparation[0]
        if pending["scan_status"]:
            print_line(f"Dans votre dossier, « {pending['title']} » est jointe et reste à contrôler.",
                       f"في ملفكم، وثيقة « {pending['title']} » مرفقة وما زالت تحتاج إلى مراجعة.",pending)
        else:
            print_line(f"Votre dossier : joignez « {pending['title']} » dans Préparer l’offre.",
                       f"في ملفكم، أرفقوا « {pending['title']} » في مساحة تحضير العرض.",pending)
    verified_lines = lines[1:].copy()
    if row["open"] and (_PLAN.search(question) or _RISK.search(question)):
        if technical := action("technical_delivery"):
            print_line("Préparez une fiche fabricant par article. Associez à chaque exigence la page du catalogue qui la prouve.",
                       "جهّزوا بطاقة مصنّع لكل بند واربطوا كل مواصفة بالصفحة التي تثبت مطابقتها.",technical)
        if execution := term_source("execution"):
            delivery = selected.get("execution") or {}
            duration = delivery.get("label")
            ar_duration = f"{delivery['days']} يومًا" if delivery.get("days") else duration
            print_line(f"Faites confirmer le délai de livraison par écrit avant de chiffrer" + (f" (contrat : {duration})." if duration else "."),
                       "اطلبوا التزامًا مكتوبًا من المورد بمدة التسليم قبل تسعير العرض" + (f" (الأجل التعاقدي {ar_duration})." if ar_duration else "."),execution)
        if financial := action(title="Pièces de l’offre financière"):
            print_line("Fixez un prix plancher par article avec achat, transport et garantie. Reportez les quantités et les totaux dans le bordereau.",
                       "حدّدوا الحد الأدنى لسعر كل بند بعد احتساب الشراء والنقل والضمان. انقلوا الكميات والمجاميع بدقة إلى جدول الأسعار.",financial)
    for item in sections if catalogue_question or _EXPLAIN.search(question) or len(citations)<2 else ():
        source = _source(reference,item)
        if source and source["excerpt"]:
            count = len(citations)
            marker = cite(item)
            if len(citations) > count:
                lines.append(("مقطع ذو صلة من الملف الرسمي" if ar else "Passage pertinent du DCE") + marker)
                break
    if not citations:
        lines.append("لا توجد صفحة موثّقة كافية لتأكيد الشروط المطلوبة." if ar else
                     "Les pièces lisibles ne permettent pas de citer une page pour la condition demandée.")
    generation = {"mode":"evidence_only"}
    wants_strategy = bool(_PLAN.search(question) or _RISK.search(question))
    if row["open"] and (wants_strategy or _EXPLAIN.search(question) or any(pattern.search(question) for pattern,_ in _TOPICS)):
        from concierge_generation import generate

        relevant = [travel,penalties,*thresholds,action("technical_delivery"),
                    term_source("execution"),action(title="Pièces de l’offre financière")]
        entries = [*relevant,*sections] if wants_strategy else [*sections,*relevant]
        evidence = _generation_evidence(reference,entries,strategy=wants_strategy)
        generated,generation = generate(question,"ar" if ar else "fr",evidence,strategy=wants_strategy)
        if generated:
            heading = "توصية مبنية على وثائق المناقصة" if ar else "Recommandation fondée sur le DCE"
            summary = "معطيات الحصة" if ar else "Repères du lot"
            lines = [lines[0],heading,
                     *["• "+item["text"]+"".join(cite({"source":source},exact_excerpt=True)
                                                for source in [item["source"],*item["additional_sources"]])
                       for item in generated],
                     summary,*verified_lines]
    return _response("\n\n".join(lines),citations,hitl=not row["open"] or decision.get("verdict")!="go",
                     reference=reference,lot=lot,generation=generation,
                     preparation_url="/preparation?"+urlencode({"reference":reference,"lot":lot,"section":"papers"}),
                     preparation_label="فتح ملف التحضير" if ar else "Ouvrir la préparation")


def reply(message, scope, date=None, reference=None, lot=None, language=None):
    from fastapi import HTTPException
    from app import db
    from bidprep_api import entitled, tenant
    from bidprep_rules import today
    from dashboard_api import _detail_opportunite
    from tender_analysis import assess
    from tender_analysis_api import _private, _source as load_facts

    question = folded(message)
    ar = language=="ar" if language else bool(re.search(r"[\u0600-\u06ff]",message))
    explicit = next((match for match in _REFERENCE.finditer(message) if any(char.isdigit() for char in match[1])), None)
    if _RANK.search(question) and not explicit:
        return _ranking(scope,date,ar)
    if not explicit and not (reference and (_SCOPE.search(message) or _RISK.search(question) or _PLAN.search(question)
                                           or _EXPLAIN.search(question) or any(pattern.search(question) for pattern,_ in _TOPICS))):
        return None
    requested = explicit[1] if explicit else reference
    company = db.get_company(scope)
    if not company:
        return None
    with tenant(company["id"]) as conn:
        rows = _reference_row(conn,scope,requested)
        if len(rows)!=1 and not (rows and rows[0]["reference"].casefold()==requested.casefold()):
            return _response("اختر المرجع الكامل لمناقصة متاحة لشركتك." if ar else
                             "Indiquez la référence exacte d’une consultation accessible à votre entreprise.")
        row = rows[0]
        actual = row["reference"]
        revision,facts = load_facts(conn,company,actual)
        asked_lot = _LOT.search(question)
        if asked_lot:
            lot = int(asked_lot[1])
        elif explicit and str(reference or "").casefold() not in {requested.casefold(),actual.casefold()}:
            lot = None
        lot_numbers = [item["number"] for item in facts["lots"]]
        if lot is None and len(lot_numbers)>1:
            choices = ", ".join(str(value) for value in lot_numbers)
            return _response((f"حدد الحصة في {actual} ({choices})." if ar else
                              f"Quel lot de {actual} souhaitez-vous examiner ({choices}) ?"),reference=actual)
        lot = lot if lot is not None else next(iter(lot_numbers),0)
        if lot not in (lot_numbers or [0]):
            return _response("الحصة المطلوبة غير موجودة في الملف الرسمي." if ar else
                             "Ce lot ne figure pas dans les pièces officielles disponibles.",reference=actual)
        profile,vault,reviews = _private(conn,company["id"],actual,lot,revision,company)
        preparation_enabled = entitled(company)
        if not preparation_enabled:
            vault,reviews = [],{}
        assessment = assess(facts,lot,profile,vault,reviews,today())
        sections = _retrieve(conn,scope,actual,lot,question,facts["requirements"])
        preparation = _preparation(conn,company,actual,lot,max(today(),row["date_remise"] or today())) if preparation_enabled else []
    try:
        detail = _detail_opportunite(actual,scope) if row["open"] else None
    except HTTPException as error:
        if error.status_code!=404:
            raise
        detail = None
    return _describe(row,actual,lot,facts,assessment,detail,sections,preparation,question,ar)
