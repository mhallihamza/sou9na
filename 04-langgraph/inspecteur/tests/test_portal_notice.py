from datetime import date

import pytest

from inspecteur import offers_status, offers_walk
from inspecteur.portal_notice import bid_deadline, historical_notice


@pytest.mark.parametrize(
    ("label", "kind", "display_date"),
    [
        ("Annonce de résultat définitif", "resultat_definitif", "Jeu 09 Dec 2027 10:27"),
        ("Annonce d’extrait de PV", "extrait_pv", "Mer 24 Nov 2027 15:39"),
    ],
)
def test_historical_notice_preserves_documents(monkeypatch, label, kind, display_date):
    page = f"""
        <div>Date de fin d'affichage :</div>
        <span id="ctl0_dateHeureLimiteRemisePlis">{display_date}</span>
        <div>Type d'annonce :</div><span>{label}</span>
    """
    closed = []
    monkeypatch.setattr(offers_status.db, "close_portal_notice", lambda *args: closed.append(args))
    assert historical_notice(page) == kind
    assert bid_deadline(page) == (None, None)
    assert offers_status.reconcile_details("ref", "source", page, date(2026, 11, 28)) == ("archived", None)
    assert closed == [("ref", "source", kind)]


def test_submission_label_cannot_read_the_next_field():
    assert bid_deadline("""
        <div>Date et heure limite de remise des plis :</div><span></span>
        <div>Date de fin d'affichage :</div><span>Jeu 09 Dec 2027 10:27</span>
    """) == (None, None)


def test_open_notice_preserves_date_and_time():
    assert bid_deadline("""
        <div>Date et heure limite de remise des plis :</div>
        <span>Lun 30 novembre 2026 à 16:30</span>
        <div>Type d'annonce :</div><span>Avis de publicité</span>
    """) == (date(2026, 11, 30), "16:30")


@pytest.mark.parametrize(("estimate", "expected"), [("1 142 640,00", 1142640), ("", None)])
def test_listing_keeps_estimate_separate_from_bid_bond(estimate, expected):
    page = f"""
        <span id="ctl0_CONTENU_PAGE_resultSearch_tableauResultSearch_ctl0_referencem">100DR6/2026</span>
        <div>Estimation TTC (en DH) :</div><span>{estimate}</span>
        <div>Caution provisoire (en DH) :</div><span>11 500,00</span>
        <div>Date et heure limite de remise des plis :</div><span>Mar 05 Jan 2027 09:30</span>
    """
    [item] = offers_walk._parse_rows(page)
    assert offers_walk.parse_amount(item["amount"]) == expected
    assert offers_walk.parse_amount(f"{estimate} Caution provisoire : 11 500,00") == expected
