"""Present source titles without shouting while preserving existing sentence case."""

import re

_ACRONYMS = set("TTC HT CPS DCE VRD BTP CHU ENSA ENSAM FSJES SAV ERP IT".split())
_WORD_FORMS = {
    "equipement": "équipement", "equipements": "équipements",
    "execution": "exécution", "materiel": "matériel", "materiels": "matériels",
    "reparation": "réparation", "rehabilitation": "réhabilitation",
    "casablanca": "Casablanca", "rabat": "Rabat", "marrakech": "Marrakech",
    "agadir": "Agadir", "tanger": "Tanger",
    "ecole": "école", "superieure": "supérieure", "metiers": "métiers",
    "universite": "université", "hassan": "Hassan",
}


def display_title(value):
    parts = re.split(r"(\s*:\s*(?:-\s*)?|\s+[-–—]\s+)", " ".join(value.split()))
    for index in range(0, len(parts), 2):
        text = parts[index]
        letters = [letter for letter in text if letter.isupper() or letter.islower()]
        if len(letters) >= 5 and sum(letter.isupper() for letter in letters) >= len(letters) * 0.85:
            parts[index] = re.sub(r"\w+", lambda word: word[0] if word[0] in _ACRONYMS else
                                  _WORD_FORMS.get(word[0].lower(), word[0].lower()), text)
            parts[index] = re.sub(r"\bdestines a\b", "destinés à", parts[index])
            parts[index] = re.sub(r"\bHassan ii\b", "Hassan II", parts[index])
    title = "".join(parts)
    title = re.sub(r"\blot\s+n[°º]\s*(?=\d)", "Lot n° ", title, flags=re.IGNORECASE)
    return title[:1].upper() + title[1:]


def short_title(title, limit=84):
    scope = re.split(r"\s+(?:au profit (?:de|du|des|l(?=[’']))|pour le compte (?:de|du|des)|destin[ée]e?s? (?:à|a|au|aux))\b",
                     title, maxsplit=1, flags=re.I)[0].rstrip(" ,;:-")
    if len(scope) <= limit:
        return scope
    prefix = scope[:limit - 1]
    if " " in prefix:
        prefix = prefix.rsplit(" ", 1)[0]
    return prefix.rstrip(" ,;:-") + "…"
