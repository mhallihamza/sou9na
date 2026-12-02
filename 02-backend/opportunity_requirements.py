"""Extract report requirements and their locators from the archived tender documents."""

import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from itertools import takewhile
from pathlib import PurePosixPath
from unicodedata import normalize

from submission_evidence import electronic_submission, notice_delivery, technical_delivery


def folded(text):
    return normalize("NFKD", text.casefold().replace("’", "'")).encode("ascii", "ignore").decode()


def delay_penalty(text):
    """Only expose terms that the extracted clause explicitly establishes."""
    clause = " ".join(text.casefold().split())
    normalized = folded(clause)
    number = r"(\d{1,3}(?:[,.]\d{1,3})?)"
    unit = r"(‰|%|pour mille\b|pour cent\b|/\s*1000\b)"
    day = r"par jour(?:nee|née)?(?: calendaire)?(?: de retard)?"
    rate = rf"\b{number}\s*\)?\s*(?:/\s*(?=[‰%]))?{unit}"
    daily = re.search(rf"{day}[^.;!?%‰]{{0,130}}?{rate}", clause)
    if not daily:
        daily = re.search(rf"{rate}[^.;!?%‰]{{0,85}}?{day}", clause)
    cap = re.search(
        rf"(?:plafonn[ée]e?s?\s+(?:à|a)|plafond(?:\s+cumul[ée])?\s+(?:est\s+(?:fix[ée]\s+[àa]|de)|de)"
        rf"|(?:ne\s+)?(?:peut|pourra)\s+(?:pas\s+)?(?:dépasser|depasser|excéder|exceder))"
        rf"\s+[^.;%‰]{{0,54}}?\b{number}\s*(?:%|pour cent\b)", clause,
    )
    units = {"‰": "‰", "pour mille": "‰", "%": "%", "pour cent": "%"}
    return {
        "daily_rate": float(daily[1].replace(",", ".")) if daily else None,
        "daily_unit": units.get(daily[2], "‰") if daily else None,
        "cap_percent": float(cap[1].replace(",", ".")) if cap else None,
        "calendar_days": bool(daily and "par jour calendaire" in daily[0]),
        "contract_amount": bool(daily and re.search(r"du montant du march[eé]", clause[daily.end():daily.end() + 100])),
        "global_delay_only": bool(re.search(r"si le retard affecte le delai global", normalized)),
        "termination_at_cap": bool(re.search(r"(?:lorsque|quand) le plafond[^.]{0,120}atteint[^.]{0,140}resilier", normalized)),
    }


_PAGE = re.compile(r"----- PAGE (\d+) -----")
_ARTICLE = re.compile(r"^article\s+(\d{1,3})\s*[.:\-–\s]+\s*(\S.*)$", re.I)
_LOT = re.compile(r"^[\s•▪–-]*lot\s*(?:n[°o.]?\s*)?(\d{1,3})\s*[:.–-]", re.I)
_ROW = re.compile(r"^(\d{1,4})[ \t]+(.+?)[ \t]+(\d+(?:[,.]\d+)?)(?:[ \t]+-+)?$")
_HEADING = re.compile(r"^(?:articles?|prix\s+n\W*|n\W+prix)\s+designation\b.{0,65}\b(?:quantite|qte)\b")
_ROW_WITH_UNIT = re.compile(
    r"^(?:(\d{1,4})\s+)?(.*?)\s*(?:\b(?:u|unite|ens|ensemble|forfait|kg|m[²³23]?|ml|lot))\s+"
    r"(\d+(?:[,.]\d+)?)(?:\s+-+)?$", re.I,
)
_PRICE_SCHEDULE = re.compile(r"(?<![a-z])(?:bpde|bdpe|bpd[e]?|bpu|bordereau)(?![a-z])")
_QUANTITY = re.compile(r"(?:\d+|\d{1,3}(?:[ \u00a0\u202f]\d{3})+)(?:[.,]\d+)?")
_LOT_FILE = re.compile(r"(?:^|[_ .–-])lot[_ .–-]*(?:n[°o.]?[_ .–-]*)?(\d{1,3})(?=\D|$)", re.I)
_QUALIFICATION_LOT = re.compile(
    r"^[\s•▪–-]*(?:pour\s+le\s+)?lot\s*(?:n[°ºo.]?\s*)?(\d{1,3})\s*(?:[:.–-]|$)", re.I
)
_ELIGIBILITY = re.compile(r"conditions? re[cq]+uises? (?:des|pour les) concurrents|qualifications?|classification|agrement|certifications? exige")
_SUBMISSION = re.compile(r"pieces justificatives a fournir|pieces justifiant les capacites|(?:presentation|contenu|composition) des dossiers? des concurrents")
_PENALTY_HEADING = re.compile(r"\bpenalites?\b.{0,55}\bretards?\b|\bretards?\b.{0,40}\bpenalites?\b")
_BIDDER_NOTE = re.compile(r"\b(?:une )?note (?:indiquant|decrivant|presentant) les moyens humains et techniques (?:du concurrent|de l'entreprise)\b")
_REFERENCE_THRESHOLD = re.compile(
    r"\battestations? dont le montant est superieur(?:e)? ou egal(?:e)? a\s+(\d{1,3})\s*%\s*"
    r"du montant de l[' ]estimation\s*\(minimum\s+(\d{1,3})\s+attestations?\)"
)
_TECH_DOCUMENTATION = re.compile(r"(?:depot|presentation).{0,45}documentation technique")
_TECH_SPECS = re.compile(r"prescriptions techniques|specifications techniques")
_SPECS_END = re.compile(r"^page\s+\d+\s*(?:et\s+)?derniere\b|^(?:annexe|bordereau des prix|signe par)\b")
_QUALIFICATION_CODE = re.compile(
    r"\b(?:iso(?:\s*/\s*iec)?\s*\d{4,5}(?::\d{4})?|"
    r"(?:qualification|agrement)\s*(?:n[°o.]?\s*)?[: ]\s*([a-z]{1,4}(?:[.-]?\d+)+))\b", re.I
)
_NO_QUALIFICATION = re.compile(
    r"\b(?:aucun(?:e)? (?:qualification|classification|agrement)(?: (?:particuliere?|specifique))? "
    r"(?:n'est |n.est )?(?:exigee?|requis(?:e)?)|(?:qualification|agrement)\s*:\s*(?:neant|sans objet))\b"
)
_TECHNICAL_CONDITION = re.compile(r"\b(?:certificat(?:ion)?|classification|agrement|qualification|references?\s+(?:de |similaires)|experience|attestations?\s+de\s+reference|capacites?\s+techniques?)\b")
_MANDATORY = re.compile(r"\b(?:doit|doivent|exige[es]*|requis[es]*|obligatoires?|disposer de|titulaire de|sont tenus?)\b")
_REQUIRED_HEADING = re.compile(r"\b(?:qualifications?|agrements?|certifications?)\s+(?:exige[es]*|requis[es]*|obligatoires?)\b")
_SUBSECTION = (
    (r"^i\.\s*le premier dossier", "Pièces signées et premier dossier électronique"),
    (r"^a[.)]\s*le dossier administratif", "Pièces administratives demandées"),
    (r"^1\s*[-.)]\s*pour chaque concurrent", "Pièces administratives au dépôt"),
    (r"^2\s*[-.)]\s*pour le concurrent auquel", "Pièces demandées à l’attributaire pressenti"),
    (r"^(?:b\s*[./)-]+\s*(?:le |un )?dossier technique|le dossier technique(?: electronique)? comprend)",
     "Capacités et contenu du dossier technique"),
    (r"^cps et rc\s*:", "CPS et RC signés"),
    (r"^(?:(?:ii\.\s*)?le deuxieme dossier|c\s*[./)-]+\s*(?:l'|une )?offre financiere)", "Pièces de l’offre financière"),
)


@dataclass
class Clause:
    article: str | None
    heading: str
    lines: list


def _lines(document):
    page = None
    first = False
    for raw in (document.get("extracted_text") or "").splitlines():
        clean = " ".join(raw.split())
        if marker := _PAGE.fullmatch(clean):
            page = int(marker[1])
            first = True
        elif clean and not re.match(r"^(?:CPS|RC) AO SIMPLIFI[EÉ]\b", clean, re.I):
            if not first or clean != str(page):
                yield page, raw.strip(" \r") if "\t" in raw else clean
            first = False


def _clauses(lines):
    current = None
    for page, line in lines:
        heading = _ARTICLE.match(line)
        if heading and not folded(heading[2]).startswith(("du decret", "de la loi", "de l'arrete")):
            if current:
                yield current
            current = Clause(heading[1], heading[2], [])
        elif current:
            current.lines.append((page, line))
    if current:
        yield current


def _pages(lines):
    values = sorted({page for page, _ in lines if page is not None})
    if not values:
        return None
    if len(values) > 1 and values == list(range(values[0], values[-1] + 1)):
        return f"{values[0]}–{values[-1]}"
    return ", ".join(map(str, values))


def _text(lines):
    paragraphs = []
    for _, line in lines:
        bullet = re.match(r"^[▪•◦o-]\s+", line)
        if bullet or re.match(r"^(?:\d+\.\s|[a-z][.)])", line) or not paragraphs:
            paragraphs.append(line[bullet.end():] if bullet else line)
        else:
            paragraphs[-1] += " " + line
    return " • ".join(paragraphs)


def _item(offer, title, text, document=None, article=None, lines=(), status="document"):
    return {
        "status": status, "title": title, "action": text,
        "source": {
            "reference": offer["source_ref"], "url": offer.get("url"),
            "filename": document.get("filename") if document else None,
            "article": f"Article {article}" if article else None, "pages": _pages(lines),
        },
    }


def _parts(clause):
    title, lines = "Pièces justificatives à fournir", []
    for page, line in clause.lines:
        key = folded(line)
        match = next((label for pattern, label in _SUBSECTION if re.match(pattern, key)), None)
        if match:
            if lines:
                yield title, lines
            title, lines = match, []
            if title == "Capacités et contenu du dossier technique":
                lines.append((page, line))
        elif lines or not re.match(r"^du present decret\s*:\s*$", key):
            lines.append((page, line))
    if lines:
        yield title, lines


def _technical_actions(offer, doc, article, lines, lot):
    text = folded(_text(lines))
    if _BIDDER_NOTE.search(text) and (_MANDATORY.search(text) or re.search(r"dossier technique(?: electronique)? comprend", text)):
        yield {
            **_item(offer, "Note sur les moyens humains et techniques",
                    "Préparer une note décrivant les moyens humains et techniques mobilisables pour ce marché.",
                    doc, article, lines),
            "category": "technical_proof", "lot": lot,
        }
    if threshold := _REFERENCE_THRESHOLD.search(text):
        percent, count = threshold.groups()
        yield {
            **_item(offer, "Attestations de référence pour prestations similaires",
                    f"Réunir au moins {count} attestations. Le RC exige que chacune atteigne {percent} % de l’estimation.",
                    doc, article, lines),
            "category": "technical_references", "lot": lot,
            "reference_requirement": {
                "minimum_count": int(count), "estimate_percent": int(percent),
                "public_issuer": bool(re.search(r"(?:maitres? d'ouvrages?|organismes?|administrations?) publics?", text)),
                "details_required": all(part in text for part in (
                    "nature des prestations", "montant", "annee de realisation", "qualite du signataire", "appreciation",
                )),
            },
        }


def _rows(lines, lot_number=None, *, unresolved=None):
    table = False
    with_unit = False
    pending = None
    for page, line in lines:
        if scope := _LOT.match(line):
            if pending and unresolved is not None:
                unresolved[lot_number].add(pending[0])
            pending = None
            lot_number = int(scope[1])
            table = False
        elif _HEADING.match(folded(line)):
            table = True
            with_unit = bool(re.search(r"\bunite\b", folded(line)))
        elif table and lot_number and with_unit:
            if line.isdigit():
                if pending and unresolved is not None:
                    unresolved[lot_number].add(pending[0])
                pending = (line, page, [])
                continue
            if row := _ROW_WITH_UNIT.fullmatch(line):
                number, label, quantity = row.groups()
                if number and label:
                    if pending and unresolved is not None:
                        unresolved[lot_number].add(pending[0])
                    yield lot_number, page, number, label.strip(), quantity
                    pending = None
                elif pending:
                    description = " ".join([*pending[2], label.strip()]).strip()
                    if description:
                        yield lot_number, pending[1], pending[0], description, quantity
                        pending = None
                continue
            if row := re.match(r"^(\d{1,4})\s+(\D.+)", line):
                if pending and unresolved is not None:
                    unresolved[lot_number].add(pending[0])
                pending = (row[1], page, [row[2]])
            elif pending and len(pending[2]) < 6:
                pending[2].append(line)
            else:
                table = False
        elif table and lot_number and (row := _ROW.fullmatch(line)):
            yield lot_number, page, row[1], row[2], row[3]
        elif table and lot_number and unresolved is not None and (row := re.match(r"^(\d{1,4})\s+\D", line)):
            unresolved[lot_number].add(row[1])
        elif table and not line.isdigit():
            table = False
    if pending and unresolved is not None:
        unresolved[lot_number].add(pending[0])


def _columns(lines, lot_number, unresolved):
    """Read spreadsheet or PDF/OCR rows with explicit column boundaries."""
    indices = None
    for page, line in lines:
        if scope := _LOT.match(line):
            lot_number = int(scope[1])
            indices = None
            continue
        if "\t" not in line:
            continue
        cells = [cell.strip() for cell in line.split("\t")]
        labels = [folded(cell) for cell in cells]
        article = next((i for i, cell in enumerate(labels)
                        if re.fullmatch(r"(?:articles?|art\.?|n\W*(?:(?:de )?prix|(?:d.')?ordre)?|prix n\W*)", cell)), None)
        description = next((i for i, cell in enumerate(labels)
                            if re.search(r"\b(?:designation[s]?|desingnation[s]?|libelle|description)\b", cell)), None)
        quantity = next((i for i, cell in enumerate(labels)
                         if re.match(r"^(?:quantites?\b|qte?s?\.?$|qtes?)", cell)), None)
        if None not in (article, description, quantity):
            indices = (article, description, quantity)
            continue
        if not indices or not lot_number or len(cells) <= max(indices):
            continue
        number, label, amount = (cells[i] for i in indices)
        if not re.fullmatch(r"\d{1,4}", number) or not label or not re.search(r"[^\W\d_]", label):
            continue
        if not _QUANTITY.fullmatch(amount):
            unresolved[lot_number].add(number)
            continue
        yield lot_number, page, number, label, amount


def _quantity_value(amount):
    return Decimal("".join(amount.split()).replace(",", "."))


def _qualification_evidence(offer, doc, clause, file_lot, technical=False):
    by_lot = defaultdict(list)
    lot = file_lot
    for page, line in clause.lines:
        if scope := _QUALIFICATION_LOT.match(line):
            lot = int(scope[1])
            line = line[scope.end():].strip()
        if line:
            by_lot[lot].append((page, line))
    for lot, lines in by_lot.items():
        body = folded(_text(lines).replace(" • ", "; "))
        keys = []
        unresolved = False
        for statement in re.split(r"(?<=[.;])\s+|\s+•\s+", body):
            if _NO_QUALIFICATION.search(statement):
                continue
            codes = [match[1] or match[0] for match in _QUALIFICATION_CODE.finditer(statement)]
            mandatory = _MANDATORY.search(statement) or _REQUIRED_HEADING.search(folded(clause.heading))
            if codes and mandatory and not re.search(r"\b(?:ou|equivalent|facultatif|non exige|n.est pas|lots?\s+n?[°o.]?\s*\d)\b", statement):
                keys.extend(code.upper() for code in codes)
                unresolved |= bool(re.search(r"\b(?:classe|categorie|references?|experience)\b", statement))
            elif _TECHNICAL_CONDITION.search(statement) and (not technical or _MANDATORY.search(statement)):
                unresolved = True
        explicit_none = bool(_NO_QUALIFICATION.search(body))
        if technical and not (keys or unresolved or explicit_none):
            continue
        yield {
            "lot": lot, "keys": keys, "manual": False,
            "explicit": bool(keys) or explicit_none, "unresolved": unresolved,
            **_item(offer, "Qualifications et conditions", _text(lines), doc, clause.article, lines),
        }


def decision_evidence(offer, documents):
    qualifications = []
    actions = build_requirements(offer, documents, qualifications=qualifications)
    numbers = [lot["number"] for lot in offer.get("lots", [])] or [None]
    amended = any(item["title"].startswith("Portée du rectificatif") for item in actions)
    result = {}
    for number in numbers:
        entries = [item for item in qualifications if item["lot"] is None or item["lot"] == number]
        keys = sorted({key for item in entries for key in item["keys"]})
        scoped = [item for item in actions if item.get("lot") in (None, number)]
        result[number] = {
            "qualification_keys": keys,
            "qualification_complete": any(item["explicit"] for item in entries)
            and not any(item["unresolved"] for item in entries) and not amended,
            "qualification_manual": not keys and not amended and any(item["manual"] for item in entries),
            "qualification_references": not keys and not amended
            and any(item.get("category") == "technical_references" for item in scoped),
            "qualification_sources": [{"source": item["source"], "text": item["action"]} for item in entries],
            "checklist": not amended and any(item.get("category") == "submission" for item in scoped),
            "quantities": not amended and any(item.get("category") == "quantities" for item in scoped)
            and not any(item.get("category") == "quantity_conflict" for item in scoped),
            "scope_text": " ".join(item["action"] for item in scoped if item.get("category") == "quantities"),
        }
    return result


def build_requirements(offer, documents, *, qualifications=None):
    actions, pending = [], []
    seen_clauses = set()
    found = set()
    lot_rows = defaultdict(dict)
    alternatives = defaultdict(dict)
    conflicts = defaultdict(set)
    unresolved_rows = defaultdict(set)
    quantity_locators = defaultdict(list)
    for doc in documents:
        name = doc.get("filename") or ""
        if doc.get("doc_type") == "ADDITIF" or re.search(r"additif|rectificatif", name, re.I):
            body = folded(doc.get("extracted_text") or "")
            if not body or re.search(r"qualific|capacites|dossier (?:administratif|technique)|piece|lot|quantite|depot|remise|ouverture|seance|delai|documentation technique", body):
                reason = ("Le texte de ce rectificatif n’est pas lisible dans l’archive." if not body else
                          "Le rectificatif peut modifier les exigences ou les lots. Les passages remplacés ne sont pas tous rattachés aux articles d’origine.")
                pending.append(_item(offer, f"Portée du rectificatif · {name}", reason, doc, status="verify"))
            continue
        lines = list(_lines(doc))
        if re.match(r"avis(?:\b|_)", PurePosixPath(name.replace("\\", "/")).name, re.I) or doc.get("doc_type") == "AVIS":
            by_page = defaultdict(list)
            for line in lines:
                by_page[line[0]].append(line)
            for page_lines in by_page.values():
                notice = _text(page_lines)
                if delivery := notice_delivery(notice, folded, offer.get("deadline")):
                    actions.append({**_item(offer, "Lieu de remise de la documentation technique", notice,
                                            doc, lines=page_lines, status="published"),
                                    "category": "technical_delivery_notice", "delivery_notice": delivery,
                                    "technical_delivery": delivery.pop("modes", None)})
                if electronic := electronic_submission(folded(notice)):
                    actions.append({**_item(offer, "Dépôt électronique des offres", notice,
                                            doc, lines=page_lines, status="published"),
                                    "category": "electronic_submission", "electronic_submission": electronic})
        file_scope = _LOT_FILE.search(name)
        file_lot = int(file_scope[1]) if file_scope else None
        only_lot = not offer.get("multi_lot") and len(offer.get("lots") or ()) <= 1
        default_lot = file_lot or ((offer.get("lots") or [{"number": 1}])[0]["number"] if only_lot else None)
        schedule = _PRICE_SCHEDULE.search(folded(PurePosixPath(name.replace("\\", "/")).name))
        if default_lot:
            for page, line in lines:
                if folded(line).startswith("bordereau des prix") and page is not None:
                    quantity_locators[default_lot].append((doc, page))
        for lot, page, number, label, quantity in _columns(lines, default_lot, unresolved_rows):
            previous = alternatives[lot].setdefault(number, (page, label, quantity, doc, None))
            if _quantity_value(previous[2]) != _quantity_value(quantity):
                conflicts[lot].add(number)
        if schedule:
            for lot, page, number, label, quantity in _rows(lines, default_lot, unresolved=unresolved_rows):
                previous = alternatives[lot].setdefault(number, (page, label, quantity, doc, None))
                if _quantity_value(previous[2]) != _quantity_value(quantity):
                    conflicts[lot].add(number)
        for clause in _clauses(lines):
            key = folded(clause.heading)
            source = (doc, clause.article)
            groups = []
            if re.search(r"(?:depot|remise) des (?:plis|offres)", key):
                body = _text(clause.lines)
                if electronic := electronic_submission(folded(body)):
                    actions.append({**_item(offer, "Dépôt électronique des offres", body, *source,
                                            clause.lines, status="published"),
                                    "category": "electronic_submission", "lot": file_lot,
                                    "electronic_submission": electronic})
            if _ELIGIBILITY.search(key) and clause.lines:
                groups = [(f"Qualifications et conditions · {clause.heading}", clause.lines)]
                found.add("qualifications")
                if qualifications is not None:
                    qualifications.extend(_qualification_evidence(offer, doc, clause, file_lot))
            elif _SUBMISSION.search(key) and clause.lines:
                groups = list(_parts(clause))
                found.add("documents")
                if qualifications is not None:
                    technical_sections = [content for title, content in groups if title == "Capacités et contenu du dossier technique"]
                    for content in technical_sections or [clause.lines]:
                        qualifications.extend(_qualification_evidence(
                            offer, doc, Clause(clause.article, clause.heading, content), file_lot, technical=True,
                        ))
                for title, subsection in groups:
                    if title != "Capacités et contenu du dossier technique":
                        continue
                    for proof in _technical_actions(offer, doc, clause.article, subsection, file_lot):
                        actions.append(proof)
                        if qualifications is not None and proof["category"] == "technical_proof":
                            qualifications.append({**proof, "lot": file_lot, "keys": [], "explicit": False,
                                                   "unresolved": False, "manual": True})
            elif _TECH_DOCUMENTATION.search(key):
                relevant = []
                for page, line in clause.lines:
                    if folded(line).startswith("a leur reception"):
                        break
                    relevant.append((page, line))
                groups = [("Documentation technique par article", relevant)]
            elif _PENALTY_HEADING.search(key):
                content = list(takewhile(
                    lambda entry: not folded(entry[1]).startswith("bordereau des prix"),
                    clause.lines,
                ))
                groups = [("Pénalités de retard prévues par le dossier", content)]
            elif re.search(r"consistance|detail des (?:lots|fournitures)|designation des", key):
                for lot, page, number, label, quantity in _rows(clause.lines, default_lot, unresolved=unresolved_rows):
                    old = lot_rows[lot].setdefault(number, (page, label, quantity, *source))
                    if _quantity_value(old[2]) != _quantity_value(quantity):
                        conflicts[lot].add(number)
            elif _TECH_SPECS.search(key):
                by_lot = defaultdict(list)
                lot = None
                for page, line in clause.lines:
                    if _SPECS_END.match(folded(line)):
                        break
                    if scope := _LOT.match(line):
                        lot = int(scope[1])
                    if lot:
                        by_lot[lot].append((page, line))
                for lot, spec_lines in by_lot.items():
                    actions.append(_item(offer, f"Lot {lot} · prescriptions techniques",
                                         f"Caractéristiques contractuelles des articles composant le lot {lot}.",
                                         *source, spec_lines))
            for title, content in groups:
                if not content:
                    continue
                text = _text(content)
                if folded(text) not in seen_clauses:
                    seen_clauses.add(folded(text))
                    action = _item(offer, title, text, *source, content)
                    if title == "Pénalités de retard prévues par le dossier":
                        action["penalty"] = delay_penalty(text)
                    if _ELIGIBILITY.search(key):
                        action.update(category="eligibility", lot=file_lot)
                    if _SUBMISSION.search(key):
                        action.update(category="submission", lot=file_lot)
                    if _TECH_DOCUMENTATION.search(key) and (delivery := technical_delivery(folded(text))):
                        action.update(category="technical_delivery", lot=file_lot, technical_delivery=delivery)
                    actions.append(action)

    scope = {lot["number"] for lot in offer.get("lots", [])} | lot_rows.keys() | alternatives.keys() | unresolved_rows.keys()
    if not scope and offer["opportunity_type"] == "appel_offres" and not offer.get("multi_lot"):
        scope = {1}
    for lot in sorted(scope):
        rows = lot_rows.get(lot, {})
        alternate = alternatives.get(lot, {})
        conflicts[lot].update(number for number in rows.keys() & alternate.keys()
                              if _quantity_value(rows[number][2]) != _quantity_value(alternate[number][2]))
        rows = {**alternate, **rows}
        missing = unresolved_rows[lot] - rows.keys()
        if missing:
            pending.append({**_item(offer, f"Lot {lot} · quantités non établies",
                                     f"Quantité illisible pour les articles {', '.join(sorted(missing, key=int))}.",
                                     status="verify"), "category": "quantity_conflict", "lot": lot if offer.get("lots") else None})
        if conflicts[lot]:
            disputed = ", ".join(sorted(conflicts[lot], key=int))
            pending.append({**_item(offer, f"Lot {lot} · quantités divergentes",
                                 f"Les pièces donnent des quantités différentes pour les articles {disputed}.",
                                 status="verify"), "category": "quantity_conflict", "lot": lot if offer.get("lots") else None})
            rows = {number: row for number, row in rows.items() if number not in conflicts[lot]}
        if not rows:
            if not conflicts[lot] and not missing:
                locator = quantity_locators[lot]
                document, page = locator[-1] if locator else (None, None)
                reason = ("Le bordereau est repéré à cette page, mais ses colonnes n’ont pas pu être lues de façon fiable."
                          if document else "Aucune colonne de quantités exploitable n’a été identifiée dans les pièces analysées.")
                pending.append({**_item(offer, f"Lot {lot} · quantités non établies", reason, document,
                                        lines=[(page, "")], status="verify"),
                                "lot": lot if offer.get("lots") else None})
            continue
        by_page = defaultdict(list)
        for number, (page, label, quantity, doc, article) in rows.items():
            by_page[page, doc.get("filename"), article].append(f"{number}. {label} × {quantity}")
        for index, ((page, filename, article), items) in enumerate(by_page.items(), 1):
            suffix = f" · p. {page}" if page is not None and len(by_page) > 1 else (f" · partie {index}" if len(by_page) > 1 else "")
            actions.append({**_item(offer, f"Lot {lot} · articles et quantités{suffix}", " • ".join(items),
                                    {"filename": filename}, article, [(page, "")]),
                            "category": "quantities", "lot": lot if offer.get("lots") else None,
                            "article_count": len(items) if not missing and not conflicts[lot] else None})
    if offer["opportunity_type"] != "bon_commande":
        for category, title in (("qualifications", "Qualifications non établies"), ("documents", "Pièces à remettre non établies")):
            if category not in found and not (category == "qualifications" and any(
                action.get("category") == "technical_proof" for action in actions
            )):
                pending.append(_item(offer, title,
                                     "Aucun passage lisible des pièces archivées ne permet d’établir cette liste pour l’appel d’offres.",
                                     status="verify"))
        if offer.get("multi_lot") and not scope:
            pending.append(_item(offer, "Périmètre des lots non établi",
                                 "L’allotissement est signalé, mais aucun tableau lisible ne permet d’identifier les lots et leurs articles.",
                                 status="verify"))
    return actions + pending
