from opportunity_requirements import build_requirements, decision_evidence


def test_delay_penalty_and_required_technical_note_use_their_own_pages():
    offer = {"source_ref": "10/2026", "opportunity_type": "appel_offres"}
    documents = [
        {
            "filename": "CPS.pdf",
            "extracted_text": """----- PAGE 12 -----
12
ARTICLE 25 : PENALITES POUR RETARD
Une pénalité par jour calendaire de retard d’un (1) pour mille du montant du marché.
Le montant cumulé est plafonné à huit pour cent (8%) du montant du marché.
Lorsque le plafond des pénalités est atteint, l’autorité compétente peut résilier le marché.
----- PAGE 18 -----
18
BORDEREAU DES PRIX - DETAILS ESTIMATIFS""",
        },
        {
            "filename": "RC.pdf",
            "extracted_text": """----- PAGE 8 -----
8
ARTICLE 18 : LISTE DES PIECES JUSTIFIANT LES CAPACITES ET QUALITES DES CONCURRENTS
B/ Dossier technique
Le concurrent doit présenter :
Une note indiquant les moyens humains et techniques du concurrent.
C/ Offre financière
L’acte d’engagement est exigé.""",
        },
    ]
    actions = build_requirements(offer, documents)
    clause = next(action for action in actions if "penalty" in action)
    assert clause["penalty"]["daily_rate"] == 1
    assert clause["penalty"]["daily_unit"] == "‰"
    assert clause["penalty"]["cap_percent"] == 8
    assert clause["penalty"]["termination_at_cap"]
    assert (clause["source"]["article"], clause["source"]["pages"]) == ("Article 25", "12")
    proof = next(action for action in actions if action.get("category") == "technical_proof")
    assert (proof["source"]["article"], proof["source"]["pages"]) == ("Article 18", "8")
    pending = next(action for action in actions if "quantités non établies" in action["title"])
    assert pending["source"]["pages"] == "18"
    facts = decision_evidence(offer, documents)[None]
    assert facts["qualification_manual"] and facts["checklist"]
    assert not facts["qualification_complete"] and not facts["quantities"]


def test_price_number_unit_and_wrapped_description_on_each_lot():
    offer = {"source_ref": "65IUH2C/2026", "opportunity_type": "appel_offres",
             "multi_lot": True, "lots": [{"number": 1}, {"number": 2}]}
    docs = [{"filename": "CPS.pdf", "extracted_text": """----- PAGE 3 -----
3
Article 2. : Consistance de Matériel
- Lot N°1 : Robotique
Prix N° Désignation des Prestations Unité Quantité
1 Drone de catégorie professionnelle U 3
2
Kit de cellule robotisée
avec architecture ouverte
U 1
----- PAGE 4 -----
4
- Lot N°2 : Réseau
Prix N° Désignation des Prestations Unité Quantité
1 Console KVM format 2U U 1
2 Routeur entreprise U 3"""}]
    evidence = decision_evidence(offer, docs)
    assert all(evidence[lot]["quantities"] for lot in (1, 2))
    assert "Kit de cellule robotisée avec architecture ouverte × 1" in evidence[1]["scope_text"]
    assert "Console KVM format 2U × 1" in evidence[2]["scope_text"]
    assert "Drone" not in evidence[2]["scope_text"]


def test_bordereau_reads_quantity_column_and_ignores_price_and_total():
    offer = {"source_ref": "11/ENSEM/2026", "opportunity_type": "appel_offres"}
    sheet = {
        "filename": "AOO_11_ENSEM_2026_-_BPDE.xlsx",
        "extracted_text": (
            "Art.\tDésignation\tUnité de mesure\tQuantité\tPU HT\tPT HT\n"
            "1\tStation scientifique\tU\t1\t\t0.00\n"
            "2\tPC Portable type 1\tU\t2\t\t0.00\n"
            "TOTAL\t\t\t\t\t0.00"
        ),
    }
    scope = decision_evidence(offer, [sheet])[None]["scope_text"]
    assert scope == "1. Station scientifique × 1 • 2. PC Portable type 1 × 2"


def test_reference_threshold_is_published_but_requires_company_evidence():
    offer = {"source_ref": "65IUH2C/2026", "opportunity_type": "appel_offres",
             "multi_lot": True, "lots": [{"number": 1}, {"number": 2}]}
    docs = [{"filename": "RC LOT 2.pdf", "extracted_text": """----- PAGE 5 -----
Article 6 : Pièces justificatives à fournir
B. Le dossier technique comprend :
Des attestations de référence pour des prestations similaires.
Ne sont acceptées que les attestations dont le montant est supérieur ou égal à 50% du montant de l’estimation (minimum 2 attestations)."""}]
    actions = build_requirements(offer, docs)
    item = next(item for item in actions if item.get("category") == "technical_references")
    assert item["lot"] == 2 and item["source"]["pages"] == "5"
    assert "au moins 2 attestations" in item["action"] and "50 %" in item["action"]
    assert item["reference_requirement"]["minimum_count"] == 2
    assert item["reference_requirement"]["estimate_percent"] == 50
    evidence = decision_evidence(offer, docs)
    assert not evidence[1]["qualification_references"]
    assert evidence[2]["qualification_references"] and not evidence[2]["qualification_complete"]


def test_submission_distinguishes_electronic_offer_and_physical_catalogues():
    offer = {"source_ref": "65IUH2C/2026", "deadline": "2026-12-03", "opportunity_type": "appel_offres"}
    rc = {"filename": "RC.pdf", "extracted_text": """----- PAGE 5 -----
Article 7 : Dépôt des plis des concurrents
Les concurrents doivent obligatoirement procéder au dépôt des plis par voie électronique.
Le dépôt requiert un certificat de signature électronique et donne lieu à un accusé de réception électronique.
----- PAGE 6 -----
Article 11 : Dépôt et examen de la documentation technique
Les concurrents présentent une documentation technique pour chacun des articles.
Elle est présentée dans une enveloppe fermée et cachetée.
Au bureau du maître d’ouvrage, contre délivrance d’un accusé de réception, au plus tard le jour ouvrable précédant l’ouverture des plis.
La remettre, séance tenante, au président de la commission."""}
    notice = {"filename": "AVIS FR.pdf", "extracted_text": """----- PAGE 1 -----
Le 03/12/2026 à 10h00min, il sera procédé à l’ouverture des plis.
Les concurrents peuvent déposer la documentation technique soit :
Au bureau du service financier (sis à 19, rue Tarik Ibnou Ziad, Casablanca) contre accusé de réception."""}
    actions = build_requirements(offer, [rc, notice])
    by_category = {item.get("category"): item for item in actions}
    electronic = by_category["electronic_submission"]
    assert electronic["electronic_submission"] == {"signature": True, "receipt": True}
    assert electronic["source"]["pages"] == "5"
    physical = by_category["technical_delivery"]
    assert all(physical["technical_delivery"][field] for field in (
        "office", "at_opening", "sealed", "per_article", "office_receipt", "prior_working_day",
    ))
    assert physical["source"]["article"] == "Article 11"
    locator = by_category["technical_delivery_notice"]
    assert locator["delivery_notice"]["planning_date"] == "2026-12-02"
    assert "19, rue Tarik Ibnou Ziad" in locator["delivery_notice"]["office_address"]
    assert build_requirements({**offer, "deadline": "2026-12-04"}, [notice])[0]["delivery_notice"].get("planning_date") is None


def test_electronic_attachment_clause_does_not_create_a_physical_step():
    offer = {"source_ref": "10/2026", "opportunity_type": "appel_offres"}
    rc = {"filename": "RC.pdf", "extracted_text": """----- PAGE 3 -----
Article 11 : Présentation de la documentation technique
Les candidats joignent les fiches techniques à leur offre électronique."""}
    actions = build_requirements(offer, [rc])
    assert any(item["title"] == "Documentation technique par article" for item in actions)
    assert not any(item.get("technical_delivery") for item in actions)
