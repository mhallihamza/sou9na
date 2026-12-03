# ═══════════════════════════════════════════════════════════════════
# Tests du MCP portail-marches — mode demo, zéro réseau.
# ═══════════════════════════════════════════════════════════════════
from urllib.parse import parse_qs

import httpx

import client_portail
from client_portail import rechercher, rechercher_avis_demo
from serveur import rechercher_avis


def test_demo_renvoie_3_pages():
    resultat = rechercher_avis_demo("2026-11-17")
    assert resultat["source"] == "demo"
    assert len(resultat["pages"]) == 3
    for page in resultat["pages"]:
        assert page["url"].startswith("fixture://avis/2026-11-17/")
        assert "AVIS" in page["contenu"]


def test_avis_fixtures_couvre_les_3_types():
    pages = rechercher_avis_demo("2026-11-17")["pages"]
    textes = " ".join(p["contenu"] for p in pages)
    assert "N°2026/DTR/0123" in textes      # ouvert (travaux)
    assert "N°2026/DTR/0124" in textes      # ouvert (informatique)
    assert "N°2026/DTR/0125" in textes      # attribution (archive P2)


def test_point_entree_mode_demo_explicite():
    resultat = rechercher("2026-11-18", mode="demo")
    assert resultat["source"] == "demo"


def test_date_invalide_rejetee():
    resultat = rechercher_avis("17/11/2026")
    assert resultat["erreur"] == "date_invalide"


def test_mode_invalide_rejete():
    resultat = rechercher_avis("2026-11-17", mode="intrus")
    assert resultat["erreur"] == "mode_invalide"


def test_live_search_preserves_date_filter_and_session_for_next_page(monkeypatch):
    def state(value):
        return f'<input name="PRADO_PAGESTATE" type="hidden" value="{value}" />'

    pages = [
        state("first") + '<a href="?refConsultation=101">Résultat</a>'
        '<a id="ctl0_CONTENU_PAGE_resultSearch_PagerBottom_ctl2">'
        '<img src="fleche-suivant.gif" /></a>',
        '<a href="?refConsultation=102">Résultat</a>',
    ]
    requests = []

    def respond(request):
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(200, text=state("initial"), headers={"Set-Cookie": "portal=session"})
        return httpx.Response(200, text=pages[len(requests) - 2])

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(client_portail.httpx, "Client", lambda **kwargs: client)
    monkeypatch.setattr(client_portail, "robots_autorise", lambda path: path == client_portail.SEARCH_PATH)
    monkeypatch.setattr(client_portail, "_attendre_delai", lambda: None)

    result = rechercher("2026-12-02", mode="portail")

    assert [page["contenu"] for page in result["pages"]] == pages
    first, second = [parse_qs(request.content.decode()) for request in requests[1:]]
    for form in (first, second):
        assert form[client_portail.SEARCH_PREFIX + "dateMiseEnLigneCalculeStart"] == ["02/12/2026"]
        assert form[client_portail.SEARCH_PREFIX + "dateMiseEnLigneCalculeEnd"] == ["02/12/2026"]
    assert first["PRADO_PAGESTATE"] == ["initial"]
    assert second["PRADO_PAGESTATE"] == ["first"]
    assert second["PRADO_POSTBACK_PARAMETER"] == ["next"]
    assert requests[2].headers["Cookie"] == "portal=session"
