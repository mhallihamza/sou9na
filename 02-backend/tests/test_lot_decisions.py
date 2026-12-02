import sys
from pathlib import Path

import pytest

from opportunity_requirements import decision_evidence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "03-agentic-ai" / "compagnon"), str(ROOT / "04-langgraph" / "juge")]

import juge  # noqa: E402
import score_local  # noqa: E402
from dashboard_api import _opportunite  # noqa: E402
from inspecteur.tender_lots import extract_lots  # noqa: E402


REFERENCE = "15FSJESAC/2026"
DOCUMENTS = [
    {"filename": "Avis.pdf", "extracted_text": """
----- PAGE 1 -----
Montant du cautionnement provisoire :
Lot 1 : 5 600 DH
Lot 2 : 8 600 DH
Estimation du coût par lot :
Lot 1 : 470 112 DH TTC
Lot 2 : 719 532 DH TTC
"""},
    {"filename": "CPS.pdf", "extracted_text": """
----- PAGE 4 -----
Article 2. Consistance des matériels
Lot 1 : Matériels informatiques et logiciels
Article Désignation Quantité
1 Ordinateurs 10
Lot 2 : Fournitures informatiques
Article Désignation Quantité
1 Consommables informatiques 20
----- PAGE 8 -----
Article 12. Délai d’exécution et lieux de livraison
Pour chaque lot : Le délai d’exécution du marché est fixé à Quarante Cinq (45)
jours à compter de la date indiquée dans l’ordre de service.
"""},
    {"filename": "RC.pdf", "extracted_text": """
----- PAGE 2 -----
Article 5. Conditions requises des concurrents
Justifient des capacités juridiques, techniques et financières requises ;
----- PAGE 3 -----
Article 6. Pièces justificatives à fournir
La déclaration sur l’honneur et l’acte d’engagement.
"""},
]
PROFILE = {
    "company_id": "test-company", "secteur": "it", "region": "casa-settat",
    "budget_max": 600_000, "max_guarantee": 7_000, "certifications": ["ISO 9001"],
}


def evidence(tender, documents):
    return decision_evidence({"source_ref": tender["reference"], "opportunity_type": "appel_offres",
                              "multi_lot": True, "lots": tender["lot_details"]}, documents)


def tender_fixture():
    tender = {"reference": REFERENCE, "region": "casa-settat", "lots": [
        "Lot 1 - Matériels informatiques et logiciels", "Lot 2 - Fournitures informatiques",
    ], "objet": "Achat de fournitures en deux lots : - Lot n° 1 : Matériels",
        "_document_summary": {"has_doc": True, "nb_documents": 3}}
    tender["lot_details"] = extract_lots(tender, DOCUMENTS)
    tender["_decision_evidence"] = evidence(tender, DOCUMENTS)
    return tender


def test_required_certifications_after_lot_headings_reach_scorer_and_judge():
    tender = tender_fixture()
    documents = DOCUMENTS[:2] + [{"filename": "RC.pdf", "extracted_text": """
Article 5. Certifications exigées
Lot N°1
ISO 9001.
Lot N°2
ISO 27001.
Article 6. Pièces justificatives à fournir
La déclaration sur l’honneur et l’acte d’engagement.
"""}]
    tender["_decision_evidence"] = evidence(tender, documents)
    first, second = score_local.score_lots(tender, PROFILE)
    assert first["factors"]["qualification_check"]["required"] == ["ISO 9001"]
    assert second["factors"]["qualification_check"]["required"] == ["ISO 27001"]
    assert first["factors"]["qualification_check"]["status"] == "covered"
    assert second["factors"]["qualification_check"]["status"] == "missing"
    for lot, expected in [(first, "GO"), (second, "NO_GO")]:
        outcome, _, _, _ = juge.evaluate(
            tender, PROFILE, {"match_total": lot["match_score"], "composantes": lot["factors"]},
            tender["_document_summary"], selected_lot=lot,
        )
        assert outcome == expected


def test_dashboard_default_does_not_clip_open_opportunities(monkeypatch):
    import dashboard_api

    entries = [{"reference": f"tender-{i}", "match_total": 72} for i in range(123)]
    outputs = iter([[PROFILE], entries, []])
    monkeypatch.setattr(dashboard_api, "_jour", lambda: "2026-11-29")
    monkeypatch.setattr(dashboard_api.db_cps, "query", lambda *args: next(outputs))
    result = dashboard_api.dashboard(limit=None, scope=PROFILE["company_id"])
    assert result["stats"]["total"] == len(result["opportunities"]) == 123
    assert result["stats"]["a_etudier"] == 123


def test_saved_go_without_qualification_evidence_is_presented_as_study():
    row = {"reference": "old-reference", "match_total": 80, "verdict": "GO",
           "controles": {"qualifications": "inconnu", "_reason": "Profil compatible."}}
    result = _opportunite(row, PROFILE)
    assert result["verdict"] == "study"
    assert result["review"]["qualification_status"] == "document_unknown"
    assert "restent à établir" in result["decision_reason"]


def test_15fsjesac_lots_share_the_same_best_lot_decision_on_read(monkeypatch):
    tender = tender_fixture()
    score = score_local.score(tender, PROFILE)
    one, two = score["composantes"]["lots"]
    assert [(lot["estimate_mad"], lot["guarantee_mad"], lot["execution"]["days"])
            for lot in (one, two)] == [(470112, 5600, 45), (719532, 8600, 45)]
    assert one["budget_status"] == "within" and two["budget_status"] == "above"
    assert two["match_score"] > 0
    assert one["factors"]["qualification_check"]["status"] == "document_unknown"
    assert one["factors"]["qualification_check"]["sources"][0]["source"]["article"] == "Article 5"

    rows = []
    monkeypatch.setattr(juge.db_juge, "write_verdicts", rows.extend)
    juge.juger("2026-11-29", PROFILE["company_id"], snapshot=([score], [tender], PROFILE))
    opportunity = _opportunite({**tender, **score, **rows[0], "declared_lots": tender["lots"]}, PROFILE)
    result = opportunity["lots"]
    assert opportunity["best_lot"] == 1 and "Lot n°" not in opportunity["title"]["fr"]
    assert opportunity["card_title"] == "Achat de fournitures en deux lots"
    assert opportunity["match_score"] == result[0]["match_score"]
    assert opportunity["verdict"] == result[0]["verdict"] == "study"
    assert opportunity["decision_reason"] == result[0]["decision_reason"]
    assert result[1]["verdict"] == "nogo"


def test_outside_sector_is_unscored():
    tender = tender_fixture()
    tender["lot_details"][1]["title"] = "Terrassement et travaux de voirie"
    tender["_decision_evidence"][2]["scope_text"] = ""
    lots = score_local.score(tender, PROFILE)["composantes"]["lots"]
    assert lots[1]["sector_status"] == "outside_sector"
    assert lots[1]["match_score"] is None


def test_historical_single_lot_has_an_actionable_review_without_inventing_a_verdict():
    row = {"reference": "11/ENSEM/2026", "match_total": 72, "verdict": "A_ETUDIER",
           "montant_mad": 301800, "caution_mad": 4000, "composantes": {"qualifications": 0},
           "controles": {"qualifications": "inconnu", "_confiance": "moyen"}}
    offer = _opportunite(row, PROFILE)
    assert offer["review"]["historical"] and offer["review"]["focus"] == "qualifications"
    reason = " ".join(offer["decision_reason"].split())
    assert "301 800" in reason and "4 000" in reason
    assert offer["verdict"] == "study" and offer["match_score"] == 72
    assert _opportunite({**row, "caution_mad": 0}, PROFILE)["guarantee_status"] == "unknown"
    assert _opportunite({**row, "caution_mad": 20000}, PROFILE)["review"]["focus"] == "guarantee_limit"


def test_65iuh2c_per_lot_decision_overrides_stale_summary():
    from bid_decision import build_bid_actions

    reason = "Qualifications à confirmer dans RC.pdf, Article 5."
    execution = {"days": 90, "label": "90 jours"}
    one = {"number": 1, "title": "Robotique", "estimate_mad": 746520, "guarantee_mad": 13400,
           "execution": execution, "sector_status": "outside_sector", "match_score": None}
    two = {"number": 2, "title": "Informatique", "estimate_mad": 252840, "guarantee_mad": 4500,
           "execution": execution, "sector_status": "relevant", "match_score": 72,
           "sources": {"execution": [{"document": "CPS.pdf", "page": 6, "article": "12"}]},
           "factors": {"confiance_detail": {"missing": ["quantities"]}}}
    row = {"reference": "65IUH2C/2026", "match_total": 85, "verdict": "GO",
           "calcule_le": "2026-11-29", "cree_le": "2026-11-29",
           "composantes": {"lots": [one, two], "best_lot": 2, "qualification_check": {}},
           "controles": {"_reason": "ancien motif", "_confiance": "eleve",
                        "_lot_decisions": {"2": {"verdict": "A_ETUDIER", "confidence": "moyen", "reason": reason}}}}
    offer = _opportunite(row, PROFILE)
    assert (offer["best_lot"], offer["match_score"], offer["verdict"], offer["confidence"], offer["decision_reason"]) == (
        2, 72, "study", "moyen", reason)
    actions = build_bid_actions(offer, PROFILE, [])
    assert not [a for a in actions if a["status"] in {"risk", "decision"}]
    assert actions[0]["status"] == "recommendation" and actions[0]["source"]["pages"] == 6
    row["controles"]["_lot_decisions"] = {}
    pending = _opportunite(row, PROFILE)
    assert pending["best_lot"] is None and pending["match_score"] is None


@pytest.mark.parametrize(("profile_fields", "guarantee", "coverage", "verdict", "control"), [
    ({}, 0, "covered", "GO", "ok"),
    ({}, None, "covered", "A_ETUDIER", "inconnu"),
    ({"certifications": []}, 0, "profile_unknown", "A_ETUDIER", "ok"),
    ({"budget_max": 100_000}, 0, "covered", "A_ETUDIER", "ok"),
    ({"budget_max": None}, 0, "covered", "A_ETUDIER", "ok"),
    ({}, 0, "document_unknown", "A_ETUDIER", "ok"),
])
def test_lot_qualification_guarantee_and_budget(profile_fields, guarantee, coverage, verdict, control):
    tender = tender_fixture()
    docs = list(DOCUMENTS)
    if coverage != "document_unknown":
        docs[2] = {**docs[2], "extracted_text": docs[2]["extracted_text"].replace(
            "Justifient des capacités juridiques, techniques et financières requises ;",
            "Le titulaire doit disposer de la certification ISO9001.")}
    tender["_decision_evidence"] = evidence(tender, docs)
    lot = tender["lot_details"][0]
    lot["guarantee_mad"] = guarantee
    lot["execution"] = {"days": 90}
    company = {**PROFILE, **profile_fields}
    assessed = score_local.score_lots(tender, company)[0]
    assert assessed["match_score"] > 0
    assert assessed["factors"]["qualification_check"]["status"] == coverage
    actual, checks, _, _ = juge.evaluate(tender, company, {
        "match_total": assessed["match_score"], "composantes": assessed["factors"],
    }, tender["_document_summary"], assessed)
    assert actual == verdict
    assert checks["caution_vs_capacite"] == control
    if profile_fields.get("budget_max") == 100_000:
        assert assessed["budget_status"] == "above"
        assert checks["_reason"].startswith("Hors budget")


@pytest.mark.parametrize("field", ["quantities", "checklist"])
def test_confidence_drops_when_key_evidence_is_missing(field):
    tender = tender_fixture()
    tender["_decision_evidence"][1][field] = False
    lot = score_local.score_lots(tender, PROFILE)[0]
    assert lot["confidence"] == "moyen" and lot["match_score"] <= 72
    assert field in lot["factors"]["confiance_detail"]["missing"]


def test_partial_quantity_row_and_lot_specific_qualification_keep_their_scope():
    tender = tender_fixture()
    docs = list(DOCUMENTS)
    docs[1] = {**docs[1], "extracted_text": docs[1]["extracted_text"].replace(
        "1 Ordinateurs 10", "1 Ordinateurs 10\n2 Licences")}
    docs[2] = {**docs[2], "extracted_text": docs[2]["extracted_text"].replace(
        "Justifient des capacités juridiques, techniques et financières requises ;",
        "Lot 1 :\nLe candidat doit être certifié ISO 9001.\nLot 2 :\nAucune qualification particulière n’est exigée.")}
    one, two = evidence(tender, docs).values()
    assert not one["quantities"] and two["quantities"]
    assert one["qualification_complete"] and one["qualification_keys"] == ["ISO 9001"]
    assert two["qualification_complete"] and two["qualification_keys"] == []


def test_saving_profile_recalculates_with_the_updated_company_profile(monkeypatch):
    import api

    company = {"id": "db-company", "company_id": "scoring-company", "matching_enabled": True}
    saved = dict(company)
    recalculations = []

    def update(company_id, fields):
        assert company_id == "db-company"
        saved.update(fields)

    def recalculate(company_id, date):
        assert company_id == "scoring-company"
        assert date
        recalculations.append(dict(saved))

    monkeypatch.setattr(api.db, "update_company_profile_ext", update)
    monkeypatch.setattr(api.db, "get_company", lambda _: saved)
    monkeypatch.setattr(api, "recalculer_decisions", recalculate)
    profile = api.patch_profile(api.ProfilePatch(max_guarantee=0, budget_max=700_000,
                                                  certifications=["ISO 9001"]), api.Response(), company)
    assert len(recalculations) == 1
    for field in ("max_guarantee", "budget_max", "certifications"):
        assert recalculations[0][field] == profile[field]
