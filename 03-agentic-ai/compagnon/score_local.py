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
from inspecteur.tender_lots import extract_lots, is_multi_lot  # noqa: E402
from lot_finance import guarantee_financial_status, lot_financial_status  # noqa: E402
_env = ROOT / "02-backend" / ".env"
for _l in (_env.read_text(encoding="utf-8").splitlines() if _env.is_file() else ()):
    _l = _l.strip()
    if _l and not _l.startswith("#") and "=" in _l:
        k, v = _l.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())

DOMAIN_ALIASES = {
    "it": ["informatique", "logiciel", "progiciel", "cybersécurité", "télécom",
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
    cur.execute("""SELECT p.*, c.max_guarantee, c.budget_min, c.budget_max
                   FROM company_matching_profiles p JOIN companies c USING (company_id)
                   WHERE p.company_id = %s AND p.statut = ANY(%s)""",
                (company_id, statuts))
    cols = [d[0] for d in cur.description]
    row = cur.fetchone()
    return dict(zip(cols, row)) if row else None


def load_tenders(cur, collect_date: str, all_open: bool = False) -> list[dict]:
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
    cur.execute(sql, params)
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    pending = {row["reference"]: row for row in rows if not row.get("lot_details") and is_multi_lot(row)}
    keys = list(pending)
    for start in range(0, len(keys), 35):
        refs = keys[start:start + 35]
        documents = {ref: [] for ref in refs}
        cur.execute("""
            SELECT reference, id, filename, extracted_text FROM tender_documents
            WHERE reference = ANY(%s) AND statut IN ('extracted', 'ready')
              AND extracted_text IS NOT NULL ORDER BY id
        """, (refs,))
        for reference, document_id, filename, text in cur.fetchall():
            documents[reference].append({"id": document_id, "filename": filename, "extracted_text": text})
        for reference in refs:
            pending[reference]["lot_details"] = extract_lots(pending[reference], documents[reference])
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
    """Niveau de preuve documentaire — jamais deviné à partir du seul titre.

    `eleve` exige caution ET budget explicites, sans erreur d'enrichissement.
    Sans preuve, le score est plafonné et le GO reste impossible côté JUGE.
    """
    extraction = as_dict(tender.get("extraction"))
    signaux = as_list(extraction.get("signals"))
    if tender.get("_lot_scope"):
        if all(tender.get(field) is not None for field in ("montant_mad", "caution_mad", "delai_jours")):
            return "eleve", {"reason": "conditions_du_lot_documentees", "signals": signaux}
        return ("moyen" if signaux else "faible"), {"reason": "conditions_du_lot_partielles", "signals": signaux}
    caution = extraction.get("caution_mad") or None
    budget = extraction.get("budget_mad") or tender.get("montant_mad") or None
    erreur = extraction.get("error") or tender.get("enrich_error") or None

    if caution and budget and not erreur:
        return "eleve", {"reason": "caution_et_budget", "signals": sorted(map(str, signaux))}
    if caution or budget or extraction.get("penalties"):
        return "moyen", {"reason": "signal_partiel", "signals": sorted(map(str, signaux))}
    return "faible", {"reason": "donnees_manquantes", "signals": sorted(map(str, signaux))}


VERSION = "2.4.0-local"


def score_lots(tender: dict, company: dict) -> list[dict]:
    assessments = []
    for lot in as_list(tender.get("lot_details")):
        if not isinstance(lot, dict):
            continue
        amount = lot.get("estimate_mad")
        guarantee = lot.get("guarantee_mad")
        duration = (lot.get("execution") or {}).get("days")
        scope = lot.get("title")
        signals = [key for key, value in (("budget", amount), ("caution", guarantee), ("delai", duration))
                   if value is not None]
        assessed = _score_single({
            **tender, "_lot_scope": True, "objet": scope, "secteur": "",
            "montant_mad": amount, "caution_mad": guarantee, "delai_jours": duration,
            "qualifications_exigees": [], "extraction": {"signals": signals},
        }, company) if scope else None
        assessments.append({
            **lot,
            "match_score": assessed["match_total"] if assessed else (0 if scope else None),
            "factors": assessed["composantes"] if assessed else {},
            "confidence": assessed["composantes"]["confiance"] if assessed else None,
            **lot_financial_status(lot, company),
        })
    return assessments


def score(tender: dict, company: dict) -> dict | None:
    lots = score_lots(tender, company)
    if len(lots) < 2:
        return None if is_multi_lot(tender) else _score_single(tender, company)
    candidates = [lot for lot in lots if lot["match_score"] and lot["factors"]]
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
        cap = float((company.get("budget_max") if tender.get("_lot_scope") else None)
                    or company.get("capacite_mad") or 0)
        mont = float(tender.get("montant_mad") or 0)
        caution_mad = float(tender.get("caution_mad") or 0)
        delai = int(tender.get("delai_jours") or 0)
    except (ValueError, TypeError):
        cap = mont = caution_mad = 0.0
        delai = 0

    # Domaine déjà filtré en amont : socle constant, pas une preuve.
    secteur = 25
    region = 15 if tender.get("region") == company.get("region") else 0

    budget_min = float(company.get("budget_min") or 0) if tender.get("_lot_scope") else 0
    if mont <= 0 or (tender.get("_lot_scope") and not cap and not budget_min):
        capacite = 10          # montant non déclaré → neutre, pas 20
    elif mont < budget_min:
        capacite = 0
    elif cap >= mont or (tender.get("_lot_scope") and not cap):
        capacite = 20
    elif cap >= mont * 0.8:
        capacite = 14
    elif cap >= mont * 0.5:
        capacite = 8
    else:
        capacite = 0

    if delai >= 60:
        delai_pts = 10
    elif delai >= 30:
        delai_pts = 6
    elif delai > 0:
        delai_pts = 2
    else:
        delai_pts = 3          # non renseigné → neutre

    known_caution = caution_mad if caution_mad > 0 or (
        tender.get("_lot_scope") and tender.get("caution_mad") == 0
    ) else None
    caution_status = guarantee_financial_status(known_caution, company.get("max_guarantee"))
    caution_pts = {"within": 10, "not_required": 10, "above": 0}.get(caution_status, 5)

    req = set(map(str, as_list(tender.get("qualifications_exigees"))))
    ent = set(map(str, as_list(company.get("qualifications"))))
    if not req:
        qualifications = 0     # aucune preuve → 0, plafond réel 85/100
        qual_source = "non_renseigne"
    elif req.issubset(ent):
        qualifications = 15
        qual_source = "tender_metadata"
    elif req.intersection(ent):
        qualifications = 7
        qual_source = "tender_metadata_partiel"
    else:
        qualifications = 0
        qual_source = "tender_metadata"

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
        pertes.append(f"delai: tendu (−{10 - delai_pts})")
    if qualifications == 0:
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
            "qualifications_source": qual_source,
            "confiance": confiance,
            "confiance_detail": confiance_detail,
        },
        "points_perdus": pertes,
        "algo_version": VERSION,
    }


def run_scoring(company_id: str, collect_date: str,
                all_open: bool = False) -> dict:
    """Outil interne COMPAGNON : score déterministe + écriture idempotente."""
    import psycopg

    conn = psycopg.connect(os.environ["DATABASE_URL"], prepare_threshold=None)
    try:
        with conn.cursor() as cur:
            company = load_company(cur, company_id)
            if not company:
                raise RuntimeError(f"entreprise {company_id} introuvable ou inactive")
            tenders = load_tenders(cur, collect_date, all_open=all_open)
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
                WHERE company_id = %s AND calcule_le::date = %s
                  AND algo_version <> %s
            """, (company_id, collect_date, version))

            inserted = 0
            for item in scores:
                cur.execute("""
                    INSERT INTO scores
                      (reference, company_id, match_total, composantes, points_perdus, algo_version)
                    VALUES (%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (company_id, reference, algo_version) DO UPDATE SET
                      match_total = EXCLUDED.match_total,
                      composantes = EXCLUDED.composantes,
                      points_perdus = EXCLUDED.points_perdus,
                      calcule_le = now()
                """, (item["reference"], item["company_id"], item["match_total"],
                      json.dumps(item["composantes"]), json.dumps(item["points_perdus"]),
                      item["algo_version"]))
                inserted += 1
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
