from inspecteur.tender_lots import extract_lots, repair_stored_guarantee


TENDER = {"lots": ["Lot 1 - Achat de matériels informatiques", "Lot 2 - Fournitures informatiques"]}
NOTICE = {"id": 1, "filename": "Avis.pdf", "extracted_text": """
----- PAGE 1 -----
Montant du cautionnement provisoire est de :
• LOT n° 1 : 5 600,00 DH
• LOT n° 2 : 8 600,00 DH
L’Estimation du coût par lot :
• Lot n° 1 : 470 112,00 DH TTC
• Lot n° 2 : 719 532,00 DHS TTC
Le contenu, la présentation
"""}
CPS = {"id": 2, "filename": "CPS.pdf", "extracted_text": """
----- PAGE 8 -----
Article 12. : Délai d’exécution et lieux de livraison
Pour chaque lot : Le délai d’exécution du marché est fixé à Quarante Cinq (45)
jours à compter de la date indiquée dans l’ordre de service.
----- PAGE 9 -----
Article 15. : Le cautionnement définitif doit être constitué dans un délai de 20 jours
"""}


def test_published_amounts_and_execution_match_the_correct_lots():
    one, two = extract_lots(TENDER, [NOTICE, CPS])
    assert (one["estimate_mad"], one["guarantee_mad"]) == (470112, 5600)
    assert (two["estimate_mad"], two["guarantee_mad"]) == (719532, 8600)
    assert one["execution"]["days"] == two["execution"]["days"] == 45
    assert one["execution"]["starts_from"] == "ordre de service"
    assert one["sources"]["execution"][0]["page"] == 8
    assert one["sources"]["execution"][0]["article"] == "12"


def test_unknown_guarantee_is_distinct_from_explicit_exemption():
    notice = {"id": 1, "filename": "Avis.pdf", "extracted_text": "Caution provisoire :\nLot 1 : Néant\n"}
    one, two = extract_lots(TENDER, [notice])
    assert one["guarantee_mad"] == 0
    assert two["guarantee_mad"] is None
    assert two["estimate_mad"] is None


def test_65iuh2c_notice_reads_whole_guarantee_before_spaced_cents():
    notice = {"id": 1, "filename": "AVIS_FR.pdf", "extracted_text": """
----- PAGE 1 -----
Montant de l’Estimation des coûts des prestations est de :
- Lot N°1 : 746 520,00 Dhs TTC
- Lot N°2 : 252 840,00 Dhs TTC
Montant du cautionnement provisoire est de :
- Lot N°1 :13 400, 00 Dhs – Treize Mille Quatre Cent Dirhams.
- Lot N°2 : 4 500, 00 Dhs- Quatre Mille Cinq Cent Dirhams.
Le contenu, la présentation
"""}
    one, two = extract_lots({"reference": "65IUH2C/2026", "objet": "Achat en 2 lots"}, [notice])
    assert (one["estimate_mad"], one["guarantee_mad"]) == (746520, 13400)
    assert (two["estimate_mad"], two["guarantee_mad"]) == (252840, 4500)
    assert two["sources"]["guarantee_mad"][0]["page"] == 1
    legacy = {**two, "guarantee_mad": 0}
    assert repair_stored_guarantee(legacy)["guarantee_mad"] == 4500
    genuine_zero = {**legacy, "sources": {"guarantee_mad": [{"excerpt": "Lot N°2 : Néant"}]}}
    assert repair_stored_guarantee(genuine_zero)["guarantee_mad"] == 0


def test_conflicting_estimates_are_flagged():
    different = {"id": 3, "filename": "Avis bis.pdf",
                 "extracted_text": "Estimation du coût : Lot 1 : 510 000 MAD\n"}
    one, two = extract_lots(TENDER, [NOTICE, different])
    assert one["estimate_mad"] is None and one["conflicts"] == ["estimate_mad"]
    assert two["estimate_mad"] == 719532


def test_table_columns_supply_each_lot_amount_and_ignore_article_numbers():
    notice = {"id": 3, "filename": "Avis.docx", "extracted_text": """
Référence	Lots	Estimation DH TTC	Caution provisoire
11/2026	Lot N°1 : Laboratoires	200 640,00	4 000,00 DH
	Lot N°2 : Digital	441 600,00	8 000,00 DH
"""}
    one, two = extract_lots({"lots": []}, [notice])
    assert (one["estimate_mad"], one["guarantee_mad"]) == (200640, 4000)
    assert (two["estimate_mad"], two["guarantee_mad"]) == (441600, 8000)
    assert extract_lots({"lots": ["Lot 1", "Lot 15"]}, []) == []


def test_terms_grouped_by_lot_and_listed_execution():
    notice = {"id": 4, "filename": "Avis.pdf", "extracted_text": """
Lot N°1 : Achat de matériels informatiques
Estimation du coût : 30 000 DH TTC
Caution provisoire : 300 DH
Lot N°2 : Fournitures informatiques
Estimation du coût : 60 000 DH TTC
Caution provisoire : 500 DH
Délai d’exécution : lot 1 : 30 jours à compter de l’ordre de service ; lot 2 : 2 mois
"""}
    one, two = extract_lots(TENDER, [notice])
    assert (one["estimate_mad"], one["guarantee_mad"]) == (30000, 300)
    assert (two["estimate_mad"], two["guarantee_mad"]) == (60000, 500)
    assert one["execution"]["days"] == 30
    assert one["execution"]["starts_from"] == "ordre de service"
    assert two["execution"]["label"] == "2 mois"


def test_numbered_spreadsheet_uses_the_figures_column_and_excel_precision():
    notice = {"id": 5, "filename": "Avis.xlsx", "extracted_text": """
N° LOT | Estimation en chiffres
(DH TTC) | Estimation en lettres (Dh TTC)
1 | 36750.000000000007 | Trente-six mille sept cent cinquante dirhams
2 | 25000 | Vingt-cinq mille dirhams
"""}
    one, two = extract_lots({"objet": "Achat en 2 lots"}, [notice])
    assert [one["estimate_mad"], two["estimate_mad"]] == [36750, 25000]
    assert [one["guarantee_mad"], two["guarantee_mad"]] == [None, None]


def test_scoped_cps_reads_duration_without_copying_it_to_the_other_lot():
    doc = {"id": 6, "filename": "CPS AO N°20-2026 LOT 01.pdf", "extracted_text": """
----- PAGE 5 -----
ARTICLE 11. Délai d’exécution des travaux
Conformément à l’article 8 du CCAG-T, le délai global d’exécution des travaux est fixé à Trois (03)
mois à compter du lendemain de la notification de l’ordre de service.
ARTICLE 13. CAUTIONNEMENTS
Le cautionnement provisoire est fixé à : (15
  000,00 Dhs)
Le cautionnement définitif doit être constitué sous 20 jours.
"""}
    one, two = extract_lots(TENDER, [doc])
    assert one["execution"]["label"] == "3 mois" and one["execution"]["days"] is None
    assert one["sources"]["execution"][0]["article"] == "11"
    assert one["guarantee_mad"] == 15000
    assert two["execution"] is None and two["guarantee_mad"] is None


def test_common_cps_clause_requires_matching_scope_on_the_cover():
    doc = {"id": 7, "filename": "C.P. AO.pdf", "extracted_text": """
Cahier des prescriptions spéciales (2 lots)
ARTICLE 8. DUREE DU MARCHE
Le présent marché est conclu pour une durée de SIX (06) mois.
La durée du présent marché court à compter de la date de commencement de l’exécution des prestations prévue par ordre de service.
ARTICLE 9. CAUTIONNEMENT PROVISOIRE
Les concurrents sont dispensés de fournir un cautionnement provisoire.
"""}
    tender = {"objet": "Achat en 2 lots"}
    lots = extract_lots(tender, [doc])
    assert [(l["execution"]["label"], l["guarantee_mad"]) for l in lots] == [("6 mois", 0)] * 2
    doc["extracted_text"] = doc["extracted_text"].replace("(2 lots)", "(3 lots)")
    assert all(l["execution"] is None and l["guarantee_mad"] is None for l in extract_lots(tender, [doc]))


def test_pdf_table_recovers_only_legible_numbered_rows_across_pages():
    notice = {"id": 8, "filename": "Avis.pdf", "extracted_text": """
----- PAGE 1 -----
Estimation en chiffres
N°LOT (DHTTC) Estimation en lettres (Dh TTC)
1 22800,00|Vingt deux mille huit cents dirhams
2 1000,00|Mille dirhams
illisible
3 3846,00|Trois mille huit cent quarante-six dirhams
----- PAGE 2 -----
4 4400,00|Quatre mille quatre cents dirhams
5 4000,00|Quatre mille dirhams
6 6000,00|Six mille dirhams
7 8000,00|Huit mille dirhams
"""}
    lots = extract_lots({"objet": "Achat en 6 lots"}, [notice])
    assert [l["estimate_mad"] for l in lots] == [22800, 1000, 3846, 4400, 4000, 6000]
    assert lots[3]["sources"]["estimate_mad"][0]["page"] == 2


def test_explicit_rectification_supersedes_only_the_identified_lot():
    addendum = {"id": 9, "filename": "Avis rectificatif.pdf", "extracted_text": """
----- PAGE 1 -----
- Le montant de l’estimation de lot ° 2 est passé à : 800 000,00 DH (huit cent mille dirhams)
au lieu du montant estimé précédent de : 719 532,00 DH.
"""}
    one, two = extract_lots(TENDER, [NOTICE, addendum])
    assert one["estimate_mad"] == 470112
    assert two["estimate_mad"] == 800000
    assert two["sources"]["estimate_mad"][0]["document_id"] == 9
    assert two["guarantee_mad"] == 8600
