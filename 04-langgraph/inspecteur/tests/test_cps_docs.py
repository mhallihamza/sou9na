from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from inspecteur import cps_dce, cps_docs, cps_extract, db

TODAY = date(2026, 11, 29)
TENDER = {"reference": "REF-1", "source_url": "https://portail.ma/avis/REF-1"}
DETAIL = (
    '<a href="https://www.marchespublics.gov.ma/index.php?page=entreprise.'
    'EntrepriseDemandeTelechargementDce&refConsultation=REF-1&orgAcronyme=ORG">DCE</a>'
)


class _Session:
    def get(self, url, timeout=None):
        return SimpleNamespace(raise_for_status=lambda: None, text=DETAIL)


def _fake_ingestion(monkeypatch, deadline):
    monkeypatch.setattr(cps_dce, "parse_portal_keys", lambda url: ("REF-1", "ORG"))
    monkeypatch.setattr(cps_docs.db, "document_for", lambda ref: None)
    monkeypatch.setattr(cps_docs, "reconcile_details",
                        lambda ref, url, markup, today: ("ouvert", deadline))
    monkeypatch.setattr(cps_dce, "fetch_dce_zip", lambda session, url: b"zip")
    monkeypatch.setattr(cps_dce, "pdfs_from_zip",
                        lambda data: [("CPS.pdf", b"%PDF-1.4\n")])
    monkeypatch.setattr(db, "sha_exists", lambda sha: False)
    monkeypatch.setattr(cps_extract, "extract_text",
                        lambda data: {"text": "Article 1", "char_count": 120,
                                      "pages": 1, "extraction": "pypdf"})
    monkeypatch.setattr(cps_extract, "split_into_sections", lambda text: [])
    monkeypatch.setattr(db, "insert_document", lambda **kw: 1)
    monkeypatch.setattr(db, "replace_sections", lambda *args: None)


def test_success_returns_confirmed_deadline(monkeypatch):
    _fake_ingestion(monkeypatch, date(2026, 12, 15))

    result = cps_docs.process_tender(TENDER, _Session(), None, TODAY)

    assert result["status"] == "ok"
    assert result["deadline"] == "2026-12-15"


def test_success_without_deadline_returns_none(monkeypatch):
    _fake_ingestion(monkeypatch, None)

    result = cps_docs.process_tender(TENDER, _Session(), None, TODAY)

    assert result["status"] == "ok"
    assert result["deadline"] is None
