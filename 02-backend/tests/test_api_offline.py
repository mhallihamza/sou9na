# =====================================================================
# API hors-ligne : health, vérification webhook Meta, payload vide.
# Aucune base de données requise (startup tolère l'absence de DB).
# =====================================================================
import hashlib
import hmac
import time

from fastapi.testclient import TestClient

from api import app

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_http_error_has_correlated_log_without_query_string(monkeypatch):
    from uuid import UUID

    from app import config, db

    records = []
    monkeypatch.setattr(config, "DATABASE_URL", "mock")
    monkeypatch.setattr(db, "record_http_request", lambda *args: records.append(args))

    response = client.post("/run?token=private")
    correlation_id = response.headers["X-Correlation-ID"]
    assert response.status_code == 401
    assert str(UUID(correlation_id)) == correlation_id
    assert len(records) == 1
    assert records[0][:3] == (correlation_id, "POST /run", 401)
    assert records[0][3] >= 0


def test_public_tender_search_filters_and_hides_private_fields(monkeypatch):
    from datetime import date

    from app import db

    def search(**filters):
        assert filters == {
            "q": "maintenance", "sector": "services", "region": "Rabat",
            "offer_type": "consultation", "date_to": date(2027, 12, 31),
            "sort": "deadline", "limit": 3, "offset": 2,
        }
        return [
            {"reference": "1", "objet": "Maintenance", "score": 100,
             "source_url": "https://www.marchespublics.gov.ma/avis"},
            {"reference": "2", "source_url": "https://internal.example/dossier"},
            {"reference": "3"},
        ]

    monkeypatch.setattr(db, "public_tenders_list", search)
    response = client.get("/api/public/tenders", params={
        "q": " maintenance ", "sector": "services", "region": "Rabat",
        "offer_type": "consultation", "date_to": "2027-12-31", "sort": "deadline",
        "limit": 2, "offset": 2,
    })

    assert response.status_code == 200
    data = response.json()
    assert data["has_more"] is True
    assert len(data["items"]) == 2
    assert data["items"][0]["source_url"] == "https://www.marchespublics.gov.ma/avis"
    assert "score" not in data["items"][0]
    assert data["items"][1]["source_url"] is None
    assert client.get("/api/public/tenders", params={"limit": 100}).status_code == 422


def test_webhook_verify_wrong_token():
    r = client.get("/webhook", params={
        "hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "123456",
    })
    assert r.status_code == 403


def test_webhook_verify_ok():
    from app import config
    r = client.get("/webhook", params={
        "hub.mode": "subscribe",
        "hub.verify_token": config.WHATSAPP_VERIFY_TOKEN,
        "hub.challenge": "123456",
    })
    assert r.status_code == 200
    assert r.json() == 123456


def test_webhook_post_empty_entry():
    r = client.post("/webhook", json={"object": "whatsapp_business_account", "entry": []})
    assert r.status_code == 200
    assert r.json() == {"received": True}


def test_webhook_post_non_text_message_ignored():
    # Accusé de réception / statut : aucun traitement, pas de DB
    payload = {
        "object": "whatsapp_business_account",
        "entry": [{"changes": [{"value": {"messages": [{"id": "wamid.x", "from": "212600000000"}]}}],
                   "id": "1"}],
    }
    r = client.post("/webhook", json=payload)
    assert r.status_code == 200


def test_auth_required_on_admin_endpoints():
    assert client.get("/stats").status_code == 401
    assert client.get("/observability").status_code == 401
    assert client.post("/run").status_code == 401


def test_suspended_company_cannot_reuse_its_session(monkeypatch):
    import api

    company_id = "e765be5a-dbc1-41a6-98f0-dc97a7e426a1"
    monkeypatch.setattr(api.db, "get_company", lambda _id: {"id": company_id, "status": "suspended"})
    token = api._sign({"role": "entreprise", "company_id": company_id, "exp": time.time() + 60})
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/dashboard", headers=headers).status_code == 403
    assert client.get("/api/profile", headers=headers).status_code == 403
    assert client.get("/api/preparation/overview", headers=headers).status_code == 403
    assert client.get("/api/tender-analysis", params={"reference":"QA/2026","lot":0},headers=headers).status_code == 403


def test_tender_score_filter_stays_in_the_signed_company(monkeypatch):
    import api

    company_id = "e765be5a-dbc1-41a6-98f0-dc97a7e426a1"
    scope = "tenant-matching-key"
    monkeypatch.setattr(api.db, "get_company", lambda _id: {"id": company_id, "company_id": scope, "status": "active"})
    filters = []
    monkeypatch.setattr(api.db, "tenders_list", lambda **kw: filters.append(kw) or [])
    monkeypatch.setattr(api.db, "tenders_count", lambda **_kw: 0)
    token = api._sign({"role": "entreprise", "company_id": company_id, "exp": time.time() + 60})
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/tenders", params={"company_id": "another", "min_score": 50}, headers=headers).status_code == 403
    assert client.get("/tenders", params={"min_score": 50, "max_score": 80}, headers=headers).status_code == 200
    assert [item["company_id"] for item in filters] == [scope]
    assert client.get("/tenders", params={"min_score": 80, "max_score": 50}, headers=headers).status_code == 422


def test_login_invalid(monkeypatch):
    # Hors-ligne : on neutralise les deux lectures DB du login (users,
    # companies). Le repli admin .env ne matche pas ("wrong" != mdp).
    monkeypatch.setattr("api.db.get_user_by_email", lambda email: None)
    monkeypatch.setattr("api.db.query", lambda sql, params=(): [])
    r = client.post("/auth/login", json={"username": "admin", "password": "wrong"})
    assert r.status_code == 401


# --- Signature webhook Meta (X-Hub-Signature-256) -------------------------


def _signed(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_webhook_signature_valid(monkeypatch):
    secret = "test-app-secret"
    import app.config as cfg
    monkeypatch.setattr(cfg, "WHATSAPP_APP_SECRET", secret)
    monkeypatch.setattr("api.config", cfg)
    body = b'{"object":"whatsapp_business_account","entry":[]}'
    r = client.post("/webhook", content=body,
                    headers={"Content-Type": "application/json",
                             "X-Hub-Signature-256": _signed(body, secret)})
    assert r.status_code == 200


def test_webhook_signature_missing_rejected(monkeypatch):
    import app.config as cfg
    monkeypatch.setattr(cfg, "WHATSAPP_APP_SECRET", "test-app-secret")
    monkeypatch.setattr("api.config", cfg)
    r = client.post("/webhook", json={"object": "whatsapp_business_account", "entry": []})
    assert r.status_code == 403


def test_webhook_signature_bad_rejected(monkeypatch):
    import app.config as cfg
    monkeypatch.setattr(cfg, "WHATSAPP_APP_SECRET", "test-app-secret")
    monkeypatch.setattr("api.config", cfg)
    r = client.post("/webhook", json={"object": "whatsapp_business_account", "entry": []},
                    headers={"X-Hub-Signature-256": "sha256=" + "0" * 64})
    assert r.status_code == 403


def test_webhook_signature_absent_secret_no_check(monkeypatch):
    # Secret non configuré (dev local) : aucune exigence de signature.
    import app.config as cfg
    monkeypatch.setattr(cfg, "WHATSAPP_APP_SECRET", "")
    monkeypatch.setattr("api.config", cfg)
    r = client.post("/webhook", json={"object": "whatsapp_business_account", "entry": []})
    assert r.status_code == 200


# --- Déclencheur cron externe (POST /cron/run) ----------------------------

def _patch_cron(monkeypatch, secret: str) -> None:
    import app.config as cfg
    monkeypatch.setattr(cfg, "CRON_SECRET", secret)
    monkeypatch.setattr("api.config", cfg)

    monkeypatch.setattr("api.list_daily_companies", lambda **_: ["test-company"])
    monkeypatch.setattr("api.enqueue", lambda company, mode, collecte: {
        "company_id": company, "mode": mode, "collecte": collecte, "state": "queued",
    })


def test_cron_run_disabled_without_secret(monkeypatch):
    import app.config as cfg
    monkeypatch.setattr(cfg, "CRON_SECRET", "")
    monkeypatch.setattr("api.config", cfg)
    r = client.post("/cron/run", headers={"X-Cron-Secret": "x"})
    assert r.status_code == 503


def test_cron_run_wrong_secret_rejected(monkeypatch):
    _patch_cron(monkeypatch, "real-cron-secret")
    r = client.post("/cron/run", headers={"X-Cron-Secret": "wrong"})
    assert r.status_code == 403


def test_cron_run_missing_header_rejected(monkeypatch):
    _patch_cron(monkeypatch, "real-cron-secret")
    r = client.post("/cron/run")
    assert r.status_code == 403


def test_cron_run_ok_starts_background(monkeypatch):
    _patch_cron(monkeypatch, "real-cron-secret")
    r = client.post("/cron/run", headers={"X-Cron-Secret": "real-cron-secret"})
    assert r.status_code == 202
    corps = r.json()
    assert corps["count"] == 1
    assert corps["companies"] == ["test-company"]
    assert corps["jobs"][0]["state"] == "queued"
