"""API du tableau de bord premium — données réelles, plus de fixtures."""
from __future__ import annotations

import json
import os
import re
import sys
import uuid
from datetime import date as _date, datetime as _datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.errors import UniqueViolation
from pydantic import BaseModel

from chat import repondre
from daily_jobs import enqueue, mark_init
import db_cps
from app.tools.storage import sign_download
from app.config import APP_URL

from canaux_locaux import trace  # noqa: E402
from bid_decision import build_bid_actions, format_mad, historical_reason, lot_risks, review_focus
from lot_finance import guarantee_financial_status, guarantee_summary, lot_financial_status
from opportunity_actions import build_actions
from opportunity_archive import load_dce_piece, load_dce_zip
from opportunity_title import display_title, short_title
from inspecteur.tender_lots import is_multi_lot, repair_stored_guarantee

routeur = APIRouter(prefix="/api")
_bearer = HTTPBearer(auto_error=False)
_utc = timezone.utc


def _company_scope(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> str | None:
    from api import _check, require_entreprise

    session = _check(creds)
    if session.get("role") == "admin":
        return None
    company = require_entreprise(session)
    return str(company.get("company_id") or company["id"])


def _require_company(requested: str | None, scope: str | None) -> str:
    if scope is not None:
        if requested is not None and requested != scope:
            raise HTTPException(403, "Accès refusé à cette entreprise")
        return scope
    if not requested:
        raise HTTPException(422, "company_id requis")
    return requested


def _objet(valeur: Any, defaut: Any) -> Any:
    if isinstance(valeur, (dict, list)):
        return valeur
    if isinstance(valeur, str):
        try:
            return json.loads(valeur)
        except Exception:
            return defaut
    return defaut


def _nombre(valeur: Any) -> float | None:
    if valeur is None:
        return None
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


def _jour() -> str:
    return db_cps.query(
        "SELECT (now() at time zone 'Africa/Casablanca')::date::text AS jour"
    )[0]["jour"]


def _secteur_ui(valeur: str | None) -> str:
    v = (valeur or "").lower()
    if v == "it" or any(x in v for x in ("informatique", "numérique", "digital", "logiciel", "cyber")):
        return "it"
    if any(x in v for x in ("travaux", "construction", "bâtiment", "génie civil")):
        return "btp"
    if any(x in v for x in ("fourniture", "mobilier", "équipement", "matériel")):
        return "fournitures"
    if any(x in v for x in ("étude", "audit", "conseil", "formation")):
        return "conseil"
    return "services"


def _statut_ui(valeur: str | None) -> str:
    return {"a_etudier": "study", "envoye": "prep", "gagne": "submitted",
            "perdu": "lost"}.get(valeur or "", "study")


class OpportunityPatch(BaseModel):
    """PATCH partiel : seuls les champs présents dans le corps sont appliqués."""
    statut: str | None = None
    note: str | None = None


_STATUTS_DB = {"a_etudier", "envoye", "gagne", "perdu"}
# Alias UI acceptés pour rester compatible avec le dashboard.
_STATUTS_ALIAS = {"study": "a_etudier", "prep": "envoye",
                  "submitted": "gagne", "lost": "perdu"}


def _statut_db(valeur: str) -> str:
    v = valeur.strip().lower()
    v = _STATUTS_ALIAS.get(v, v)
    if v not in _STATUTS_DB:
        raise HTTPException(400, "statut invalide")
    return v


def _new_since_hours() -> float:
    """Fenêtre « nouveau pour vous » (heures), configurable sans migration."""
    try:
        return max(0.0, float(os.getenv("NEW_SINCE_HOURS", "24")))
    except (TypeError, ValueError):
        return 24.0


def _horodatage(value: Any) -> _datetime | None:
    """Convertit un horodatage DB (timestamptz/date/texte ISO) en UTC conscient."""
    if isinstance(value, _datetime):
        return value if value.tzinfo else value.replace(tzinfo=_utc)
    if isinstance(value, _date):
        return _datetime(value.year, value.month, value.day, tzinfo=_utc)
    if isinstance(value, str) and value.strip():
        try:
            parsed = _datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed = _datetime.strptime(value.strip()[:10], "%Y-%m-%d")
            except ValueError:
                return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=_utc)
    return None


def _est_nouveau(row: dict[str, Any]) -> bool:
    """Déduit 'is_new' du premier horodatage de publication disponible."""
    for colonne in ("first_seen_at", "cree_le", "date_collecte"):
        seen = _horodatage(row.get(colonne))
        if seen is None:
            continue
        delta = (_datetime.now(_utc) - seen).total_seconds()
        return -60 <= delta <= _new_since_hours() * 3600
    return False


_LEGACY_CHECKLIST = {
    "vérifier les qualifications dans le cps et les additifs",
    "vérifier le détail des lots et sous-lots avant dépôt",
    "contrôler les pièces administratives exigées par l'avis",
    "vérifier les conditions de remise et la date limite dans le dossier officiel",
    "vérifier le délai d'exécution dans l'avis officiel et le cctp",
    "vérifier le délai de livraison ou d’exécution avec l’équipe chargée du lot",
    "vérifier la faisabilité du planning avec le conducteur de travaux",
    "confirmer la caution et la capacité financière dans l'avis et les documents officiels",
    "confirmer la caution provisoire auprès de la banque",
    "caution non confirmée dans le dossier officiel",
    "la comparaison des qualifications avec le profil de l’entreprise reste à établir",
}


def _display_justifications(row, company, lot=None, *, multi_lot=False):
    if _objet(row.get("controles"), {}).get("_reason") and (lot or not multi_lot):
        return _objet(row.get("justifications"), [])
    verified = []
    for item in _objet(row.get("justifications"), []) or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("constat") or "").casefold()
        if item.get("kind") == "provisional_guarantee" or (
            text.startswith("caution ") and (
                "vs capacité" in text or "capacité financière" in text
            )
        ) or re.match(r"lot \d+ — caution ", text):
            continue
        verified.append(item)
    if row.get("offer_type") == "bon_de_commande" or (multi_lot and lot is None):
        return verified
    amount = lot.get("guarantee_mad") if lot else (_nombre(row.get("caution_mad")) or None)
    if lot is None and amount is None:
        return verified
    evidence = ((lot or {}).get("sources", {}).get("guarantee_mad") or [{}])[0]
    prefix = f"Lot {lot['number']} — " if lot else ""
    return [{
        "constat": prefix + guarantee_summary(amount, (company or {}).get("max_guarantee")),
        "reference": evidence.get("document") or "Avis officiel",
        "pages": evidence.get("page"),
    }, *verified]


_VERDICT = {"GO": "go", "A_ETUDIER": "study", "NO_GO": "nogo"}


def _opportunite(row: dict[str, Any], company: dict[str, Any] | None = None) -> dict[str, Any]:
    controles = _objet(row.get("controles"), {})
    composantes = _objet(row.get("composantes"), {})
    decision_reason = controles.get("_reason")
    risques = [str(risk) for risk in (_objet(row.get("risques_a_verifier"), []) or [])
               if str(risk).strip().casefold().rstrip(".!") not in _LEGACY_CHECKLIST
               and not str(risk).startswith(("Cautionnement provisoire", "Montant du cautionnement provisoire"))]
    if row.get("offer_type") == "bon_de_commande":
        risques = [
            risk for risk in risques
            if not any(term in str(risk).casefold() for term in (
                "conducteur de travaux", "caution", "budget estimatif", "montant estimatif",
                "attestation de capacité", "cps",
            ))
        ]
    reference = row["reference"]
    documented_lots = [repair_stored_guarantee(lot) for lot in _objet(row.get("lot_details"), [])]
    scored_lots = composantes.get("lots", [])
    lots = documented_lots if len(documented_lots) > 1 else scored_lots
    multi_lot = len(lots) > 1 or is_multi_lot({"objet": row.get("objet"), "lots": row.get("declared_lots")})
    if lots and scored_lots and lots is not scored_lots:
        by_number = {item["number"]: item for item in scored_lots}
        # A DCE update can invalidate the corresponding score until recalculation.
        score_fields = ("match_score", "factors", "confidence", "budget_status", "guarantee_status", "sector_status")
        lots = [{**item, **{field: by_number[item["number"]].get(field) for field in score_fields}} if all(
            by_number.get(item["number"], {}).get(field) == item.get(field)
            for field in ("title", "estimate_mad", "guarantee_mad", "execution")
        ) and item["number"] in by_number else item for item in lots]
    finance_changed = False
    if company is not None and "qualification_check" not in composantes:
        refreshed = []
        for lot in lots:
            finance = lot_financial_status(lot, company)
            changed = lot.get("match_score") is not None and any(
                lot.get(field) != value for field, value in finance.items()
            )
            finance_changed |= changed
            refreshed.append({**lot, **finance, **({"match_score": None} if changed else {})})
        lots = refreshed
    decisions = controles.get("_lot_decisions") or {}
    annotated = []
    for item in lots:
        item = {**item, "documented_risks": lot_risks(item, company or {})}
        if item.get("match_score") == 0 and not item.get("factors") and item.get("title"):
            item = {**item, "match_score": None, "sector_status": "outside_sector"}
        elif item.get("match_score") is not None and (decision := decisions.get(str(item["number"]))):
            qualifications = (item.get("factors") or {}).get("qualification_check") or {}
            qualifications_source = next((q["source"] for q in qualifications.get("sources", [])
                                          if q.get("source", {}).get("filename")), None)
            lot_verdict = _VERDICT[decision["verdict"]]
            reason = decision["reason"]
            if lot_verdict == "go" and qualifications.get("status") != "covered":
                lot_verdict = "study"
                reason = "Les qualifications exigées et leurs justificatifs restent à établir pour ce lot."
            item = {**item, "verdict": lot_verdict, "decision_reason": reason,
                    "qualification_source": qualifications_source,
                    "confidence": decision["confidence"],
                    "evidence_gaps": item.get("factors", {}).get("confiance_detail", {}).get("missing", [])}
        annotated.append(item)
    lots = annotated
    best = next((item for item in lots if item.get("number") == composantes.get("best_lot")
                 and item.get("sector_status") != "outside_sector" and item.get("verdict")
                 and item.get("match_score") is not None), None)
    justifs = _display_justifications(row, company, best, multi_lot=multi_lot)
    citation = next((item for item in justifs if item.get("pages") or item.get("source_url")), None)
    raisons = [item["constat"] for item in justifs if item.get("constat")][:3]
    estimate = best.get("estimate_mad") if best else None if multi_lot else _nombre(row.get("montant_mad"))
    estimate_known = estimate is not None and estimate > 0
    unverified_estimate = "Montant estimatif non établi dans les pièces disponibles."
    estimate_warnings = {"budget estimatif non confirmé dans le dossier officiel", unverified_estimate.casefold().rstrip(".")}
    risques = [unverified_estimate if risk.strip().casefold().rstrip(".") in estimate_warnings else risk
               for risk in risques
               if not estimate_known or risk.strip().casefold().rstrip(".") not in estimate_warnings]
    single_status = None
    if not multi_lot and row.get("offer_type") != "bon_de_commande":
        raw = _nombre(row.get("caution_mad"))
        amount = raw if raw is not None and raw > 0 else 0 if composantes.get("guarantee_status") == "not_required" else None
        limit = (company or {}).get("max_guarantee")
        single_status = guarantee_financial_status(amount, limit)
        if single_status == "above" and not decision_reason:
            risques.append(guarantee_summary(amount, limit))
    lot_analysis_pending = multi_lot and best is None
    if lot_analysis_pending:
        risques = []
        raisons = []
        citation = None
    elif multi_lot:
        risques = [risk["text"] for risk in best["documented_risks"]]
    verdict = best["verdict"] if best else "study" if lot_analysis_pending else _VERDICT.get(row.get("verdict"), "study")
    profile = company or {}
    per_lot = best or {}
    guarantee = per_lot.get("guarantee_mad") if multi_lot else amount if single_status else None
    finances = lot_financial_status({"estimate_mad": estimate if estimate_known else None, "guarantee_mad": guarantee}, profile)
    factors = per_lot.get("factors") or composantes
    qualification = (factors.get("qualification_check") or {}).get("status")
    if qualification is None and not multi_lot:
        qualification = {"ok": "covered", "risque": "missing"}.get(controles.get("qualifications"), "document_unknown")
    if not multi_lot and verdict == "go" and qualification != "covered":
        verdict = "study"
        decision_reason = "Les qualifications exigées et leurs justificatifs restent à établir."
    gaps = (factors.get("confiance_detail") or {}).get("missing") or []
    focus = review_focus(verdict, finances["budget_status"], finances["guarantee_status"], qualification, gaps,
                         pending=lot_analysis_pending, order=row.get("offer_type") == "bon_de_commande")
    stored_reason = per_lot.get("decision_reason") or decision_reason
    decision_reason = ("Les données disponibles ne permettent pas de recommander un lot. Comparez leurs périmètres dans le DCE."
                       if lot_analysis_pending else stored_reason or historical_reason(
                           focus, estimate, guarantee, finances["budget_status"], finances["guarantee_status"]))
    reference_officielle = row.get("reference_officielle") or reference
    official_title = row.get("objet") or reference_officielle
    title = display_title(official_title)
    if multi_lot:
        title = re.split(r"\s*(?::\s*-?\s*|\s+-\s+)Lot n°\s*\d+", title, maxsplit=1, flags=re.I)[0].rstrip()
    opportunity_type = {
        "bon_de_commande": "bon_commande",
        "consultation": "consultation",
    }.get(row.get("offer_type"), "appel_offres")
    return {
        "id": reference,
        "source_ref": reference_officielle,
        "title": {"fr": title, "ar": title},
        "official_title": official_title,
        "card_title": short_title(title),
        "buyer": {"fr": row.get("organisme") or "", "ar": row.get("organisme") or ""},
        "city": row.get("region") or "",
        "sector": _secteur_ui(row.get("secteur")),
        "opportunity_type": opportunity_type,
        "deadline": str(row["date_remise"]) if row.get("date_remise") else "",
        "deadline_time": str(row["heure_remise"])[:5] if row.get("heure_remise") else None,
        "publication_time": str(row["heure_publication"])[:5] if row.get("heure_publication") else None,
        "publication_date": str(row["date_publication"]) if row.get("date_publication") else None,
        "amount": None if multi_lot else _nombre(row.get("montant_mad")),
        "guarantee": None if multi_lot else guarantee,
        "guarantee_status": single_status,
        "budget_status": finances["budget_status"],
        "review": {"focus": focus, "budget_min": _nombre(profile.get("budget_min")),
                   "budget_max": _nombre(profile.get("budget_max")), "guarantee_limit": _nombre(profile.get("max_guarantee")),
                   "budget_status": finances["budget_status"], "guarantee_status": finances["guarantee_status"],
                   "qualification_status": qualification,
                   "calculated_at": calculated_at.isoformat() if (calculated_at := _horodatage(row.get("calcule_le"))) else None,
                   "historical": not stored_reason and not lot_analysis_pending},
        "match_score": best["match_score"] if best else None if multi_lot else row["match_total"],
        "multi_lot": multi_lot,
        "lots": lots,
        "best_lot": best["number"] if best else None,
        "finance_changed": finance_changed,
        "verdict": verdict,
        "decision_reason": decision_reason,
        "risks": list(dict.fromkeys(risk for risk in risques if risk != decision_reason)),
        "reasons": [str(x) for x in raisons],
        "recommendations": [],
        "advice": decision_reason,
        "breakdown": {
            "secteur": composantes.get("secteur", 0),
            "keywords": composantes.get("qualifications", 0),
            "region": composantes.get("region", 0),
            "size": composantes.get("capacite", 0),
            "history": composantes.get("historique", 0),
            "caution": composantes.get("caution", 0),
            "delai": composantes.get("delai", 0),
        },
        "confidence": best["confidence"] if best else "faible" if lot_analysis_pending else controles.get("_confiance", "faible"),
        "evidence_gaps": best["evidence_gaps"] if best else _objet(composantes.get("confiance_detail"), {}).get("missing", []),
        "source_preuve": controles.get("_source_preuve", "metadata_seul"),
        "citation": citation,
        "saved": bool(row.get("statut_dossier")),
        "status": _statut_ui(row.get("statut_dossier")),
        "note": row.get("note") or "",
        "url": row.get("source_url") or None,
        "is_new": _est_nouveau(row),
    }


@routeur.get("/dashboard")
def dashboard(company_id: str | None = None, date: str | None = None,
              limit: int | None = Query(None, ge=1, le=500),
              scope: str | None = Depends(_company_scope)) -> dict[str, Any]:
    company_id = _require_company(company_id, scope)
    digest_date = date or _jour()
    entreprise = db_cps.query(
        "SELECT p.company_id, p.nom, p.secteur, p.region, p.email, p.canaux_optin, "
        "       p.init_status, p.init_started_at, p.init_error, p.qualifications, "
        "       c.qualification, c.certifications, c.max_guarantee, c.budget_min, c.budget_max "
        "FROM company_matching_profiles p LEFT JOIN companies c ON c.company_id = p.company_id "
        "WHERE p.company_id = %s", (company_id,)
    )
    if not entreprise:
        raise HTTPException(404, "entreprise introuvable")

    rows = db_cps.query(
        """
        WITH latest_scores AS (
            SELECT DISTINCT ON (reference)
                   company_id, reference, match_total, composantes, points_perdus, calcule_le
            FROM scores
            WHERE company_id = %s
              AND (%s::date IS NULL OR (calcule_le AT TIME ZONE 'Africa/Casablanca')::date = %s::date)
            ORDER BY reference, calcule_le DESC
        )
        SELECT s.reference, s.match_total, s.composantes, s.points_perdus, s.calcule_le,
               v.verdict, v.controles, v.justifications, v.risques_a_verifier,
               t.objet, t.organisme, t.secteur, t.region, t.montant_mad,
               t.caution_mad, t.date_remise, t.heure_remise, t.date_publication, t.heure_publication, t.source_url,
               t.reference_officielle, t.offer_type, t.lots AS declared_lots, t.lot_details,
               t.cree_le, f.statut_dossier, f.note
        FROM latest_scores s
        LEFT JOIN verdicts v
          ON v.company_id = s.company_id AND v.reference = s.reference
         AND v.rendu_le >= s.calcule_le
        JOIN tenders t ON t.reference = s.reference
        LEFT JOIN favoris f
          ON f.company_id = s.company_id AND f.reference = s.reference
        WHERE t.statut = 'ouvert'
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
        ORDER BY CASE v.verdict WHEN 'GO' THEN 0 WHEN 'NO_GO' THEN 2 ELSE 1 END, s.match_total DESC
        """,
        (company_id, date, date),
    )
    digests = db_cps.query(
        "SELECT contenu_fr, statut_envoi FROM digests "
        "WHERE company_id = %s AND jour = %s ORDER BY jour DESC LIMIT 1",
        (company_id, digest_date),
    )
    digest = _objet(digests[0].get("contenu_fr"), {}) if digests else {}
    if isinstance(digest, dict) and isinstance(digest.get("top_matchs"), list):
        active_refs = {r["reference"] for r in rows}
        top = [item for item in digest["top_matchs"]
               if isinstance(item, dict) and item.get("reference") in active_refs]
        digest = {
            **digest,
            "top_matchs": top,
            "verdicts": {
                key: sum(item.get("verdict") == label for item in top)
                for key, label in (("go", "GO"), ("a_etudier", "A_ETUDIER"), ("no_go", "NO_GO"))
            },
        }
    opportunities = [_opportunite(row, entreprise[0]) for row in rows]
    stats = {
        "total": len(rows),
        "go": sum(1 for offer in opportunities if offer["verdict"] == "go"),
        "a_etudier": sum(1 for offer in opportunities if offer["verdict"] == "study"),
        "no_go": sum(1 for offer in opportunities if offer["verdict"] == "nogo"),
        "dossiers_suivis": sum(1 for r in rows if r.get("statut_dossier")),
        "init_status": entreprise[0].get("init_status") or "ready",
        "init_started_at": str(entreprise[0].get("init_started_at") or "") or None,
    }
    profile = entreprise[0]
    return {
        "date": digest_date,
        "company": entreprise[0],
        "profile": {
            "name": profile.get("nom"),
            "sector": profile.get("secteur"),
            "region": profile.get("region"),
            "missing": {
                "qualifications": not any(profile.get(field) for field in ("qualifications", "qualification", "certifications")),
                "budget": profile.get("budget_max") is None,
                "guarantee": profile.get("max_guarantee") is None,
            },
        },
        "init_status": stats["init_status"],
        "init_error": entreprise[0].get("init_error"),
        "stats": stats,
        "opportunities": opportunities[:limit],
        "digest": digest,
        "digest_status": digests[0].get("statut_envoi") if digests else None,
    }


@routeur.get("/opportunity-document")
def opportunity_document(response: Response, reference: str = Query(min_length=1, max_length=512),
                         scope: str | None = Depends(_company_scope)) -> dict[str, str]:
    if scope is not None and not db_cps.query(
        "SELECT 1 FROM scores WHERE company_id = %s AND reference = %s LIMIT 1", (scope, reference),
    ):
        raise HTTPException(404, "Document indisponible")
    documents = db_cps.query(
        """SELECT storage_bucket, storage_path FROM tender_documents
           WHERE reference = %s AND storage_bucket IN ('tender-originaux', 'cps-originaux', 'cps_documents')
             AND NULLIF(btrim(storage_path), '') IS NOT NULL
           ORDER BY (storage_bucket = 'tender-originaux') DESC,
                    (doc_type = 'CPS') DESC NULLS LAST, id DESC LIMIT 5""", (reference,),
    )
    for document in documents:
        try:
            url = sign_download(document["storage_bucket"], document["storage_path"])
        except RuntimeError as exc:
            raise HTTPException(503, "Service de téléchargement indisponible") from exc
        if url:
            response.headers["Cache-Control"] = "no-store"
            return {"url": url}
    raise HTTPException(404, "Document indisponible")


@routeur.post("/opportunity-archive")
def opportunity_archive(reference: str = Query(min_length=1, max_length=512),
                        scope: str | None = Depends(_company_scope),
                        filename: str | None = Query(None, min_length=1, max_length=512)) -> Response:
    rows = db_cps.query(
        """SELECT t.source_url FROM tenders t WHERE t.reference = %s
           AND (%s::text IS NULL OR EXISTS (
               SELECT 1 FROM scores s WHERE s.reference = t.reference AND s.company_id = %s
           ))""", (reference, scope, scope),
    )
    if not rows:
        raise HTTPException(404, "Dossier indisponible")
    if filename:
        data, media_type = load_dce_piece(reference, rows[0]["source_url"], filename)
        return Response(data, media_type=media_type, headers={"Cache-Control": "private, no-store",
                        "Content-Disposition": "inline" if media_type == "application/pdf" else "attachment",
                        "X-Content-Type-Options": "nosniff"})
    content = load_dce_zip(reference, rows[0]["source_url"])
    name = re.sub(r"[^a-zA-Z0-9_-]+", "-", reference).strip("-")[:100] or "consultation"
    return Response(content, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="dce-{name}.zip"',
        "Cache-Control": "private, no-store",
    })


def _detail_opportunite(reference: str, scope: str | None) -> dict[str, Any]:
    """Dossier complet d'une opportunité documentée, cadré sur l'entreprise."""
    sql = """
        SELECT s.reference, s.company_id, s.match_total, s.composantes, s.points_perdus,
               s.calcule_le, v.verdict, v.controles, v.justifications, v.risques_a_verifier,
               t.objet, t.organisme, t.secteur, t.region, t.montant_mad,
               t.caution_mad, t.date_remise, t.heure_remise, t.date_publication,
               t.heure_publication, t.source_url, t.reference_officielle, t.offer_type,
               t.extraction, t.lots AS declared_lots, t.lot_details, t.cree_le,
               f.statut_dossier, f.note
        FROM scores s
        LEFT JOIN verdicts v
          ON v.company_id = s.company_id AND v.reference = s.reference
         AND v.rendu_le >= s.calcule_le
        JOIN tenders t ON t.reference = s.reference
        LEFT JOIN favoris f
          ON f.company_id = s.company_id AND f.reference = s.reference
        WHERE s.reference = %s
          AND t.statut = 'ouvert'
          AND t.date_remise >= (now() AT TIME ZONE 'Africa/Casablanca')::date
          AND (t.heure_remise IS NULL OR t.date_remise + t.heure_remise > now() AT TIME ZONE 'Africa/Casablanca')
          AND EXISTS (
            SELECT 1 FROM tender_documents d
            WHERE d.reference = t.reference AND (
              (d.statut IN ('extracted', 'ready') AND (
                COALESCE(d.char_count, 0) > 0 OR COALESCE(d.sections, 0) > 0
                OR NULLIF(btrim(COALESCE(d.extracted_text, '')), '') IS NOT NULL))
              OR EXISTS (SELECT 1 FROM cps_sections sec WHERE sec.document_id = d.id)
            )
          )
    """
    params: tuple = (reference,)
    if scope is not None:
        sql += " AND s.company_id = %s"
        params += (scope,)
    sql += " ORDER BY s.calcule_le DESC LIMIT 1"
    rows = db_cps.query(sql, params)
    if not rows:
        raise HTTPException(404, "Opportunité documentée introuvable")
    row = rows[0]
    company_id = scope or str(row["company_id"])
    entreprise = db_cps.query(
        "SELECT p.nom, c.max_guarantee, c.budget_min, c.budget_max "
        "FROM company_matching_profiles p LEFT JOIN companies c ON c.company_id = p.company_id "
        "WHERE p.company_id = %s", (company_id,)
    )
    company = entreprise[0] if entreprise else {}
    opportunite = _opportunite(row, company)
    factors = list(opportunite["breakdown"].values())
    score_components = sum(value for value in factors if isinstance(value, (int, float)))
    score = opportunite["match_score"]
    score_note = ("Les conseils utilisent votre profil actuel. Le Match affiché est celui du dernier calcul."
                  if opportunite["finance_changed"] else None)
    if not opportunite["multi_lot"] and all(isinstance(value, (int, float)) for value in factors) and score_components > score:
        score_note = f"Les facteurs totalisent {score_components} points. Le score retenu après ajustement est {score}/100."
    elif not opportunite["multi_lot"] and score_components < score:
        score_note = "Le détail du calcul enregistré est incomplet. Le total doit être confirmé au prochain calcul."
    documents = db_cps.query(
        """
        SELECT id, doc_type, filename, statut, char_count, sections,
               left(extracted_text, 260000) AS extracted_text
        FROM tender_documents WHERE reference = %s
        ORDER BY CASE
          WHEN doc_type = 'ADDITIF' OR filename ~* '(additif|rectificatif)' THEN 0
          WHEN doc_type IN ('CPS', 'RC') OR filename ~* '(^rc[_. -]|r[eé]glement)' THEN 1
          WHEN doc_type = 'AVIS' THEN 2
          ELSE 3 END, char_count DESC NULLS LAST, id DESC LIMIT 32
        """, (reference,),
    )
    sections = db_cps.query(
        """
        SELECT sec.numero, sec.titre, sec.texte, sec.pages_section, d.filename
        FROM cps_sections sec
        JOIN tender_documents d ON d.id = sec.document_id
        WHERE d.reference = %s
        ORDER BY sec.id LIMIT 40
        """, (reference,),
    )
    best = next((l for l in opportunite["lots"] if l["number"] == opportunite["best_lot"]), None)
    justifications = _display_justifications(row, company, best, multi_lot=opportunite["multi_lot"])
    extraction = _objet(row.get("extraction"), {}) or {}
    points = list(opportunite["risks"])
    actions = build_actions(opportunite, sections, _objet(row.get("controles"), {}), documents)
    bid_actions = build_bid_actions(opportunite, company, actions)
    focus = opportunite["review"]["focus"]
    priority_source = None
    if focus in {"qualifications", "technical_proof"}:
        category = "eligibility"
        if focus == "technical_proof":
            category = ("technical_references" if opportunite["review"]["qualification_status"] == "references_required"
                        else "technical_proof")
        published_source = next((
            item["source"] for item in actions if item.get("category") == category
            and item.get("lot") in (None, opportunite["best_lot"])
        ), None)
        score_source = (best or {}).get("qualification_source")
        priority_source = (published_source or score_source if focus == "technical_proof"
                           else score_source or published_source)
    elif best and focus in {"budget_limit", "guarantee_limit"}:
        field = "estimate_mad" if focus == "budget_limit" else "guarantee_mad"
        evidence = next(iter(best.get("sources", {}).get(field, [])), {})
        if evidence.get("document"):
            priority_source = {"filename": evidence["document"], "pages": evidence.get("page"), "article": evidence.get("article")}
    penalty = next((item for item in actions if item["title"] == "Pénalités de retard prévues par le dossier"), None)
    if penalty:
        points = [point for point in points if not point.startswith("pénalités de retard mentionnées")]
    elif extraction.get("penalty_text"):
        points.insert(0, "Le passage relatif aux pénalités a été repéré, mais sa clause et sa page restent à établir.")
    if extraction.get("visit") and not any(item["title"] == "Modalités de visite" for item in actions):
        points.insert(0, "Une visite est mentionnée, mais les données extraites ne permettent pas d’établir si elle est obligatoire.")
    return {
        "company": {"company_id": company_id,
                    "nom": entreprise[0]["nom"] if entreprise else "Entreprise"},
        "date": _jour(),
        "opportunity": opportunite,
        "analysis": {
            "summary": opportunite["advice"],
            "recommendations": opportunite["recommendations"],
            "advice": opportunite["advice"],
            "points_to_verify": points,
            "evidence": justifications,
            "actions": bid_actions + actions,
            "score_note": score_note,
            "priority_source": priority_source,
        },
        "documents": [{
            "filename": d.get("filename") or "Document du dossier",
            "doc_type": d.get("doc_type") or "",
            "statut": d.get("statut") or "",
            "char_count": d.get("char_count") or 0,
            "sections": d.get("sections") or 0,
            "excerpt": (d.get("extracted_text") or "")[:900],
        } for d in documents[:8]],
        "sections": [{
            "numero": s.get("numero") or "",
            "titre": s.get("titre") or "",
            "texte": (s.get("texte") or "")[:700],
            "pages": s.get("pages_section") or "",
            "filename": s.get("filename") or "",
        } for s in sections],
    }


def _pdf_report(detail: dict[str, Any]) -> bytes:
    """Rapport PDF professionnel, généré à partir des données documentées."""
    from io import BytesIO

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas

    vert = colors.HexColor("#17734f")
    encre = colors.HexColor("#12202b")
    gris = colors.HexColor("#66717a")
    buf = BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    largeur, _ = A4
    y = 800

    def ecrire(texte: str, taille: int = 10, gras: bool = False,
               couleur=None, ecart: int = 14, lien: str | None = None) -> None:
        nonlocal y
        Police = "Helvetica-Bold" if gras else "Helvetica"
        couleur = couleur or encre
        texte = str(texte or "").replace("\u202f", " ").replace("\u00a0", " ")
        for ligne in simpleSplit(texte, Police, taille, largeur - 90):
            if y < 60:
                pdf.showPage()
                y = 800
            pdf.setFont(Police, taille)
            pdf.setFillColor(couleur)
            pdf.drawString(45, y, ligne)
            if lien:
                pdf.linkURL(lien, (45, y - 2, 45 + pdf.stringWidth(ligne, Police, taille), y + taille))
            y -= ecart

    def titre(text: str) -> None:
        nonlocal y
        y -= 6
        ecrire(text, 12, True, vert, 18)
        pdf.setStrokeColor(colors.HexColor("#d9e5de"))
        pdf.line(45, y + 4, largeur - 45, y + 4)
        y -= 10

    o = detail["opportunity"]
    a = detail["analysis"]
    def piece(filename, pages=None):
        query = {"reference": o["id"], "filename": filename}
        first = re.match(r"^(?:p(?:ages?)?\.?\s*)?([1-9]\d*)\b", str(pages or ""), re.I)
        if first:
            query["page"] = first[1]
        return f"{APP_URL.rstrip('/')}/source?{urlencode(query)}"
    ecrire("SOU9NA", 20, True, vert, 26)
    ecrire("Rapport d’analyse d’opportunité", 13, True, encre, 20)
    ecrire(f"Entreprise : {detail['company']['nom']}  |  Généré le {detail['date']}",
           9, False, gris, 22)

    titre("Synthèse de l’opportunité")
    ecrire(o.get("official_title") or o["title"]["fr"], 12, True, encre, 17)
    ecrire(f"{o['source_ref']}  |  {o['buyer']['fr']}", 9, False, gris)
    labels = {"go": "À préparer", "study": "À étudier", "nogo": "À écarter"}
    if o.get("best_lot") is not None:
        ecrire(f"Meilleur match : lot {o['best_lot']} · {o['match_score']}/100 · {labels[o['verdict']]}",
               11, True, encre, 18)
    elif not o.get("multi_lot"):
        ecrire(f"Match {o['match_score']}/100  |  {labels[o['verdict']]}  |  Confiance {o['confidence']}",
               11, True, vert if o["verdict"] == "go" else encre, 18)
    ecrire(o["decision_reason"], 10)
    if a.get("score_note"):
        ecrire(a["score_note"], 9, False, gris, 13)
    deadline = " à ".join(filter(None, (o["deadline"], o.get("deadline_time"))))
    ecrire(f"Remise : {deadline or 'à confirmer'}", 10, True, encre, 16)
    if o.get("multi_lot"):
        titre("Montants, délais et match par lot")
        for lot in o.get("lots", []):
            if y < 135:
                pdf.showPage()
                y = 800
            ecrire(f"Lot {lot['number']} · {lot.get('title') or 'Périmètre à confirmer'}", 10, True, encre)
            amounts = ("Estimation", lot.get("estimate_mad")), ("Caution provisoire", lot.get("guarantee_mad"))
            ecrire("  |  ".join(f"{label} : {format_mad(amount)}" if amount is not None
                              else f"{label} : à confirmer" for label, amount in amounts), 9, False, gris)
            execution = lot.get("execution") or {}
            if lot.get("sector_status") == "outside_sector":
                decision = "Hors secteur"
            elif lot.get("verdict") and lot.get("match_score") is not None:
                decision = f"{labels[lot['verdict']]} · Match {lot['match_score']}/100"
            else:
                decision = "À confirmer"
            ecrire(decision, 10, True)
            if lot.get("decision_reason"):
                ecrire(lot["decision_reason"], 9)
            qual = lot.get("qualification_source")
            if qual:
                caption = " · ".join(str(v) for v in (qual["filename"], qual.get("article"),
                                     f"p. {qual['pages']}" if qual.get("pages") else None) if v)
                ecrire(f"Qualifications : {caption}", 8, False, vert, lien=piece(qual["filename"], qual.get("pages")))
            ecrire(f"Exécution : {execution.get('label') or 'à confirmer'}"
                   + (f" · {execution['starts_from']}" if execution.get("starts_from") else ""), 9)
            for field, sources in lot.get("sources", {}).items():
                if sources:
                    source = sources[0]
                    page_ref = f" · p. {source['page']}" if source.get("page") else ""
                    label = {"estimate_mad": "Estimation", "guarantee_mad": "Caution",
                             "execution": "Exécution"}.get(field, field)
                    filename = source.get("document")
                    article = f" · art. {source['article']}" if source.get("article") else ""
                    ecrire(f"{label} : {filename or 'Pièce du dossier'}{article}{page_ref}", 8, False,
                           vert if filename else gris, lien=piece(filename, source.get("page")) if filename else None)
    else:
        amounts = ("Budget", o["amount"]), ("Caution", o["guarantee"])
        ecrire("  |  ".join(f"{label} : {format_mad(amount)}" if amount is not None
                          else f"{label} : à confirmer" for label, amount in amounts), 9, False, gris)
    source = o.get("url")
    if source and source.startswith(("https://", "http://")):
        label = "Ouvrir l’annonce sur le portail officiel"
        ecrire(label, 9, True, vert, 17, lien=source)

    titre("Exigences et pièces à remettre")
    for item in a["actions"]:
        if y < 130:
            pdf.showPage()
            y = 800
        badge = {"published": "Publié", "document": "Extrait de la pièce", "verify": "À vérifier",
                 "decision": "Décision conseillée", "risk": "Risque", "recommendation": "Recommandation"}[item["status"]]
        ecrire(f"{badge} · {item['title']}", 10, True, encre)
        ref = item["source"]
        parts = [ref.get("filename") or ref.get("reference"), ref.get("article"),
                 f"p. {ref['pages']}" if ref.get("pages") else None]
        link = piece(ref["filename"], ref.get("pages")) if ref.get("filename") else source
        ecrire("Source : " + " · ".join(str(part) for part in parts if part), 8, False, vert, 13, lien=link)
        for line in item["action"].split(" • "):
            ecrire(line, 9, False, encre, 12)
        excerpt = item.get("excerpt")
        if excerpt and not re.search(r"[\u0600-\u06ff]", excerpt):
            ecrire(excerpt, 8, False, gris, 11)
        y -= 5

    if a["points_to_verify"]:
        titre("Vérifications complémentaires")
        for point in dict.fromkeys(a["points_to_verify"]):
            ecrire(f"- {point}", 9, False, encre)
    if detail["documents"]:
        titre("Pièces exploitées")
        for doc in detail["documents"]:
            ecrire(f"{doc['filename']} · {doc['doc_type'] or 'document'}", 9, False, vert, lien=piece(doc["filename"]))
    pdf.save()
    return buf.getvalue()


@routeur.get("/opportunity-detail")
def opportunity_detail(reference: str = Query(min_length=1, max_length=512),
                       scope: str | None = Depends(_company_scope)) -> dict[str, Any]:
    return _detail_opportunite(reference, scope)


@routeur.get("/opportunity-report")
def opportunity_report(reference: str = Query(min_length=1, max_length=512),
                       scope: str | None = Depends(_company_scope)) -> Response:
    detail = _detail_opportunite(reference, scope)
    pdf = _pdf_report(detail)
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in reference)[:80]
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="sou9na-rapport-{safe}.pdf"'},
    )


def _require_scored(reference: str, company_id: str) -> None:
    """Un favori ne peut viser qu'une offre effectivement scorée pour l'entreprise.

    Appliqué aussi aux admins : le company_id fourni reste borné à une
    relation de score réelle, pas à une référence arbitraire.
    """
    rows = db_cps.query(
        """SELECT 1 FROM scores s
           JOIN tenders t ON t.reference = s.reference
           WHERE s.company_id = %s AND s.reference = %s LIMIT 1""",
        (company_id, reference),
    )
    if not rows:
        raise HTTPException(404, "Opportunité indisponible pour cette entreprise")


@routeur.post("/opportunity-save")
@routeur.post("/opportunities/{reference}/save")
def save_opportunity(reference: str, company_id: str = Query(...),
                     saved: bool = Query(True),
                     scope: str | None = Depends(_company_scope)) -> dict[str, Any]:
    company_id = _require_company(company_id, scope)
    if saved:
        _require_scored(reference, company_id)
        db_cps.execute(
            """
            INSERT INTO favoris (company_id, reference) VALUES (%s, %s)
            ON CONFLICT (company_id, reference) DO NOTHING
            """, (company_id, reference),
        )
    else:
        db_cps.execute(
            "DELETE FROM favoris WHERE company_id = %s AND reference = %s",
            (company_id, reference),
        )
    return {"reference": reference, "saved": saved}


@routeur.patch("/opportunity-follow-up")
@routeur.patch("/opportunities/{reference}")
def update_opportunity(reference: str, company_id: str = Query(...),
                       patch: OpportunityPatch | None = None,
                       # Compatibilité avec l'ancien client : query params.
                       statut: str | None = None, note: str | None = None,
                       scope: str | None = Depends(_company_scope)) -> dict[str, Any]:
    company_id = _require_company(company_id, scope)
    if patch is None:
        fournis: set[str] = set()
    else:
        fournis = set(getattr(patch, "model_fields_set", None)
                      or getattr(patch, "__fields_set__", ()))
    statut_fourni = ("statut" in fournis) or statut is not None
    note_fournie = ("note" in fournis) or note is not None
    valeur_statut = patch.statut if patch is not None and "statut" in fournis else statut
    valeur_note = patch.note if patch is not None and "note" in fournis else note
    # Un statut nul n'a pas de sens en base : on le traite comme non fourni.
    statut_fourni = statut_fourni and valeur_statut is not None
    statut_db = _statut_db(valeur_statut) if statut_fourni else None
    if statut_fourni or note_fournie:
        _require_scored(reference, company_id)
    db_cps.execute(
        """
        INSERT INTO favoris (company_id, reference, statut_dossier, note)
        VALUES (%s, %s, COALESCE(%s, 'a_etudier'), %s)
        ON CONFLICT (company_id, reference) DO UPDATE SET
          statut_dossier = CASE WHEN %s THEN EXCLUDED.statut_dossier
                                ELSE favoris.statut_dossier END,
          note = CASE WHEN %s THEN EXCLUDED.note ELSE favoris.note END
        """, (company_id, reference, statut_db, valeur_note,
              statut_fourni, note_fournie),
    )
    return {"reference": reference, "statut": statut_db, "note": valeur_note}


@routeur.post("/companies/{company_id}/init", status_code=202)
def initialiser_company(company_id: str) -> dict[str, Any]:
    """Première analyse immédiate d'une entreprise inscrite en journée."""
    existe = db_cps.query(
        "SELECT 1 FROM company_matching_profiles WHERE company_id = %s", (company_id,)
    )
    if not existe:
        raise HTTPException(404, "entreprise introuvable")
    job = enqueue(company_id, "full", "full")
    mark_init(company_id, "running")
    return {
        "company_id": company_id,
        "init_status": "running",
        "job": job,
    }


def _concierge_agentic_d_abord() -> bool:
    return os.getenv("SOU9NA_AGENTIC_FIRST", "1").strip().lower() in (
        "1", "true", "oui", "yes")


@routeur.post("/chat")
def chat(response: Response, message: str = Query(..., min_length=1, max_length=1200),
         company_id: str | None = None, date: str | None = None,
         reference: str | None = Query(None, max_length=512),
         lot: int | None = Query(None, ge=0, le=999),
         language: Literal["fr", "ar"] | None = None,
         scope: str | None = Depends(_company_scope)) -> dict[str, Any]:
    """Utilise le même moteur local que le service CONCIERGE A2A."""
    company_id = _require_company(company_id, scope)
    response.headers["Cache-Control"] = "private, no-store"
    request_id = f"chat-{uuid.uuid4().hex[:12]}"
    if scope is not None:
        from bidprep_concierge import preparation_reply
        from concierge_tenders import reply

        if result := reply(message, scope, date, reference, lot, language):
            trace("concierge_flow", "ok", request_id, scope, None,
                  [{"agent": "concierge_db_rag", "duration_s": 0.0}])
            return result
        result = preparation_reply(message, scope)
        if result is not None:
            return result
    reponse = repondre(message, company_id, date)
    reponse.setdefault("donnees", {})["source"] = "concierge_local"
    trace("concierge_flow", "ok", request_id, company_id, None,
          [{"agent": "concierge_local", "duration_s": 0.0}])
    return reponse


@routeur.post("/chat/visiteur")
def chat_visiteur(message: str = Query(..., min_length=1)) -> dict[str, Any]:
    return repondre(message, "visiteur")


def _chat_agentic_legacy(message: str, company_id: str,
                         date: str | None = None) -> dict[str, Any]:
    """CONCIERGE : flow Agentic d'abord, repli déterministe si erreur/timeout.

    Le repli reste local et cité : aucun message n'est envoyé depuis ce
    endpoint, la réponse est uniquement renvoyée à l'interface.
    """
    request_id = f"chat-{uuid.uuid4().hex[:12]}"
    detail = "flow Agentic non tenté"
    if _concierge_agentic_d_abord():
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                                "03-agentic-ai" / "compagnon"))
        import agentic_flow

        try:
            # Le chat reste interactif : on ne laisse pas le timeout global
            # (900 s pour les jobs batch) bloquer l'interface.
            timeout = min(int(os.getenv("SOU9NA_AGENTIC_TIMEOUT", "90")), 120)
        except ValueError:
            timeout = 90
        try:
            ok, texte = agentic_flow.run_concierge_flow(
                company_id, message, date, timeout)
            if ok and texte.strip():
                trace("concierge_flow", "ok", request_id, company_id, None,
                      [{"agent": "agentic_concierge", "duration_s": 0.0,
                        "detail": texte[:400]}])
                return {
                    "texte": texte.strip(),
                    "citation": None,
                    "hitl": False,
                    "donnees": {"source": "flow_concierge"},
                }
            detail = texte or "réponse flow vide"
        except Exception as err:  # noqa: BLE001
            detail = f"{type(err).__name__}: {err}"
    reponse = repondre(message, company_id, date)
    reponse.setdefault("donnees", {})["source"] = "langgraph_fallback"
    reponse["donnees"]["detail_agentic"] = detail[:300]
    trace("concierge_flow", "fallback", request_id, company_id, detail[:240],
          [{"agent": "concierge_local", "duration_s": 0.0}])
    return reponse


@routeur.post("/prospects", status_code=201)
def creer_prospect(payload: dict[str, Any]) -> dict[str, Any]:
    """Formulaire d'accès anticipé de la landing — remplace le Supabase externe."""
    nom = str(payload.get("company_name") or "").strip()
    email = str(payload.get("email") or "").strip().lower()
    secteur = str(payload.get("sector") or "").strip()
    if not nom or not email or not secteur or "@" not in email:
        raise HTTPException(422, "nom, email et secteur requis")
    if not payload.get("consent"):
        raise HTTPException(422, "consentement loi 09-08 requis")
    whatsapp = str(payload.get("whatsapp") or "").strip() or None
    taille = str(payload.get("company_size") or "").strip() or None
    lang = "ar" if str(payload.get("lang") or "").lower().startswith("ar") else "fr"
    source = str(payload.get("source") or "landing").strip()[:60] or "landing"

    # Un contact public alimente désormais AUSSI la file d'attente admin :
    # prospects = traces marketing, waitlist = parcours invitation/onboarding.
    deja = db_cps.query(
        """SELECT 1 FROM prospects WHERE lower(email) = %s
           UNION ALL
           SELECT 1 FROM waitlist WHERE lower(email) = %s LIMIT 1""",
        (email, email),
    )
    if deja:
        raise HTTPException(409, "cet email est déjà enregistré")

    try:
        db_cps.execute(
            """
            INSERT INTO prospects (nom, email, whatsapp, secteur, taille,
                                   consentement_loi_09_08, honeypot)
            VALUES (%s, %s, %s, %s, %s, true, '')
            """,
            (nom, email, whatsapp, secteur, taille),
        )
    except UniqueViolation:
        raise HTTPException(409, "cet email est déjà enregistré")

    try:
        db_cps.execute(
            """
            INSERT INTO waitlist (company_name, email, whatsapp, sector,
                                  company_size, lang, consent, source, status)
            VALUES (%s, %s, %s, %s, %s, %s, true, %s, 'pending')
            """,
            (nom, email, whatsapp, secteur, taille, lang, source),
        )
    except UniqueViolation:
        # Course entre deux soumissions simultanées : le contact existe déjà,
        # on ne casse pas l'expérience utilisateur pour autant.
        pass

    return {"succes": True}
