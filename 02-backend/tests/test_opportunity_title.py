from opportunity_title import display_title, short_title


def test_display_title_repairs_common_missing_accents_and_preserves_acronyms():
    assert display_title("L’ACHAT DE MATERIELS ET D’EQUIPEMENTS POUR L’ENSAM") == (
        "L’achat de matériels et d’équipements pour l’ENSAM"
    )


def test_short_title_keeps_subject_and_cuts_at_word_boundary():
    subject = "Achat de matériels, de fournitures informatiques et de logiciels"
    assert short_title(subject + " au profit de la Faculté d’Aïn Chock à Casablanca") == subject
    assert short_title(subject, limit=25) == "Achat de matériels, de…"
