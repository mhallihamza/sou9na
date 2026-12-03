"""Deterministic preparation rules. Source documents are data only."""
from datetime import date, datetime
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from hashlib import sha256
import json
import re
from zoneinfo import ZoneInfo

CASABLANCA = ZoneInfo("Africa/Casablanca")
CENT = Decimal("0.01")
HUNDRED = Decimal(100)
ROW = re.compile(r"^(\d{1,4})\.\s+(.+?)\s+×\s+(\d[\d\s.,]*)$")
RECEIPT = re.compile(r"(?:r[ée]c[ée]piss[ée]|justificatif|preuve).{0,80}caution(?:nement)? provisoire", re.I)
SIGNATORY = re.compile(r"pouvoirs?.{0,50}(?:signataire|personne qui agit|signature)", re.I)

ADMIN_HEADINGS = {
    "pieces administratives au depot": "submission",
    "pieces administratives demandees": "submission",
    "pieces demandees a l'attributaire pressenti": "after_selection",
    "pieces signees et premier dossier electronique": "submission",
    "cps et rc signes": "submission",
    "pieces justificatives a fournir": "unclassified",
    "pieces de l'offre financiere": "finance",
}

# Stable document identities are separate from vault classifications.
ADMIN_DOCUMENTS = (
    ("signer", "Pouvoir du signataire", "authority", "represented", r"justifiant les pouvoirs|pouvoirs? (?:du signataire|conferes a la personne)"),
    ("delegation", "Acte de délégation du signataire", "authority", "delegated", r"(?:delegue|delegation).{0,65}(?:pouvoir|signature|tierce)"),
    ("declaration", "Déclaration sur l’honneur", "administrative", None, r"declaration sur l.honneur"),
    ("guarantee", "Justificatif de caution", "guarantee", None, r"recepisse du cautionnement|attestation de la caution personnelle et solidaire"),
    ("group", "Convention constitutive du groupement", "administrative", "group", r"convention constitutive du groupement"),
    ("tax", "Attestation de régularité fiscale", "fiscal", None, r"attestation fiscale|attestation (?:du|par le) percepteur|situation fiscale reguliere"),
    ("social", "Attestation de régularité CNSS", "cnss", None, r"caisse nationale de securite sociale|attestation cnss"),
    ("registration", "Certificat d’immatriculation au registre du commerce", "rc", "registered", r"certificat d.immatriculation au registre de commerce|(?:extrait|copie).{0,50}registre du commerce|modele\s*(?:n[°o.]?\s*)?9\b"),
    ("insurance", "Attestation d’assurance", "insurance", None, r"attestation d.assurance"),
    ("signed_rc", "Règlement de consultation signé (RC)", "administrative", None, r"reglement de consultation\s*(?:paraphe|signe)|reglement de consultationparaphe|\brc signes?\b"),
    ("signed_cps", "Cahier des prescriptions spéciales signé (CPS)", "administrative", None, r"cahier des prescriptions speciales.{0,110}(?:paraphe|signe)|\bcps (?:et rc )?signes?\b"),
)


def profile_applicability(condition, company):
    """Resolve positive profile evidence. Signing and grouping choices belong to the bid."""
    if condition == "registered" and str(company.get("rc") or "").strip():
        return True
    if condition == "represented" and re.search(
        r"(?:^|\s)(?:s\.?\s*a\.?\s*r\.?\s*l\.?(?:\s+a\.?\s*u\.?)?|s\.?\s*a\.?|s\.?\s*a\.?\s*s\.?|coopérative)$",
        str(company.get("name") or "").strip(), re.IGNORECASE,
    ):
        return True
    return None


def effective_applicability(source, company):
    inferred = profile_applicability(source.get("condition"), company)
    if inferred is not None:
        return {**source, "applicable": inferred, "applicability_origin": "profile"}
    return source

ATTACHMENT_LINE = re.compile(
    r"^(?:(?:[a-z]|\d+)\s*[).:-]\s*)?(?:l'|le |la |les |un |une |des )?"
    r"(?:attestations?|certificats?|autorisations?|declarations?|copies?|engagements?|fiches?|extraits?)\b"
)


def administrative_checklist(items):
    """Split official section summaries into documented, independent attachments."""
    from opportunity_requirements import folded

    documents, headings = {}, []
    for item in items:
        source = item["source"]
        title = folded(source.get("section_heading") or item["title"])
        stage = ADMIN_HEADINGS.get(title)
        if stage is None or source.get("guidance"):
            continue
        headings.append(item)
        if stage == "finance":
            continue
        fragments = re.split(r"\s*•\s*|\s+(?=[a-z]\)\s)", item["requirement"], flags=re.I)
        item_stage = item["stage"] if stage == "unclassified" else stage
        for code, label, kind, condition, pattern in ADMIN_DOCUMENTS:
            for fragment in fragments:
                normalized = folded(fragment)
                if not re.search(pattern, normalized):
                    continue
                applies_when = condition
                if re.search(r"(?:si|lorsque)\s|le cas echeant|assujetti", normalized) and not applies_when:
                    applies_when = "specific"
                identifier = (item_stage, code)
                if identifier not in documents:
                    documents[identifier] = {
                        "key": source_key(["administrative-document", item_stage, code]),
                        "title": label, "requirement": fragment, "stage": item_stage,
                        "source": {**source, "envelope": "administratif", "category": "administrative",
                                   "document_type": kind, "admin_document": code, "condition": applies_when,
                                   "initial_stage": item_stage, "check": kind if kind in {"guarantee", "authority"} else None},
                    }
                break
        # Keep other explicitly enumerated documents attachable, including
        # tender-specific certificates outside the standard checklist.
        if title not in {"pieces administratives au depot", "pieces demandees a l'attributaire pressenti"}:
            continue
        for fragment in fragments:
            normalized = folded(fragment.strip()).strip(" *-•")
            if (not ATTACHMENT_LINE.match(normalized) or re.search(r"procuration|extrait des statuts|proces-verbal", normalized)
                    or any(re.search(pattern, normalized) for *_, pattern in ADMIN_DOCUMENTS)):
                continue
            code = "other:" + source_key(normalized)
            label = re.sub(r"^(?:[a-z]|\d+)\s*[).:-]\s*", "", fragment.strip(" *-"), flags=re.I)
            documents[(item_stage,code)] = {
                "key": source_key(["administrative-document", item_stage, code]),
                "title": label[:105].strip(), "requirement": fragment, "stage": item_stage,
                "source": {**source, "envelope":"administratif", "category":"administrative", "document_type":"administrative",
                           "admin_document":code, "initial_stage":item_stage,
                           "condition":"specific" if re.search(r"\b(?:si|lorsque)\s|le cas echeant",normalized) else None,
                           "mandatory":False if re.search(r"\bfacultati",normalized) else True},
            }
    return headings, [item for (stage, code), item in documents.items() if stage != "unclassified"
                      or not any((known, code) in documents for known in ("submission", "after_selection"))]


def today() -> date:
    return datetime.now(CASABLANCA).date()


def document_status(version, on, soon=30):
    if not version:
        return "missing"
    if version.get("scan_status") != "clean":
        return "quarantined"
    if not version.get("issue_date") or version["issue_date"] > on:
        return "unknown"
    expiry = version.get("expiry_date")
    if expiry is None:
        return "valid" if version.get("expiry_not_applicable") else "unknown"
    if expiry < on:
        return "expired"
    return "expiring" if (expiry - on).days <= soon else "valid"


def source_key(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def requirements(actions, lot):
    items = []
    for action in actions:
        if action.get("status") != "document" or action.get("lot") not in (None, lot):
            continue
        source = action.get("source") or {}
        if not source.get("filename"):
            continue
        title = action["title"]
        category = action.get("category")
        if category not in {"submission", "technical_proof", "technical_references"} and title != "Documentation technique par article":
            continue
        if "attributaire pressenti" in title.casefold():
            stage = "after_selection"
        elif category in {"technical_proof", "technical_references"} or "au dépôt" in title.casefold() or title == "Documentation technique par article":
            stage = "submission"
        else:
            stage = "unclassified"
        lower=title.casefold()
        envelope = ("administratif" if "pièces administratives" in lower else
                    "technique" if category in {"technical_proof","technical_references"} or
                    "dossier technique" in lower or title == "Documentation technique par article" else
                    "financier" if "offre financière" in lower else None)
        key = source_key([category, title, source, action["action"]])
        if any(item["key"] == key for item in items):
            continue
        items.append({"key": key, "title": title, "requirement": action["action"],
                      "source": {**source, "envelope": envelope,
                                 "check": "line_technical" if title == "Documentation technique par article" else None},
                      "stage": stage})
        if stage == "submission":
            for pattern, kind, label in ((RECEIPT,"guarantee","Justificatif de caution"),
                                         (SIGNATORY,"authority","Pouvoir du signataire")):
                match=pattern.search(action["action"])
                if match:
                    items.append({"key":source_key([key,kind]),"title":label,"requirement":match[0],
                                  "source":{**source,"check":kind,"envelope":envelope}, "stage":stage})
    return items


def schedule(actions, lot):
    lines, conflicts = {}, set()
    for action in actions:
        if action.get("category") != "quantities" or action.get("lot") not in (None, lot):
            continue
        for text in action["action"].split(" • "):
            row = ROW.fullmatch(text.strip())
            if not row:
                continue
            number, designation, raw = row.groups()
            quantity = Decimal("".join(raw.split()).replace(",", "."))
            if not Decimal(0) < quantity < Decimal("1000000000000") or quantity.as_tuple().exponent < -4:
                continue
            if number in lines and lines[number]["quantity"] != quantity:
                conflicts.add(number)
            lines.setdefault(number, {"number": number, "designation": designation[:600], "quantity": quantity,
                                      "source": action["source"]})
    for number in conflicts:
        lines[number]["quantity"] = None
    return list(lines.values())


def round_money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def price_totals(lines, assumptions=None):
    assumptions = assumptions or {}
    ht = vat_total = costs = Decimal(0)
    missing = []
    cost_complete = True
    for line in lines:
        quantity, price, vat = (line.get(key) for key in ("quantity", "unit_price", "vat"))
        if any(value is None for value in (quantity, price, vat)):
            missing.append(line["number"])
            continue
        subtotal = round_money(quantity * price)
        ht += subtotal
        vat_total += round_money(subtotal * vat / HUNDRED)
        if line.get("unit_cost") is None:
            cost_complete = False
        else:
            costs += round_money(quantity * line["unit_cost"])
    costs += sum((Decimal(assumptions.get(key) or "0") for key in ("transport", "warranty", "finance", "contingency")), Decimal(0))
    complete = bool(lines) and not missing
    profit = round_money(ht - costs) if cost_complete and complete else None
    target = assumptions.get("minimum_margin")
    minimum = (costs / (1 - Decimal(target) / HUNDRED)).quantize(CENT, rounding=ROUND_CEILING) if target is not None and profit is not None else None
    return {"ht": ht, "vat": vat_total, "ttc": ht + vat_total, "missing": missing,
            "complete": complete, "profit": profit, "minimum_ht": minimum,
            "margin": round_money(profit / ht * HUNDRED) if profit is not None and ht else None}


def compare_supplier_offers(quotes, lines, today_value):
    """Rank only quotes that cover the full request in a single currency."""
    quantities = {line["price_line_id"]: Decimal(str(line["snapshot"]["quantity"])) for line in lines}
    groups = {}
    for row in quotes:
        groups.setdefault(row["id"], []).append(row)
    results = []
    for quote_id, rows in groups.items():
        quote = rows[0]
        if (not quantities or {row["price_line_id"] for row in rows} != set(quantities)
                or len(rows) != len(quantities) or not quote["expires_on"] or quote["expires_on"] < today_value
                or any(not row["confirmed_at"] or row["conformity"] != "conforming" for row in rows)):
            continue
        results.append({"id": quote_id, "contact_id": quote["contact_id"], "currency": quote["currency"],
                        "lead_days": quote["lead_days"], "expires_on": quote["expires_on"], "warranty":quote.get("warranty"),
                        "total_ht": str(sum(row["unit_cost"] * quantities[row["price_line_id"]] for row in rows))})
    return sorted(results, key=lambda row: (row["currency"], Decimal(row["total_ht"]),
                                            row["lead_days"] is None, row["lead_days"] or 0, str(row["id"])))


def preparation_audit(room, items, pricing, today_value, lines=()):
    issues = []
    def issue(code, severity, message, source=None, item=None):
        result = {"code": code, "severity": severity, "message": message, "source": source}
        if item is not None and "id" in item:
            result.update(item_id=str(item["id"]),
                          area=source.get("area", "administrative"), section=source.get("section"))
        issues.append(result)

    important = [day for day in (today_value, room.get("submission_date"), room.get("opening_date")) if day]
    validation_date = max(important)
    if room.get("submission_date") is None:
        issue("deadline", "blocker", "Date de remise non établie.")
    elif room["submission_date"] < today_value:
        issue("deadline", "blocker", "Date de remise dépassée.")
    if room.get("opening_date") is None:
        issue("opening", "warning", "Date d’ouverture non établie.")
    if not room.get("scope_reviewed") or not items:
        issue("scope", "blocker", "Valider le périmètre et la liste des pièces à partir du DCE.")
    for item in items:
        source = item["source"]
        if item["stage"] == "after_selection" or source.get("exempt") or source.get("guidance") or source.get("applicable") is False or source.get("mandatory") is False:
            continue
        if source.get("condition") and source.get("applicable") is None:
            issue("piece", "blocker", item["title"] + " · applicabilité à préciser.", source, item)
            continue
        status = document_status(item if item.get("document_version_id") else None, validation_date)
        check=item["source"].get("check")
        if item["stage"] == "unclassified":
            issue("stage", "blocker", item["title"] + " · étape de remise à préciser.", item["source"], item)
        elif check == "line_technical":
            if not lines:
                issue("technical_sheet","blocker","Articles à identifier dans le bordereau.", item["source"], item)
            for line in lines:
                if not line.get("technical_reviewed") or document_status(line.get("technical_version"), validation_date) not in {"valid","expiring"}:
                    issue("technical_sheet","blocker",f"Article {line['number']} · fiche technique à vérifier.",item["source"], item)
        elif item["source"].get("section"):
            if not item.get("section_approved"):
                issue("proposal_section", "blocker", item["title"] + " · section à rédiger et à vérifier.", item["source"], item)
        elif item["source"].get("reference_threshold"):
            if not item.get("reference_versions"):
                issue("reference_evidence", "blocker", item["title"] + " · références au seuil à vérifier dans l’analyse.", item["source"], item)
        elif check in {"authority","guarantee"} and item.get("document_type")!=check:
            issue(check,"blocker",item["title"] + " · justificatif correspondant requis.",item["source"], item)
        elif item["source"].get("category") == "submission" and not item["source"].get("document_type") and item.get("confirmation") == "reviewed" and (item.get("comments") or "").strip():
            continue
        elif status not in {"valid", "expiring"} or item.get("confirmation") != "reviewed":
            issue("piece", "blocker", item["title"] + " · pièce à joindre ou à contrôler (" + status + ").", item["source"], item)
    if not pricing["complete"]:
        issue("pricing", "blocker", "Chiffrage incomplet. Vérifier les quantités, prix HT et taux de TVA.")
    return issues
