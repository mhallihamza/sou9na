from bid_decision import build_bid_actions, lot_risks
from lot_finance import lot_financial_status


def test_pilot_decisions_keep_guarantee_and_budget_independent():
    company = {"max_guarantee": 7000, "budget_min": 50000, "budget_max": 600000}
    lots = [
        {"number": 1, "estimate_mad": 470112, "guarantee_mad": 5600},
        {"number": 2, "estimate_mad": 719532, "guarantee_mad": 8600},
    ]
    for lot in lots:
        lot.update(lot_financial_status(lot, company))
        lot["documented_risks"] = lot_risks(lot, company)
    assert [(l["budget_status"], l["guarantee_status"]) for l in lots] == [
        ("within", "within"), ("above", "above"),
    ]
    actions = build_bid_actions({"source_ref": "15FSJESAC/2026", "lots": lots}, company, [])
    assert not any(a["status"] == "decision" for a in actions)
    assert any(a["status"] == "risk" and "1 600 MAD" in " ".join(a["action"].split()) for a in actions)
    assert any(a["status"] == "risk" and "119 532 MAD" in " ".join(a["action"].split()) for a in actions)


def test_zero_capacity_is_distinct_from_unknown_and_exempt():
    lot = {"estimate_mad": 10, "guarantee_mad": 5}
    assert lot_financial_status(lot, {"max_guarantee": 0})["guarantee_status"] == "above"
    assert lot_financial_status(lot, {})["guarantee_status"] == "capacity_unknown"
    assert lot_financial_status({**lot, "guarantee_mad": 0}, {"max_guarantee": 0})["guarantee_status"] == "not_required"
from opportunity_requirements import delay_penalty


def test_delay_penalty_extracts_only_documented_terms():
    text = (
        "Application de l’article 65 du CCAG-Travaux. Si le retard affecte le délai global du marché, "
        "il sera appliqué au fournisseur une pénalité par jour calendaire de retard de 1 /‰ du montant du marché. "
        "Le montant cumulé des pénalités est plafonné à huit pour cent 8% du montant du marché. "
        "Lorsque le plafond des pénalités est atteint, l’autorité compétente est en droit de résilier le marché."
    )
    assert delay_penalty(text) == {
        "daily_rate": 1, "daily_unit": "‰", "calendar_days": True, "contract_amount": True,
        "cap_percent": 8, "global_delay_only": True, "termination_at_cap": True,
    }
    unknown = delay_penalty("Les pénalités éventuelles sont régies par le CCAG, article 65.")
    assert unknown["daily_rate"] is None and unknown["cap_percent"] is None


def test_concierge_uses_authenticated_company_when_client_omits_company(monkeypatch):
    import bidprep_concierge
    import concierge_tenders
    import dashboard_api
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    monkeypatch.setattr(concierge_tenders, "reply", lambda *args: None)
    monkeypatch.setattr(bidprep_concierge, "preparation_reply", lambda *args: None)
    monkeypatch.setattr(dashboard_api, "repondre", lambda message, company, date: {"texte": company})
    monkeypatch.setattr(dashboard_api, "trace", lambda *args: None)

    app = FastAPI()
    app.include_router(dashboard_api.routeur)
    app.dependency_overrides[dashboard_api._company_scope] = lambda: "company-a"

    with TestClient(app) as client:
        response = client.post("/api/chat", params={"message": "Question"})
        assert response.status_code == 200
        assert response.json()["texte"] == "company-a"
        assert response.headers["Cache-Control"] == "private, no-store"

        rejected = client.post("/api/chat", params={"message": "Question", "company_id": "company-b"})
        assert rejected.status_code == 403
