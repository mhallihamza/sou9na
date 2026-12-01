"""Recognize submission instructions supported by the archived DCE."""

import re
from datetime import date, timedelta


def electronic_submission(text):
    if not re.search(
        r"(?:doivent (?:obligatoirement )?(?:proceder au depot|deposer)|"
        r"(?:depot|remise) des (?:plis|offres) (?:s'effectue|se fait)).{0,120}voie electronique",
        text,
    ):
        return None
    return {
        "signature": "signature electronique" in text,
        "receipt": "accuse de reception electronique" in text,
    }


def technical_delivery(text):
    # The sealed envelope alone does not establish an in-person delivery.
    office = bool(re.search(r"\bau bureau (?:du|de la|des)\b", text))
    session = bool(re.search(r"(?:seance tenante|pendant la seance).{0,80}president de la commission", text))
    if not (office or session):
        return None
    return {
        "office": office,
        "at_opening": session,
        "sealed": bool(re.search(r"enveloppe.{0,36}fermee et cachetee", text)),
        "per_article": bool(re.search(r"pour (?:chacun des|tous les) articles", text)),
        "marking_details": all(phrase in text for phrase in (
            "l'adresse du concurrent", "l'objet du marche", "date et l'heure",
        )),
        "office_receipt": office and "accuse de reception" in text,
        "prior_working_day": office and bool(re.search(
            r"jour ouvrable precedant.{0,45}ouverture des plis", text,
        )),
    }


def notice_delivery(text, folded, deadline):
    step = re.search(r"(?:deposer|remettre) la documentation technique", folded(text))
    if not step:
        return None
    # Retain the original spelling for the address. Opening venue and delivery
    # address can differ, so only take a venue attached to the delivery clause.
    delivery = re.search(
        r"(?:déposer|deposer|remettre) la documentation technique.{0,420}?"
        r"\b(Au bureau [^();•]{1,220}?)\s*\(sis\s+[àa]\s+([^()]{5,220})\)",
        text, re.I,
    )
    opening = re.search(
        r"\ble (\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\s+a\s+\d{1,2}\s*[h:]"
        r".{0,380}?(?:ouverture des plis|ouverture des offres)",
        folded(text),
    )
    result = {}
    if modes := technical_delivery(folded(text)[step.start():]):
        result["modes"] = modes
    if delivery:
        result["office_address"] = re.sub(r"\bde la de la\b", "de la", delivery[1], flags=re.I) + " · " + delivery[2]
    if opening:
        day, month, year = map(int, opening.groups())
        try:
            opening_day = date(year, month, day)
        except ValueError:
            return result or None
        if opening_day.isoformat() == deadline:
            previous = opening_day - timedelta(days=1)
            while previous.weekday() >= 5:
                previous -= timedelta(days=1)
            result["planning_date"] = previous.isoformat()
    return result or None
