from datetime import date, time
from types import SimpleNamespace

import dashboard_api
import concierge_generation
from concierge_tenders import _describe, _generation_evidence, _ranking, _retrieve, folded


def test_ranking_prefers_feasible_lots_and_keeps_the_dashboard_scores(monkeypatch):
    base = {"id":"65IUH2C/2026","source_ref":"65IUH2C/2026","multi_lot":True,
            "deadline":"2026-12-03","deadline_time":"10:00"}
    lots = [
        {"number":1,"title":"Robotique","verdict":"go","match_score":95,"guarantee_status":"above"},
        {"number":2,"title":"Réseau","verdict":"study","match_score":85,
         "decision_reason":"Préparer les attestations de prestations similaires."},
        {"number":3,"title":"Autre","verdict":"study","match_score":100,"sector_status":"outside_sector"},
    ]
    monkeypatch.setattr(dashboard_api,"dashboard",lambda **kwargs: {"opportunities":[{**base,"lots":lots}]})
    monkeypatch.setattr(dashboard_api,"_detail_opportunite",lambda *_: {"analysis":{"actions":[
        {"category":"technical_references","source":{"filename":"RC.pdf","article":6,"pages":"4–5"}},
    ]}})
    result = _ranking("company",None,True)
    assert [(row["lot"],row["score"]) for row in result["donnees"]["opportunities"]]==[(2,85),(1,95)]
    assert result["citations"][0]["article"]=="Article 6"


def test_retrieval_keeps_only_shared_and_requested_lot_evidence():
    section = {"filename":"CPS.pdf","article":"12","pages":"6","title":"Délai d’exécution",
               "excerpt":"La durée est calculée à partir de l’ordre de service."}
    other = {**section, "title":"Lot n° 1", "excerpt":"Lot 1. La durée est différente."}
    conn = SimpleNamespace(execute=lambda sql,params: SimpleNamespace(fetchall=lambda: [section,other]))
    current = {"lot":2,"description":"Délai officiel","source":{"filename":"RC.pdf","pages":"4","excerpt":"Délai du lot 2"}}
    wrong = {**current,"lot":1}
    rows = _retrieve(conn,"company","65IUH2C/2026",2,folded("مدة التنفيذ délai"),[wrong,current])
    assert [row["source"]["filename"] for row in rows]==["RC.pdf","CPS.pdf"]
    assert folded("ما المخاطر؟").startswith("ما المخاطر")


def test_narrative_keeps_financial_values_and_reference_threshold_scoped(monkeypatch):
    monkeypatch.setattr(concierge_generation,"generate",lambda *args, **kwargs: ([],{"mode":"evidence_fallback"}))
    ref = {"lot":2,"reference_threshold":{"minimum_count":2,"estimate_percent":50},
           "reference_minimum_mad":"126420", "source":{"filename":"RC.pdf","article":"6","pages":"4–5"}}
    finance = {"lot":2,"field":"guarantee_mad","source":{"filename":"Avis.pdf","pages":1}}
    row = {"reference_officielle":"65IUH2C/2026","open":True,"date_remise":date(2026,12,3),
           "heure_remise":time(10)}
    facts = {"lots":[{"number":1,"guarantee_mad":13400},{"number":2,"guarantee_mad":"4500"}],
             "requirements":[finance,ref]}
    result = _describe(row,"65IUH2C/2026",2,facts,{"requirements":[ref],"risks":[]},None,[],[],"مخاطر",True)
    assert "4\u202f500" in result["texte"] and "13\u202f400" not in result["texte"]
    assert "126\u202f420" in result["texte"]
    assert {source["filename"] for source in result["citations"]}=={"RC.pdf","Avis.pdf"}


def test_rag_validates_passage_ids_and_values(monkeypatch):
    monkeypatch.setattr(concierge_generation,"make_llm",lambda _: (object(),"openrouter"))
    def call(_llm,prompt,_fallback):
        assert "Fournir deux attestations" in prompt
        return {"items":[
            {"passage_id":"9.1","text":"Source introuvable"},
            {"passage_id":"1.7","text":"Passage introuvable"},
            {"passage_id":"1.1","text":"Préparez 3 attestations."},
        ]},"openrouter",None
    evidence = [{"filename":"RC.pdf","pages":"4","article":"Article 6","reference":"65IUH2C/2026",
                 "excerpt":"Fournir deux attestations de prestations similaires et les pièces techniques."}]
    monkeypatch.setattr(concierge_generation,"call_llm_json",call)
    assert concierge_generation.generate("Que préparer ?", "fr", evidence)==(
        [],{"mode":"evidence_fallback","reason":"insufficient_grounded_answer"})

    monkeypatch.setattr(concierge_generation,"call_llm_json",lambda *_: ({"items":[{
        "passage_id":"1.1",
        "text":"Sélectionnez deux attestations portant sur des prestations similaires.",
    }]},"openrouter",{"in":100,"out":20}))
    items, generation = concierge_generation.generate("Que préparer ?", "fr", evidence)
    assert items[0]["source"]["pages"]=="4" and generation["mode"]=="rag"
    assert items[0]["source"]["excerpt"]==evidence[0]["excerpt"]
    assert generation["tokens"]["out"]==20
    assert concierge_generation.generate("ماذا أجهّز؟", "ar", evidence)[1]["mode"]=="evidence_fallback"


def test_pre_submission_advice_excludes_proposed_awardee_documents():
    stage = {"stage":"award","description":"Pièce demandée à l’attributaire",
             "source":{"filename":"RC.pdf","pages":"4","excerpt":"Document demandé après la sélection du candidat."}}
    unlabeled = {"description":"Dispositions administratives",
                 "source":{"filename":"RC.pdf","pages":"4","excerpt":"Une attestation de régularité fiscale de moins d’un an."}}
    technical = {"source":{"filename":"RC.pdf","pages":"6","excerpt":"Documentation technique détaillée pour chaque article."}}
    evidence = _generation_evidence("65IUH2C/2026",[stage,unlabeled,technical],strategy=True)
    assert len(evidence)==1 and evidence[0]["pages"]=="6"


def test_advice_on_late_delivery_adds_the_penalty_clause(monkeypatch):
    monkeypatch.setattr(concierge_generation,"make_llm",lambda _: (object(),"openrouter"))
    monkeypatch.setattr(concierge_generation,"call_llm_json",lambda *_: ({"items":[{
        "passage_id":"1.1","text":"Validez le délai fournisseur pour éviter des pénalités.",
    }]},"openrouter",None))
    deadline = {"filename":"CPS.pdf","reference":"65IUH2C/2026","article":"Article 12","pages":"6",
                "excerpt":"Le délai de livraison court à compter de l’ordre de service."}
    penalty = {**deadline,"article":"Article 24","pages":"9–10",
               "excerpt":"Des pénalités de retard sont déduites des sommes dues au fournisseur."}
    items,_ = concierge_generation.generate("Quel risque de livraison ?", "fr", [deadline,penalty])
    assert items[0]["additional_sources"]==[penalty]
