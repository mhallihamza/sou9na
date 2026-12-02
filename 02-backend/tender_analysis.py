"""Document evidence and company assessment, separate from the Match score."""

import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from bidprep_rules import document_status, source_key
from inspecteur.tender_lots import extract_lots, is_multi_lot
from opportunity_requirements import (
    _ELIGIBILITY, _LOT_FILE, _MANDATORY, _NO_QUALIFICATION, _QUALIFICATION_CODE, _QUALIFICATION_LOT,
    _SUBMISSION, _TECH_SPECS, _clauses, _lines, _parts, build_requirements, folded,
)

PARSER_VERSION = 1
_DOCUMENTS = (
    ("cnss", r"\bcnss\b|caisse nationale de securite sociale"),
    ("fiscal", r"regularite fiscale|attestation (?:fiscale|du percepteur)|en situation fiscale"),
    ("rc", r"(?:certificat|extrait|copie).{0,65}registre (?:du|de) commerce|modele\s*(?:n[°o.]?\s*)?9\b"),
    ("ice", r"identifiant commun de l.entreprise"),
    ("authority", r"pouvoirs? (?:du|de la personne|de signature)|procuration|justifiant les pouvoirs"),
    ("guarantee", r"recepisse du cautionnement|attestation (?:de la|du) caution"),
    ("declaration", r"declaration sur l.honneur"),
)
_HEADINGS = (
    ("evaluation", r"criteres? (?:d.'?|de )?(?:evaluation|jugement|notation)|bareme|ponderation"),
    ("disqualification", r"rejet|elimination|irrecevabilite"),
    ("submission", r"presentation |depot des |remise des |visite des lieux|echantillons"),
    ("financial", r"offre financiere|garanties? financieres?|cautionnement|paiement|chiffre d.affaires"),
    ("technical", r"moyens humains|moyens materiels|personnel|equipement|references professionnelles"),
)
_OPENING = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\s+a\s+(\d{1,2})[h:]\s*(\d{2})?.{0,370}?ouverture des (?:plis|offres)")
_AMOUNT = re.compile(r"(?<!\w)(\d{1,3}(?:[ .]\d{3})+|\d+)(?:[,.](\d{1,2}))?\s*(?:dhs?\.?|dirhams?|mad)\b")
_FINANCIAL_CUES = (
    ("guarantee_mad", r"caution(?:nement)? provisoire"),
    ("estimate_mad", r"montant de l.estimation|estimation des (?:couts|prestations)"),
)
_EXPLANATIONS = {
    "satisfied": "checked_version",
    "not_satisfied": "expired_checked_version",
    "missing": "no_evidence",
    "verify": "evidence_unverified",
    "not_applicable": "explicit_exemption",
}


def evidence_type_matches(required, actual):
    return not required or actual==required or ({required,actual}<={"qualification","certification"})


def requirement(category, title, excerpt, filename, pages, article=None, lot=None, mandatory=None, **facts):
    source = {"filename": filename, "pages": pages, "article": article, "excerpt": excerpt.strip()[:1100]}
    return {
        "key": source_key([category, title, lot, source]), "category": category, "description": title,
        "original": source["excerpt"], "mandatory": mandatory, "lot": lot, "source": source,
        "confidence": "high" if pages is not None else "limited", **facts,
    }


def _administrative(doc, clause, lot):
    for title, lines in _parts(clause):
        if "technique" in folded(title) or "financiere" in folded(title):
            continue
        stage = ("award" if "attributaire" in folded(title) else
                 "submission" if title == "Pièces administratives au dépôt" else "unknown")
        for i, (page, line) in enumerate(lines):
            # Only extend the current clause when the extractor wrapped a line.
            following = lines[i + 1] if i + 1 < len(lines) else None
            suffix = following[1] if following and following[0] == page and not re.match(r"^[▪•-]|^[a-z]\)", following[1]) else ""
            excerpt = (line + " " + suffix).strip()
            key = folded(line)
            for kind, pattern in _DOCUMENTS:
                if re.search(pattern, key) or (suffix and re.search(pattern, folded(excerpt)) and re.match(r"^\s*(?:[a-z]\)|[▪•-])", line)):
                    conditional = bool(re.search(r"s.il|si le|le cas echeant|lorsque|personnes assujetties", folded(excerpt)))
                    optional = bool(re.search(r"facultati|non (?:exige|requis)|n.est pas (?:exige|requis)", key))
                    yield requirement("administrative", line[:145], excerpt, doc["filename"], page,
                                      f"Article {clause.article}", lot,
                                      False if optional else True if stage != "unknown" and not conditional else None,
                                      document_type=kind, stage=stage, informational=optional)


def extract(tender, documents):
    docs = [doc for doc in documents if doc.get("filename")]
    readable = [doc for doc in docs if (doc.get("extracted_text") or "").strip()]
    lots = extract_lots(tender, readable) or tender.get("lot_details") or []
    multi = bool(lots or is_multi_lot(tender))
    offer = {"source_ref": tender["reference"], "url": tender.get("source_url"),
             "deadline": tender.get("deadline"), "opportunity_type": tender.get("offer_type") or "appel_offres",
             "lots": lots, "multi_lot": multi}
    existing = build_requirements(offer, readable)
    entries, warnings, opening = {}, [], {}
    types = set()
    singular = {}

    def add(item):
        entries.setdefault(item["key"], item)

    for doc in readable:
        filename = doc["filename"]
        label = folded(filename)
        kind = (doc.get("doc_type") or "").upper()
        types.update(value for value in ("RC", "CPS", "AVIS") if kind == value or re.match(value.lower() + r"[\s_.-]", label))
        scope = _LOT_FILE.search(filename)
        file_lot = int(scope[1]) if scope else None
        lines = list(_lines(doc))
        if kind == "AVIS" or label.startswith("avis"):
            if not multi:
                for index, (page, line) in enumerate(lines):
                    text = folded(line)
                    field = next((field for field,pattern in _FINANCIAL_CUES if re.search(pattern,text)),None)
                    if not field:
                        continue
                    excerpt = line
                    if index + 1 < len(lines) and lines[index+1][0] == page and re.match(r"^\s*[:\-]?\s*\d",lines[index+1][1]):
                        excerpt += " " + lines[index+1][1]
                    statement = folded(excerpt)
                    amount = _AMOUNT.search(statement)
                    exemption = field == "guarantee_mad" and bool(re.search(r"(?:non exige|n.est pas exige|neant|sans objet|dispense)",statement))
                    if amount:
                        value = format(Decimal(amount[1].replace(" ","").replace(".","")+"."+(amount[2] or "0")).normalize(),"f")
                    elif exemption:
                        value = "0"
                    else:
                        continue
                    singular.setdefault(field, {}).setdefault(Decimal(value), requirement(
                        "financial","Caution provisoire" if field=="guarantee_mad" else "Estimation publiée",
                        excerpt,filename,page,mandatory=Decimal(value)>0 if field=="guarantee_mad" else None,
                        document_type="guarantee" if field=="guarantee_mad" else None,
                        exempt=field=="guarantee_mad" and Decimal(value)==0,informational=field=="estimate_mad",
                        value=value,field=field))
            pages = {}
            for page, line in lines:
                pages.setdefault(page, []).append(line)
            for page, lines_on_page in pages.items():
                segment = " ".join(lines_on_page)[:5000]
                match = _OPENING.search(folded(segment))
                if match:
                    day, month, year, hour, minutes = [int(value or 0) for value in match.groups()]
                    try:
                        day_time = datetime(year, month, day, hour, minutes).isoformat(timespec="minutes")
                    except ValueError:
                        continue
                    opening[day_time] = {"filename": filename, "pages": page, "excerpt": segment[:850]}
        for clause in _clauses(lines):
            heading = folded(clause.heading)
            if _SUBMISSION.search(heading):
                for item in _administrative(doc, clause, file_lot):
                    add(item)
            category = ("eligibility" if _ELIGIBILITY.search(heading) else
                        "technical" if _TECH_SPECS.search(heading) else
                        next((kind for kind, pattern in _HEADINGS if re.search(pattern, heading)), None))
            if not category:
                continue
            scope = file_lot
            for page, line in clause.lines:
                if match := _QUALIFICATION_LOT.match(line):
                    scope = int(match[1])
                text = folded(line)
                mandatory = bool(_MANDATORY.search(text))
                if category in {"evaluation", "disqualification"} or mandatory or _NO_QUALIFICATION.search(text):
                    if len(line) < 20:
                        continue
                    codes = [match[1] or match[0] for match in _QUALIFICATION_CODE.finditer(text)]
                    execution = bool(re.match(r"^(?:le titulaire|le fournisseur|le prestataire|l.entrepreneur|le maitre d.ouvrage)\b",text))
                    optional = bool(re.search(r"\b(?:facultati\w*|non exige\w*|n.est pas exige\w*)\b",text))
                    add(requirement(category, clause.heading, line, filename, page, f"Article {clause.article}",
                                    scope, True if mandatory and not (execution or optional) else None,
                                    informational=category == "evaluation" or execution or optional,
                                    exempt=bool(_NO_QUALIFICATION.search(text)), qualification_codes=codes,
                                    document_type="qualification" if codes else None))
    for item in existing:
        source = item["source"]
        category = item.get("category")
        if item["status"] == "verify":
            warnings.append({"code": "unclear_source", "description": item["title"], "source": source, "excerpt": item["action"], "lot": item.get("lot")})
        elif category in {"technical_references", "technical_proof", "quantities", "technical_delivery", "electronic_submission"} and source.get("filename"):
            # Threshold and note actions are summaries. Recover the passage from its original document.
            doc = next((value for value in readable if value["filename"] == source["filename"]), None)
            pages = str(source.get("pages") or "")
            first_page = re.match(r"\d+", pages)
            last_page = re.findall(r"\d+", pages)
            lines = [(page, line) for page, line in _lines(doc or {})
                     if first_page and page is not None and int(first_page[0]) <= page <= int(last_page[-1])]
            pattern = (r"attestations?.{0,100}(?:montant|references?)|du montant de l.estimation" if category == "technical_references"
                       else r"moyens humains et techniques" if category == "technical_proof"
                       else r".+")
            excerpts = [line for _, line in lines if re.search(pattern, folded(line))]
            if excerpts:
                add(requirement("submission" if "submission" in category or category == "technical_delivery" else "technical",
                                item["title"], " ".join(excerpts) if category in {"technical_references","technical_proof"} else item["action"] if category in {"technical_delivery","electronic_submission"} else " ".join(excerpts[:8]),
                                source["filename"], source.get("pages"), source.get("article"), item.get("lot"),
                                True if category in {"technical_references", "technical_proof"} else None,
                                document_type="reference" if category == "technical_references" else None,
                                informational=category == "quantities", reference_threshold=item.get("reference_requirement")))
    for lot in lots:
        for field, label in (("guarantee_mad", "Caution provisoire"), ("estimate_mad", "Estimation publiée"), ("execution", "Délai d’exécution")):
            locators = lot.get("sources", {}).get(field, [])
            if field in lot.get("conflicts", []):
                for source in locators:
                    warnings.append({"code": "contradiction", "description": label, "lot": lot["number"],
                                     "source": {"filename": source["document"], "pages": source.get("page"), "article": source.get("article")},
                                     "excerpt": source.get("excerpt")})
                continue
            value = lot.get(field)
            if value is None:
                continue
            for source in locators[:1]:
                if source.get("document") and source.get("excerpt"):
                    add(requirement("financial" if field != "execution" else "technical", label, source["excerpt"],
                                    source["document"], source.get("page"), source.get("article"), lot["number"],
                                    field == "guarantee_mad" and value > 0 if field == "guarantee_mad" else None,
                                    document_type="guarantee" if field == "guarantee_mad" else None,
                                    exempt=field == "guarantee_mad" and value == 0,
                                    informational=field == "estimate_mad", value=value, field=field))
    if len(opening) > 1:
        for value, source in opening.items():
            warnings.append({"code":"contradiction","description":value,"source":source,"excerpt":source["excerpt"]})
    single_finance = {}
    for field, versions in singular.items():
        if len(versions) == 1:
            item = next(iter(versions.values()))
            single_finance[field] = item["value"]
            add(item)
        else:
            warnings.extend({"code":"contradiction","description":item["description"],"source":item["source"]}
                            for item in versions.values())
    if len(entries)>350:
        warnings.append({"code":"unclear_source","description":"Trop de passages pour une seule analyse."})
    return {
        "reference": tender["reference"], "title": tender["objet"], "buyer": tender.get("organisme"),
        "deadline": tender.get("deadline"), "deadline_time": tender.get("deadline_time"),
        "opening": next(iter(opening), None) if len(opening) == 1 else None,
        "opening_source": next(iter(opening.values()), None) if len(opening) == 1 else None,
        "lots": lots, "multi_lot": multi, "types": sorted(types), "requirements": list(entries.values())[:350],
        "single_finance": single_finance,
        "uncertainties": warnings,
        "documents": [{"filename": doc["filename"], "readable": doc in readable,
                       "has_pages": bool(re.search(r"(?m)^----- PAGE \d+ -----", doc.get("extracted_text") or ""))}
                      for doc in docs],
    }


def _money(value):
    try:
        parsed = Decimal(str(value))
        return parsed if parsed.is_finite() and parsed >= 0 else None
    except InvalidOperation:
        return None


def _reference_count(threshold, estimate, proofs, checked_docs, valid_on):
    if not threshold or estimate is None:
        return None, None
    minimum = (estimate * Decimal(threshold["estimate_percent"]) / 100)
    qualified = set()
    for proof in proofs:
        version = proof.get("version_id")
        document = checked_docs.get(version)
        amount = _money(proof.get("amount_mad"))
        if (document and document["document_type"]=="reference" and amount is not None and amount>=minimum
                and (not threshold.get("public_issuer") or proof.get("public_issuer"))
                and document_status(document,valid_on) in {"valid","expiring"}):
            qualified.add(version)
    return len(qualified),format(minimum,"f")


def assess(facts, lot, profile, documents, reviews, today):
    applied = [item for item in facts["requirements"] if item["lot"] in (None, lot) and not item.get("informational")]
    selected = next((entry for entry in facts["lots"] if entry["number"] == lot), facts.get("single_finance", {}))
    current_date = date.fromisoformat(facts["deadline"]) if facts.get("deadline") else today
    valid_on = max(today, current_date)
    checked_docs = {str(doc["version_id"]): doc for doc in documents if doc.get("version_id")}
    risks, results = [], []
    estimate = _money(selected.get("estimate_mad"))
    for item in applied:
        review = reviews.get(item["key"], {})
        kind = item.get("document_type")
        matching = [doc for doc in documents if evidence_type_matches(kind,doc["document_type"])] if kind else []
        bound = checked_docs.get(str(review.get("evidence_version")))
        if bound is not None and not evidence_type_matches(kind,bound["document_type"]):
            bound = None
        checked = review.get("checked_evidence") and review.get("verified_source") and not review.get("correction")
        effective = bound if checked else None
        validity = document_status(effective, valid_on)
        threshold = item.get("reference_threshold")
        proofs = review.get("reference_proofs",[])
        count, minimum = _reference_count(threshold,estimate,proofs if checked else [],checked_docs,valid_on)
        codes = item.get("qualification_codes") or []
        declared = [profile.get("qualification") or "",*(profile.get("qualifications") or []),*(profile.get("certifications") or [])]
        matched_codes = [code.upper() for code in codes if any(
            re.search(r"(?<!\w)"+re.escape(code)+r"(?!\w)",folded(str(value))) for value in declared)]
        signal = bool(matched_codes or (kind=="reference" and profile.get("references_projets")) or
                      (kind in {"rc","ice","cnss"} and profile.get("cnss_number" if kind=="cnss" else kind)))
        if item.get("exempt"):
            state = "not_applicable"
        elif threshold and count is not None and count>=threshold["minimum_count"]:
            state = "satisfied"
        elif effective and validity == "expired" and item["mandatory"] is True and item.get("stage")!="award":
            state = "not_satisfied"
        elif effective and validity in {"valid", "expiring"} and not threshold:
            state = "satisfied"
        elif matching or effective or review or signal:
            state = "verify"
        else:
            state = "missing"
        evidence_docs = ([bound] if bound else []) + [doc for doc in matching if doc != bound]
        summary = [{key: doc.get(key) for key in ("version_id","title","expiry_date","document_type")} |
                   {"validity": document_status(doc,valid_on)} for doc in evidence_docs[:8]]
        results.append({**item,"status":state,"reason":_EXPLANATIONS[state],
                        "review":review,"evidence":summary,
                        "profile_signal":signal,"matching_profile_codes":matched_codes,
                        "references_matched":count,"reference_minimum_mad":minimum})
        if state in {"missing", "not_satisfied", "verify"} and item["mandatory"] is True:
            risks.append({"code":"expired_document" if state == "not_satisfied" else "mandatory_unresolved",
                          "severity":"critical" if state == "not_satisfied" else "high",
                          "description":item["description"],"source":item["source"],"requirement_key":item["key"]})
        if state=="verify" and matching and all(document_status(doc,valid_on)=="expired" for doc in matching):
            risks.append({"code":"expired_document","severity":"high","description":item["description"],
                          "source":item["source"],"requirement_key":item["key"]})
        if checked and threshold and count is not None and count < threshold["minimum_count"]:
            risks.append({"code":"references_shortfall","severity":"high","description":item["description"],
                          "source":item["source"],"requirement_key":item["key"]})
    ceiling = _money(profile.get("max_guarantee"))
    guarantee = _money(selected.get("guarantee_mad"))
    budget = _money(profile.get("budget_max"))
    for code, value, limit, field in (("guarantee_limit",guarantee,ceiling,"guarantee_mad"),
                                     ("budget_limit",estimate,budget,"estimate_mad")):
        if value is not None and limit is not None and value > limit:
            source = next((item["source"] for item in applied if item.get("field") == field), None)
            if source is None:
                source = next((item["source"] for item in facts["requirements"] if item.get("field") == field and item["lot"] in (None,lot)), None)
            risks.append({"code":code,"severity":"high","source":source,"value":str(value),"limit":str(limit)})
    for warning in facts["uncertainties"]:
        if warning.get("lot") in (None, lot):
            risks.append({**warning,"severity":"high"})
    if facts.get("deadline") and current_date <= today + timedelta(days=2):
        risks.append({"code":"deadline","severity":"high","date":facts["deadline"]})
    incomplete = not {"RC","CPS"}.issubset(facts["types"]) or any(not doc["readable"] for doc in facts["documents"])
    incomplete |= any(item["confidence"]=="limited" for item in results if item["mandatory"] is True)
    incomplete |= bool(facts.get("multi_lot") and not facts["lots"])
    incomplete |= any(risk["code"] in {"unclear_source","contradiction"} for risk in risks)
    if incomplete:
        risks.append({"code":"coverage","severity":"high"})
    priority = {"contradiction":0,"coverage":1,"deadline":2,"guarantee_limit":3,
                "budget_limit":4,"references_shortfall":5,"expired_document":6}
    risks.sort(key=lambda item:(item["severity"]!="critical",priority.get(item["code"],8)))
    mandatory = [item for item in results if item["mandatory"] is True]
    if any(item["status"] == "not_satisfied" for item in mandatory):
        eligibility = "not_eligible"
    elif mandatory and not incomplete and all(item["status"] in {"satisfied","not_applicable"} for item in mandatory) and all(
        item["mandatory"] is not None or item["status"] in {"satisfied","not_applicable"} for item in results
    ):
        eligibility = "eligible"
    else:
        eligibility = "potentially_eligible"
    return {"eligibility":eligibility,"requirements":results,"risks":risks,"incomplete":incomplete,
            "informational":[item for item in facts["requirements"] if item.get("informational") and item["lot"] in (None,lot)]}
