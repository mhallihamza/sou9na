"""Extract sourced, lot-scoped terms from public consultation documents."""

import re
import unicodedata
from decimal import Decimal

_FRENCH_FOLD = str.maketrans({
    char: unicodedata.normalize("NFD", char)[0].lower()
    for char in "ÀÂÄÇÉÈÊËÎÏÔÖÙÛÜŸàâäçéèêëîïôöùûüÿ"
} | {"’": "'", "º": "°", "İ": "i"})

def normalized(value):
    # Preserve offsets so excerpts and PDF pages still refer to the raw text.
    return str(value or "").translate(_FRENCH_FOLD).lower()


_LOT = r"(?<![A-Za-z0-9])lot[ \t]*(?:n[°o.]?[ \t]*)?(\d{1,3})(?!\d)"
_LOT_TITLE = re.compile(rf"{_LOT}[ \t]*[-–:.)|][ \t]*([^\n;]+)", re.I)
_DOC_LOT_TITLE = re.compile(rf"^\s*[•–-]?[ \t]*{_LOT}[ \t]*[-–:.)|][ \t]*([^\n;]+)", re.I | re.M)
_TITLE_CONTINUATION = re.compile(r"\n[ \t]*([a-zàâäçéèêëîïôöùûüÿ][^\n;]{0,100})(?=\n|$)")
_LOT_HEADING = re.compile(rf"^[ \t]*[•–-]?[ \t]*{_LOT}[ \t]*[:–.-]", re.M)
_CENTS = r"(?:[ \t]*[,.][ \t]*\d{1,2})?"
_NUMBER = rf"((?:\d{{1,3}}(?:[ .\u00a0\u202f]\d{{3}})+|\d+){_CENTS})"
_AMOUNT = re.compile(rf"(?<!\d){_NUMBER}\s*(?:mad|dhs?|dirhams)\b", re.I)
_WRAPPED_AMOUNT = re.compile(
    rf"(?<!\d)((?:\d{{1,3}}(?:(?:[ \t\r\n]+|\.)\d{{3}})+|\d+){_CENTS})\s*(?:mad|dhs?|dirhams)\b", re.I,
)
_CELL_AMOUNT = re.compile(rf"{_NUMBER}(?:\s*(?:mad|dhs?|dirhams))?(?:\s*(?:ttc|ht))?", re.I)
_FIELDS = re.compile(
    r"(?P<estimate_mad>\bestimation\b|\bmontant (?:estimatif|previsionnel)\b)"
    r"|(?P<guarantee_mad>\bcaution(?:nement)? provisoire\b)"
    r"|(?P<stop>\bcaution(?:nement)? definitif\b|\bdate (?:et heure )?limite\b"
    r"|\ble contenu,? la presentation\b|\bprix de reference\b)", re.I,
)
_EXECUTION = re.compile(r"\b(?:delai|duree)\s+(?:(?:global|total|contractuel)\s+)?(?:d[' ]execution|de livraison)\b", re.I)
_DURATION = re.compile(r"(?<!\d)(\d{1,4})\s*\)?\s*(jours?|semaines?|mois)\b(?:\s+(ouvres?|ouvrables?|calendaires?))?", re.I)
_MULTI = re.compile(r"\b(?:en|alloti en)\s+([2-9]|[1-9]\d{1,2}|deux|trois|quatre|cinq|six|sept|huit|neuf|dix)(?:\s*\(\d+\))?\s+lots\b")
_COUNTS = dict(zip(("deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix"), range(2, 11)))
_SHARED = re.compile(r"\bpour\s+(?:chaque lot|chacun des lots|(?:tous )?les (?:deux |trois |quatre |\d+\s+)?lots)\b")
_PAGE = re.compile(r"----- PAGE (\d+) -----", re.I)
_ARTICLE = re.compile(r"\barticle\s+(\d+)\s*[.:]", re.I)
_LOT_FILE = re.compile(r"(?<![a-z0-9])lot[\s_.-]*(?:n[°o.]?[\s_.-]*)?([0-9]{1,3})(?![0-9])", re.I)
_CPS_FILE = re.compile(r"(?<![a-z0-9])cps(?![a-z0-9])|cahier des prescriptions", re.I)
_CPS_COVER = re.compile(r"cahier\s+des\s+prescriptions\s+speciales")
_PV_COVER = re.compile(r"extrait\s+du\s+proces.?verbal")
_AMOUNT_HEADER = re.compile(r"\b(estimation|caution(?:nement)?)\b[^|\t\n]{0,55}\ben chiffres?\b")
_NUMERIC_LOT_HEADER = re.compile(r"(?:n[°o.]\s*)?lot(?:\s*n[°o.])?")
_NUMERIC_PDF_ROW = re.compile(
    r"^\s*\[?(\d{1,3})[ \t]+(?:[|\[\]_]\s*)*((?:\d{1,3}(?:[ .]\d{3})+|\d+)[,.]\d{2})"
    r"\s*(?:[|\[{]\s*|(?=[a-z]))[^\n\d]{0,145}\bdirhams?\b", re.I,
)
_COMPACT_TAB_ROW = re.compile(r"\t\t(\d{1,3})\t([^\n]*?)(?=\t\t|\n|$)")
_FLAT_TABLE_HEADER = re.compile(r"(?m)^[ \t]*lot[ \t]*\n[ \t]*objet\s+montant de l'estimation\s+cautionnement\s+provisoire[ \t]*$")
_FLAT_LOT_ROW = re.compile(r"(?m)^[ \t]*(\d{1,3})[ \t]*$")
_FLAT_TABLE_END = re.compile(r"\ble contenu,? la presentation\b|\bdate (?:et heure )?limite\b")
_LINE_AMOUNT = re.compile(rf"(?m)^[ \t]*{_NUMBER}[ \t]*(?:dhs?|mad|dirhams)\b")
_FIXED_EXECUTION = re.compile(
    r"\b(?:le\s+delai\s+(?:(?:global|contractuel|total)\s+)?(?:d'execution|de livraison)|"
    r"la\s+duree\s+d'execution)\b[^.;]{0,110}?\b(?:fix[eé]|est\s+(?:de\b|d'|du\b))"
)
_START_ORDER = re.compile(r"ordre\s+(?:de\s+)?service")
_SCOPED_GUARANTEE = re.compile(r"\b(?:le\s+)?caution(?:nement)? provisoire (?:est\s+)?fix[eé]\b[^.;\n]{0,72}")
_NO_GUARANTEE = re.compile(r"\b(?:aucun(?:e)? caution(?:nement)? provisoire n'est (?:prevu|exige)e?|"
                           r"(?:le |la )?caution(?:nement)? provisoire (?:n'est pas (?:prevu|exige)e?|[:–-]\s*neant)|"
                           r"les concurrents sont dispenses de fournir un cautionnement provisoire)\b")
_COMMON_EXECUTION = re.compile(
    r"(?:l'execution des livraisons s'etalera sur un delai de\s*|"
    r"le present marche est conclu pour une duree de\s*)"
)
_AMENDMENT = re.compile(
    r"(?m)^[ \t]*[-•]?[ \t]*(?:le\s+)?(?:montant\s+(?:de\s+l'|du\s+|de\s+la\s+))?"
    r"(?P<field>estimation|caution(?:nement)? provisoire)\s+(?:du|de)\s+"
    r"lot\s*(?:n[°o.]?|[©°])?\s*(?P<number>\d{1,3})(?!\d)\s+"
    r"est\s+(?:(?:passe|fixe|ramene)\s+a\s*:?\s*)?(?=\d)"
)


def _money(raw):
    raw = re.sub(r"[\s\u202f\u00a0]", "", raw)
    suffix = re.search(r"[,.](\d{1,2})$", raw)
    whole = raw[:suffix.start()] if suffix else raw
    amount = Decimal(whole.replace(".", "")) + (Decimal("0." + suffix[1]) if suffix else 0)
    return float(amount)


def _amount_in(text, pattern=_AMOUNT):
    for match in pattern.finditer(text):
        if not re.search(r"\d[ \t]*[,.][ \t]*$", text[:match.start()]):
            return match
    return None


def repair_stored_guarantee(lot):
    """Reconcile legacy zeros with a numeric citation for the same lot."""
    if lot.get("guarantee_mad") != 0:
        return lot
    readings = set()
    for source in (lot.get("sources") or {}).get("guarantee_mad", []):
        excerpt = normalized(source.get("excerpt"))
        heading = re.match(_LOT, excerpt)
        if heading and int(heading[1]) == lot["number"] and (amount := _amount_in(excerpt[heading.end():])):
            readings.add(_money(amount[1]))
    if any(readings):
        return {**lot, "guarantee_mad": next(iter(readings)) if len(readings) == 1 else None}
    return lot


def _source(document, raw, offset, excerpt):
    pages = list(_PAGE.finditer(raw, 0, offset))
    articles = list(_ARTICLE.finditer(raw, 0, offset))
    return {
        "document": document.get("filename"),
        "document_id": document.get("id"),
        "page": int(pages[-1][1]) if pages else None,
        "article": articles[-1][1] if articles else None,
        "excerpt": " ".join(excerpt.split())[:250],
    }


def _candidate_title(value):
    title = " ".join(value.strip(" -:.;").split())
    if not re.search(r"[A-Za-zÀ-ÿ\u0600-\u06ff]", title) or re.match(
        r"(?:\d|\b(?:néant|sans caution|délai)\b)", title, re.I,
    ):
        return ""
    return title[:220]


def is_multi_lot(tender):
    return bool(_MULTI.search(normalized(tender.get("objet")))) or sum(
        bool((m := _LOT_TITLE.search(label)) and _candidate_title(m[2]))
        for label in tender.get("lots") or ()
    ) > 1


def _numeric_amount(cell):
    cell = normalized(cell).strip()
    if amount := _CELL_AMOUNT.fullmatch(cell):
        return _money(amount[1])
    # Spreadsheet doubles may be serialized as, for example, 36750.000000000007.
    if re.fullmatch(r"\d+\.\d{3,17}", cell):
        exact = Decimal(cell)
        cents = exact.quantize(Decimal("0.01"))
        if abs(exact - cents) <= Decimal("0.000001"):
            return float(cents)
    return None


def _numbered_financial_tables(raw, text, document, declared_count):
    """Read a specified numeric column of a table whose row key is a bare lot number."""
    for header in re.finditer(r"(?m)^[^\n]*(?:en chiffres?|n°\s*lot)[^\n]*", text):
        fields = re.split(r"\t|\|", header[0])
        if len(fields) >= 2 and _NUMERIC_LOT_HEADER.fullmatch(fields[0].strip()):
            column = next(((i, m[1]) for i, cell in enumerate(fields) if (m := _AMOUNT_HEADER.search(cell))), None)
            if column is None:
                continue
            index, title = column
            field = "estimate_mad" if title == "estimation" else "guarantee_mad"
            if "\t\t" in header[0]:
                body = header.start() + header[0].index("\t\t")
                for row in _COMPACT_TAB_ROW.finditer(text, body, header.end()):
                    cells = row[2].split("\t")
                    if 0 < index <= len(cells) and (amount := _numeric_amount(cells[index - 1])) is not None:
                        yield int(row[1]), "", field, amount, _source(document, raw, row.start(), raw[row.start():row.end()])
                continue
            for row in re.compile(r"[^\n]+").finditer(text, header.end()):
                cells = row[0].split("|" if "|" in header[0] else "\t")
                key = cells[0].strip()
                if key.startswith("(dh") or _PAGE.fullmatch(row[0].strip()):
                    continue
                if index >= len(cells) or not re.fullmatch(r"\d{1,3}", key):
                    break
                if (amount := _numeric_amount(cells[index])) is not None:
                    yield int(key), "", field, amount, _source(document, raw, row.start(), raw[row.start():row.end()])
            continue
        if not re.fullmatch(r"\s*estimation en chiffres\s*", header[0]):
            continue
        signature = re.match(r"\n\s*n°\s*lot\s+\(dh\s*ttc\)\s+estimation en lettres[^\n]*", text[header.end():header.end() + 150])
        if not signature:
            continue
        if not declared_count:
            continue
        first = header.end() + signature.end()
        pages = [first, *(m.start() for m in _PAGE.finditer(text, first)), len(text)]
        for page_start, page_end in zip(pages, pages[1:]):
            rows = [(row, key) for row in re.finditer(r"[^\n]+", text[page_start:page_end])
                    if (key := _NUMERIC_PDF_ROW.match(row[0])) and 1 <= int(key[1]) <= declared_count]
            if len(rows) < 3:
                continue
            for row, key in rows:
                start = page_start + row.start()
                end = page_start + row.end()
                yield int(key[1]), "", "estimate_mad", _money(key[2]), _source(document, raw, start, raw[start:end])
        return


def _financial_tables(raw, document):
    """Read column-based avis tables when their headings and row alignment survive extraction."""
    if "\t" not in raw and "|" not in raw:
        return
    columns = {}
    for line in re.finditer(r"[^\n]+", raw):
        cells = [cell.strip() for cell in re.split(r"\t|\|", line[0])]
        if len(cells) < 3:
            if columns and line[0].strip():
                columns = {}
            continue
        headings = {}
        for index, cell in enumerate(cells):
            for field in _FIELDS.finditer(normalized(cell)):
                if field.lastgroup != "stop":
                    headings[field.lastgroup] = index
        if len(headings) == 2:
            columns = headings
            continue
        if not columns or max(columns.values()) >= len(cells):
            continue
        lot = re.search(_LOT, line[0], re.I)
        if not lot:
            columns = {}
            continue
        lot_cell = next((cell for cell in cells if re.search(_LOT, cell, re.I)), "")
        title = _LOT_TITLE.search(lot_cell)
        for field, index in columns.items():
            cell = cells[index]
            amount = _CELL_AMOUNT.fullmatch(normalized(cell))
            if amount or (field == "guarantee_mad" and normalized(cell) in {"neant", "non exigee"}):
                yield int(lot[1]), _candidate_title(title[2]) if title else "", field, (
                    _money(amount[1]) if amount else 0.0
                ), _source(document, raw, line.start(), line[0])


def _flat_notice_table(raw, text, document, count):
    if not (header := _FLAT_TABLE_HEADER.search(text)):
        return
    if not count and (declared := _MULTI.search(text[max(0, header.start() - 210):header.start()])):
        count = int(declared[1]) if declared[1].isdigit() else _COUNTS[declared[1]]
    if not count:
        return
    tail = text[header.end():header.end() + 6500]
    if end := _FLAT_TABLE_END.search(tail):
        tail = tail[:end.start()]
    rows = list(_FLAT_LOT_ROW.finditer(tail))
    for index, row in enumerate(rows):
        number = int(row[1])
        if not 1 <= number <= count:
            continue
        row_end = rows[index + 1].start() if index + 1 < len(rows) else len(tail)
        body = tail[row.end():row_end]
        amounts = list(_LINE_AMOUNT.finditer(body))
        if len(amounts) != 2:
            continue
        start = header.end() + row.start()
        stop = header.end() + row.end() + amounts[1].end()
        source = _source(document, raw, start, raw[start:stop])
        title = _candidate_title(raw[header.end() + row.end():header.end() + row.end() + amounts[0].start()])
        for field, amount in zip(("estimate_mad", "guarantee_mad"), amounts):
            yield number, title, field, _money(amount[1]), source


def _lot_terms_in_cps(raw, text, document):
    filename = document.get("filename") or ""
    if not _CPS_FILE.search(filename):
        return
    scopes = {int(label[1]) for label in _LOT_FILE.finditer(filename)}
    if len(scopes) != 1:
        return
    number = scopes.pop()
    for clause in _FIXED_EXECUTION.finditer(text):
        body = text[clause.end():clause.end() + 260]
        boundary = re.search(r"\n\s*article\s+\d+|\.\s|;", body)
        end = boundary.start() if boundary else len(body)
        if (duration := _DURATION.search(body[:min(end, 110)])) and int(duration[1]):
            condition = text[max(0, clause.start() - 115):clause.start()] + body[:end + 95]
            value = _execution_value(duration, condition)
            yield number, "execution", value, _source(document, raw, clause.start(), raw[clause.start():clause.end() + end])
    for clause in _SCOPED_GUARANTEE.finditer(text):
        body = text[clause.start():clause.start() + 185]
        boundary = re.search(r"\bcaution(?:nement)? definitif\b|\n\s*[-•]|;", body)
        body = body[:boundary.start()] if boundary else body
        if (amount := _amount_in(body, _WRAPPED_AMOUNT)) and not re.search(_LOT, body):
            yield number, "guarantee_mad", _money(amount[1]), _source(
                document, raw, clause.start(), raw[clause.start():clause.start() + amount.end()]
            )
    for clause in _NO_GUARANTEE.finditer(text):
        yield number, "guarantee_mad", 0.0, _source(document, raw, clause.start(), raw[clause.start():clause.end()])


def _common_cps_terms(raw, text, document, count):
    filename = document.get("filename") or ""
    if not count or _LOT_FILE.search(filename):
        return
    if not (_CPS_FILE.search(filename) or _CPS_COVER.search(text[:450])):
        return
    if not re.search(rf"(?:\ben\s+{count}\s+lots\b|\(\s*{count}\s+lots\s*\))", text[:2800]):
        return
    for clause in _NO_GUARANTEE.finditer(text):
        yield "guarantee_mad", 0.0, _source(document, raw, clause.start(), raw[clause.start():clause.end()])
    for clause in _COMMON_EXECUTION.finditer(text):
        body = text[clause.end():clause.end() + 340]
        duration = _DURATION.search(body[:72])
        if not duration or not int(duration[1]) or not _START_ORDER.search(body):
            continue
        if clause[0].startswith("le present marche") and not re.search(
            r"la duree du present marche court[^.]{0,180}commencement de l'execution", body
        ):
            continue
        end = _START_ORDER.search(body).end()
        yield "execution", _execution_value(duration, body[:end]), _source(
            document, raw, clause.start(), raw[clause.start():clause.end() + end],
        )


def _amended_amounts(raw, text, document):
    if not re.search(r"rectificatif|additif", normalized(document.get("filename"))):
        return
    for clause in _AMENDMENT.finditer(text):
        body = text[clause.end():clause.end() + 460]
        contrast = re.search(r"\bau lieu (?:de|du)\b", body)
        if not contrast or not (new := _AMOUNT.match(body[:contrast.start()])):
            continue
        if not _AMOUNT.search(body[contrast.end():]):
            continue
        field = "estimate_mad" if clause["field"] == "estimation" else "guarantee_mad"
        value = _money(new[1])
        if value or field == "guarantee_mad":
            end = clause.end() + contrast.start()
            yield int(clause["number"]), field, value, _source(document, raw, clause.start(), raw[clause.start():end])


def extract_lots(tender, documents):
    """Return [] for single lots and leave absent or conflicting fields unknown."""
    titles = {}
    for label in tender.get("lots") or ():
        for match in _LOT_TITLE.finditer(label):
            if title := _candidate_title(match[2]):
                titles[int(match[1])] = title
    for match in _LOT_TITLE.finditer(tender.get("objet") or ""):
        if title := _candidate_title(match[2]):
            titles.setdefault(int(match[1]), title)

    values = {}
    amendments = {}
    shared = {"execution": [], "guarantee_mad": []}
    ids = set(titles)
    declared_count = None
    # The portal may publish a lot number before the corresponding DCE is available.
    if declared := _MULTI.search(normalized(tender.get("objet"))):
        declared_count = int(declared[1]) if declared[1].isdigit() else _COUNTS[declared[1]]
        ids.update(range(1, declared_count + 1))
    for document in documents:
        raw = (document.get("extracted_text") or "").replace("\u202f", " ").replace("\u00a0", " ")
        if not raw.strip() or re.match(r"b[dp]pe?(?:\b|_)|bordereau", document.get("filename") or "", re.I):
            continue
        text = normalized(raw)
        if _PV_COVER.search(text[:850]):
            continue
        for number, field, value, source in _amended_amounts(raw, text, document):
            amendments.setdefault((number, field), []).append((value, source))
        for rows in (
            _financial_tables(raw, document),
            _numbered_financial_tables(raw, text, document, declared_count),
            _flat_notice_table(raw, text, document, declared_count),
        ):
            for number, title, field, value, source in rows:
                if field == "estimate_mad" and not value:
                    continue
                if title:
                    titles.setdefault(number, title)
                ids.add(number)
                values.setdefault((number, field), []).append((value, source))
        for number, field, value, source in _lot_terms_in_cps(raw, text, document):
            ids.add(number)
            values.setdefault((number, field), []).append((value, source))
        for field, value, source in _common_cps_terms(raw, text, document, declared_count):
            shared[field].append((value, source))
        # Use candidate titles only from the opening pages, away from price-item tables.
        opening = raw[:7000].split("----- PAGE 3 -----", 1)[0]
        for match in _DOC_LOT_TITLE.finditer(opening):
            tail = _TITLE_CONTINUATION.match(opening, match.end())
            raw_title = match[2] + (" " + tail[1] if tail and not re.match(_LOT, tail[1], re.I) else "")
            if title := _candidate_title(raw_title):
                number = int(match[1])
                if number not in titles or title.lower().startswith(titles[number].lower()):
                    titles[number] = title
                    if is_multi_lot(tender) or _MULTI.search(normalized(opening)):
                        ids.add(number)

        fields = list(_FIELDS.finditer(text))
        for index, field in enumerate(fields):
            if field.lastgroup == "stop":
                continue
            end = min(field.end() + 1600, fields[index + 1].start() if index + 1 < len(fields) else len(text))
            block = text[field.end():end]
            matches = list(re.finditer(_LOT, block, re.I))
            # Some notices group the estimate and guarantee under each lot's heading.
            nearby = text[max(0, field.start() - 350):field.start()]
            headings = list(_LOT_HEADING.finditer(nearby))
            labelled = block[:matches[0].start()] if matches else block
            amount = _amount_in(labelled[:115])
            if headings and amount and re.fullmatch(
                r"[ \t]*(?:(?:du cout|du marche|de la depense)(?: ttc)?)?[ \t]*:[ \t]*",
                labelled[:amount.start()],
            ):
                heading = headings[-1]
                number = int(heading[1])
                if number in ids and nearby[heading.end():].count("\n") <= 4:
                    value = _money(amount[1])
                    if value or field.lastgroup == "guarantee_mad":
                        stop = field.end() + amount.end()
                        values.setdefault((number, field.lastgroup), []).append(
                            (value, _source(document, raw, field.start(), raw[field.start():stop]))
                        )
            for j, lot in enumerate(matches):
                start = field.end() + lot.start()
                limit = min(lot.end() + 200, matches[j + 1].start() if j + 1 < len(matches) else len(block))
                detail = block[lot.end():limit]
                amount = _amount_in(detail)
                explicit_zero = re.match(r"[\s:–.-]*(?:neant|sans caution|non exigee?)\b", detail)
                if not amount and not (explicit_zero and field.lastgroup == "guarantee_mad"):
                    continue
                value = _money(amount[1]) if amount else 0.0
                if field.lastgroup == "estimate_mad" and not value:
                    continue
                stop = field.end() + lot.end() + (amount.end() if amount else explicit_zero.end())
                number = int(lot[1])
                ids.add(number)
                values.setdefault((number, field.lastgroup), []).append(
                    (value, _source(document, raw, start, raw[start:stop]))
                )

        for match in _EXECUTION.finditer(text):
            # A legal security deadline or an unrelated article cannot supply execution time.
            boundary = re.search(r"\b(?:article\s+\d+|caution(?:nement)?|penalites)\b", text[match.end():match.end() + 330])
            end = match.end() + (boundary.start() if boundary else 330)
            body = text[match.end():end]
            listed = list(re.finditer(_LOT, body))
            if len(listed) > 1 and re.fullmatch(r"[\s:–-]*(?:par lot[\s:–-]*)?", body[:listed[0].start()]):
                for index, lot in enumerate(listed):
                    limit = listed[index + 1].start() if index + 1 < len(listed) else len(body)
                    segment = body[lot.end():limit]
                    if duration := _DURATION.search(segment[:75]):
                        number = int(lot[1])
                        offset = match.end() + lot.start()
                        ids.add(number)
                        value = _execution_value(duration, segment[duration.end():])
                        source = _source(document, raw, offset, raw[offset:match.end() + limit])
                        if int(duration[1]) > 0:
                            values.setdefault((number, "execution"), []).append((value, source))
                continue
            duration = _DURATION.search(body[:215])
            if not duration or int(duration[1]) <= 0:
                continue
            start = max(0, match.start() - 65)
            clause = text[start:match.end() + duration.end()]
            value = _execution_value(duration, body[duration.end():])
            source = _source(document, raw, match.start(), raw[match.start():min(end, match.end() + duration.end() + 120)])
            if _SHARED.search(clause) and not re.search(r"\b(?:selon|suivant)\s+(?:le|chaque)\s+lot\b", clause):
                shared["execution"].append((value, source))
            elif lot := re.search(_LOT, clause, re.I):
                number = int(lot[1])
                ids.add(number)
                values.setdefault((number, "execution"), []).append((value, source))

    if len(ids) < 2:
        return []
    result = []
    for number in sorted(ids):
        row = {"number": number, "title": titles.get(number), "sources": {}, "conflicts": []}
        for field in ("estimate_mad", "guarantee_mad", "execution"):
            readings = amendments.get((number, field)) or (
                values.get((number, field), []) +
                (shared.get(field, []) if not declared_count or number <= declared_count else [])
            )
            variants = {}
            for value, _ in readings:
                key = value["label"] if field == "execution" else value
                if key not in variants or (field == "execution" and value.get("starts_from")):
                    variants[key] = value
            row[field] = next(iter(variants.values())) if len(variants) == 1 else None
            if readings:
                row["sources"][field] = list({(s["document_id"], s["page"], s["excerpt"]): s
                                              for _, s in readings}.values())
            if len(variants) > 1:
                row["conflicts"].append(field)
        result.append(row)
    return result


def _execution_value(duration, condition):
    unit = duration[2]
    return {
        "days": int(duration[1]) * (7 if unit.startswith("semaine") else 1) if unit != "mois" else None,
        "label": f"{int(duration[1])} {unit}" + (f" {duration[3]}" if duration[3] else ""),
        "unit": unit,
        "starts_from": "ordre de service" if _START_ORDER.search(condition) else None,
    }
