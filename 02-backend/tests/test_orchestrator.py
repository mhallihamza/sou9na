# =====================================================================
# Orchestrateur : classification heuristique (repli sans LLM).
# Leçons du projet clinique : les messages anglais avec chiffres ne
# doivent PAS détourner l'intention ; les salutations restent des
# salutations même longues.
# =====================================================================
from app.nodes.orchestrator import heuristic_intent


def test_greeting_fr():
    assert heuristic_intent("Bonjour")["intent"] == "greeting"
    assert heuristic_intent("Salam, comment allez-vous ?")["intent"] == "greeting"


def test_greeting_ar():
    assert heuristic_intent("سلام عليكم")["intent"] == "greeting"


def test_opportunities_fr():
    assert heuristic_intent("Quelles opportunités pour moi aujourd'hui ?")["intent"] == "opportunities"
    assert heuristic_intent("Montre-moi les appels d'offres matchés")["intent"] == "opportunities"


def test_opportunities_english_with_number_not_hijacked():
    # Un chiffre dans un message anglais ne doit pas casser la classification
    assert heuristic_intent("Hello, what opportunities do you have for 2026?")["intent"] == "opportunities"


def test_digest_request_priority_over_opportunities():
    # « synthèse des opportunités » = demande de synthèse (plus précis)
    assert heuristic_intent("Envoie-moi la synthèse des opportunités")["intent"] == "digest_request"


def test_profile_update():
    assert heuristic_intent("Je veux changer mon secteur : Informatique")["intent"] == "profile_update"
    assert heuristic_intent("mettre à jour mon profil")["intent"] == "profile_update"


def test_other():
    assert heuristic_intent("Quel temps fait-il à Casablanca ?")["intent"] == "other"
    assert heuristic_intent("12345")["intent"] == "other"


def test_faq_questions_fr_ar_en():
    # posé sur Soukna elle-même : tarifs, fonctionnement, compte…
    assert heuristic_intent("C'est combien l'abonnement ?")["intent"] == "faq"
    assert heuristic_intent("Comment fonctionne Soukna ?")["intent"] == "faq"
    assert heuristic_intent("Où trouver le contact du support ?")["intent"] == "faq"
    assert heuristic_intent("Quel est le prix tarif ?")["intent"] == "faq"
    assert heuristic_intent("كيف أغير тариф؟")["intent"] == "faq"  # comment changer tarif
    assert heuristic_intent("How much is the subscription price?")["intent"] == "faq"


def test_faq_does_not_hijack_useful_intents():
    # « combien » + offres = demande d'opportunités, pas une question faq
    assert heuristic_intent("Combien d'offres aujourd'hui ?")["intent"] == "opportunities"
    # salutation longue avec « comment » = toujours une salutation
    assert heuristic_intent("Salam, comment allez-vous ?")["intent"] == "greeting"
    # « help me change my profile » = update de profil
    assert heuristic_intent("help me change my sector")["intent"] == "profile_update"


def test_language_detection_arabic():
    assert heuristic_intent("شنو هي الخدمة؟")["language"] == "ar"
    assert heuristic_intent("Comment ça marche ?")["language"] == "fr"
    assert heuristic_intent("How much is it?")["language"] == "en"



def test_whatsapp_sender_is_normalized_and_ambiguous_numbers_are_rejected(monkeypatch):
    from app import db

    company = {"phone": "+212600000123"}
    def lookup(sql, params):
        assert "regexp_replace" in sql
        assert params == ("212600000123",)
        return [company]

    monkeypatch.setattr(db, "query", lookup)
    assert db.get_company_by_phone("212600000123") == company
    assert db.get_company_by_phone("+212 600 000 123") == company
    monkeypatch.setattr(db, "query", lambda *_: [company, company])
    assert db.get_company_by_phone("212600000123") is None


def test_whatsapp_dashboard_question_answers_with_link_without_generating_digest(monkeypatch):
    import asyncio
    from app.nodes import orchestrator, response

    company = {"id": "company-test", "status": "active"}
    monkeypatch.setattr(orchestrator.db, "get_company_by_phone", lambda _: company)
    monkeypatch.setattr(response, "APP_URL", "https://capmarches.example")
    monkeypatch.setattr(response, "send_whatsapp", lambda *_: (True, "simulated"))
    state = {
        "message": "Bonjour, où puis-je consulter mes opportunités et le rapport du jour ?",
        "sender_phone": "212600000123",
    }
    routed = asyncio.run(orchestrator.orchestrator_node(state))
    assert routed["intent"] == "dashboard_help"
    reply = asyncio.run(response.response_node(state | routed))
    assert "https://capmarches.example/dashboard" in reply["reply_text"]
    assert "CapMarchés" in reply["reply_text"]
    assert reply["whatsapp_sent"] is True
