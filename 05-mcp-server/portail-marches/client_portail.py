# ═══════════════════════════════════════════════════════════════════
# SOU9NA — MCP portail-marches · client HTTP respectueux du portail
# Règles (obligatoires) : robots.txt · débit limité · identification
# transparente · repli propre si le portail est en panne.
# ═══════════════════════════════════════════════════════════════════

from __future__ import annotations

import os
import re
import time
from datetime import date
from html.parser import HTMLParser
from threading import Lock
from urllib.error import HTTPError
from urllib.parse import urljoin
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

import httpx

# ── Configuration (variables d'environnement) ──────────────────────
MODE = os.environ.get("PORTAIL_MODE", "demo")
BASE_URL = os.environ.get("PORTAIL_BASE_URL", "https://www.marchespublics.gov.ma")
DELAI_S = float(os.environ.get("DELAI_ENTRE_APPELS_S", "2"))
CONTACT = os.environ.get("CONTACT_BOT", "contact@sou9na.ma")

USER_AGENT = f"Sou9naBot/1.0 (+{CONTACT})"
SEARCH_PATH = "/index.php?page=entreprise.EntrepriseAdvancedSearch"
SEARCH_PREFIX = "ctl0$CONTENU_PAGE$AdvancedSearch$"
NEXT_PAGE = re.compile(
    r'id="ctl0_CONTENU_PAGE_resultSearch_PagerBottom_(ctl\d+)"'
    r'[^>]*>\s*<img[^>]*fleche-suivant'
)
MAX_PAGES = 100

# Timestamp du dernier appel — pour le débit limité.
_dernier_appel = 0.0
_verrou_appels = Lock()


def _attendre_delai() -> None:
    """Débit limité : jamais deux requêtes plus vite que DELAI_S."""
    global _dernier_appel
    with _verrou_appels:
        pause = DELAI_S - (time.monotonic() - _dernier_appel)
        if pause > 0:
            time.sleep(pause)
        _dernier_appel = time.monotonic()


class _PortailForm(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.fields: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        if tag != "input":
            return
        attributes = dict(attrs)
        name = attributes.get("name")
        if name and attributes.get("type", "text") in {"hidden", "text"}:
            self.fields[name] = attributes.get("value") or ""


def _form_fields(html: str) -> dict[str, str]:
    form = _PortailForm()
    form.feed(html)
    return form.fields


def robots_autorise(chemin: str) -> bool:
    """robots.txt du portail — si illisible, on refuse (par excès de prudence)."""
    try:
        parser = RobotFileParser()
        robots_url = urljoin(BASE_URL, "/robots.txt")
        request = Request(robots_url, headers={"User-Agent": USER_AGENT})
        with urlopen(request, timeout=10) as response:
            parser.parse(response.read().decode("utf-8").splitlines())
        return parser.can_fetch(USER_AGENT, urljoin(BASE_URL, chemin))
    except HTTPError as err:
        return err.code in (404, 410)
    except Exception:
        return False


def rechercher_avis_portail(date_iso: str) -> dict:
    """Appel réel du portail — pages brutes pour la date donnée.

    Ce client ne parse rien : il ramène le HTML. L'extraction structurée
    (référence, organisme, montant…) est le travail d'INSPECTEUR.
    """
    if not robots_autorise(SEARCH_PATH):
        return {"erreur": "robots_interdit",
                "detail": "Règles robots.txt indisponibles ou recherche non autorisée."}

    url = urljoin(BASE_URL, SEARCH_PATH)
    date_portail = date.fromisoformat(date_iso).strftime("%d/%m/%Y")
    criteres = {
        SEARCH_PREFIX + "dateMiseEnLigneCalculeStart": date_portail,
        SEARCH_PREFIX + "dateMiseEnLigneCalculeEnd": date_portail,
    }
    submit = SEARCH_PREFIX + "lancerRecherche"
    action = {submit: "Lancer la recherche", "PRADO_POSTBACK_TARGET": submit}
    pages = []
    pages_vues = set()

    try:
        with httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=30,
            follow_redirects=True,
        ) as client:
            _attendre_delai()
            reponse = client.get(url)
            reponse.raise_for_status()
            for _ in range(MAX_PAGES):
                fields = _form_fields(reponse.text)
                if not fields.get("PRADO_PAGESTATE"):
                    return {"erreur": "portail_indisponible", "detail": "Formulaire de recherche introuvable."}
                _attendre_delai()
                reponse = client.post(url, data={**fields, **criteres, **action})
                reponse.raise_for_status()
                html = reponse.text
                references = tuple(re.findall(r"refConsultation=(\d+)", html))
                if references and references in pages_vues:
                    return {"erreur": "portail_indisponible", "detail": "Le portail a répété une page de résultats."}
                pages_vues.add(references)
                pages.append({"url": str(reponse.url), "contenu": html})
                suivante = NEXT_PAGE.search(html)
                if not suivante:
                    return {"date": date_iso, "source": "portail", "pages": pages}
                action = {
                    "PRADO_POSTBACK_TARGET": f"ctl0$CONTENU_PAGE$resultSearch$PagerBottom${suivante[1]}",
                    "PRADO_POSTBACK_PARAMETER": "next",
                }
            return {"erreur": "portail_indisponible", "detail": "Limite de pagination atteinte."}
    except httpx.HTTPStatusError as err:
        return {"erreur": "portail_erreur_http", "detail": f"HTTP {err.response.status_code}"}
    except httpx.HTTPError as err:
        # Panne documentée (oct.–nov. 2026) → INSPECTEUR bascule en mode secours.
        return {"erreur": "portail_indisponible", "detail": str(err)}


def rechercher_avis_demo(date_iso: str) -> dict:
    """Mode demo : fixtures locales — zéro réseau, idéal CI / tests."""
    return {
        "date": date_iso,
        "source": "demo",
        "pages": [
            {
                "url": f"fixture://avis/{date_iso}/001",
                "contenu": (
                    "AVIS D'APPEL D'OFFRES OUVERT N°2026/DTR/0123 — Commune de "
                    "Sidi X (Casa-Settat) — objet : travaux d'extension du réseau "
                    "d'éclairage public — montant estimé : 1 500 000 MAD — "
                    "caution provisoire : 30 000 MAD — délai : 120 jours — "
                    "qualification : catégorie C — remise des plis avant le "
                    f"{date_iso} à 10h00."
                ),
            },
            {
                "url": f"fixture://avis/{date_iso}/002",
                "contenu": (
                    "AVIS D'APPEL D'OFFRES OUVERT N°2026/DTR/0124 — Agence "
                    "urbaine (Rabat-Salé-Kénitra) — objet : acquisition de "
                    "solutions informatiques et services numériques — montant "
                    "estimé : 950 000 MAD — caution provisoire : 20 000 MAD — "
                    "délai : 90 jours — qualifications exigées : ISO 9001 — "
                    f"remise des plis avant le {date_iso} à 15h00."
                ),
            },
            {
                "url": f"fixture://avis/{date_iso}/003",
                "contenu": (
                    "AVIS D'ATTRIBUTION N°2026/DTR/0125 — Office régional "
                    "(Souss-Massa) — objet : transport de marchandises — attribué "
                    "à la société Y pour 2 100 000 MAD (archive — SENTINELLE P2)."
                ),
            },
        ],
    }


def rechercher(date_iso: str, mode: str | None = None) -> dict:
    """Point d'entrée unique : mode réel ou demo selon la configuration."""
    mode = mode or MODE
    if mode == "demo":
        return rechercher_avis_demo(date_iso)
    return rechercher_avis_portail(date_iso)
