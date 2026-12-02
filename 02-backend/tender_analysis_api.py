"""Authenticated, versioned tender analysis over official archives and tenant evidence."""

import json
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from bidprep_api import session, tenant
from bidprep_review import review as review_with_ai
from bidprep_rules import source_key, today
from tender_analysis import PARSER_VERSION, assess, evidence_type_matches, extract

router = APIRouter(prefix="/api/tender-analysis")
_REFERENCE = Query(min_length=1, max_length=512)
_LOT = Query(ge=0, le=999)


class RunRequest(BaseModel):
    reference: str = Field(min_length=1, max_length=512)
    lot: int = Field(ge=0, le=999)
    use_ai: bool = False
    language: Literal["fr", "ar"] = "fr"


class ReferenceProof(BaseModel):
    version_id: UUID
    amount_mad: Decimal = Field(ge=0, max_digits=14, decimal_places=2, allow_inf_nan=False)
    public_issuer: bool = False


class RequirementReview(BaseModel):
    reference: str = Field(min_length=1, max_length=512)
    lot: int = Field(ge=0, le=999)
    source_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    requirement_key: str = Field(pattern=r"^[a-f0-9]{64}$")
    correction: str | None = Field(None, max_length=650)
    verified_source: bool = False
    evidence_version: UUID | None = None
    reference_proofs: list[ReferenceProof] = Field(default_factory=list,max_length=12)
    checked_evidence: bool = False


def _json(value):
    return json.loads(json.dumps(value, default=str, ensure_ascii=False))


def _record(conn, company, reference):
    company_id = str(company.get("company_id") or company["id"])
    row = conn.execute("""SELECT t.reference,t.objet,t.organisme,t.date_remise,t.heure_remise,t.lots,
            t.lot_details,t.source_url,t.offer_type
        FROM public.tenders t
        WHERE t.reference=%s AND EXISTS (SELECT 1 FROM public.scores s
            WHERE s.reference=t.reference AND s.company_id=%s)""", (reference,company_id)).fetchone()
    if not row:
        raise HTTPException(404, "Opportunité indisponible pour cette entreprise.")
    return {**_json(row), "deadline": str(row["date_remise"]) if row["date_remise"] else None,
            "deadline_time": str(row["heure_remise"])[:5] if row["heure_remise"] else None}


def _source(conn, company, reference, *, parse=True):
    record = _record(conn, company, reference)
    documents = conn.execute("""SELECT id,filename,doc_type,statut,left(extracted_text,260000) AS extracted_text,
                length(extracted_text)>260000 AS truncated
        FROM public.tender_documents WHERE reference=%s
        ORDER BY CASE WHEN doc_type IN ('RC','CPS','AVIS','ADDITIF') THEN 0 ELSE 1 END,id DESC LIMIT 33""",
        (reference,)).fetchall()
    revision = source_key([PARSER_VERSION, record, _json(documents)])
    if not parse:
        return revision, None
    cached = conn.execute("SELECT facts FROM tender_analysis.sources WHERE reference=%s AND revision=%s",
                          (reference, revision)).fetchone()
    if cached:
        return revision, cached["facts"]
    facts = extract(record, documents[:32])
    if len(documents)>32 or any(doc["truncated"] for doc in documents):
        facts["uncertainties"].append({"code":"unclear_source","description":"Limite de lecture des pièces du dossier atteinte."})
    return revision, _json(facts)


def _lot(facts, number):
    official = {item["number"] for item in facts["lots"]}
    if number not in (official or {0}):
        raise HTTPException(422, "Sélectionnez un lot de cette consultation.")


def _private(conn, cid, reference, lot, revision, company):
    profile = {key: company.get(key) for key in (
        "sectors","keywords","qualification","qualifications","certifications","references_projets","budget_max","max_guarantee",
        "rc","ice","cnss_number","experience_years",
    )}
    docs = conn.execute("""SELECT d.title,d.document_type,v.id AS version_id,
               v.issue_date,v.expiry_date,v.expiry_not_applicable,v.scan_status
        FROM bidprep.company_documents d JOIN LATERAL (
          SELECT id,issue_date,expiry_date,expiry_not_applicable,scan_status FROM bidprep.document_versions
          WHERE company_id=d.company_id AND document_id=d.id ORDER BY version DESC LIMIT 1
        ) v ON TRUE
        WHERE d.company_id=%s AND d.deleted_at IS NULL ORDER BY d.id""", (cid,)).fetchall()
    reviews = conn.execute("""SELECT requirement_key,correction,verified_source,evidence_version,reference_proofs,checked_evidence,updated_at
        FROM tender_analysis.reviews WHERE company_id=%s AND reference=%s AND lot=%s AND source_revision=%s
        ORDER BY requirement_key""", (cid, reference, lot, revision)).fetchall()
    return profile, docs, {row["requirement_key"]:_json(row) for row in reviews}


def _state(conn, company, reference, lot):
    revision, facts = _source(conn, company, reference)
    _lot(facts,lot)
    profile, docs, reviews = _private(conn,company["id"],reference,lot,revision,company)
    day = today()
    digest = source_key(_json([revision,profile,docs,reviews,day]))
    return revision, facts, profile, docs, reviews, day, digest


def _cached(conn, cid, reference, lot, fingerprint):
    return conn.execute("""SELECT result,created_at FROM tender_analysis.runs
        WHERE company_id=%s AND reference=%s AND lot=%s AND fingerprint=%s""",
        (cid,reference,lot,fingerprint)).fetchone()


def _persist(conn, cid, reference, lot, state, fingerprint, ai):
    revision,facts,profile,docs,reviews,day,digest = state
    conn.execute("""INSERT INTO tender_analysis.sources(reference,revision,facts)
        VALUES(%s,%s,%s) ON CONFLICT DO NOTHING""", (reference,revision,Jsonb(facts)))
    evaluation = assess(facts,lot,profile,docs,reviews,day)
    result = _json({**evaluation,"tender":{key:facts[key] for key in (
        "title","buyer","reference","lots","deadline","deadline_time","opening","opening_source","documents")},
        "lot":lot,"source_revision":revision,"input_revision":digest,"fingerprint":fingerprint,"ai":ai,
        "vault_evidence":[{"version_id":doc["version_id"],"title":doc["title"],
                           "document_type":doc["document_type"],"expiry_date":doc["expiry_date"]}
                          for doc in docs if doc["scan_status"]=="clean"]})
    row = conn.execute("""INSERT INTO tender_analysis.runs(company_id,reference,lot,source_revision,fingerprint,result)
        VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING result,created_at""",
        (cid,reference,lot,revision,fingerprint,Jsonb(result))).fetchone()
    return row or _cached(conn,cid,reference,lot,fingerprint)


def _answer(row, current):
    if not row:
        return {"analysis":None,"stale":False}
    result = {**row["result"],"created_at":row["created_at"]}
    stale = result["input_revision"] != current
    if stale:
        # A previous revision stays in the audit history. Do not expose private
        # evidence after a document is removed or replaced.
        return {"analysis":None,"stale":True}
    return {"analysis":result,"stale":False}


def _ai(facts, lot, lang):
    items = {item["key"]:item["source"] for item in facts["requirements"]
             if item["lot"] in (None,lot) and item["source"].get("pages") is not None}
    sections = [{"locator":key,"text":source["excerpt"]} for key,source in items.items()]
    result = review_with_ai(sections,language=lang,use_ai=True)
    findings = [{**item,"source":items[item["locator"]]} for item in result["findings"] if item["locator"] in items]
    return {"status":result["ai_status"],"findings":findings}


@router.get("")
def latest(response: Response, reference: str = _REFERENCE, lot: int = _LOT, company=Depends(session)):
    response.headers["Cache-Control"] = "private, no-store"
    cid = company["id"]
    with tenant(cid) as conn:
        state = _state(conn,company,reference,lot)
        row = conn.execute("""SELECT result,created_at FROM tender_analysis.runs
            WHERE company_id=%s AND reference=%s AND lot=%s
            ORDER BY (result->>'input_revision'=%s) DESC,created_at DESC LIMIT 1""",
            (cid,reference,lot,state[-1])).fetchone()
        return _answer(row,state[-1])


@router.post("/run")
def run(body: RunRequest, response: Response, company=Depends(session)):
    response.headers["Cache-Control"] = "private, no-store"
    cid=company["id"]
    with tenant(cid) as conn:
        state = _state(conn,company,body.reference,body.lot)
        fingerprint = source_key([state[-1],body.use_ai,body.language if body.use_ai else None])
        if cached := _cached(conn,cid,body.reference,body.lot,fingerprint):
            return _answer(cached,state[-1])
        if not body.use_ai:
            row = _persist(conn,cid,body.reference,body.lot,state,fingerprint,{"status":"not_requested","findings":[]})
            return _answer(row,state[-1])
    ai = _ai(state[1],body.lot,body.language)
    with tenant(cid) as conn:
        current = _state(conn,company,body.reference,body.lot)
        if current[-1] != state[-1]:
            raise HTTPException(409,"Le dossier a changé. Relancez l’analyse.")
        row = _persist(conn,cid,body.reference,body.lot,current,fingerprint,ai)
        return _answer(row,current[-1])


@router.put("/review")
def review(body: RequirementReview, response: Response, company=Depends(session)):
    response.headers["Cache-Control"] = "private, no-store"
    cid=company["id"]
    with tenant(cid) as conn:
        # Serializes updates from multiple tabs for the same consultation and lot.
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                     (f"{cid}:{body.reference}:{body.lot}",))
        state = _state(conn,company,body.reference,body.lot)
        revision, facts, _, docs, _, _, _ = state
        if revision != body.source_revision:
            raise HTTPException(409,"Les pièces officielles ont changé. Relancez l’analyse.")
        requirement = next((item for item in facts["requirements"] if item["key"] == body.requirement_key
                            and item["lot"] in (None,body.lot)), None)
        if not requirement:
            raise HTTPException(404,"Exigence introuvable.")
        if body.evidence_version:
            matched = next((doc for doc in docs if doc["version_id"] == body.evidence_version and doc["scan_status"] == "clean"), None)
            if not matched or not evidence_type_matches(requirement.get("document_type"),matched["document_type"]):
                raise HTTPException(404,"Version de justificatif indisponible.")
        checked_versions = {doc["version_id"] for doc in docs if doc["document_type"]=="reference" and doc["scan_status"]=="clean"}
        proof_ids = {proof.version_id for proof in body.reference_proofs}
        if body.reference_proofs and (not requirement.get("reference_threshold") or len(proof_ids) != len(body.reference_proofs)):
            raise HTTPException(422,"Indiquez une version distincte par attestation.")
        if not proof_ids <= checked_versions:
            raise HTTPException(404,"Version de justificatif indisponible.")
        if body.checked_evidence and (not (body.evidence_version or body.reference_proofs) or not body.verified_source):
            raise HTTPException(422,"Vérifiez la source et choisissez une version du justificatif.")
        conn.execute("""INSERT INTO tender_analysis.sources(reference,revision,facts)
            VALUES(%s,%s,%s) ON CONFLICT DO NOTHING""", (body.reference,revision,Jsonb(facts)))
        conn.execute("""INSERT INTO tender_analysis.reviews AS r
            (company_id,reference,lot,source_revision,requirement_key,correction,verified_source,evidence_version,reference_proofs,checked_evidence)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(company_id,reference,lot,source_revision,requirement_key) DO UPDATE SET
                correction=excluded.correction,verified_source=excluded.verified_source,
                evidence_version=excluded.evidence_version,reference_proofs=excluded.reference_proofs,
                checked_evidence=excluded.checked_evidence,updated_at=now()
            WHERE (r.correction,r.verified_source,r.evidence_version,r.reference_proofs,r.checked_evidence)
                IS DISTINCT FROM (excluded.correction,excluded.verified_source,excluded.evidence_version,
                                  excluded.reference_proofs,excluded.checked_evidence)""",
            (cid,body.reference,body.lot,revision,body.requirement_key,
             (body.correction or "").strip() or None,body.verified_source,body.evidence_version,
             Jsonb(_json([proof.model_dump() for proof in body.reference_proofs])),body.checked_evidence))
        refreshed = _state(conn,company,body.reference,body.lot)
        fingerprint = source_key([refreshed[-1],False,None])
        row = _persist(conn,cid,body.reference,body.lot,refreshed,fingerprint,{"status":"not_requested","findings":[]})
        return _answer(row,refreshed[-1])
