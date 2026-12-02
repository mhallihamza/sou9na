"""Documented next steps for the decision to prepare a bid."""
from currency import format_mad


def review_focus(verdict, budget, guarantee, qualification, gaps, *, pending=False, order=False):
    """Which question should a bid manager resolve first? Independent from the Match."""
    if pending:
        return "lot_scope"
    if not order and guarantee == "above":
        return "guarantee_limit"
    if verdict == "nogo":
        return "blocking"
    if budget == "above":
        return "budget_limit"
    if not order and guarantee in {"unknown", "capacity_unknown"}:
        return "guarantee_document" if guarantee == "unknown" else "guarantee_profile"
    if qualification in {"technical_required", "references_required"}:
        return "technical_proof"
    if qualification in {"document_unknown", "missing", "profile_unknown"}:
        return "qualifications"
    if "quantities" in gaps:
        return "quantities"
    if "checklist" in gaps:
        return "checklist"
    return "prepare" if verdict == "go" else "costing"


def historical_reason(focus, amount, guarantee, budget_status, guarantee_status):
    facts = []
    if amount is not None and budget_status == "within":
        facts.append(f"L’estimation de {format_mad(amount)} entre dans votre budget cible.")
    if guarantee and guarantee_status == "within":
        facts.append(f"La caution de {format_mad(guarantee)} respecte votre plafond déclaré.")
    action = {
        "qualifications": "Les justificatifs de qualification restent à rapprocher des exigences du règlement.",
        "technical_proof": "Le règlement demande une note sur les moyens humains et techniques mobilisables.",
        "budget_limit": "L’estimation dépasse votre budget cible. Chiffrez les postes avant d’engager votre équipe.",
        "guarantee_limit": "La caution dépasse le plafond déclaré par votre entreprise.",
        "guarantee_document": "Le montant de la caution ou sa dispense reste à établir dans le dossier.",
        "guarantee_profile": "Renseignez votre plafond de caution pour établir votre capacité à soumissionner.",
        "blocking": "Le dernier verdict est défavorable. Identifiez le critère bloquant dans les pièces avant de mobiliser votre équipe.",
        "quantities": "Les quantités par article restent à établir pour chiffrer l’offre.",
        "checklist": "La liste des pièces exigées reste à établir dans le règlement.",
        "prepare": "Le dernier verdict est favorable. Préparez le chiffrage et les justificatifs avant dépôt.",
        "costing": "Le calcul enregistré ne détaille pas tous les critères. Établissez le coût de revient avant de décider.",
    }
    return " ".join([*facts, action[focus]])


def lot_risks(lot, company):
    risks = []
    for field, status, limit, label in [
        ("estimate_mad", "budget_status", "budget_max", "L’estimation dépasse le budget cible"),
        ("guarantee_mad", "guarantee_status", "max_guarantee", "La caution dépasse le plafond déclaré"),
    ]:
        amount, ceiling = lot.get(field), company.get(limit)
        if lot.get(status) == "above" and amount is not None and ceiling is not None and amount > float(ceiling):
            risks.append({"field": field, "text": f"{label} de {format_mad(amount - float(ceiling))}."})
    qualification = (lot.get("factors") or {}).get("qualification_check") or {}
    if qualification.get("status") == "missing" and qualification.get("missing"):
        text = "Qualifications exigées absentes du profil déclaré : " + ", ".join(qualification["missing"]) + "."
        sources = [q["source"] for q in qualification.get("sources", []) if q.get("source")]
        risks.append({"field": "qualifications", "text": text, "source": sources[0] if len(sources) == 1 else None})
    return risks


def build_bid_actions(offer, company, requirements):
    reference = {"reference": offer["source_ref"], "url": offer.get("url")}
    plan = []

    def add(title, action, source=reference, status="recommendation"):
        plan.append({"status": status, "title": title, "action": action, "source": source})

    def lot_source(lot, field):
        sources = lot.get("sources", {}).get(field) or []
        if not sources:
            return reference
        source = sources[0]
        return {**reference, "filename": source.get("document"), "pages": source.get("page"),
                "article": f"Article {source['article']}" if source.get("article") else None}

    lots = offer.get("lots") or []
    if not offer.get("multi_lot"):
        review = offer.get("review") or {}
        single = {
            "estimate_mad": offer.get("amount"), "guarantee_mad": offer.get("guarantee"),
            "budget_status": review.get("budget_status") or offer.get("budget_status"),
            "guarantee_status": review.get("guarantee_status") or offer.get("guarantee_status"),
        }
        for risk in lot_risks(single, company):
            title = "Budget cible dépassé" if risk["field"] == "estimate_mad" else "Plafond de caution dépassé"
            add(title, risk["text"], status="risk")
    delivery_steps = {}
    for lot in lots:
        if lot.get("sector_status") == "outside_sector":
            continue
        number = lot["number"]
        label = f"Lot {number}"
        for risk in lot.get("documented_risks", []):
            add(label, risk["text"], risk.get("source") or lot_source(lot, risk["field"]), "risk")
        if lot.get("guarantee_status") == "unknown":
            add(f"{label} · Caution non établie",
                "Aucune valeur utilisable ne permet de comparer la caution de ce lot au plafond de l’entreprise.",
                lot_source(lot, "guarantee_mad"), "verify")
        execution = lot.get("execution") or {}
        if execution.get("label"):
            term = execution["label"]
            if execution.get("starts_from"):
                term += " (point de départ : " + execution["starts_from"] + ")"
            source = lot_source(lot, "execution")
            key = (term, source.get("filename"), source.get("article"), source.get("pages"))
            delivery_steps.setdefault(key, (source, []))[1].append(str(number))
    for (term, _, _, _), (source, numbers) in delivery_steps.items():
        label = ("Lot " if len(numbers) == 1 else "Lots ") + ", ".join(numbers)
        add(f"{label} · Planifier l’exécution", f"Délai publié : {term}. "
            "Comparer le calendrier de votre équipe au délai contractuel avant de déposer.", source)

    by_title = {item["title"]: item for item in requirements if item["status"] == "document"}
    review = offer.get("review") or {}
    selected = offer.get("best_lot")
    for item in requirements:
        if item.get("category") == "technical_references" and item.get("lot") in (None, selected):
            add(item["title"], item["action"], item["source"])
    if review.get("focus") in {"qualifications", "technical_proof"}:
        proof = next((item for item in requirements
                      if item.get("category") == "technical_proof" and item.get("lot") in (None, selected)), None)
        eligibility = next((item for item in requirements
                            if item.get("category") == "eligibility" and item.get("lot") in (None, selected)), None)
        if proof and review.get("focus") == "technical_proof":
            add(proof["title"], proof["action"], proof["source"])
        elif eligibility:
            action = {
                "profile_unknown": "Renseigner les qualifications détenues puis joindre les justificatifs correspondants.",
                "missing": "Vérifier si l’entreprise dispose des justificatifs exigés avant d’engager la préparation.",
            }.get(review.get("qualification_status"),
                  "Lire les conditions de participation et relever les justificatifs exigés pour ce marché. "
                  "Les comparer aux pièces disponibles dans l’entreprise avant de décider du dépôt.")
            add("Justificatifs de qualification à valider", action, eligibility["source"], "verify")
    if not delivery_steps and (duration := by_title.get("Délai d’exécution")):
        add("Confirmer le calendrier de livraison",
            "Relever la durée et son point de départ dans la clause. Confirmer les délais des fournisseurs avant de déposer.",
            duration["source"])
    technical = by_title.get("Documentation technique par article")
    if technical:
        add("Éviter l’écartement pour dossier technique incomplet",
            "Pour le lot retenu, attribuer une fiche fabricant ou une notice à chaque ligne du bordereau. "
            "Indiquer la page qui démontre chaque spécification minimale et isoler les écarts avant le dépôt.",
            technical["source"])
    financial = by_title.get("Pièces de l’offre financière")
    if financial:
        add("Fixer votre prix plancher avant de finaliser l’offre",
            "Chiffrer les achats, la livraison, la garantie et les frais financiers par ligne. Ajouter une provision "
            "pour les aléas et la marge minimale. Contrôler les quantités, les totaux HT et la TVA du bordereau.",
            financial["source"])
    admin = by_title.get("Pièces administratives au dépôt") or by_title.get("Pièces justificatives à fournir")
    if admin:
        add("Prévenir un rejet administratif",
            "Attribuer les pièces de dépôt à une personne de l’équipe. Contrôler le signataire, le reçu de caution "
            "lorsqu’il est exigé et la présence des fichiers dans leurs enveloppes avant l’envoi.",
            admin["source"])
    return plan
