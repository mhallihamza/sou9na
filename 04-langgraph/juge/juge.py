# =====================================================================
# JUGE — verdicts GO / A_ETUDIER / NO_GO (déterministe, zéro LLM).
# Lit les scores du jour + tenders + entreprises, écrit verdicts.
# =====================================================================
from __future__ import annotations

import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db_juge
from lot_finance import guarantee_financial_status, guarantee_summary


def _qualifications_ok(entreprise: dict[str, Any], tender: dict[str, Any]) -> tuple[str, list[str]]:
    exigees = set(tender.get("qualifications_exigees") or [])
    detenues = set(entreprise.get("qualifications") or [])
    if not exigees:
        return "inconnu", []
    if not detenues:
        return "inconnu", sorted(exigees)
    manquantes = exigees - detenues
    if not manquantes:
        return "ok", []
    return "risque", sorted(manquantes)


def _dict(valeur: Any) -> dict[str, Any]:
    if isinstance(valeur, dict):
        return valeur
    if isinstance(valeur, str):
        try:
            charge = json.loads(valeur)
            return charge if isinstance(charge, dict) else {}
        except Exception:
            return {}
    return {}


def _nombre(valeur: Any) -> float | None:
    """Retourne un nombre exploitable, ou None si la donnée est absente.

    Une valeur nulle/vide n'est jamais interprétée comme 0 : dans un avis,
    cela veut dire « non extrait », pas « gratuit ».
    """
    if valeur is None or valeur == "":
        return None
    try:
        nombre = float(valeur)
    except (TypeError, ValueError):
        return None
    return nombre if nombre > 0 else None


def _mad(valeur: Any) -> str:
    nombre = _nombre(valeur)
    return "inconnu" if nombre is None else f"{nombre:,.0f} MAD"


def _jours(valeur: Any) -> str:
    nombre = _nombre(valeur)
    return "inconnu" if nombre is None else f"{nombre:,.0f}"


def _confiance(tender: dict[str, Any], score: dict[str, Any]) -> str:
    """La confiance vient du score COMPAGNON, avec repli sur l'extraction."""
    composantes = _dict(score.get("composantes"))
    niveau = composantes.get("confiance")
    if niveau in ("eleve", "moyen", "faible"):
        return str(niveau)
    extraction = _dict(tender.get("extraction"))
    caution = _nombre(extraction.get("caution_mad"))
    budget = _nombre(extraction.get("budget_mad"))
    if budget is None:
        budget = _nombre(tender.get("montant_mad"))
    erreur = extraction.get("error") or tender.get("enrich_error")
    if caution is not None and budget is not None and not erreur:
        return "eleve"
    if caution is not None or budget is not None or extraction.get("penalties"):
        return "moyen"
    return "faible"


def evaluate(tender, entreprise, sc, preuve, selected_lot=None):
    if selected_lot:
        tender = {**tender, "montant_mad": selected_lot.get("estimate_mad"),
                  "caution_mad": selected_lot.get("guarantee_mad"),
                  "delai_jours": (selected_lot.get("execution") or {}).get("days")}
    has_doc = bool(preuve.get("has_doc"))
    nb_documents = int(preuve.get("nb_documents") or 0)
    nb_sections = int(preuve.get("nb_sections") or 0)
    factors = _dict(sc.get("composantes"))
    caution = selected_lot.get("guarantee_mad") if selected_lot else _nombre(tender.get("caution_mad"))
    if factors.get("guarantee_status") == "not_required":
        caution = 0
    elif caution == 0 and not selected_lot and _dict(tender.get("extraction")).get("guarantee_not_required") is not True:
        caution = None
    target = entreprise.get("budget_max")
    capacite = _nombre(target if target is not None else entreprise.get("capacite_mad"))
    plafond = entreprise.get("max_guarantee")
    caution_status = guarantee_financial_status(caution, plafond)
    ctrl_caution = {"not_required": "ok", "within": "ok", "above": "ko"}.get(caution_status, "inconnu")

    # --- Contrôle 2 : ICE / attestations (proxy : montant vs capacité) ---
    montant = _nombre(tender.get("montant_mad"))
    if capacite is None or capacite <= 0 or montant is None or montant <= 0:
        ctrl_ice = "inconnu"
    elif montant > 10 * capacite:
        ctrl_ice = "risque"
    else:
        ctrl_ice = "ok"

    # --- Contrôle 3 : qualifications ---
    qual = factors.get("qualification_check")
    if qual is None:
        ctrl_qual, manquantes = ("inconnu", []) if selected_lot else _qualifications_ok(entreprise, tender)
        qual = {"status": "covered" if ctrl_qual == "ok" else
                "profile_unknown" if manquantes and ctrl_qual == "inconnu" else
                "document_unknown" if ctrl_qual == "inconnu" else "missing"}
    else:
        ctrl_qual = {"covered": "ok", "missing": "risque"}.get(qual["status"], "inconnu")
        manquantes = qual["missing"]
    first_source = next(iter(qual.get("sources", [])), {}).get("source", {})
    locator = ", ".join(filter(None, (first_source.get("filename"), first_source.get("article"))))
    qual_reason = {
        "technical_required": "Le dossier technique exige une note sur les moyens humains et techniques à mobiliser.",
        "references_required": "Le règlement fixe des conditions pour les attestations de prestations similaires. Rassemblez les preuves chiffrées avant de déposer.",
        "document_unknown": (f"Qualifications à confirmer : {locator} ne suffit pas à établir des critères comparables au profil."
                             if locator else "Les pièces extraites ne permettent pas d’établir les qualifications exigées."),
        "profile_unknown": f"Qualifications à renseigner dans le profil : {', '.join(manquantes)}.",
        "missing": f"Qualifications exigées à confirmer avant le dépôt : {', '.join(manquantes)}.",
    }.get(qual["status"])

    # --- Contrôle 4 : délai atteignable ---
    delai = _nombre(tender.get("delai_jours"))
    execution = (selected_lot or {}).get("execution") or {}
    duration = execution.get("label") or (f"{_jours(delai)} jours" if delai is not None else None)
    ctrl_delai = "ok" if execution.get("label") or (delai is not None and delai > 0) else "inconnu"

    controles = {
        "caution_vs_capacite": ctrl_caution,
        "ice_attestations": ctrl_ice,
        "qualifications": ctrl_qual,
        "delai_atteignable": ctrl_delai,
    }

    finance = selected_lot or {}
    budget_status = finance.get("budget_status", factors.get("budget_status"))
    if budget_status == "above":
        controles["budget"] = "risque"
    elif budget_status == "unknown":
        controles["budget"] = "inconnu"

    score = int(sc.get("match_total") or 0)
    confiance = _confiance(tender, sc)
    if not has_doc:
        confiance = "faible"       # aucun document -> jamais "eleve"

    bloquant = any(valeur == "ko" for valeur in controles.values()) or score < 45
    if bloquant:
        verdict = "NO_GO"
    elif (
        not has_doc
        or score < 75
        or confiance != "eleve"
        or {"risque", "inconnu"}.intersection(controles.values())
    ):
        verdict = "A_ETUDIER"
    else:
        verdict = "GO"

    missing_evidence = _dict(factors.get("confiance_detail")).get("missing", [])
    missing_labels = {"quantities": "quantités", "checklist": "pièces à remettre"}
    evidence_reason = ("Éléments non établis dans les pièces extraites : "
                       + " et ".join(missing_labels[field] for field in missing_evidence) + "."
                       if missing_evidence else None)
    reason = next(message for message in (
        "Le cautionnement publié dépasse le plafond déclaré." if ctrl_caution == "ko" else None,
        "Le Match est inférieur au seuil de décision." if score < 45 else None,
        "Hors budget : l’estimation dépasse votre budget cible." if budget_status == "above" else None,
        "Budget cible à renseigner dans le profil." if budget_status == "unknown" and montant else None,
        qual_reason,
        evidence_reason,
        guarantee_summary(caution, plafond) if ctrl_caution == "inconnu" else None,
        "Montant estimatif ou capacité financière non établis." if ctrl_ice != "ok" else None,
        "Délai d’exécution non établi dans les pièces disponibles."
        if ctrl_delai == "inconnu" else None,
        "Les pièces disponibles ne permettent pas encore d’établir une décision favorable."
        if confiance != "eleve" else None,
        "Le Match reste inférieur au seuil requis pour préparer l’offre." if score < 75 else None,
        "Les contrôles documentés sont compatibles avec votre profil.",
    ) if message)

    source_preuve = "document" if has_doc else "metadata_seul"
    controles.update({
        "_score": score,
        "_confiance": confiance,
        "_source_preuve": source_preuve,
        "_documents_exploites": nb_documents,
        "_sections_exploitees": nb_sections,
        "_reason": reason,
    })

    # --- Justifications (≥ 1 citation) ---
    evidence = ((selected_lot or {}).get("sources", {}).get("guarantee_mad") or [{}])[0]
    prefix = f"Lot {selected_lot['number']} — " if selected_lot else ""
    justifications = [{
        "kind": "provisional_guarantee",
        "constat": prefix + guarantee_summary(caution, plafond),
        "reference": evidence.get("document") or "Avis officiel",
        "pages": evidence.get("page"),
    }]
    if ctrl_ice == "inconnu":
        justifications.append({
            "constat": "Montant estimatif ou attestation de capacité non vérifié",
            "reference": "avis officiel, art. montant et attestations",
        })
    elif ctrl_ice == "risque":
        justifications.append({
            "constat": f"montant {_mad(montant)} vs capacité {_mad(capacite)} — effort financier élevé",
            "reference": "avis officiel, art. montant et attestations",
        })
    if not has_doc:
        justifications.append({
            "constat": "Aucun document exploitable pour ce dossier",
            "reference": "dossier officiel à télécharger (CPS / CCTP / additifs)",
        })
    for qualification in qual.get("sources", []):
        source = qualification["source"]
        justifications.append({"constat": qualification["text"],
                               "reference": source["filename"], "article": source["article"],
                               "pages": source["pages"], "source_url": source["url"]})
    if qual_reason and not qual.get("sources"):
        justifications.append({"constat": qual_reason, "reference": "Dossier officiel"})
    if ctrl_delai == "inconnu":
        justifications.append({
            "constat": "Délai d'exécution non renseigné",
            "reference": "avis officiel et CCTP du dossier",
        })
    elif duration:
        execution_source = ((selected_lot or {}).get("sources", {}).get("execution") or [{}])[0]
        justifications.append({
            "constat": f"{prefix}Délai d’exécution publié · {duration}.",
            "reference": execution_source.get("document") or "Dossier officiel",
            "article": execution_source.get("article"),
            "pages": execution_source.get("page"),
        })

    # --- Risques établis lors des contrôles ---
    risques: list[str] = []
    extraction = _dict(tender.get("extraction"))
    if verdict == "A_ETUDIER":
        if not has_doc:
            risques.append("télécharger et analyser le dossier officiel (CPS / CCTP / additifs) avant décision")
        if caution_status in {"unknown", "capacity_unknown", "above"}:
            risques.append(guarantee_summary(caution, plafond))
        if ctrl_ice == "inconnu":
            risques.append("Montant estimatif non établi dans les pièces disponibles." if montant is None
                           else "Renseignez votre budget cible pour comparer ce montant au profil.")
        if ctrl_ice == "risque":
            risques.append("confirmer la capacité financière avec un partenaire")
        if qual_reason:
            risques.append(qual_reason)
        if evidence_reason:
            risques.append(evidence_reason)
        if ctrl_delai == "inconnu":
            risques.append("vérifier le délai d'exécution dans l'avis officiel et le CCTP")
        if extraction.get("penalty_text"):
            risques.append("pénalités de retard mentionnées : " + str(extraction["penalty_text"])[:160])
        if extraction.get("visit"):
            risques.append("visite ou reconnaissance des lieux mentionnée : " + str(extraction["visit"])[:160])

    return verdict, controles, justifications, risques


def juger(date_cible: str, company: str | None = None, *, snapshot=None, connection=None) -> dict[str, Any]:
    """Produit les verdicts pour tous les scores du jour. Retourne un rapport."""
    if snapshot is None:
        scores = db_juge.scores_for_date(date_cible, company)
        docs = db_juge.doc_index()
        tenders = None
        entreprises = {}
    else:
        scores, tender_rows, profile = snapshot
        tenders = {row["reference"]: row for row in tender_rows}
        docs = {row["reference"]: row["_document_summary"] for row in tender_rows}
        entreprises = {company: profile}
    go = a_et = no_go = 0
    avec_doc = sans_doc = 0
    confiances = {"eleve": 0, "moyen": 0, "faible": 0}
    verdict_rows: list[dict[str, Any]] = []
    details = []

    for sc in scores:
        company_id = sc["company_id"]
        reference = sc["reference"]
        tender = db_juge.tender_by_reference(reference) if tenders is None else tenders.get(reference)
        if company_id not in entreprises:
            entreprises[company_id] = db_juge.entreprise_by_id(company_id)
        entreprise = entreprises[company_id]
        if not tender or not entreprise:
            continue
        factors = _dict(sc.get("composantes"))
        preuve = docs.get(reference) or {}
        has_doc = bool(preuve.get("has_doc"))
        lot_decisions = {}
        for lot in factors.get("lots", []):
            if lot.get("match_score") is None or not lot.get("factors"):
                continue
            result = evaluate(tender, entreprise, {"match_total": lot["match_score"],
                              "composantes": lot["factors"]}, preuve, lot)
            lot_decisions[str(lot["number"])] = result
        best = str(factors.get("best_lot"))
        verdict, controles, justifications, risques = (
            lot_decisions[best] if best in lot_decisions else evaluate(tender, entreprise, sc, preuve)
        )
        controles = {**controles, "_best_lot": factors.get("best_lot"), "_lot_decisions": {
            number: {"verdict": info[0], "reason": info[1]["_reason"], "confidence": info[1]["_confiance"]}
            for number, info in lot_decisions.items()
        }}
        confiance = controles["_confiance"]
        source_preuve = controles["_source_preuve"]
        confiances[confiance] += 1

        verdict_rows.append({
            "company_id": company_id,
            "reference": reference,
            "score_version": sc.get("algo_version"),
            "score_timestamp": sc.get("calcule_le"),
            "verdict": verdict,
            "controles": controles,
            "justifications": justifications,
            "risques_a_verifier": risques,
        })
        if has_doc:
            avec_doc += 1
        else:
            sans_doc += 1
        if verdict == "GO":
            go += 1
        elif verdict == "A_ETUDIER":
            a_et += 1
        else:
            no_go += 1
        details.append({
            "company_id": company_id,
            "reference": reference,
            "verdict": verdict,
            "confiance": confiance,
            "source_preuve": source_preuve,
        })

    if connection is None:
        db_juge.write_verdicts(verdict_rows)
    else:
        db_juge.write_verdicts(verdict_rows, connection=connection)

    return {
        "date": date_cible,
        "verdicts_ecrits": len(verdict_rows),
        "go": go,
        "a_etudier": a_et,
        "no_go": no_go,
        "avec_document": avec_doc,
        "sans_document": sans_doc,
        "confiances": confiances,
        "details": details,
    }


if __name__ == "__main__":
    d = sys.argv[1] if len(sys.argv) > 1 else date.today().isoformat()
    company = sys.argv[2] if len(sys.argv) > 2 else None
    print(json.dumps(juger(d, company), indent=2, ensure_ascii=False))
