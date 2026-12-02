# =====================================================================
# COMPAGNON — Scorer déterministe local (production, 6000+ tenders)
#
# Pourquoi : un LLM ne peut pas restituer 6000 objets JSON de façon
# fiable (troncature, control chars, timeouts). Ce scorer fait le même
# calcul que le Prompt Template-KCyaz du flow, mais en Python pur :
#   - filtre DOMAINE (seulement les AO du secteur de l'entreprise)
#   - score déterministe (25/15/20/10/10/15/5), plafonné à 85 sans
#     qualifications déclarées : on n'invente pas de preuve documentaire.
#   - écriture DB idempotente (ON CONFLICT DO NOTHING)
#
# Le flow platform COMPAGNON reste disponible pour les petits runs /
# démos ; ce script est la voie de production pour la collecte complète.
# =====================================================================
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "02-backend"))
sys.path.insert(0, str(ROOT / "04-langgraph"))
from inspecteur.tender_lots import extract_lots, is_multi_lot, repair_stored_guarantee  # noqa: E402
from lot_finance import guarantee_financial_status, lot_financial_status  # noqa: E402
from opportunity_requirements import decision_evidence, folded  # noqa: E402
_env = ROOT / "02-backend" / ".env"
for _l in (_env.read_text(encoding="utf-8").splitlines() if _env.is_file() else ()):
    _l = _l.strip()
    if _l and not _l.startswith("#") and "=" in _l:
        k, v = _l.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())

DOMAIN_ALIASES = {
    "it": ["informatique", "logiciel", "progiciel", "ordinateur", "serveur informatique", "routeur", "cybersécurité", "télécom",
           "système d’information", "hébergement cloud", "fibre optique"],
    "btp": ["travaux", "construction", "rehabilitation", "réhabilitation",
            "batiment", "bâtiment", "architecture", "genie civil", "génie civil",
            "assainissement", "électricité", "electricite"],
    "construction": ["travaux", "construction", "rehabilitation", "réhabilitation",
                     "batiment", "bâtiment", "architecture", "genie civil",
                     "génie civil", "assainissement", "électricité", "electricite"],
    "fournitures": ["fourniture", "mobilier", "equipement", "équipement",
                    "materiel", "matériel", "consommables"],
    "maintenance": ["maintenance", "nettoyage", "gardiennage", "entretien",
                    "proprete", "propreté", "transport"],
    "transport": ["transport", "logistique"],
    "agriculture": ["agriculture", "agroalimentaire", "alimentaire", "agro"],
    "conseil": ["etude", "étude", "audit", "conseil", "formation",
                "traduction", "communication"],
    "mobilier": ["mobilier", "meuble", "amenagement"],
    "formation": ["formation", "enseignement", "pedagogie"],
    "gardiennage": ["gardiennage", "surveillance", "securite privee"],
    "nettoyage": ["nettoyage", "proprete", "hygiene"],
    "energie": ["energie", "electricite", "photovoltaïque", "eclairage"],
    "eau": ["eau", "assainissement", "hydraulique"],
    "sante": ["sante", "medical", "biomedical", "hospitalier", "pharmaceutique"],
    "impression": ["impression", "imprimerie", "reprographie", "communication"],
    "telecom": ["telecom", "telecommunication", "fibre optique"],
    "hydrocarbures": ["hydrocarbure", "carburant", "lubrifiant", "chimie"],
    "environnement": ["environnement", "dechet", "recyclage"],
    "communication": ["communication", "publicite", "evenementiel"],
    "audit": ["audit", "comptabilite", "commissariat aux comptes"],
    "traduction": ["traduction", "interpretariat"],
    "audiovisuel": ["photographie", "audiovisuel", "production video"],
    "architecture": ["architecture", "architecte", "maitrise d œuvre"],
    "rehabilitation": ["rehabilitation", "renovation", "restauration du batiment"],
    "logiciels": ["logiciel", "progiciel", "application informatique", "developpement logiciel"],
    "cybersecurite": ["cybersecurite", "securite informatique", "securite des systemes"],
    "restauration": ["alimentaire", "denree alimentaire", "restauration collective", "traiteur"],
    "fournitures scolaires": ["fournitures scolaires", "fourniture scolaire", "materiel pedagogique", "cartable", "manuel scolaire"],
}

for code, axe in {"informatique": "it", "travaux": "btp", "etudes": "conseil",
                  "agroalimentaire": "agriculture"}.items():
    DOMAIN_ALIASES[code] = DOMAIN_ALIASES[axe]


def _normalize_domain(value: str | None) -> str:
    word = unicodedata.normalize("NFKD", str(value or "").casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in word if not unicodedata.combining(c))))


def same_domain(company_secteur: str, tender_secteur: str, objet: str = "") -> bool:
    cs = _normalize_domain(company_secteur)
    ts = _normalize_domain(tender_secteur)
    if not cs:
        return False
    if cs in {"it", "informatique"}:
        scope = _normalize_domain(objet)
        specialist_equipment = re.search(
            r"\b(?:photogrammetr\w*|prises? de vues aeriennes?|plongee sous marine|"
            r"photograph\w* sous marines?|videograph\w* sous marines?)\b", scope
        )
        if specialist_equipment and not re.search(r"\b(?:logiciels?|progiciels?|informatique)\b", scope):
            return False
    if cs == ts:
        return True
    if ts in {"", "services", "services et maintenance", "fournitures", "travaux",
              "btp", "conseil et etudes", "bons de commande", "autre"}:
        ts = f"{ts} {_normalize_domain(objet)}"
    aliases = {cs, *(_normalize_domain(a) for a in DOMAIN_ALIASES.get(cs, []))}
    return any(re.search(rf"\b{re.escape(alias)}(?:s|es)?\b", ts) for alias in aliases)


def load_company(cur, company_id: str) -> dict | None:
    statuts = [s.strip() for s in
               os.getenv("SOU9NA_COMPANY_STATUSES", "actif,essai").split(",")
               if s.strip()] or ["actif"]
    cur.execute("""SELECT p.*, c.max_guarantee, c.budget_min, c.budget_max,
                          c.qualification, c.certifications
                   FROM company_matching_profiles p JOIN companies c USING (company_id)
                   WHERE p.company_id = %s AND p.statut = ANY(%s)""",
                (company_id, statuts))
    cols = [d[0] for d in cur.description]
    row = cur.fetchone()
    return dict(zip(cols, row)) if row else None


def load_tenders(cur, collect_date: str, all_open: bool = False, reference: str | None = None) -> list[dict]:
    """Tenders à scorer.

    `all_open=True` sert au rattrapage d'une entreprise inscrite en cours de
    journée : on reprend TOUTES les offres ouvertes déjà collectées (pas
    seulement celles dont `date_collecte` vaut aujourd'hui), sans attendre le
    run du lendemain ni appeler la plateforme Agentic.
    """
    sql = """
        SELECT t.* FROM tenders t
        WHERE t.statut = %s
          AND t.date_remise >= (now() AT TIME ZONE 'Africa/Casablanca')::date
          AND (t.heure_remise IS NULL OR t.date_remise + t.heure_remise > now() AT TIME ZONE 'Africa/Casablanca')
          AND EXISTS (
              SELECT 1 FROM tender_documents d
              WHERE d.reference = t.reference
                AND (
                  (
                    d.statut IN ('extracted', 'ready')
                    AND (
                      COALESCE(d.char_count, 0) > 0
                      OR COALESCE(d.sections, 0) > 0
                      OR NULLIF(btrim(COALESCE(d.extracted_text, '')), '') IS NOT NULL
                    )
                  )
                  OR EXISTS (SELECT 1 FROM cps_sections s WHERE s.document_id = d.id)
                )
          )
    """
    params: tuple = ("ouvert",)
    if not all_open:
        sql += ' AND date_collecte = %s'
        params += (collect_date,)
    if reference is not None:
        sql += " AND t.reference = %s"
        params += (reference,)
    cur.execute(sql, params)
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    by_reference = {row["reference"]: row for row in rows}
    keys = list(by_reference)
    for start in range(0, len(keys), 35):
        refs = keys[start:start + 35]
        documents = {ref: [] for ref in refs}
        cur.execute("""
            SELECT d.reference, d.id, d.filename, d.doc_type,
                   COALESCE(NULLIF(btrim(d.extracted_text), ''), (
                       SELECT string_agg(concat_ws(E'\\n', s.titre, s.texte), E'\\n' ORDER BY s.id)
                       FROM cps_sections s WHERE s.document_id = d.id
                   ))
            FROM tender_documents d
            WHERE d.reference = ANY(%s) AND (
                d.statut IN ('extracted', 'ready') OR d.doc_type = 'ADDITIF'
                OR d.filename ~* '(additif|rectificatif)'
                OR EXISTS (SELECT 1 FROM cps_sections s WHERE s.document_id = d.id)
            ) ORDER BY d.id
        """, (refs,))
        for reference, document_id, filename, doc_type, text in cur.fetchall():
            documents[reference].append({"id": document_id, "filename": filename, "doc_type": doc_type,
                                         "extracted_text": text})
        for reference in refs:
            tender = by_reference[reference]
            tender["_document_summary"] = {"has_doc": True, "nb_documents": sum(
                bool(doc.get("extracted_text")) for doc in documents[reference]
            )}
            multi_lot = is_multi_lot(tender)
            if multi_lot and not tender.get("lot_details"):
                tender["lot_details"] = extract_lots(tender, documents[reference])
            tender["_decision_evidence"] = decision_evidence({
                "source_ref": tender.get("reference_officielle") or reference,
                "url": tender.get("source_url"),
                "opportunity_type": "bon_commande" if tender.get("offer_type") == "bon_de_commande" else "appel_offres",
                "multi_lot": multi_lot,
                "lots": as_list(tender.get("lot_details")),
            }, documents[reference])
    return rows


def as_list(v) -> list:
    if isinstance(v, list):
        return v
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:
            return []
    return []


def as_dict(v) -> dict:
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            parsed = json.loads(v)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def _confidence(tender: dict) -> tuple[str, dict]:
    """Niveau de preuve documentaire utilisé pour plafonner le Match."""
    extraction = as_dict(tender.get("extraction"))
    signaux = as_list(extraction.get("signals"))
    evidence = tender.get("_scope_evidence")
    missing = [field for field in ("quantities", "checklist") if evidence is not None and not evidence.get(field)]
    if tender.get("_lot_scope"):
        if not missing and all(tender.get(field) is not None for field in ("montant_mad", "caution_mad", "delai_jours")):
            return "eleve", {"reason": "conditions_du_lot_documentees", "signals": signaux}
        return ("moyen" if signaux else "faible"), {"reason": "conditions_du_lot_partielles", "signals": signaux, "missing": missing}
    caution = extraction.get("caution_mad") or None
    budget = extraction.get("budget_mad") or tender.get("montant_mad") or None
    erreur = extraction.get("error") or tender.get("enrich_error") or None

    if (caution or _known_guarantee(tender) == 0) and budget and not erreur and not missing:
        return "eleve", {"reason": "caution_et_budget", "signals": sorted(map(str, signaux))}
    if caution or budget or extraction.get("penalties"):
        return "moyen", {"reason": "signal_partiel", "signals": sorted(map(str, signaux)), "missing": missing}
    return "faible", {"reason": "donnees_manquantes", "signals": sorted(map(str, signaux)), "missing": missing}


VERSION = "2.7.0-local"


def _known_guarantee(tender):
    amount = tender.get("caution_mad")
    try:
        amount = float(amount) if amount is not None else None
    except (ValueError, TypeError):
        return None
    if amount is not None and amount > 0:
        return amount
    extraction = as_dict(tender.get("extraction"))
    if amount == 0 and (tender.get("_lot_scope") or extraction.get("guarantee_not_required") is True):
        return 0
    return None


def _qualification_points(company, requirements, complete):
    def code(value):
        return re.sub(r"\s+", "", folded(str(value)))

    declared = {code(value) for value in (
        as_list(company.get("qualifications")) + as_list(company.get("certifications"))
        + re.split(r"[,;\n]", company.get("qualification") or "")
    ) if str(value).strip()}
    expected = {code(value): value for value in requirements}
    missing = [expected[key] for key in sorted(expected.keys() - declared)]
    if not complete:
        if declared and missing:
            return 0, "missing", missing
        return 0, "document_unknown", []
    if not expected or not missing:
        return 15, "covered", []
    if not declared:
        return 0, "profile_unknown", missing
    return (7 if len(missing) < len(expected) else 0), "missing", missing


def score_lots(tender: dict, company: dict) -> list[dict]:
    assessments = []
    has_sector = _normalize_domain(company.get("secteur")) not in {"", "autre"}
    for lot in as_list(tender.get("lot_details")):
        if not isinstance(lot, dict):
            continue
        lot = repair_stored_guarantee(lot)
        amount = lot.get("estimate_mad")
        guarantee = lot.get("guarantee_mad")
        duration = (lot.get("execution") or {}).get("days")
        evidence = tender.get("_decision_evidence", {}).get(lot["number"], {})
        title = lot.get("title")
        scope = " ".join(filter(None, (title, evidence.get("scope_text"))))
        signals = [key for key, value in (("budget", amount), ("caution", guarantee), ("delai", duration))
                   if value is not None]
        assessed = _score_single({
            **tender, "_lot_scope": True, "objet": scope, "secteur": "",
            "montant_mad": amount, "caution_mad": guarantee, "delai_jours": duration,
            "_scope_evidence": evidence, "extraction": {"signals": signals},
        }, company) if scope and has_sector else None
        assessments.append({
            **lot,
            "match_score": assessed["match_total"] if assessed else None,
            "sector_status": "relevant" if assessed else "outside_sector" if scope and has_sector else "unknown",
            "factors": assessed["composantes"] if assessed else {},
            "confidence": assessed["composantes"]["confiance"] if assessed else None,
            **lot_financial_status(lot, company),
        })
    return assessments


def score(tender: dict, company: dict) -> dict | None:
    lots = score_lots(tender, company)
    if len(lots) < 2:
        evidence_by_lot = tender.get("_decision_evidence", {})
        evidence = evidence_by_lot.get(None) or next(iter(evidence_by_lot.values()), None)
        return None if is_multi_lot(tender) else _score_single({**tender, "_scope_evidence": evidence}, company)
    candidates = [lot for lot in lots if lot["match_score"] is not None]
    if not candidates:
        return None
    best = max(candidates, key=lambda lot: lot["match_score"])
    return {
        "reference": tender["reference"], "company_id": company["company_id"],
        "match_total": best["match_score"], "algo_version": VERSION,
        "composantes": {**best["factors"], "lots": lots, "best_lot": best["number"]},
        "points_perdus": [],
    }


def _score_single(tender: dict, company: dict) -> dict | None:
    if not same_domain(company.get("secteur"), tender.get("secteur"), tender.get("objet") or ""):
        return None

    try:
        maximum = company.get("budget_max")
        cap = float(maximum if maximum is not None else company.get("capacite_mad") or 0)
        mont = float(tender.get("montant_mad") or 0)
        delai = int(tender.get("delai_jours") or 0)
    except (ValueError, TypeError):
        cap = mont = 0.0
        delai = 0

    # Domaine déjà filtré en amont : socle constant, pas une preuve.
    secteur = 25
    region = 15 if tender.get("region") == company.get("region") else 0

    budget_min = float(company.get("budget_min") or 0)
    if mont <= 0 or (maximum is None and not cap and not budget_min):
        capacite = 10          # montant non déclaré → neutre, pas 20
    elif mont < budget_min:
        capacite = 0
    elif cap >= mont or (maximum is None and not cap):
        capacite = 20
    elif cap >= mont * 0.8:
        capacite = 14
    elif cap >= mont * 0.5:
        capacite = 8
    else:
        capacite = 0

    # Disponibilité de la durée officielle. La capacité de livraison dépend du fournisseur.
    delai_pts = 10 if delai > 0 else 3

    known_caution = _known_guarantee(tender)
    caution_status = guarantee_financial_status(known_caution, company.get("max_guarantee"))
    caution_pts = {"within": 10, "not_required": 10, "above": 0}.get(caution_status, 5)

    evidence = tender.get("_scope_evidence")
    req = as_list(tender.get("qualifications_exigees")) if evidence is None else evidence["qualification_keys"]
    complete = bool(req) if evidence is None else evidence["qualification_complete"]
    qualifications, qual_status, qual_missing = _qualification_points(company, req, complete)
    if qual_status == "document_unknown":
        if (evidence or {}).get("qualification_references"):
            qual_status = "references_required"
        elif (evidence or {}).get("qualification_manual"):
            qual_status = "technical_required"

    historique = 5
    for h in as_list(company.get("historique")):
        if isinstance(h, dict) and h.get("resultat") == "perdu":
            historique -= 2
    historique = max(historique, 0)

    total = secteur + region + capacite + caution_pts + delai_pts + qualifications + historique
    pertes = []
    if region == 0:
        pertes.append("region: mismatch (−15)")
    if capacite == 0:
        pertes.append("capacite: insuffisante (−20)")
    elif capacite < 20:
        pertes.append(f"capacite: partielle (−{20 - capacite})")
    if caution_pts < 10:
        motif = {
            "above": "au-dessus du plafond de cautionnement",
            "capacity_unknown": "plafond de cautionnement non renseigné",
            "unknown": "montant non établi",
        }[caution_status]
        pertes.append(f"caution: {motif} (−{10 - caution_pts})")
    if delai_pts < 10:
        pertes.append(f"delai: durée non établie (−{10 - delai_pts})")
    if qual_status == "references_required":
        pertes.append("qualifications: attestations de référence exigées, justificatifs à rapprocher")
    elif qual_status == "technical_required":
        pertes.append("qualifications: dossier technique demandé, contrôle des moyens après constitution")
    elif qualifications == 0:
        pertes.append("qualifications: non renseignées ou manquantes (−15)")
    elif qualifications < 15:
        pertes.append("qualifications: partiellement couvertes (−8)")
    if historique < 5:
        pertes.append("historique: marchés perdus")

    confiance, confiance_detail = _confidence(tender)
    if confiance == "faible":
        total = min(total, 65)
        pertes.append("preuves: caution/budget non confirmés (plafond 65)")
    elif confiance == "moyen":
        total = min(total, 72)
        pertes.append("preuves: signal partiel (plafond 72)")

    return {
        "reference": tender.get("reference"),
        "company_id": company.get("company_id"),
        "match_total": total,
        "composantes": {
            "secteur": secteur, "region": region, "capacite": capacite,
            "caution": caution_pts, "delai": delai_pts,
            "qualifications": qualifications, "historique": historique,
            "qualification_check": {"status": qual_status, "missing": qual_missing,
                                    "required": req, "sources": (evidence or {}).get("qualification_sources", [])},
            "guarantee_status": caution_status,
            "budget_status": lot_financial_status({"estimate_mad": mont or None}, company)["budget_status"],
            "confiance": confiance,
            "confiance_detail": confiance_detail,
        },
        "points_perdus": pertes,
        "algo_version": VERSION,
    }


def run_scoring(company_id: str, collect_date: str,
                all_open: bool = False, *, publish_verdicts: bool = False,
                reference: str | None = None) -> dict:
    """Outil interne COMPAGNON : score déterministe + écriture idempotente."""
    import psycopg

    conn = psycopg.connect(os.environ["DATABASE_URL"], prepare_threshold=None)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (company_id,))
            company = load_company(cur, company_id)
            if not company:
                raise RuntimeError(f"entreprise {company_id} introuvable ou inactive")
            tenders = load_tenders(cur, collect_date, all_open=all_open, reference=reference)
            scores = []
            for tender in tenders:
                resultat = score(tender, company)
                if resultat:
                    scores.append(resultat)

            version = VERSION
            # Remplace l'ancienne version pour cette date : sans cela le JUGE
            # verrait deux scores par référence et écraserait le verdict 2 fois.
            cur.execute("""
                DELETE FROM scores
                WHERE company_id = %s AND (calcule_le AT TIME ZONE 'Africa/Casablanca')::date = %s
                  AND algo_version <> %s
                  AND reference = ANY(%s)
            """, (company_id, collect_date, version, [t["reference"] for t in tenders]))
            if all_open:
                cur.execute("""
                    DELETE FROM scores
                    WHERE company_id = %s AND reference = ANY(%s)
                      AND NOT (reference = ANY(%s))
                """, (company_id, [t["reference"] for t in tenders],
                      [item["reference"] for item in scores]))

            inserted = 0
            for item in scores:
                cur.execute("""
                    INSERT INTO scores
                      (reference, company_id, match_total, composantes, points_perdus, algo_version, calcule_le)
                    VALUES (%s,%s,%s,%s,%s,%s,statement_timestamp())
                    ON CONFLICT (company_id, reference, algo_version) DO UPDATE SET
                      match_total = EXCLUDED.match_total,
                      composantes = EXCLUDED.composantes,
                      points_perdus = EXCLUDED.points_perdus,
                      calcule_le = EXCLUDED.calcule_le
                    RETURNING calcule_le
                """, (item["reference"], item["company_id"], item["match_total"],
                      json.dumps(item["composantes"]), json.dumps(item["points_perdus"]),
                      item["algo_version"]))
                item["calcule_le"] = cur.fetchone()[0]
                inserted += 1
            verdicts = None
            if publish_verdicts and scores:
                import juge

                verdicts = juge.juger(collect_date, company_id,
                                      snapshot=(scores, tenders, company), connection=conn)
            conn.commit()

            cur.execute("SELECT count(*) FROM scores")
            total_scores = cur.fetchone()[0]
    finally:
        conn.close()

    return {
        "scores_ecrits": inserted,
        "scores_calcules": len(scores),
        "tenders_lus": len(tenders),
        "total_scores_db": total_scores,
        "algo_version": VERSION,
        "verdicts": verdicts,
        "source": "local_fallback",
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--company", default="EXPLEO-IT-001")
    ap.add_argument("--date", default=date.today().isoformat())
    args = ap.parse_args()

    resultat = run_scoring(args.company, args.date)
    print(f"Scores same-domain: {resultat['scores_calcules']} "
          f"sur {resultat['tenders_lus']} tenders")
    print(f"DB scores: +{resultat['scores_ecrits']}, "
          f"total={resultat['total_scores_db']}")


if __name__ == "__main__":
    main()
