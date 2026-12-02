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
    monkeypatch.setattr(bidprep_review, "make_llm", lambda: (object(), "test"))
    monkeypatch.setattr(bidprep_review, "call_llm_json", lambda *args: ({"findings": [
        {"locator":"§ 3","quote":"Deux techniciens sont affectés","action":"Indiquez leur disponibilité."},
        {"locator":"§ 3","quote":"Six ingénieurs inexistants","action":"Inventer une justification"},
        {"locator":"p. 42","quote":"Deux techniciens sont affectés","action":"Mauvaise page"},
    ]}, "test", None))
    review = bidprep_review.review(sections, language="fr", use_ai=True)
    assert review["ai_status"] == "reviewed"
    assert [row["action"] for row in review["findings"]] == ["Indiquez leur disponibilité."]


def test_rewrite_preserves_numeric_inputs(monkeypatch):
    monkeypatch.setattr(bidprep_review, "make_llm", lambda: (object(), "test"))
    monkeypatch.setattr(bidprep_review, "call_llm_json",
                        lambda *args: ({"sections": {"team": "6 techniciens mobilisés."}}, "test", None))
    assert bidprep_review.rewrite_sections({"team": "2 techniciens"}, "fr") is None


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
