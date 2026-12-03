from datetime import date, timedelta
from decimal import Decimal

from bidprep_files import docx, pdf
import bidprep_review
from bidprep_rules import compare_supplier_offers
from bidprep_supplier_discovery import sourced_candidates


def test_review_reads_generated_files_and_requires_observed_evidence(monkeypatch):
    sections = bidprep_review.read_sections("note.docx", docx(
        ["Brouillon", "# Note de moyens", "Deux techniciens sont affectés au projet."], structured=True))
    assert sections[1]["text"] == "Note de moyens"
    assert bidprep_review.read_sections("devis.pdf", pdf("Devis", ["Exemple de ligne"]))[0]["locator"] == "p. 1"
    assert bidprep_review.review(sections, language="fr", use_ai=False, missing=["Moyens techniques"])["missing_fields"] == ["Moyens techniques"]
    monkeypatch.setattr(bidprep_review, "make_review_llm", lambda: (object(), "test"))
    monkeypatch.setattr(bidprep_review, "call_llm_json", lambda *args: ({"findings": [
        {"locator":"§ 3","quote":"Deux techniciens sont affectés","action":"Indiquez leur disponibilité."},
        {"locator":"§ 3","quote":"Six ingénieurs inexistants","action":"Inventer une justification"},
        {"locator":"p. 42","quote":"Deux techniciens sont affectés","action":"Mauvaise page"},
    ]}, "test", None))
    review = bidprep_review.review(sections, language="fr", use_ai=True, document_review=True)
    assert review["ai_status"] == "reviewed"
    assert [row["action"] for row in review["findings"]] == ["Indiquez leur disponibilité."]


def test_rewrite_preserves_numeric_inputs(monkeypatch):
    monkeypatch.setattr(bidprep_review, "make_llm", lambda: (object(), "test"))
    monkeypatch.setattr(bidprep_review, "call_llm_json",
                        lambda *args: ({"sections": {"team": "6 techniciens mobilisés."}}, "test", None))
    assert bidprep_review.rewrite_sections({"team": "2 techniciens"}, "fr") is None


def test_document_comparison_checks_lot_guarantee_and_cited_arabic_dates(monkeypatch):
    page = "نموذج تجريبي. مرجع 65IUH2C/2026. الحصة ٢. الضمان ٤٬٥٠٠٫٠٠ درهم. Date d’expiration : ٣١ مارس ٢٠٢٧. ختم ١ ديسمبر ٢٠٢٦."
    def fact(field, raw, quote, locator="p. 2"):
        return {"field": field, "raw": raw, "quote": quote, "locator": locator}
    monkeypatch.setattr(bidprep_review, "make_review_llm", lambda: (object(), "test"))
    monkeypatch.setattr(bidprep_review, "call_llm_json", lambda *args: ({"facts": [
        fact("reference", "65IUH2C/2026", "مرجع 65IUH2C/2026."),
        fact("lot", "٢", "الحصة ٢."),
        fact("amount", "٤٬٥٠٠٫٠٠ درهم", "الضمان ٤٬٥٠٠٫٠٠ درهم."),
        fact("expiry_date", "٣١ مارس ٢٠٢٧", "Date d'expiration : ٣١ مارس ٢٠٢٧."),
        fact("unclassified_date", "١ ديسمبر ٢٠٢٦", "ختم ١ ديسمبر ٢٠٢٦."),
        fact("issue_date", "١ ديسمبر ٢٠٢٦", "ختم ١ ديسمبر ٢٠٢٦.", "p. 10"),
        fact("amount", "٥٠٠٫٠٠", "الضمان ٤٬٥٠٠٫٠٠ درهم."),
    ]}, "test", None))
    result = bidprep_review.compare_proof([{"locator": "p. 2", "text": page}], language="ar",
        requirement="Justificatif de caution", expected={"reference": "65IUH2C/2026", "lot": 2, "amount": "4500"},
        metadata={"expiry_date": date(2027, 4, 1)}, as_of="2027-04-02")
    checks = {check["field"]: check for check in result["checks"]}
    assert checks["issue_date"]["state"] == "unknown"
    assert checks["expiry_date"]["observed"] == "2027-03-31"
    assert checks["expiry_date"]["state"] == checks["valid_on"]["state"] == "mismatch"
    assert checks["lot"]["state"] == checks["amount"]["state"] == checks["reference"]["state"] == "consistent"
    assert checks["specimen"]["state"] == "mismatch"
    assert any("Date d’expiration" in fact["quote"] for fact in result["facts"])
    assert any(fact["field"] == "unclassified_date" and fact["value"] == "2026-12-01" for fact in result["facts"])


def test_signatory_comparison_prioritizes_wrong_document_and_specimen(monkeypatch):
    def unexpected_extract(*args):
        raise AssertionError("Explicit document issues already explain the result")

    monkeypatch.setattr(bidprep_review, "extract_proof_facts", unexpected_extract)
    delegation = [{"locator": "p. 1", "text": "SPÉCIMEN\nActe de délégation de pouvoir\nSignature et dépôt"}]
    appointment = [{"locator": "p. 1", "text": "SPÉCIMEN\nExtrait du procès-verbal de nomination de la gérante"}]
    for kind, wrong, right in (("signer", delegation, appointment), ("delegation", appointment, delegation)):
        assert bidprep_review.signatory_mismatch(right, kind) is None
        result = bidprep_review.compare_proof(wrong, language="fr", requirement="", expected=None,
                                              metadata={}, as_of="2026-12-03", requirement_kind=kind)
        assert result["ai_status"] == "local_findings"
        assert [check["field"] for check in result["checks"]] == ["signatory_document_kind", "specimen"]
        assert result["checks"][0]["expected"] == kind
        result = bidprep_review.compare_proof(right, language="fr", requirement="", expected=None,
                                              metadata={}, as_of="2026-12-03", requirement_kind=kind)
        assert [check["field"] for check in result["checks"]] == ["specimen"]


def test_complete_quotes_compare_by_currency_total_and_lead():
    today = date(2026, 12, 1)
    lines = [{"price_line_id":"a","snapshot":{"quantity":"2"}}, {"price_line_id":"b","snapshot":{"quantity":"3"}}]
    base = {"contact_id":"supplier","currency":"MAD","expires_on":today,"lead_days":4,
            "confirmed_at":today,"conformity":"conforming"}
    quotes = [
        {**base,"id":"valid","price_line_id":"a","unit_cost":Decimal("15.50")},
        {**base,"id":"valid","price_line_id":"b","unit_cost":Decimal("7.25")},
        {**base,"id":"partial","price_line_id":"a","unit_cost":Decimal("1")},
        {**base,"id":"unreviewed","price_line_id":"a","unit_cost":Decimal("1")},
        {**base,"id":"unreviewed","price_line_id":"b","unit_cost":Decimal("1"),"confirmed_at":None},
        {**base,"id":"expired","price_line_id":"a","unit_cost":Decimal("1"),"expires_on":today-timedelta(days=1)},
    ]
    assert [(row["id"],row["total_ht"]) for row in compare_supplier_offers(quotes, lines, today)] == [("valid","52.75")]


def test_supplier_discovery_discards_uncited_or_unsafe_results():
    payload = {"output": [
        {"type":"web_search_call","status":"completed","action":{"sources":[{"url":"https://supplier.example/site"}]}},
        {"type":"message","content":[{"type":"output_text","text":'''{"suppliers":[
          {"name":"Fournisseur","source_url":"https://supplier.example/site","evidence":"Équipements réseau à Casablanca"},
          {"name":"Inventé","source_url":"https://unsourced.example","evidence":"Non sourcé"}]}'''}]},
    ]}
    assert [item["name"] for item in sourced_candidates(payload,"Casablanca")] == ["Fournisseur"]
