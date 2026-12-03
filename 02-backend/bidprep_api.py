"""Authenticated API for bid preparation. There is no signing or filing endpoint."""
from __future__ import annotations

import base64
import binascii
from contextlib import contextmanager
from collections import Counter
from datetime import date, datetime, time
from decimal import Decimal
import json
import os
import re
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from requests import RequestException

from app import config, db
import bidprep_channels
import bidprep_review
import bidprep_storage
import bidprep_supplier_discovery
import bidprep_workspace as workspace
from bidprep_files import DOCX, MAX_FILE, bounded_pdf_rows, docx, intake, pdf, safe_filename, scan, spreadsheet_rows, xlsx, zip_entries
from bidprep_forms import fill_word, model_candidates
from bidprep_rules import CASABLANCA, administrative_checklist, compare_supplier_offers, document_status, effective_applicability, preparation_audit, price_totals, requirements, schedule, today

class PreparationRoute(APIRoute):
    def get_route_handler(self):
        handler=super().get_route_handler()

        async def redacted(request):
            length=request.headers.get("content-length")
            if length is not None and (not length.isdecimal() or int(length)>MAX_FILE*4//3+8192):
                raise HTTPException(413,"Requête trop volumineuse.")
            try:
                return await handler(request)
            except RequestValidationError as error:
                raise HTTPException(422,"Vérifiez les champs de la préparation.") from error
        return redacted


router = APIRouter(prefix="/api/preparation", tags=["preparation"], route_class=PreparationRoute)
bearer = HTTPBearer(auto_error=False)
MONEY = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=4)]
RATE = Annotated[Decimal, Field(ge=0, le=100, max_digits=7, decimal_places=4)]
Text = Annotated[str, Field(min_length=1, max_length=180)]
KEY = Annotated[str, Header(alias="Idempotency-Key", min_length=16, max_length=100, pattern=r"^[a-zA-Z0-9_.:-]+$")]
NOTICE = "Sou9na prépare et contrôle le dossier. L’entreprise vérifie, signe et dépose elle-même."
ALERTS = ("deadline", "expiry", "blockers", "rfq_due", "quote_expiry")


def enabled():
    return os.getenv("SOU9NA_BIDPREP", "0") == "1"


def limit(name, default):
    try:
        return max(1, int(os.getenv("SOU9NA_BIDPREP_" + name, str(default))))
    except ValueError:
        return default


def session(creds: HTTPAuthorizationCredentials | None = Depends(bearer)):
    from api import _check, require_entreprise

    payload = _check(creds)
    company = require_entreprise(payload)
    if company.get("status") != "active":
        raise HTTPException(403, "Compte entreprise indisponible.")
    return company


def entitled(company):
    plans = set(filter(None, os.getenv("SOU9NA_BIDPREP_PLANS", "").split(",")))
    return enabled() and (not plans or company.get("plan") in plans)


def access(request: Request, company=Depends(session)):
    if not entitled(company):
        raise HTTPException(404, "Assistant de préparation indisponible.")
    if request.method not in {"GET", "HEAD"}:
        with tenant(company["id"]) as conn:
            used=conn.execute("""INSERT INTO bidprep.api_budget(company_id,bucket,count)
                VALUES(%s,date_trunc('minute',now()),1) ON CONFLICT(company_id) DO UPDATE
                SET bucket=EXCLUDED.bucket,count=CASE WHEN bidprep.api_budget.bucket=EXCLUDED.bucket
                    THEN bidprep.api_budget.count+1 ELSE 1 END
                WHERE bidprep.api_budget.bucket<>EXCLUDED.bucket OR bidprep.api_budget.count<%s RETURNING count""",
                (company["id"],limit("WRITES_PER_MINUTE",45))).fetchone()
            if not used:
                raise HTTPException(429,"Trop d’opérations de préparation.",headers={"Retry-After":"60"})
    return company


@contextmanager
def tenant(company_id):
    conn = db.connect()
    try:
        with conn.transaction():
            conn.execute("SELECT set_config('sou9na.bid_company', %s, true)", (str(company_id),))
            yield conn
    finally:
        db.putconn(conn)


def one(conn, sql, params):
    row = conn.execute(sql, params).fetchone()
    if row is None:
        raise HTTPException(404, "Élément introuvable.")
    return row


def audit(conn, cid, action, target=None, operation_key=None):
    conn.execute("""INSERT INTO bidprep.audit_events(company_id,target_id,action,operation_key)
        VALUES (%s,%s,%s,%s) ON CONFLICT (company_id,action,operation_key) DO NOTHING""",
                 (cid, target, action, operation_key))


def approval(conn, company, action, target, detail=None):
    actor = "account:" + str(company["id"])
    conn.execute("INSERT INTO bidprep.approvals(company_id,target_id,action,actor,detail) VALUES(%s,%s,%s,%s,%s)",
                 (company["id"], target, action, actor, Jsonb(detail or {})))
    audit(conn, company["id"], action, target)


def lock_company(conn, cid):
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 29))", (str(cid),))


def encrypt_key():
    secret = os.getenv("SOU9NA_BIDPREP_ENCRYPTION_KEY", "")
    if len(secret) < 32:
        raise HTTPException(503, "Chiffrement du coffre indisponible.")
    return secret


def decimals(row):
    return {key: str(value) if isinstance(value, Decimal) else value for key, value in row.items()}


def attachment(content, filename, media_type):
    return Response(content, media_type=media_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(safe_filename(filename), safe='')}",
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class VaultDocumentFields(Body):
    document_type: Text
    title: Text
    issuer: Text | None = None
    issue_date: date | None = None
    expiry_date: date | None = None
    expiry_not_applicable: bool = False
    notes: str | None = Field(default=None, max_length=800)
    document_id: UUID | None = None


class Upload(VaultDocumentFields):
    filename: Text
    content_base64: str = Field(max_length=MAX_FILE * 4 // 3 + 4)


class DocumentMetadata(Body):
    version_id: UUID
    title: Text | None = None
    issuer: Text | None = None
    issue_date: date | None = None
    expiry_date: date | None = None
    expiry_not_applicable: bool = False
    notes: str | None = Field(default=None, max_length=800)


class OpenRoom(Body):
    reference: str = Field(min_length=1, max_length=512)
    lot: int | None = Field(default=None, ge=1, le=999)


class OpeningReview(Body):
    opening_date: date
    filename: str = Field(min_length=1,max_length=500)
    page: int | None = Field(default=None,ge=1,le=10000)
    article: Text | None = None


class ItemEdit(Body):
    assignee: Text | None = None
    due_date: date | None = None
    comments: str | None = Field(default=None, max_length=1200)
    document_version_id: UUID | None = None
    stage: Literal["submission", "after_selection", "unclassified"]
    confirmation: Literal["reviewed", "to_sign"] | None = None


class PriceLine(Body):
    number: Annotated[str, Field(pattern=r"^[0-9A-Za-z_-]{1,20}$")]
    designation: Annotated[str, Field(min_length=1, max_length=600)]
    quantity: Annotated[Decimal, Field(gt=0, max_digits=16, decimal_places=4)] | None = None
    unit: Annotated[str, Field(min_length=1, max_length=30)] | None = None
    unit_price: MONEY | None = None
    unit_cost: MONEY | None = None
    vat: RATE | None = None
    technical_version_id: UUID | None = None
    technical_reviewed: bool = False


class Assumptions(Body):
    transport: MONEY | None = None
    warranty: MONEY | None = None
    finance: MONEY | None = None
    contingency: MONEY | None = None
    minimum_margin: Annotated[Decimal, Field(ge=0, lt=100, decimal_places=2)] | None = None


class SpreadsheetPreview(Body):
    version_id: UUID


class ScheduleImport(SpreadsheetPreview):
    articles: list[Annotated[str, Field(pattern=r"^[0-9A-Za-z_-]{1,20}$")]] = Field(min_length=1,max_length=250)


class SupplierProfile(Body):
    name: Text
    categories: list[Text] = Field(default_factory=list, max_length=12)
    city: Text | None = None
    notes: str | None = Field(default=None, max_length=800)
    terms: str | None = Field(default=None, max_length=500)
    rating: int | None = Field(default=None, ge=1, le=5)


class Supplier(SupplierProfile):
    email: Text | None = None
    phone: str | None = Field(default=None, pattern=r"^\+[1-9]\d{7,14}$")
    purpose_note: str | None = Field(default=None, max_length=600)
    whatsapp_opt_in: bool = False


class Rfq(Body):
    contact_ids: list[UUID] = Field(min_length=1, max_length=15)
    line_ids: list[UUID] = Field(min_length=1, max_length=250)
    response_due: date
    language: Literal["fr", "ar"] = "fr"


class QuoteLine(Body):
    line_id: UUID
    unit_cost: MONEY
    brand: Text | None = None
    notes: str | None = Field(default=None, max_length=800)
    page: int | None = Field(default=None, ge=1, le=10000)
    conformity: Literal["unknown", "conforming", "nonconforming"] = "unknown"
    confirmed: bool = False


class Quote(Body):
    contact_id: UUID
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    expires_on: date | None = None
    lead_days: int | None = Field(default=None, ge=0, le=3000)
    warranty: Text | None = None
    document_version_id: UUID | None = None
    lines: list[QuoteLine] = Field(min_length=1, max_length=250)


class QuoteImport(Body):
    version_id: UUID
    contact_id: UUID
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    expires_on: date | None = None
    lead_days: int | None = Field(default=None, ge=0, le=3000)


class QuoteConfirmation(Body):
    conformity: Literal["conforming", "nonconforming"]


class Draft(Body):
    item_id: UUID
    kind: Literal["technical_memo", "company_identification"]
    team: str | None = Field(default=None, max_length=2500)
    equipment: str | None = Field(default=None, max_length=2500)
    methodology: str | None = Field(default=None, max_length=2500)
    planning: str | None = Field(default=None, max_length=2500)
    quality: str | None = Field(default=None, max_length=2500)
    references: str | None = Field(default=None, max_length=2500)


class OfficialDraft(Body):
    item_id: UUID
    filename: str = Field(min_length=1,max_length=500)
    individual_company: Literal[True]


class ReviewRequest(Body):
    use_ai: bool = False
    language: Literal["fr", "ar"] = "fr"


class ItemDocumentReview(Body):
    version_id: UUID
    language: Literal["fr", "ar"] = "fr"


class MemoRewrite(Body):
    language: Literal["fr", "ar"] = "fr"
    sections: dict[Literal["team", "equipment", "methodology", "planning", "quality", "references"],
                   Annotated[str, Field(min_length=1, max_length=2500)]] = Field(min_length=1, max_length=6)


class ProposalEdit(Body):
    content: str = Field(max_length=12000)
    revision: int = Field(ge=0)
    approve: bool = False


class SubmissionEvent(Body):
    revision: int = Field(ge=0)
    status: Literal["preparing", "submitted", "under_evaluation", "awarded", "not_awarded", "cancelled", "archived"]
    submitted_on: date | None = None
    external_reference: str | None = Field(default=None, max_length=160)
    evidence_version_id: UUID | None = None
    note: str | None = Field(default=None, max_length=800)


class ProposalAid(Body):
    content: str = Field(min_length=1, max_length=2500)
    language: Literal["fr", "ar"] = "fr"


class Preference(Body):
    enabled: bool = True
    language: Literal["fr", "ar"] = "fr"
    email_enabled: bool = False
    whatsapp_enabled: bool = False
    quiet_start: time | None = None
    quiet_end: time | None = None


@router.get("/capabilities")
def capabilities(company=Depends(session)):
    return {"enabled": entitled(company), "max_file_bytes": MAX_FILE, "rfq_email": bidprep_channels.available(),
            "document_ai": entitled(company) and config.llm_ready(config.DOCUMENT_REVIEW_LLM_PROVIDER),
            "supplier_discovery": entitled(company) and bidprep_supplier_discovery.search_enabled()}


@router.get("/vault")
def vault(offset: int = Query(0, ge=0), size: int = Query(30, ge=1, le=100), company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        types = conn.execute("SELECT * FROM bidprep.document_types ORDER BY category,code").fetchall()
        docs = conn.execute("""SELECT d.id,d.title,d.document_type,v.id AS version_id,v.version,v.filename,v.sha256,
                 v.issuer,v.issue_date,v.expiry_date,v.expiry_not_applicable,v.notes,v.scan_status,v.scan_reason
          FROM bidprep.company_documents d JOIN LATERAL (
            SELECT * FROM bidprep.document_versions WHERE company_id=d.company_id AND document_id=d.id
            ORDER BY version DESC LIMIT 1) v ON true
          WHERE d.company_id=%s AND d.deleted_at IS NULL ORDER BY d.created_at DESC,d.id DESC LIMIT %s OFFSET %s""",
                            (cid, size, offset)).fetchall()
        for row in docs:
            row["status"] = document_status(row, today(), limit("EXPIRY_DAYS", 30))
        audit(conn,cid,"list_vault")
        return {"types": types, "documents": docs}


def validate_document_dates(issue_date: date | None, expiry_date: date | None, no_expiry: bool) -> None:
    if issue_date and issue_date > today():
        raise HTTPException(422, "La date d’émission ne peut pas être dans le futur.")
    if expiry_date and no_expiry:
        raise HTTPException(422, "Effacez la date d’expiration ou décochez la validité sans échéance.")
    if issue_date and expiry_date and expiry_date < issue_date:
        raise HTTPException(422, "La date d’expiration doit être égale ou postérieure à la date d’émission.")


@router.post("/vault", status_code=201)
def upload(body: Upload, company=Depends(access)):
    cid = company["id"]
    key = encrypt_key()
    validate_document_dates(body.issue_date, body.expiry_date, body.expiry_not_applicable)
    try:
        content = base64.b64decode(body.content_base64, validate=True)
    except (ValueError, binascii.Error) as error:
        raise HTTPException(422, "Fichier illisible.") from error
    filename, media_type, digest, state = intake(body.filename, content)
    with tenant(cid) as conn:
        lock_company(conn, cid)
        if not body.document_id:
            existing = existing_vault_document(conn, cid, digest)
            if existing:
                return {**existing, "already_present": True}
        version = save_upload(conn, cid, body, filename, media_type, digest, state, content, key)
    if state.status == "clean":
        version["review"] = bidprep_review.review(
            bidprep_review.read_sections(filename, content), language="fr", use_ai=False,
            validity=document_status({**body.model_dump(), "scan_status": state.status}, today()),
        )
    return version


def existing_vault_document(conn, cid, digest):
    return conn.execute("""SELECT v.id,v.document_id,v.version,v.scan_status,v.scan_reason
        FROM bidprep.company_documents d JOIN LATERAL (
            SELECT id,document_id,version,scan_status,scan_reason,sha256 FROM bidprep.document_versions
            WHERE company_id=d.company_id AND document_id=d.id ORDER BY version DESC LIMIT 1
        ) v ON true WHERE d.company_id=%s AND d.deleted_at IS NULL AND v.sha256=%s
        ORDER BY (v.scan_status='clean') DESC,d.created_at,d.id LIMIT 1""", (cid, digest)).fetchone()


@router.post("/vault/import-profile/{digest}", status_code=201)
def import_profile_document(digest: str, company=Depends(access)):
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise HTTPException(404, "Élément introuvable.")
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        profile = one(conn, """SELECT filename,pdf,document_type,issued_on,expires_on
            FROM public.company_documents WHERE company_id=%s AND sha256=%s FOR SHARE""", (cid, digest))
        existing = existing_vault_document(conn, cid, digest)
        if existing:
            return {**existing, "already_present": True}
        content = bytes(profile["pdf"])
        filename, media_type, verified_digest, state = intake(profile["filename"], content)
        if verified_digest != digest:
            raise HTTPException(409, "Le contenu ne correspond pas à la pièce du profil.")
        meta = VaultDocumentFields(document_type=profile["document_type"] or "other", title=filename,
                                   issue_date=profile["issued_on"], expiry_date=profile["expires_on"])
        version = save_upload(conn, cid, meta, filename, media_type, digest, state, content, encrypt_key())
        audit(conn, cid, "import_profile_document", version["id"])
        return version


def save_upload(conn, cid, body, filename, media_type, digest, state, content, key):
    with conn.transaction():
        consumed = conn.execute("SELECT COALESCE(sum(size_bytes),0) AS used FROM bidprep.document_versions WHERE company_id=%s",
                                (cid,)).fetchone()["used"]
        if consumed + len(content) > limit("STORAGE_MIB", 100) * 1024 * 1024:
            raise HTTPException(429, "Quota du coffre atteint.")
        one(conn, "SELECT 1 FROM bidprep.document_types WHERE code=%s", (body.document_type,))
        if body.document_id:
            doc = one(conn, """SELECT id FROM bidprep.company_documents
                WHERE company_id=%s AND id=%s AND document_type=%s AND deleted_at IS NULL FOR UPDATE""",
                      (cid, body.document_id, body.document_type))
        else:
            doc = one(conn, """INSERT INTO bidprep.company_documents(company_id,document_type,title)
                               VALUES(%s,%s,%s) RETURNING id""", (cid, body.document_type, body.title))
        ciphertext = conn.execute("SELECT pgp_sym_encrypt_bytea(%s,%s,'cipher-algo=aes256') AS payload",
                                  (content,key)).fetchone()["payload"]
        object_key = bidprep_storage.write(cid, ciphertext) if bidprep_storage.configured() else None
        try:
            version = one(conn, """INSERT INTO bidprep.document_versions
              (company_id,document_id,version,filename,media_type,size_bytes,sha256,encrypted_content,object_key,issuer,
               issue_date,expiry_date,expiry_not_applicable,notes,scan_status,scan_reason)
           VALUES(%s,%s,(SELECT COALESCE(max(version),0)+1 FROM bidprep.document_versions WHERE company_id=%s AND document_id=%s),
               %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           RETURNING id,document_id,version,scan_status,scan_reason""",
                      (cid, doc["id"], cid, doc["id"], filename, media_type, len(content), digest,
                       None if object_key else ciphertext, object_key, body.issuer,
                       body.issue_date, body.expiry_date, body.expiry_not_applicable, body.notes, state.status, state.reason))
            audit(conn, cid, "upload_document", version["id"])
        except Exception:
            if object_key:
                bidprep_storage.remove(cid, object_key)
            raise
        return version


@router.patch("/vault/{document_id}")
def edit_document_metadata(document_id: UUID, body: DocumentMetadata, company=Depends(access)):
    cid = company["id"]
    changes = body.model_dump(exclude_unset=True, exclude={"version_id"})
    if not changes or ("title" in changes and changes["title"] is None):
        raise HTTPException(422, "Renseignez les informations à modifier.")
    with tenant(cid) as conn:
        lock_company(conn, cid)
        current = one(conn, """SELECT d.title, v.id AS version_id, v.issuer, v.issue_date,
                 v.expiry_date, v.expiry_not_applicable, v.notes
            FROM bidprep.company_documents d JOIN LATERAL (
              SELECT * FROM bidprep.document_versions
              WHERE company_id=d.company_id AND document_id=d.id ORDER BY version DESC LIMIT 1
            ) v ON true WHERE d.company_id=%s AND d.id=%s AND d.deleted_at IS NULL""", (cid, document_id))
        if current["version_id"] != body.version_id:
            raise HTTPException(409, "Une nouvelle version est disponible. Actualisez le coffre puis réessayez.")
        values = {**current, **changes}
        issue, expiry, no_expiry = (values[key] for key in ("issue_date", "expiry_date", "expiry_not_applicable"))
        date_changes = any(values[key] != current[key] for key in ("issue_date", "expiry_date", "expiry_not_applicable"))
        if date_changes:
            validate_document_dates(issue, expiry, no_expiry)
        if any(values[key] != current[key] for key in changes):
            conn.execute("UPDATE bidprep.company_documents SET title=%s WHERE company_id=%s AND id=%s",
                         (values["title"], cid, document_id))
            conn.execute("""UPDATE bidprep.document_versions SET issuer=%s,issue_date=%s,expiry_date=%s,
                         expiry_not_applicable=%s,notes=%s WHERE company_id=%s AND id=%s""",
                         (values["issuer"], issue, expiry, no_expiry, values["notes"], cid, body.version_id))
            if date_changes:
                refs = (cid, body.version_id)
                conn.execute("""WITH items AS (
                      UPDATE bidprep.preparation_items SET confirmation=NULL
                      WHERE company_id=%s AND document_version_id=%s RETURNING room_id
                    ), lines AS (
                      UPDATE bidprep.price_lines SET technical_reviewed=false
                      WHERE company_id=%s AND technical_version_id=%s RETURNING room_id
                    )
                    UPDATE bidprep.preparation_rooms SET readiness='draft',updated_at=now()
                    WHERE company_id=%s AND id IN (SELECT room_id FROM items UNION SELECT room_id FROM lines)""",
                             (*refs, *refs, cid))
            audit(conn, cid, "edit_document_metadata", body.version_id)
        return {"id": document_id, **values}


@router.get("/vault/{document_id}/versions")
def versions(document_id: UUID, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        one(conn, "SELECT id FROM bidprep.company_documents WHERE company_id=%s AND id=%s AND deleted_at IS NULL", (cid, document_id))
        rows = conn.execute("""SELECT id,version,filename,issue_date,expiry_date,expiry_not_applicable,scan_status,scan_reason,issuer,created_at
                              FROM bidprep.document_versions WHERE company_id=%s AND document_id=%s ORDER BY version DESC""",
                            (cid, document_id)).fetchall()
        audit(conn, cid, "view_document", document_id)
        return rows


def clean_version(conn, cid, version_id):
    return one(conn, """SELECT v.filename,v.media_type,v.sha256,v.encrypted_content,v.object_key
        FROM bidprep.document_versions v JOIN bidprep.company_documents d ON d.company_id=v.company_id AND d.id=v.document_id
        WHERE v.company_id=%s AND v.id=%s AND d.deleted_at IS NULL AND v.scan_status='clean'""", (cid, version_id))


def clean_binary(conn, cid, version_id, key):
    row = clean_version(conn, cid, version_id)
    return {**{field: row[field] for field in ("filename", "media_type")},
            "content": vault_bytes(conn, cid, row, key)}


def vault_bytes(conn, cid, row, key):
    from hashlib import sha256

    try:
        blob = bidprep_storage.read(cid, row["object_key"]) if row["object_key"] else row["encrypted_content"]
    except (OSError, ValueError, KeyError) as error:
        raise HTTPException(503,"Objet du coffre indisponible.") from error
    content = conn.execute("SELECT pgp_sym_decrypt_bytea(%s,%s) AS content", (blob, key)).fetchone()["content"]
    if sha256(content).hexdigest() != row["sha256"]:
        raise HTTPException(503,"Contrôle d’intégrité du coffre en échec.")
    return bytes(content)


@router.post("/vault/versions/{version_id}/rescan")
def rescan_vault_document(version_id: UUID, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        locked = conn.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 36)) AS locked",
                              (f"{cid}:{version_id}",)).fetchone()["locked"]
        if not locked:
            raise HTTPException(409, "Un contrôle de sécurité est déjà en cours pour cette pièce.")
        row = one(conn, """SELECT v.sha256,v.encrypted_content,v.object_key,v.scan_status,v.scan_reason
            FROM bidprep.document_versions v JOIN bidprep.company_documents d
              ON d.company_id=v.company_id AND d.id=v.document_id
            WHERE v.company_id=%s AND v.id=%s AND d.deleted_at IS NULL""", (cid, version_id))
        if row["scan_status"] == "clean":
            return {"scan_status": "clean", "scan_reason": None}
        result = scan(vault_bytes(conn, cid, row, encrypt_key()))
        lock_company(conn, cid)
        saved = one(conn, """UPDATE bidprep.document_versions v SET scan_status=%s,scan_reason=%s
            FROM bidprep.company_documents d WHERE v.company_id=%s AND v.id=%s
              AND d.company_id=v.company_id AND d.id=v.document_id AND d.deleted_at IS NULL
            RETURNING v.scan_status,v.scan_reason""", (result.status, result.reason, cid, version_id))
        audit(conn, cid, "rescan_document", version_id)
        return saved


@router.post("/vault/versions/{version_id}/review")
def review_vault_document(version_id: UUID, body: ReviewRequest, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        version = clean_binary(conn, cid, version_id, encrypt_key())
        metadata = one(conn, """SELECT issue_date,expiry_date,expiry_not_applicable,scan_status
            FROM bidprep.document_versions WHERE company_id=%s AND id=%s""", (cid, version_id))
        audit(conn, cid, "review_vault_content", version_id)
    sections = bidprep_review.read_sections(version["filename"], bytes(version["content"]))
    return bidprep_review.review(sections, language=body.language, use_ai=body.use_ai,
                                 validity=document_status(metadata, today()), document_review=True)


@router.post("/vault/versions/{version_id}/download-link")
def issue_download(version_id: UUID, response: Response, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        clean_version(conn, cid, version_id)
        audit(conn, cid, "issue_download", version_id)
    token = bidprep_storage.issue_ticket(cid, version_id, encrypt_key())
    response.headers["Cache-Control"] = "private, no-store"
    return {"url":f"/api/preparation/vault/versions/{version_id}/download#{token}",
            "expires_in":bidprep_storage.TICKET_SECONDS}


@router.get("/vault/versions/{version_id}/download")
def download_document(version_id: UUID, ticket: str | None = Header(None, alias="X-Vault-Ticket"), company=Depends(access)):
    cid = company["id"]
    key = encrypt_key()
    bidprep_storage.check_ticket(ticket,cid,version_id,key)
    with tenant(cid) as conn:
        row = clean_binary(conn, cid, version_id, key)
        audit(conn, cid, "download_document", version_id)
        return attachment(bytes(row["content"]), row["filename"], row["media_type"])


@router.delete("/vault/{document_id}", status_code=204)
def remove_document(document_id: UUID, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        conn.execute("""UPDATE bidprep.preparation_rooms r SET readiness='draft',updated_at=now()
             WHERE r.company_id=%s AND EXISTS(SELECT 1 FROM bidprep.preparation_items i JOIN bidprep.document_versions v
               ON v.company_id=i.company_id AND v.id=i.document_version_id
               WHERE i.company_id=r.company_id AND i.room_id=r.id AND v.document_id=%s)""", (cid, document_id))
        one(conn, "DELETE FROM bidprep.company_documents WHERE company_id=%s AND id=%s RETURNING id", (cid, document_id))
        audit(conn, cid, "delete_document", document_id)
    with tenant(cid) as conn:
        bidprep_storage.flush_cleanup(conn,cid)
    return Response(status_code=204)


def room_row(conn, cid, room_id):
    return one(conn, "SELECT * FROM bidprep.preparation_rooms WHERE company_id=%s AND id=%s", (cid, room_id))


def touch(conn, cid, room):
    conn.execute("UPDATE bidprep.preparation_rooms SET readiness='draft',updated_at=now() WHERE company_id=%s AND id=%s",
                 (cid, room))


def sync_requirements(conn, company, room):
    from tender_analysis_api import _source

    cid = company["id"]
    room_id = room["id"]
    revision, facts = _source(conn, company, room["reference"])
    if revision == room.get("analysis_revision"):
        return
    lot = room["lot"] or (facts["lots"][0]["number"] if len(facts["lots"]) == 1 else 0)
    current = list(workspace.official_items(facts, lot))
    if current or room.get("analysis_revision"):
        has_technical_lines = any(item["source"].get("check") == "line_technical" for item in current)
        conn.execute("""UPDATE bidprep.preparation_items SET source=source || '{"retired":true}'::jsonb
            WHERE company_id=%s AND room_id=%s AND (%s OR COALESCE(source->>'check','') <> 'line_technical')""",
            (cid, room_id, has_technical_lines))
    for item in current:
        conn.execute("""INSERT INTO bidprep.preparation_items(company_id,room_id,source_key,title,requirement,source,stage)
            VALUES(%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(company_id,room_id,source_key) DO UPDATE SET source=excluded.source || CASE
                WHEN bidprep.preparation_items.source->>'condition'=excluded.source->>'condition'
                 AND bidprep.preparation_items.source ? 'applicable'
                THEN jsonb_build_object('applicable',bidprep.preparation_items.source->'applicable')
                ELSE '{}'::jsonb END,
            stage=excluded.stage,confirmation=NULL""",
            (cid, room_id, item["key"], item["title"], item["requirement"], Jsonb(item["source"]), item["stage"]))
    conn.execute("""UPDATE bidprep.proposal_sections SET approved_at=NULL,revision=revision+1
        WHERE company_id=%s AND room_id=%s AND approved_at IS NOT NULL""", (cid, room_id))
    conn.execute("""UPDATE bidprep.preparation_rooms SET analysis_revision=%s,scope_reviewed=false,readiness='draft'
        WHERE company_id=%s AND id=%s""", (revision, cid, room_id))


def room_data(conn, cid, room_id):
    room = room_row(conn, cid, room_id)
    def read_items():
        return conn.execute("""SELECT i.*,v.filename,v.issue_date,v.expiry_date,v.expiry_not_applicable,
        CASE WHEN d.deleted_at IS NULL THEN v.scan_status END AS scan_status,d.document_type
        FROM bidprep.preparation_items i LEFT JOIN bidprep.document_versions v ON v.company_id=i.company_id
        AND v.id=i.document_version_id LEFT JOIN bidprep.company_documents d ON d.company_id=v.company_id AND d.id=v.document_id
        WHERE i.company_id=%s AND i.room_id=%s AND COALESCE(i.source->>'retired','false')='false' ORDER BY i.created_at,i.title""",
                            (cid, room_id)).fetchall()

    items = read_items()
    headings, documents = administrative_checklist(items)
    if headings:
        lock_company(conn, cid)
        items = read_items()
        headings, documents = administrative_checklist(items)
        for heading in headings:
            conn.execute("""UPDATE bidprep.preparation_items SET source=source || '{"guidance":true}'::jsonb
                WHERE company_id=%s AND room_id=%s AND id=%s""", (cid, room_id, heading["id"]))
        heading_ids = {heading["id"] for heading in headings}
        for item in documents:
            source = item["source"]
            existing = next((row for row in items if row["id"] not in heading_ids
                             and row["stage"] == item["stage"] and (row["title"] == item["title"] or
                             (source["admin_document"] in {"signer", "guarantee"} and row["source"].get("check") == source["check"]))), None)
            if existing:
                if not existing["source"].get("admin_document") and not existing["source"].get("exempt"):
                    conn.execute("""UPDATE bidprep.preparation_items SET source=source || %s,requirement=%s
                        WHERE company_id=%s AND room_id=%s AND id=%s""",
                        (Jsonb(source), item["requirement"], cid, room_id, existing["id"]))
            else:
                conn.execute("""INSERT INTO bidprep.preparation_items(company_id,room_id,source_key,title,requirement,source,stage)
                    VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(company_id,room_id,source_key) DO UPDATE
                    SET source=(bidprep.preparation_items.source - 'retired') || excluded.source,
                        requirement=excluded.requirement""",
                    (cid,room_id,item["key"],item["title"],item["requirement"],Jsonb(source),item["stage"]))
        if headings:
            conn.execute("""UPDATE bidprep.preparation_rooms SET scope_reviewed=false,readiness='draft'
                WHERE company_id=%s AND id=%s""", (cid,room_id))
            room = room_row(conn,cid,room_id)
            items = read_items()
    if any(item["source"].get("condition") in {"registered", "represented"} for item in items):
        identity = one(conn, "SELECT name,to_jsonb(c)->>'rc' AS rc FROM public.companies c WHERE id=%s", (cid,))
        for item in items:
            item["source"] = effective_applicability(item["source"], identity)
    price = conn.execute("SELECT assumptions FROM bidprep.pricing_sheets WHERE company_id=%s AND room_id=%s", (cid, room_id)).fetchone()
    lines = conn.execute("""SELECT p.*,v.issue_date AS technical_issue,v.expiry_date AS technical_expiry,
                v.expiry_not_applicable AS technical_no_expiry,v.scan_status AS technical_scan
                FROM bidprep.price_lines p LEFT JOIN bidprep.document_versions v ON v.company_id=p.company_id AND v.id=p.technical_version_id
                WHERE p.company_id=%s AND p.room_id=%s ORDER BY length(p.number),p.number""", (cid, room_id)).fetchall()
    estimate = conn.execute("""SELECT t.date_remise,t.heure_remise,t.organisme,t.statut, CASE WHEN r.lot=0 THEN t.montant_mad
             ELSE (SELECT NULLIF(l->>'estimate_mad','')::numeric FROM jsonb_array_elements(t.lot_details) l
              WHERE l->>'number'=r.lot::text LIMIT 1) END AS amount
        FROM bidprep.preparation_rooms r JOIN public.tenders t ON t.reference=r.reference
        WHERE r.company_id=%s AND r.id=%s""", (cid, room_id)).fetchone()
    if estimate:
        room["submission_date"] = estimate["date_remise"]
    deadline = {"date": estimate["date_remise"], "time": estimate["heure_remise"]} if estimate else {}
    today_value=today()
    validity_date=max(value for value in (today_value,room["submission_date"],room["opening_date"]) if value is not None)
    for item in items:
        item["document_status"]=document_status(item if item["document_version_id"] else None,validity_date)
    for line in lines:
        line["technical_version"]={"issue_date":line["technical_issue"],"expiry_date":line["technical_expiry"],
            "expiry_not_applicable":line["technical_no_expiry"],"scan_status":line["technical_scan"]} if line["technical_version_id"] else None
    assumptions = price["assumptions"] if price else {}
    totals = price_totals(lines, assumptions)
    supported = workspace.available(conn)
    sections = conn.execute("""SELECT section,content,revision,approved_at FROM bidprep.proposal_sections
        WHERE company_id=%s AND room_id=%s ORDER BY section""", (cid, room_id)).fetchall() if supported else []
    workspace.sections_status(items, sections)
    if room.get("analysis_revision") and any(item["source"].get("reference_threshold") for item in items):
        from tender_analysis import _reference_count
        from tender_analysis_api import _private

        review_lot = room["lot"] or next((item["source"].get("lot") for item in items if item["source"].get("lot")), 0)
        _, docs, reviews = _private(conn, cid, room["reference"], review_lot, room["analysis_revision"], {})
        docs = {str(doc["version_id"]): doc for doc in docs}
        for item in items:
            threshold = item["source"].get("reference_threshold")
            review = reviews.get(item["source_key"].removeprefix("analysis:"), {})
            if not threshold or not (review.get("checked_evidence") and review.get("verified_source")) or review.get("correction"):
                continue
            proofs = review.get("reference_proofs") or []
            amount = estimate["amount"] if estimate else None
            eligible = [proof["version_id"] for proof in proofs
                        if _reference_count(threshold, amount, [proof], docs, validity_date)[0] == 1]
            if len(set(eligible)) >= threshold["minimum_count"]:
                item["reference_versions"] = sorted(set(eligible))
    audit_results = preparation_audit(room, items, totals, today_value, lines)
    if supported and not room.get("analysis_revision"):
        audit_results.insert(0, {"code":"scope","severity":"blocker",
                                 "message":"Actualisez les exigences du DCE pour ce dossier.","source":None})
    for line in lines:
        published = line["source"].get("official_quantity")
        if published is not None and line["quantity"] is not None and Decimal(published) != line["quantity"]:
            audit_results.append({"code":"pricing","severity":"blocker",
                                  "message":f"Article {line['number']} · la quantité de travail diffère de la quantité publiée.",
                                  "source":line["source"]})
    if (estimate and estimate["date_remise"] == today_value and estimate["heure_remise"] is not None
        and datetime.now(CASABLANCA).time() >= estimate["heure_remise"]):
        audit_results.insert(0, {"code":"deadline","severity":"blocker","message":"Heure limite de remise dépassée.","source":None})
    for section in sections:
        if not section["approved_at"] and not any(result.get("section") == section["section"] for result in audit_results):
            audit_results.append({"code":"proposal_section","area":"technical","section":section["section"],
                                  "severity":"blocker","message":workspace.SECTIONS[section["section"]] + " · brouillon à vérifier."})
    if estimate and estimate["statut"] != "ouvert":
        audit_results.insert(0, {"code":"closed","severity":"blocker","message":"Consultation fermée.", "source":None})
    documents = conn.execute("""SELECT id,item_id,document_kind,version,fields,provenance,text_content,missing,approved_at,official_filename
        FROM bidprep.generated_documents WHERE company_id=%s AND room_id=%s ORDER BY created_at DESC LIMIT 100""", (cid, room_id)).fetchall()
    rfqs = conn.execute("""SELECT * FROM bidprep.rfqs WHERE company_id=%s AND room_id=%s ORDER BY created_at DESC LIMIT 100""",
                        (cid, room_id)).fetchall()
    readiness = "draft" if any(result["severity"] == "blocker" for result in audit_results) else room["readiness"]
    return {"room": {**room, "readiness": readiness}, "items": items,
            "lines": [{**decimals(row), "line_ht": workspace.line_amount(row)} for row in lines], "assumptions": assumptions,
            "workspace_enabled": supported, "sections": sections, "progress": workspace.progress(items, audit_results),
            "deadline": deadline, "buyer": estimate["organisme"] if estimate else None,
            "estimate": str(estimate["amount"]) if estimate and estimate["amount"] is not None else None,
            "pricing": {k: str(v) if isinstance(v, Decimal) else v for k, v in totals.items()},
            "audit": audit_results, "drafts": documents, "rfqs": rfqs, "notice": NOTICE}


@router.post("/rooms")
def open_room(body: OpenRoom, company=Depends(access)):
    from dashboard_api import _detail_opportunite

    cid = company["id"]
    with tenant(cid) as conn:
        record = one(conn, """SELECT t.date_remise FROM public.favoris f
               JOIN public.tenders t ON t.reference=f.reference WHERE f.company_id=%s AND f.reference=%s""",
                     (str(cid), body.reference))
        existing = conn.execute("""SELECT id FROM bidprep.preparation_rooms WHERE company_id=%s AND reference=%s AND lot=%s""",
                                (cid, body.reference, body.lot or 0)).fetchone()
        if existing:
            return room_data(conn, cid, existing["id"])
    detail = _detail_opportunite(body.reference, str(cid))
    offer = detail["opportunity"]
    lots = {item["number"]: item for item in offer.get("lots", [])}
    if offer.get("multi_lot") and body.lot not in lots:
        raise HTTPException(422, "Sélectionnez un lot officiel.")
    if not offer.get("multi_lot") and body.lot is not None:
        raise HTTPException(422, "Cette offre se prépare au niveau de la consultation.")
    evidence_lot = body.lot if offer.get("multi_lot") else next(iter(lots), None)
    actions = detail["analysis"]["actions"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        one(conn, "SELECT 1 FROM public.favoris WHERE company_id=%s AND reference=%s", (str(cid), body.reference))
        room = one(conn, """INSERT INTO bidprep.preparation_rooms(company_id,reference,lot,title,submission_date)
             VALUES (%s,%s,%s,%s,%s) ON CONFLICT(company_id,reference,lot) DO UPDATE SET reference=EXCLUDED.reference
             RETURNING id""", (cid, body.reference, body.lot or 0,
                              (lots.get(body.lot) or {}).get("title") or offer["official_title"], record["date_remise"]))
        for item in requirements(actions, evidence_lot):
            conn.execute("""INSERT INTO bidprep.preparation_items(company_id,room_id,source_key,title,requirement,source,stage)
                VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                         (cid, room["id"], item["key"], item["title"], item["requirement"],
                          Jsonb({**item["source"], "initial_stage": item["stage"]}), item["stage"]))
        for line in schedule(actions, evidence_lot):
            source = {**line["source"], "official_quantity": str(line["quantity"]) if line["quantity"] is not None else None,
                      "official_designation": line["designation"]}
            conn.execute("""INSERT INTO bidprep.price_lines(company_id,room_id,number,designation,quantity,source)
                 VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                         (cid, room["id"], line["number"], line["designation"], line["quantity"], Jsonb(source)))
        if workspace.available(conn):
            sync_requirements(conn, company, room_row(conn, cid, room["id"]))
        return room_data(conn, cid, room["id"])


@router.get("/rooms")
def find_room(reference: str = Query(min_length=1, max_length=512),
              lot: int = Query(0, ge=0, le=999), company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        existing = conn.execute(
            "SELECT id FROM bidprep.preparation_rooms WHERE company_id=%s AND reference=%s AND lot=%s",
            (cid, reference, lot),
        ).fetchone()
        return current_room_data(conn, company, existing["id"]) if existing else None


@router.get("/overview")
def preparation_overview(company=Depends(access)):
    cid = company["id"]
    current_day = today()
    with tenant(cid) as conn:
        active_rooms = """FROM bidprep.preparation_rooms r
            JOIN public.tenders t ON t.reference=r.reference
            WHERE r.company_id=%s AND t.statut='ouvert'
            AND (t.date_remise IS NULL OR t.date_remise >= %s)"""
        total = conn.execute(
            "SELECT count(*) AS count " + active_rooms, (cid, current_day),
        ).fetchone()["count"]
        recent = conn.execute(
            "SELECT r.id " + active_rooms + " ORDER BY r.updated_at DESC,r.id LIMIT 5",
            (cid, current_day),
        ).fetchall()
        documents = conn.execute("""SELECT d.id,d.title,v.issue_date,v.expiry_date,
                v.expiry_not_applicable,v.scan_status
            FROM bidprep.company_documents d JOIN LATERAL (
                SELECT issue_date,expiry_date,expiry_not_applicable,scan_status
                FROM bidprep.document_versions v WHERE v.company_id=d.company_id AND v.document_id=d.id
                ORDER BY version DESC LIMIT 1
            ) v ON true WHERE d.company_id=%s AND d.deleted_at IS NULL""", (cid,)).fetchall()
        attention = []
        for doc in documents:
            status = document_status(doc, current_day, limit("EXPIRY_DAYS", 30))
            if status != "valid":
                attention.append({"id": doc["id"], "title": doc["title"], "status": status,
                                  "expiry_date": doc["expiry_date"]})
        attention.sort(key=lambda doc: (doc["expiry_date"] or current_day, doc["title"], str(doc["id"])))
        upcoming_tasks = conn.execute("""SELECT r.reference,r.lot,i.title,i.due_date
            FROM bidprep.preparation_items i
            JOIN bidprep.preparation_rooms r ON r.company_id=i.company_id AND r.id=i.room_id
            JOIN public.tenders t ON t.reference=r.reference
            WHERE i.company_id=%s AND i.stage<>'after_selection' AND i.confirmation IS DISTINCT FROM 'reviewed'
            AND i.due_date >= %s AND t.statut='ouvert'
            AND (t.date_remise IS NULL OR t.date_remise >= %s)
            ORDER BY i.due_date,i.id LIMIT 5""", (cid, current_day, current_day)).fetchall()
        rooms = []
        for row in recent:
            data = room_data(conn, cid, row["id"])
            room = data["room"]
            rooms.append({key: room[key] for key in ("reference", "lot", "title", "submission_date", "readiness")} | {
                "reviewed": data["progress"]["completed"], "requirements": data["progress"]["total"],
                "blockers": sum(item["severity"] == "blocker" for item in data["audit"]),
            })
        result = {"room_count": total, "document_attention_count": len(attention), "documents": attention[:4],
                "rooms": rooms, "upcoming_tasks": upcoming_tasks}
        if submission_tracking_available(conn):
            result["pending_quotes"] = conn.execute("""SELECT count(*) AS total
                FROM bidprep.rfqs f JOIN bidprep.rfq_recipients r ON r.company_id=f.company_id AND r.rfq_id=f.id
                WHERE f.company_id=%s AND f.response_due >= %s AND r.state IN ('sent','ambiguous')
                AND NOT EXISTS (SELECT 1 FROM bidprep.supplier_quotes q
                  WHERE q.company_id=r.company_id AND q.rfq_id=r.rfq_id AND q.contact_id=r.contact_id)""",
                (cid,current_day)).fetchone()["total"]
            result["outcomes"] = conn.execute("""SELECT t.reference,t.lot,e.status,e.submitted_on
                FROM bidprep.preparation_rooms t JOIN LATERAL (
                  SELECT status,submitted_on,created_at FROM bidprep.submission_events
                  WHERE company_id=t.company_id AND room_id=t.id ORDER BY revision DESC LIMIT 1
                ) e ON true WHERE t.company_id=%s AND e.status IN ('submitted','under_evaluation','awarded','not_awarded','cancelled','archived')
                ORDER BY e.created_at DESC LIMIT 5""", (cid,)).fetchall()
        return result


@router.get("/rooms/{room_id}")
def get_room(room_id: UUID, company=Depends(access)):
    with tenant(company["id"]) as conn:
        return current_room_data(conn, company, room_id)


def current_room_data(conn, company, room_id):
    data = room_data(conn, company["id"], room_id)
    try:
        require_current_analysis(conn, company, data)
    except HTTPException as exc:
        if exc.status_code not in (404, 409):
            raise
        data["room"]["readiness"] = "draft"
        data["audit"].insert(0, {"code":"scope","severity":"blocker","message":"Actualisez les exigences du DCE avant la revue finale."})
    return data


def submission_tracking_available(conn):
    return conn.execute("SELECT to_regclass('bidprep.submission_events') IS NOT NULL AS available").fetchone()["available"]


def submission_events(conn, cid, room_id):
    return conn.execute("""SELECT e.revision,e.status,e.submitted_on,e.external_reference,e.note,e.created_at,
        CASE WHEN d.deleted_at IS NULL AND v.scan_status='clean' THEN v.id END AS evidence_version_id,
        CASE WHEN d.deleted_at IS NULL AND v.scan_status='clean' THEN v.filename END AS evidence_filename
        FROM bidprep.submission_events e
        LEFT JOIN bidprep.document_versions v ON v.company_id=e.company_id AND v.id=e.evidence_version_id
        LEFT JOIN bidprep.company_documents d ON d.company_id=v.company_id AND d.id=v.document_id
        WHERE e.company_id=%s AND e.room_id=%s ORDER BY e.revision DESC LIMIT 50""", (cid, room_id)).fetchall()


@router.get("/rooms/{room_id}/submission")
def read_submission(room_id: UUID, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        room_row(conn, cid, room_id)
        available = submission_tracking_available(conn)
        return {"available":available,"history":submission_events(conn,cid,room_id) if available else []}


@router.post("/rooms/{room_id}/submission", status_code=201)
def record_submission(room_id: UUID, body: SubmissionEvent, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        room_row(conn, cid, room_id)
        if not submission_tracking_available(conn):
            raise HTTPException(409, "Le suivi du dépôt doit être activé.")
        history = submission_events(conn, cid, room_id)
        previous = history[0] if history else {}
        if body.revision != previous.get("revision", 0):
            raise HTTPException(409, "Le suivi a changé. Rechargez le dossier avant de réessayer.")
        submitted_on = body.submitted_on
        if submitted_on and submitted_on > today():
            raise HTTPException(422, "La date déclarée ne peut pas être dans le futur.")
        if body.status in {"submitted","under_evaluation","awarded","not_awarded"} and not submitted_on:
            raise HTTPException(422, "Renseignez la date de dépôt déclarée.")
        if body.status == "preparing" and (submitted_on or body.evidence_version_id):
            raise HTTPException(422, "Retirez la date et le reçu avant de revenir à la préparation.")
        if body.evidence_version_id:
            one(conn, """SELECT 1 FROM bidprep.document_versions v JOIN bidprep.company_documents d
                ON d.company_id=v.company_id AND d.id=v.document_id WHERE v.company_id=%s AND v.id=%s
                AND d.deleted_at IS NULL AND v.scan_status='clean' AND d.document_type='submission_receipt'""",
                (cid, body.evidence_version_id))
        candidate = (body.status, submitted_on,(body.external_reference or "").strip() or None, body.evidence_version_id,
                     (body.note or "").strip() or None)
        if previous and candidate == tuple(previous[key] for key in (
            "status","submitted_on","external_reference","evidence_version_id","note"
        )):
            return {"available":True,"history":history}
        conn.execute("""INSERT INTO bidprep.submission_events
            (company_id,room_id,revision,status,submitted_on,external_reference,evidence_version_id,note)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (cid,room_id,body.revision+1,*candidate))
        approval(conn,company,"record_submission_status",room_id,{"status":body.status,"revision":body.revision+1})
        return {"available":True,"history":submission_events(conn,cid,room_id)}


@router.post("/rooms/{room_id}/requirements/sync")
def refresh_requirements(room_id: UUID, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        room = room_row(conn, cid, room_id)
        if not workspace.available(conn):
            raise HTTPException(409, "Le référentiel de préparation doit être activé.")
        sync_requirements(conn, company, room)
        return room_data(conn, cid, room_id)


@router.post("/rooms/{room_id}/proposal/{section}/rewrite")
def rewrite_proposal_section(room_id: UUID, section: str, body: ProposalAid, company=Depends(access)):
    if section not in workspace.SECTIONS:
        raise HTTPException(422, "Section inconnue.")
    cid = company["id"]
    with tenant(cid) as conn:
        room_row(conn, cid, room_id)
        audit(conn, cid, "suggest_proposal_wording", room_id)
    suggested = bidprep_review.rewrite_sections({section:body.content}, body.language, output_language=body.language)
    if suggested is None:
        raise HTTPException(503, "La reformulation n’est pas disponible.")
    return {"content": suggested[section]}


@router.post("/rooms/{room_id}/proposal/{section}/evidence-check")
def check_proposal_evidence(room_id: UUID, section: str, body: ProposalEdit, company=Depends(access)):
    if section not in workspace.SECTIONS:
        raise HTTPException(422, "Section inconnue.")
    with tenant(company["id"]) as conn:
        data = current_room_data(conn, company, room_id)
    items = [item for item in data["items"] if item["source"].get("section")==section]
    excerpts = " ".join(item["requirement"] for item in items)
    # Flag business commitments for human review. An amount in the RC is not a proof of company capacity.
    pattern = re.compile(r"\d|certifi|qualifi|expérience|référence|iso\b|accrédit|garanti|nضمن|شهاد|خبرة|اعتماد", re.I)
    claims = [sentence.strip()[:280] for sentence in re.split(r"\n+|(?<=[.!?])\s+", body.content)
              if pattern.search(sentence) and sentence.strip() not in excerpts][:12]
    return {"claims":claims, "sources":[item["source"] for item in items if item["source"].get("filename")],
            "linked_proofs":[{"title":item["title"],"filename":item["filename"],"source":item["source"]}
                for item in data["items"] if item.get("filename") and item.get("confirmation")=="reviewed"
                and item.get("document_status") in {"valid","expiring"} and item["source"].get("area")=="technical"][:12]}


@router.put("/rooms/{room_id}/proposal/{section}")
def save_proposal_section(room_id: UUID, section: str, body: ProposalEdit, company=Depends(access)):
    cid = company["id"]
    content = body.content.strip()
    if section not in workspace.SECTIONS or not content:
        raise HTTPException(422, "Sélectionnez une section et renseignez son contenu.")
    with tenant(cid) as conn:
        lock_company(conn, cid)
        room_row(conn, cid, room_id)
        if not workspace.available(conn):
            raise HTTPException(409, "L’éditeur de proposition doit être activé.")
        previous = conn.execute("""SELECT content,revision FROM bidprep.proposal_sections
            WHERE company_id=%s AND room_id=%s AND section=%s""", (cid, room_id, section)).fetchone()
        if body.revision != (previous["revision"] if previous else 0):
            raise HTTPException(409, "Cette section a changé. Rechargez-la avant d’enregistrer.")
        if body.approve and (not previous or previous["content"] != content):
            raise HTTPException(409, "Enregistrez la version à relire avant de l’approuver.")
        section_data = one(conn, """INSERT INTO bidprep.proposal_sections
            (company_id,room_id,section,content,approved_at) VALUES(%s,%s,%s,%s,CASE WHEN %s THEN now() END)
            ON CONFLICT(company_id,room_id,section) DO UPDATE SET content=excluded.content,
            revision=bidprep.proposal_sections.revision+1,approved_at=excluded.approved_at,updated_at=now()
            RETURNING section,content,revision,approved_at""", (cid, room_id, section, content, body.approve))
        touch(conn, cid, room_id)
        if body.approve:
            approval(conn, company, "approve_proposal_section", room_id, {"section":section,"revision":section_data["revision"]})
        return section_data


@router.put("/rooms/{room_id}/opening")
def review_opening(room_id: UUID, body: OpeningReview, company=Depends(access)):
    cid=company["id"]
    with tenant(cid) as conn:
        lock_company(conn,cid)
        room=room_data(conn,cid,room_id)["room"]
        if room["submission_date"] and body.opening_date<room["submission_date"]:
            raise HTTPException(422,"L’ouverture ne peut précéder la date de remise.")
        one(conn,"SELECT 1 FROM public.tender_documents WHERE reference=%s AND filename=%s LIMIT 1",
            (room["reference"],body.filename))
        source={"filename":body.filename,"pages":body.page,"article":body.article,"value_source":"company_review"}
        conn.execute("""UPDATE bidprep.preparation_rooms SET opening_date=%s,opening_source=%s,readiness='draft',updated_at=now()
                         WHERE company_id=%s AND id=%s""",(body.opening_date,Jsonb(source),cid,room_id))
        approval(conn,company,"confirm_opening_date",room_id,source)
        return room_data(conn,cid,room_id)


@router.post("/rooms/{room_id}/items/{item_id}/document-review")
def review_item_document(room_id: UUID, item_id: UUID, body: ItemDocumentReview, company=Depends(access)):
    """Advisory checks only. The company decides whether to mark the evidence reviewed."""
    from tender_analysis import _money, evidence_type_matches
    from inspecteur.tender_lots import repair_stored_guarantee

    cid = company["id"]
    with tenant(cid) as conn:
        room = room_row(conn, cid, room_id)
        item = one(conn, """SELECT requirement,source,stage FROM bidprep.preparation_items
            WHERE company_id=%s AND room_id=%s AND id=%s""", (cid, room_id, item_id))
        source = effective_applicability(item["source"], company)
        if source.get("exempt") or source.get("retired") or source.get("guidance") or (source.get("condition") and source.get("applicable") is not True):
            raise HTTPException(409, "Cette exigence ne fait plus partie du dossier actif.")
        metadata = one(conn, """SELECT d.document_type,v.issue_date,v.expiry_date,v.expiry_not_applicable
            FROM bidprep.document_versions v JOIN bidprep.company_documents d
            ON d.company_id=v.company_id AND d.id=v.document_id
            WHERE v.company_id=%s AND v.id=%s AND d.deleted_at IS NULL AND v.scan_status='clean'""",
                       (cid, body.version_id))
        required = source.get("document_type") or source.get("check")
        if not evidence_type_matches(required, metadata["document_type"]):
            raise HTTPException(422, "Le type de la pièce ne correspond pas à l’exigence.")
        tender = one(conn, """SELECT date_remise,lot_details,to_jsonb(t)->>'reference_officielle' AS official_ref
            FROM public.tenders t WHERE reference=%s""", (room["reference"],))
        expected = None
        if required == "guarantee":
            lot = room["lot"]
            lots = tender["lot_details"] or []
            facts = None
            if conn.execute("SELECT to_regclass('tender_analysis.sources') IS NOT NULL AS enabled").fetchone()["enabled"]:
                from tender_analysis_api import _source
                _, facts = _source(conn, company, room["reference"])
                lots = facts["lots"]
            selected = next((entry for entry in lots if entry.get("number") == lot), None)
            if selected is None and not lot and len(lots) == 1:
                selected = lots[0]
            official = repair_stored_guarantee(selected) if selected else {}
            locator = ((official.get("sources") or {}).get("guarantee_mad") or [{}])[0]
            citation = {"filename": locator.get("document"), "pages": locator.get("page"), "article": locator.get("article")}
            amount = None if "guarantee_mad" in (official.get("conflicts") or []) else _money(official.get("guarantee_mad"))
            if not lot and not lots and facts:
                amount = _money(facts["single_finance"].get("guarantee_mad"))
                citation = next((entry["source"] for entry in facts["requirements"] if entry.get("field") == "guarantee_mad"), {})
            if not citation.get("filename") or citation.get("pages") is None:
                amount = None
            expected = {"reference": tender["official_ref"] or room["reference"], "lot": lot,
                        "amount": str(amount) if amount is not None else None, "source": citation}
        version = clean_binary(conn, cid, body.version_id, encrypt_key())
        audit(conn, cid, "review_item_document", item_id)
    expires_on = tender["date_remise"] if item["stage"] == "submission" else None
    return {**bidprep_review.compare_proof(
        bidprep_review.read_sections(version["filename"], bytes(version["content"]), ocr=True),
        language=body.language, requirement=item["requirement"], expected=expected, metadata=metadata,
        as_of=expires_on.isoformat() if expires_on else None, requirement_kind=source.get("admin_document")),
        "amount_source": expected["source"] if expected else None}


@router.patch("/rooms/{room_id}/items/{item_id}")
def update_item(room_id: UUID, item_id: UUID, body: ItemEdit, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        existing = one(conn, """SELECT source FROM bidprep.preparation_items WHERE company_id=%s AND room_id=%s AND id=%s""",
                       (cid, room_id, item_id))
        source = effective_applicability(existing["source"], company)
        stage = source.get("initial_stage")
        if stage in {"submission", "after_selection"} and body.stage != stage:
            raise HTTPException(422, "L’étape établie par le dossier est conservée.")
        if source.get("retired") or source.get("exempt"):
            raise HTTPException(409, "Cette exigence ne fait pas partie des pièces à renseigner.")
        if source.get("guidance") or (source.get("condition") and source.get("applicable") is not True):
            raise HTTPException(422, "Confirmez l’applicabilité de cette pièce avant de la joindre.")
        if body.document_version_id:
            document = one(conn, """SELECT d.document_type,v.scan_status FROM bidprep.document_versions v JOIN bidprep.company_documents d
               ON d.company_id=v.company_id AND d.id=v.document_id WHERE v.company_id=%s AND v.id=%s AND d.deleted_at IS NULL""",
                (cid, body.document_version_id))
            from tender_analysis import evidence_type_matches
            if document["scan_status"] != "clean" or not evidence_type_matches(
                source.get("document_type") or source.get("check"), document["document_type"]
            ):
                raise HTTPException(422, "Ce fichier ne correspond pas à l’exigence ou son contrôle est en attente.")
            other_links = conn.execute("""SELECT source FROM bidprep.preparation_items
                WHERE company_id=%s AND room_id=%s AND id<>%s AND document_version_id=%s
                  AND source ? 'admin_document' AND source->>'retired' IS DISTINCT FROM 'true'""",
                (cid,room_id,item_id,body.document_version_id)).fetchall() if source.get("admin_document") else ()
            if any(effective_applicability(row["source"], company).get("applicable") is not False for row in other_links):
                raise HTTPException(422,"Cette version est déjà associée à une autre pièce administrative de ce dossier.")
            kind = source.get("admin_document")
            if kind in {"signer", "delegation"}:
                version = clean_binary(conn, cid, body.document_version_id, encrypt_key())
                sections = bidprep_review.read_sections(version["filename"], version["content"])
                if bidprep_review.signatory_mismatch(sections, kind):
                    message = (
                        "Cette pièce est un acte de délégation. Joignez ici le document qui établit les pouvoirs du signataire."
                        if kind == "signer" else
                        "Ce procès-verbal établit le mandat du dirigeant. Joignez ici l’acte qui délègue la signature."
                    )
                    raise HTTPException(422, message)
        item = one(conn, """UPDATE bidprep.preparation_items SET assignee=%s,due_date=%s,comments=%s,
                  document_version_id=%s,stage=%s,confirmation=%s
                  WHERE company_id=%s AND room_id=%s AND id=%s RETURNING *""",
                   (body.assignee, body.due_date, body.comments, body.document_version_id, body.stage, body.confirmation, cid, room_id, item_id))
        touch(conn, cid, room_id)
        audit(conn, cid, "update_item", item_id)
        return item


class ItemApplicability(Body):
    applicable: bool


@router.put("/rooms/{room_id}/items/{item_id}/applicability")
def set_item_applicability(room_id: UUID, item_id: UUID, body: ItemApplicability, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn,cid)
        item = one(conn,"""SELECT source FROM bidprep.preparation_items WHERE company_id=%s AND room_id=%s AND id=%s""",
                   (cid,room_id,item_id))
        source = effective_applicability(item["source"], company)
        if source.get("applicability_origin") == "profile":
            raise HTTPException(422,"Cette pièce est déterminée à partir du profil de l’entreprise.")
        if not source.get("condition") or source.get("retired") or source.get("guidance"):
            raise HTTPException(422,"L’applicabilité de cette exigence est fixée par le DCE.")
        condition = source["condition"]
        shared = condition in {"registered", "represented", "delegated", "group"}
        conn.execute("""UPDATE bidprep.preparation_items SET source=source || %s, confirmation=NULL
            WHERE company_id=%s AND room_id=%s AND (id=%s OR (%s AND source->>'condition'=%s))
              AND source->>'retired' IS DISTINCT FROM 'true' AND source->>'guidance' IS DISTINCT FROM 'true'
              AND source->>'exempt' IS DISTINCT FROM 'true' AND source->'applicable' IS DISTINCT FROM %s""",
            (Jsonb({"applicable": body.applicable}),cid,room_id,item_id,shared,condition,Jsonb(body.applicable)))
        touch(conn,cid,room_id)
        audit(conn,cid,"set_item_applicability",item_id)
        return {"applicable":body.applicable}


@router.put("/rooms/{room_id}/pricing/lines")
def save_line(room_id: UUID, body: PriceLine, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        room_row(conn, cid, room_id)
        if body.technical_version_id:
            one(conn,"""SELECT v.id FROM bidprep.document_versions v JOIN bidprep.company_documents d
                 ON d.company_id=v.company_id AND d.id=v.document_id
                 WHERE v.company_id=%s AND v.id=%s AND d.document_type='technical'
                 AND d.deleted_at IS NULL AND v.scan_status='clean'""",(cid,body.technical_version_id))
        result = one(conn, """INSERT INTO bidprep.price_lines
             (company_id,room_id,number,designation,quantity,unit,unit_price,unit_cost,vat,source,technical_version_id,technical_reviewed)
             VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
             ON CONFLICT(company_id,room_id,number) DO UPDATE SET designation=excluded.designation,quantity=excluded.quantity,
             unit=excluded.unit,unit_price=excluded.unit_price,unit_cost=excluded.unit_cost,vat=excluded.vat,
             technical_version_id=excluded.technical_version_id,technical_reviewed=excluded.technical_reviewed,
             source=bidprep.price_lines.source || excluded.source RETURNING id""", (
            cid, room_id, body.number, body.designation, body.quantity, body.unit, body.unit_price, body.unit_cost, body.vat,
            Jsonb({"manual_values": {"designation": body.designation, "quantity": str(body.quantity) if body.quantity else None,
                                     "unit": body.unit, "unit_price": str(body.unit_price) if body.unit_price is not None else None,
                                     "vat": str(body.vat) if body.vat is not None else None}}),
            body.technical_version_id,body.technical_reviewed and bool(body.technical_version_id)))
        touch(conn, cid, room_id)
        return result


@router.put("/rooms/{room_id}/pricing/assumptions")
def save_assumptions(room_id: UUID, body: Assumptions, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        room_row(conn, cid, room_id)
        conn.execute("""INSERT INTO bidprep.pricing_sheets(company_id,room_id,assumptions) VALUES(%s,%s,%s)
          ON CONFLICT(company_id,room_id) DO UPDATE SET assumptions=excluded.assumptions,updated_at=now()""",
                     (cid, room_id, Jsonb(body.model_dump(mode="json"))))
        touch(conn, cid, room_id)
        return room_data(conn, cid, room_id)


def sheet_preview(conn,cid,version_id,required):
    binary=clean_binary(conn,cid,version_id,encrypt_key())
    if not binary["filename"].lower().endswith(".xlsx"):
        raise HTTPException(422,"Sélectionnez un classeur XLSX contrôlé.")
    rows=iter(spreadsheet_rows(bytes(binary["content"])))
    header=next(rows,[])
    if not set(required).issubset(header) or len(header)!=len(set(header)):
        raise HTTPException(422,"Colonnes Excel attendues : " + ", ".join(required) + ".")
    audit(conn,cid,"preview_spreadsheet",version_id)
    return {"rows":[dict(zip(header,values)) for values in rows],
            "source":{"filename":binary["filename"],"version_id":str(version_id),"sheet":1}}


@router.post("/rooms/{room_id}/pricing/preview-xlsx")
def preview_pricing(room_id: UUID, body: SpreadsheetPreview, company=Depends(access)):
    with tenant(company["id"]) as conn:
        room_row(conn,company["id"],room_id)
        return sheet_preview(conn,company["id"],body.version_id,("Article","Désignation","Quantité"))


@router.post("/rooms/{room_id}/pricing/import-xlsx")
def import_prices(room_id: UUID, body: ScheduleImport, company=Depends(access)):
    cid=company["id"]
    with tenant(cid) as conn:
        lock_company(conn,cid)
        room_row(conn,cid,room_id)
        data=sheet_preview(conn,cid,body.version_id,("Article","Désignation","Quantité"))
        articles=set(body.articles)
        rows=[row for row in data["rows"] if row.get("Article") in articles]
        if len(rows)!=len(articles) or {row["Article"] for row in rows}!=articles:
            raise HTTPException(422,"Les articles sélectionnés doivent apparaître une seule fois dans le classeur.")
        params=[]
        for row in rows:
            try:
                line=PriceLine(number=row["Article"],designation=row.get("Désignation",""),
                    quantity=(row.get("Quantité") or "").replace(",",".") or None,unit=row.get("Unité") or None)
            except ValidationError as error:
                raise HTTPException(422,"Vérifiez la désignation et la quantité des lignes sélectionnées.") from error
            params.append((cid,room_id,line.number,line.designation,line.quantity,line.unit,
                           Jsonb({"workbook":data["source"],"article":line.number})))
        with conn.cursor() as cur:
            cur.executemany("""INSERT INTO bidprep.price_lines(company_id,room_id,number,designation,quantity,unit,source)
                VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(company_id,room_id,number) DO UPDATE SET
                designation=EXCLUDED.designation,quantity=EXCLUDED.quantity,unit=EXCLUDED.unit,
                unit_price=NULL,unit_cost=NULL,vat=NULL,technical_reviewed=false,
                source=(bidprep.price_lines.source - 'unit_cost_source' - 'manual_values') || EXCLUDED.source""",params)
        touch(conn,cid,room_id)
        audit(conn,cid,"import_price_schedule",room_id)
        return {"imported":len(params)}


@router.post("/rooms/{room_id}/review-scope")
def scope_review(room_id: UUID, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        one(conn, """UPDATE bidprep.preparation_rooms SET scope_reviewed=true,readiness='draft',updated_at=now()
            WHERE company_id=%s AND id=%s RETURNING id""", (cid, room_id))
        approval(conn, company, "scope_review", room_id)
        return room_data(conn, cid, room_id)


def require_current_analysis(conn, company, data):
    if not data["workspace_enabled"]:
        return
    from tender_analysis_api import _source
    room = data["room"]
    revision, _ = _source(conn, company, room["reference"], parse=False)
    if room.get("analysis_revision") != revision:
        raise HTTPException(409, "Actualisez les exigences du DCE avant de poursuivre.")


@router.post("/rooms/{room_id}/approve")
def room_approve(room_id: UUID, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        data = room_data(conn, cid, room_id)
        require_current_analysis(conn, company, data)
        if any(issue["severity"] == "blocker" for issue in data["audit"]):
            raise HTTPException(409, "Corrigez les points bloquants avant d’approuver le dossier.")
        conn.execute("UPDATE bidprep.preparation_rooms SET readiness='ready',updated_at=now() WHERE company_id=%s AND id=%s",
                     (cid, room_id))
        approval(conn, company, "approve_pack", room_id)
        return room_data(conn, cid, room_id)


@router.post("/rooms/{room_id}/drafts", status_code=201)
def create_draft(room_id: UUID, body: Draft, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        room = room_row(conn, cid, room_id)
        item = one(conn, """SELECT * FROM bidprep.preparation_items WHERE company_id=%s AND room_id=%s AND id=%s""",
                   (cid, room_id, body.item_id))
        if body.kind == "technical_memo" and item["title"] != "Note sur les moyens humains et techniques":
            raise HTTPException(422, "Le brouillon technique doit être rattaché à la note demandée par le RC.")
        model = conn.execute("""SELECT filename FROM public.tender_documents WHERE reference=%s AND
                  filename ~* '(annexe|mod[eè]le|engagement|d[eé]claration|canevas|formulaire)' LIMIT 1""",
                             (room["reference"],)).fetchone()
        if body.kind == "company_identification" and model:
            raise HTTPException(409, "Utilisez en priorité le modèle du DCE, puis joignez-le à la checklist.")
        fields = {"Entreprise": company.get("name"), "Consultation": room["reference"]}
        source = {"Entreprise": {"profile": "name"}, "Consultation": item["source"]}
        if room["title"] and room["title"] != room["reference"]:
            fields["Objet"] = room["title"]
            source["Objet"] = {"reference": room["reference"], "lot": room["lot"] or None}
        if room["lot"]:
            fields["Lot"] = room["lot"]
            source["Lot"] = item["source"]
        if body.kind == "technical_memo":
            sections = {
                "Moyens humains": "team", "Moyens techniques": "equipment",
                "Organisation et méthode": "methodology", "Étapes et délais": "planning",
                "Contrôles et réception": "quality", "Références et annexes": "references",
            }
            fields.update({label: getattr(body, key) for label, key in sections.items()})
            source.update({label: {"entry": key} for label, key in sections.items()})
            missing = [label for label in ("Entreprise", "Moyens humains", "Moyens techniques") if not fields[label]]
            parts = ["# Note sur les moyens humains et techniques", "## Identification de la consultation"]
            parts.extend(f"{label} — {value or '[À renseigner]'}" for label, value in fields.items() if label not in sections)
            parts += ["## Exigence du dossier", item["requirement"]]
            locator = item["source"] or {}
            citation = " — ".join(str(locator[key]) for key in ("filename", "article", "pages") if locator.get(key))
            if citation:
                parts.append(citation)
            for label in sections:
                value = fields[label]
                if value or label in missing:
                    parts.extend([f"## {label}", value or "[À renseigner]"])
        else:
            for label, key in (("ICE", "ice"), ("Registre de commerce", "rc"), ("Identifiant fiscal", "if_fiscal"),
                               ("Adresse du siège", "address"), ("Affiliation CNSS", "cnss_number")):
                fields[label] = company.get(key)
                source[label] = {"profile": key}
            missing = [label for label in ("Entreprise", "ICE", "Registre de commerce", "Identifiant fiscal") if not fields[label]]
            parts = ["# Fiche d’identification de l’entreprise", "## Consultation"]
            parts.extend(f"{label} — {fields[label]}" for label in ("Consultation", "Objet", "Lot") if fields.get(label))
            parts.append("## Identité et immatriculation")
            parts.extend(f"{label} — {value or '[À renseigner]'}" for label, value in fields.items()
                         if label not in ("Consultation", "Objet", "Lot") and (value or label in missing))
        parts += ["## Validation par l’entreprise", "Fait à ______________________________  Le __________________",
                  "Nom et qualité du signataire __________________________________________",
                  "", "", "Signature et cachet de l’entreprise"]
        content = "\n".join(parts)
        draft = one(conn, """INSERT INTO bidprep.generated_documents
                (company_id,room_id,item_id,document_kind,version,fields,provenance,text_content,missing)
              VALUES(%s,%s,%s,%s,(SELECT COALESCE(max(version),0)+1 FROM bidprep.generated_documents
                 WHERE company_id=%s AND item_id=%s AND document_kind=%s),%s,%s,%s,%s) RETURNING id,version""",
                    (cid, room_id, item["id"], body.kind, cid, item["id"], body.kind,
                     Jsonb(fields), Jsonb(source), content, Jsonb(missing)))
        touch(conn, cid, room_id)
        audit(conn, cid, "draft_created", draft["id"])
        return draft


def official_models(conn, room):
    rows=conn.execute("""SELECT filename FROM public.tender_documents WHERE reference=%s
                         AND filename IS NOT NULL GROUP BY filename ORDER BY filename LIMIT 100""",(room["reference"],)).fetchall()
    return model_candidates(rows,room["lot"])


@router.get("/rooms/{room_id}/official-forms")
def forms_list(room_id: UUID, company=Depends(access)):
    with tenant(company["id"]) as conn:
        return official_models(conn,room_row(conn,company["id"],room_id))


@router.post("/rooms/{room_id}/official-forms",status_code=201)
def fill_official(room_id: UUID, body: OfficialDraft, company=Depends(access)):
    from opportunity_archive import piece_from_dce

    cid=company["id"]
    with tenant(cid) as conn:
        lock_company(conn,cid)
        room=room_row(conn,cid,room_id)
        item=one(conn,"SELECT id, source FROM bidprep.preparation_items WHERE company_id=%s AND room_id=%s AND id=%s",
                 (cid,room_id,body.item_id))
        candidates={model["filename"]:model["supported"] for model in official_models(conn,room)}
        if body.filename not in candidates:
            raise HTTPException(404,"Modèle introuvable pour cette consultation et ce lot.")
        if not candidates[body.filename]:
            raise HTTPException(422,"Ce modèle nécessite un remplissage manuel.")
        stored=one(conn,"SELECT content FROM public.dce_archives WHERE reference=%s",(room["reference"],))
        raw, media_type=piece_from_dce(bytes(stored["content"]),body.filename)
        if media_type!=DOCX:
            raise HTTPException(422,"Ce modèle n’est pas un document Word reconnu.")
        content, output_type, fields, source, missing=fill_word(raw,company,body.filename)
        provenance={**source,"DCE":{"reference":room["reference"],"filename":body.filename,"lot":room["lot"] or None}}
        draft=one(conn,"""INSERT INTO bidprep.generated_documents
             (company_id,room_id,item_id,document_kind,version,fields,provenance,text_content,missing,
              official_filename,official_media_type,official_encrypted_content)
             VALUES(%s,%s,%s,'official_dce',
                (SELECT COALESCE(max(version),0)+1 FROM bidprep.generated_documents WHERE company_id=%s AND item_id=%s AND document_kind='official_dce'),
                %s,%s,%s,%s,%s,%s,pgp_sym_encrypt_bytea(%s,%s,'cipher-algo=aes256'))
             RETURNING id,version""",(cid,room_id,item["id"],cid,item["id"],Jsonb(fields),Jsonb(provenance),
             "\n".join(f"{label} — {value or '[Manquant]'}" for label,value in fields.items()),Jsonb(missing),
             safe_filename(body.filename),output_type,content,encrypt_key()))
        touch(conn,cid,room_id)
        audit(conn,cid,"fill_official_dce",draft["id"])
        return draft


def draft_at(conn, cid, room_id, draft_id):
    return one(conn, "SELECT * FROM bidprep.generated_documents WHERE company_id=%s AND room_id=%s AND id=%s", (cid, room_id, draft_id))


@router.post("/rooms/{room_id}/drafts/rewrite")
def suggest_memo(room_id: UUID, body: MemoRewrite, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        room_row(conn, cid, room_id)
        audit(conn, cid, "suggest_memo_wording", room_id)
    result = bidprep_review.rewrite_sections(body.sections, body.language)
    if result is None:
        raise HTTPException(503, "La reformulation n’est pas disponible. Vos champs sont conservés.")
    return {"sections": result}


@router.post("/rooms/{room_id}/drafts/{draft_id}/review")
def review_draft(room_id: UUID, draft_id: UUID, body: ReviewRequest, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        draft = draft_at(conn, cid, room_id, draft_id)
        content = official_content(conn, draft) if draft["official_filename"] else docx(draft_lines(draft), structured=True)
        audit(conn, cid, "review_draft_content", draft_id)
    sections = bidprep_review.read_sections(draft["official_filename"] or "brouillon.docx", content)
    return bidprep_review.review(sections, language=body.language, use_ai=body.use_ai, missing=draft["missing"])


@router.get("/rooms/{room_id}/drafts/{draft_id}/diff")
def draft_diff(room_id: UUID, draft_id: UUID, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        draft = draft_at(conn, cid, room_id, draft_id)
        previous = conn.execute("""SELECT version,fields FROM bidprep.generated_documents WHERE company_id=%s AND item_id=%s
            AND document_kind=%s AND version<%s ORDER BY version DESC LIMIT 1""",
                                (cid, draft["item_id"], draft["document_kind"], draft["version"])).fetchone()
        fields = (previous or {}).get("fields", {})
        return {"previous": (previous or {}).get("version"), "version": draft["version"], "changes": [
            {"field": label, "from": fields.get(label), "to": value, "source": draft["provenance"].get(label)}
            for label, value in draft["fields"].items() if fields.get(label) != value]}


@router.post("/rooms/{room_id}/drafts/{draft_id}/approve")
def approve_draft(room_id: UUID, draft_id: UUID, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        draft = draft_at(conn, cid, room_id, draft_id)
        if draft["missing"]:
            raise HTTPException(409, "Complétez les valeurs manquantes avant d’approuver.")
        if not draft["approved_at"]:
            conn.execute("UPDATE bidprep.generated_documents SET approved_at=now() WHERE company_id=%s AND id=%s", (cid, draft_id))
            approval(conn, company, "approve_draft", draft_id)
        return {"state": "reviewed_unsigned"}


def draft_lines(draft):
    label = "Vérifié par l’entreprise · document non signé" if draft["approved_at"] else "Brouillon à vérifier et signer"
    return [label, *draft["text_content"].splitlines()]


@router.get("/rooms/{room_id}/drafts/{draft_id}/download")
def draft_download(room_id: UUID, draft_id: UUID, format: Literal["pdf","docx"] = "docx", company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        draft = draft_at(conn, cid, room_id, draft_id)
        audit(conn, cid, "download_draft", draft_id)
        if draft["official_filename"]:
            if format!="docx":
                raise HTTPException(422,"Le modèle officiel est fourni dans son format Word.")
            return attachment(official_content(conn,draft), "brouillon-" + draft["official_filename"][:120],draft["official_media_type"])
        lines = draft_lines(draft)
        name = f"version-{draft['version']}-non-signee.{format}"
        return attachment(docx(lines, structured=True) if format == "docx" else
                          pdf("Document de préparation", [line.removeprefix("## ").removeprefix("# ") for line in lines]), name,
                          DOCX if format == "docx" else "application/pdf")


def official_content(conn,draft):
    return bytes(conn.execute("SELECT pgp_sym_decrypt_bytea(%s,%s) AS payload",
                              (draft["official_encrypted_content"],encrypt_key())).fetchone()["payload"])


@router.get("/suppliers")
def suppliers(offset: int = Query(0, ge=0), size: int = Query(30,ge=1,le=100), company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        return conn.execute("""SELECT s.*,c.id AS contact_id,c.email,c.phone,c.whatsapp_opt_in,c.opted_out_at,c.purpose_note
           FROM bidprep.suppliers s LEFT JOIN bidprep.supplier_contacts c ON c.company_id=s.company_id AND c.supplier_id=s.id
           WHERE s.company_id=%s AND s.deleted_at IS NULL ORDER BY s.name,s.id LIMIT %s OFFSET %s""", (cid,size,offset)).fetchall()


@router.patch("/suppliers/{supplier_id}")
def edit_supplier(supplier_id: UUID, body: SupplierProfile, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        updated = one(conn, """UPDATE bidprep.suppliers SET name=%s,categories=%s,city=%s,notes=%s,terms=%s,rating=%s
            WHERE company_id=%s AND id=%s AND deleted_at IS NULL RETURNING id""",
            (body.name,body.categories,body.city,body.notes,body.terms,body.rating,cid,supplier_id))
        audit(conn,cid,"edit_supplier",supplier_id)
        return updated


@router.get("/suppliers/{supplier_id}/interactions")
def supplier_interactions(supplier_id: UUID, company=Depends(access)):
    cid=company["id"]
    with tenant(cid) as conn:
        one(conn,"SELECT id FROM bidprep.suppliers WHERE company_id=%s AND id=%s AND deleted_at IS NULL",(cid,supplier_id))
        return conn.execute("""SELECT f.id AS rfq_id,r.reference,r.lot,f.response_due,f.state AS rfq_state,p.state,
            q.received,q.latest_quote
            FROM bidprep.supplier_contacts c
            JOIN bidprep.rfq_recipients p ON p.company_id=c.company_id AND p.contact_id=c.id
            JOIN bidprep.rfqs f ON f.company_id=p.company_id AND f.id=p.rfq_id
            JOIN bidprep.preparation_rooms r ON r.company_id=f.company_id AND r.id=f.room_id
            LEFT JOIN LATERAL (SELECT count(*) AS received,max(s.created_at) AS latest_quote FROM bidprep.supplier_quotes s
                WHERE s.company_id=f.company_id AND s.rfq_id=f.id AND s.contact_id=c.id) q ON TRUE
            WHERE c.company_id=%s AND c.supplier_id=%s ORDER BY f.created_at DESC LIMIT 50""",(cid,supplier_id)).fetchall()


class SupplierSearch(Body):
    category: str = Field(min_length=3, max_length=100, pattern=r"^[^@\r\n<>/]+$")
    city: Literal["Casablanca", "Rabat", "Tanger", "Marrakech", "Agadir", "Fès", "Meknès", "Oujda"]
    language: Literal["fr", "ar"] = "fr"


@router.post("/suppliers/discover")
def search_suppliers(body: SupplierSearch, company=Depends(access)):
    if not bidprep_supplier_discovery.search_enabled():
        raise HTTPException(503, "La recherche web des fournisseurs n’est pas activée.")
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        used = conn.execute("""SELECT count(*) AS used FROM bidprep.audit_events
            WHERE company_id=%s AND action='supplier_web_search' AND created_at>now()-interval '1 day'""",
                            (cid,)).fetchone()["used"]
        if used >= limit("SUPPLIER_SEARCH_PER_DAY", 8):
            raise HTTPException(429, "Limite de recherche web atteinte. Utilisez votre répertoire ou réessayez demain.")
        audit(conn, cid, "supplier_web_search")
    try:
        return bidprep_supplier_discovery.discover_suppliers(body.category, body.city, body.language)
    except (RequestException, ValueError, KeyError, TypeError) as error:
        raise HTTPException(502, "La recherche web a échoué. Réessayez ou utilisez votre répertoire.") from error


def create_supplier(conn, cid, body):
    if body.email and not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", body.email):
        raise HTTPException(422, "Adresse électronique invalide.")
    if (body.email or body.phone) and not body.purpose_note:
        raise HTTPException(422, "Indiquez le motif de conservation du contact.")
    if body.whatsapp_opt_in and not body.phone:
        raise HTTPException(422, "Le consentement WhatsApp nécessite un numéro.")
    row = one(conn, """INSERT INTO bidprep.suppliers(company_id,name,categories,city,notes,terms,rating)
         VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
              (cid, body.name, body.categories, body.city, body.notes, body.terms, body.rating))
    if body.email or body.phone:
        conn.execute("""INSERT INTO bidprep.supplier_contacts(company_id,supplier_id,email,phone,purpose_note,whatsapp_opt_in)
                        VALUES(%s,%s,%s,%s,%s,%s)""", (cid, row["id"], body.email, body.phone, body.purpose_note, body.whatsapp_opt_in))
    audit(conn, cid, "create_supplier", row["id"])
    return row


@router.post("/suppliers", status_code=201)
def add_supplier(body: Supplier, company=Depends(access)):
    with tenant(company["id"]) as conn:
        return create_supplier(conn, company["id"], body)


class SupplierImport(Body):
    csv: str = Field(min_length=3, max_length=80000)


@router.post("/suppliers/import")
def import_suppliers(body: SupplierImport, company=Depends(access)):
    from csv import DictReader
    from io import StringIO
    from pydantic import ValidationError

    reader = DictReader(StringIO(body.csv.lstrip("\ufeff")))
    accepted = {"name", "city", "email", "phone", "purpose_note"}
    if not reader.fieldnames or "name" not in reader.fieldnames or set(reader.fieldnames) - accepted:
        raise HTTPException(422, "Colonnes CSV attendues : name, city, email, phone, purpose_note.")
    with tenant(company["id"]) as conn:
        count = 0
        for count, row in enumerate(reader, 1):
            if count > 100:
                raise HTTPException(422, "Maximum 100 fournisseurs par import.")
            try:
                supplier = Supplier(**{k: v for k, v in row.items() if k and v})
            except ValidationError as exc:
                raise HTTPException(422, f"Ligne CSV {count + 1} invalide.") from exc
            create_supplier(conn, company["id"], supplier)
        return {"imported": count}


@router.post("/suppliers/{supplier_id}/opt-out")
def opt_out(supplier_id: UUID, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        one(conn, "SELECT id FROM bidprep.suppliers WHERE company_id=%s AND id=%s", (cid,supplier_id))
        conn.execute("""UPDATE bidprep.supplier_contacts SET opted_out_at=now(),whatsapp_opt_in=false
                         WHERE company_id=%s AND supplier_id=%s""", (cid,supplier_id))
        audit(conn, cid, "supplier_opt_out", supplier_id)
        return {"opted_out": True}


@router.delete("/suppliers/{supplier_id}", status_code=204)
def delete_supplier(supplier_id: UUID, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        one(conn, "DELETE FROM bidprep.suppliers WHERE company_id=%s AND id=%s RETURNING id", (cid,supplier_id))
        audit(conn, cid, "delete_supplier", supplier_id)
    return Response(status_code=204)


def rfq_row(conn, cid, rfq_id):
    return one(conn, "SELECT * FROM bidprep.rfqs WHERE company_id=%s AND id=%s", (cid,rfq_id))


@router.post("/rooms/{room_id}/rfqs", status_code=201)
def create_rfq(room_id: UUID, body: Rfq, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        room = room_row(conn, cid, room_id)
        if body.response_due < today() or (room["submission_date"] and body.response_due >= room["submission_date"]):
            raise HTTPException(422, "La réponse fournisseur doit précéder la remise de l’offre.")
        count = conn.execute("SELECT count(*) AS n FROM bidprep.rfqs WHERE company_id=%s AND created_at>=now()-interval '24 hours'", (cid,)).fetchone()["n"]
        if count >= limit("RFQS_PER_DAY", 30):
            raise HTTPException(429, "Quota quotidien de demandes de prix atteint.")
        rfq = one(conn, """INSERT INTO bidprep.rfqs(company_id,room_id,response_due,language)
            VALUES(%s,%s,%s,%s) RETURNING id""", (cid,room_id,body.response_due,body.language))
        for line_id in dict.fromkeys(body.line_ids):
            line = one(conn, """SELECT id,number,designation,quantity,unit,source FROM bidprep.price_lines
                     WHERE company_id=%s AND room_id=%s AND id=%s""", (cid,room_id,line_id))
            if line["quantity"] is None:
                raise HTTPException(409, "Une quantité reste à établir avant la demande.")
            del line["id"]
            conn.execute("INSERT INTO bidprep.rfq_lines(company_id,rfq_id,price_line_id,snapshot) VALUES(%s,%s,%s,%s)",
                         (cid,rfq["id"],line_id,Jsonb(decimals(line))))
        for contact in dict.fromkeys(body.contact_ids):
            one(conn, """SELECT c.id FROM bidprep.supplier_contacts c JOIN bidprep.suppliers s
               ON s.company_id=c.company_id AND s.id=c.supplier_id WHERE c.company_id=%s AND c.id=%s
               AND c.opted_out_at IS NULL AND s.deleted_at IS NULL""", (cid,contact))
            conn.execute("INSERT INTO bidprep.rfq_recipients(company_id,rfq_id,contact_id) VALUES(%s,%s,%s)", (cid,rfq["id"],contact))
        audit(conn,cid,"create_rfq",rfq["id"])
        return rfq


def rfq_data(conn,cid,rfq_id):
    rfq = rfq_row(conn,cid,rfq_id)
    lines = conn.execute("SELECT price_line_id,snapshot FROM bidprep.rfq_lines WHERE company_id=%s AND rfq_id=%s ORDER BY length(snapshot->>'number'),snapshot->>'number'",
                         (cid,rfq_id)).fetchall()
    recipients = conn.execute("""SELECT r.contact_id,r.state,r.provider_ref,s.name,s.terms,c.email,c.phone,c.whatsapp_opt_in,c.opted_out_at
         FROM bidprep.rfq_recipients r JOIN bidprep.supplier_contacts c ON c.company_id=r.company_id AND c.id=r.contact_id
         JOIN bidprep.suppliers s ON s.company_id=c.company_id AND s.id=c.supplier_id
         WHERE r.company_id=%s AND r.rfq_id=%s ORDER BY s.name""", (cid,rfq_id)).fetchall()
    by_line = {}
    quotes = conn.execute("""SELECT q.id,q.contact_id,q.currency,q.expires_on,q.lead_days,q.warranty,
                              l.price_line_id,l.unit_cost,l.brand,l.notes,l.page,l.conformity,l.confirmed_at,q.document_version_id
         FROM bidprep.supplier_quotes q JOIN bidprep.quote_lines l ON l.company_id=q.company_id AND l.quote_id=q.id
         WHERE q.company_id=%s AND q.rfq_id=%s ORDER BY l.confirmed_at DESC NULLS LAST""", (cid,rfq_id)).fetchall()
    for row in quotes:
        if (row["confirmed_at"] and row["conformity"] == "conforming" and row["expires_on"]
                and row["expires_on"] >= today()):
            key = (row["price_line_id"], row["currency"])
            by_line[key] = min(by_line.get(key,row["unit_cost"]),row["unit_cost"])
    for row in quotes:
        key = (row["price_line_id"],row["currency"])
        row["lowest"] = bool(by_line.get(key)==row["unit_cost"] and row["confirmed_at"] and
                             row["conformity"]=="conforming" and row["expires_on"] and row["expires_on"]>=today())
        row["expired"] = bool(row["expires_on"] and row["expires_on"] < today())
    label = "Demande de prix" if rfq["language"] == "fr" else "طلب عرض أسعار"
    summary = [label, str(rfq["response_due"]), *[
        "{number} · {designation} · {quantity} {unit}".format(**{**line["snapshot"],"unit":line["snapshot"].get("unit") or ""}) for line in lines]]
    if rfq["state"] == "approved" and rfq["response_due"] >= today():
        for recipient in recipients:
            if recipient["opted_out_at"]:
                continue
            if recipient["email"]:
                recipient["email_link"] = "mailto:" + quote(recipient["email"], safe="@") + "?subject=" + quote(label) + "&body=" + quote("\n".join(summary))
            if recipient["phone"] and recipient["whatsapp_opt_in"]:
                recipient["whatsapp_link"] = "https://wa.me/" + recipient["phone"][1:] + "?text=" + quote("\n".join(summary))
    comparison = compare_supplier_offers(quotes, lines, today())
    return {"rfq":rfq,"lines":lines,"recipients":recipients,"quotes":[decimals(row) for row in quotes],
            "comparison":comparison,"text":"\n".join(summary)}


@router.get("/rfqs/{rfq_id}")
def read_rfq(rfq_id: UUID, company=Depends(access)):
    with tenant(company["id"]) as conn:
        return rfq_data(conn,company["id"],rfq_id)


@router.post("/rfqs/{rfq_id}/quotes/preview")
def preview_quotes(rfq_id: UUID, body: SpreadsheetPreview, company=Depends(access)):
    with tenant(company["id"]) as conn:
        rfq_row(conn,company["id"],rfq_id)
        version=clean_binary(conn,company["id"],body.version_id,encrypt_key())
        if not version["filename"].lower().endswith(".pdf"):
            return sheet_preview(conn,company["id"],body.version_id,("Article","Prix unitaire HT"))
        rows=bounded_pdf_rows(bytes(version["content"]))
        audit(conn,company["id"],"preview_pdf_quote",body.version_id)
        return {"rows":rows,"source":{"filename":version["filename"],"version_id":str(body.version_id)}}


@router.post("/rfqs/{rfq_id}/approve")
def approve_rfq(rfq_id: UUID, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn,cid)
        rfq = rfq_row(conn,cid,rfq_id)
        if rfq["response_due"] < today():
            raise HTTPException(409,"Date de réponse dépassée.")
        if rfq["state"] != "approved":
            conn.execute("UPDATE bidprep.rfqs SET state='approved' WHERE company_id=%s AND id=%s",(cid,rfq_id))
            approval(conn,company,"approve_rfq",rfq_id)
        return rfq_data(conn,cid,rfq_id)


@router.post("/rfqs/{rfq_id}/recipients/{contact_id}/send")
def send_rfq(rfq_id: UUID, contact_id: UUID, key: KEY, company=Depends(access)):
    cid = company["id"]
    if not bidprep_channels.available():
        raise HTTPException(503,"Canal e-mail fournisseur indisponible. Utilisez le message préparé.")
    with tenant(cid) as conn:
        lock_company(conn,cid)
        data=rfq_data(conn,cid,rfq_id)
        if data["rfq"]["state"]!="approved" or data["rfq"]["response_due"]<today():
            raise HTTPException(409,"Approbation valable requise avant l’envoi.")
        recipient=next((row for row in data["recipients"] if row["contact_id"]==contact_id),None)
        if not recipient:
            raise HTTPException(404,"Destinataire introuvable.")
        if not recipient["email"] or recipient["opted_out_at"]:
            raise HTTPException(409,"Contact indisponible pour l’envoi.")
        if recipient["state"]!="prepared":
            return {"state":recipient["state"]}
        existing=conn.execute("""SELECT target_id FROM bidprep.audit_events
           WHERE company_id=%s AND action='reserve_rfq_send' AND operation_key=%s""",(cid,key)).fetchone()
        if existing:
            raise HTTPException(409,"Clé d’idempotence déjà utilisée.")
        audit(conn,cid,"reserve_rfq_send",rfq_id,key)
        conn.execute("""UPDATE bidprep.rfq_recipients SET state='dispatching'
             WHERE company_id=%s AND rfq_id=%s AND contact_id=%s""",(cid,rfq_id,contact_id))
    # A committed reservation makes a provider timeout an investigation state, never a retry.
    with tenant(cid) as conn:
        lock_company(conn,cid)
        contact=conn.execute("""SELECT email,opted_out_at FROM bidprep.supplier_contacts
                       WHERE company_id=%s AND id=%s""",(cid,contact_id)).fetchone()
        state, provider = "blocked", None
        if contact and contact["email"] and not contact["opted_out_at"]:
            ref=f"bidprep:{rfq_id}:{contact_id}"
            try:
                provider=bidprep_channels.send_rfq_email(email=contact["email"],language=data["rfq"]["language"],
                                                        text=data["text"],reference=ref)
            except Exception:
                provider=None
            state="sent" if provider else "ambiguous"
        conn.execute("""UPDATE bidprep.rfq_recipients SET state=%s,provider_ref=%s
             WHERE company_id=%s AND rfq_id=%s AND contact_id=%s""",(state,provider,cid,rfq_id,contact_id))
        audit(conn,cid,"rfq_delivery_"+state,rfq_id)
        return {"state":state,"provider_ref":provider}


@router.post("/rfqs/{rfq_id}/quotes", status_code=201)
def quote_supplier(rfq_id: UUID, body: Quote, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn,cid)
        rfq = rfq_row(conn,cid,rfq_id)
        if rfq["state"] != "approved":
            raise HTTPException(409,"Approuvez d’abord la demande de prix.")
        one(conn,"SELECT contact_id FROM bidprep.rfq_recipients WHERE company_id=%s AND rfq_id=%s AND contact_id=%s",
            (cid,rfq_id,body.contact_id))
        if body.document_version_id:
            one(conn,"SELECT id FROM bidprep.document_versions WHERE company_id=%s AND id=%s",(cid,body.document_version_id))
        elif any(line.page for line in body.lines):
            raise HTTPException(422,"Une page doit désigner une pièce source du coffre.")
        if len({line.line_id for line in body.lines}) != len(body.lines):
            raise HTTPException(422,"Lignes de devis dupliquées.")
        row = one(conn,"""INSERT INTO bidprep.supplier_quotes(company_id,rfq_id,contact_id,document_version_id,currency,expires_on,lead_days,warranty)
           VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",(cid,rfq_id,body.contact_id,body.document_version_id,body.currency,
                                                              body.expires_on,body.lead_days,body.warranty))
        for line in body.lines:
            one(conn,"SELECT price_line_id FROM bidprep.rfq_lines WHERE company_id=%s AND rfq_id=%s AND price_line_id=%s",
                (cid,rfq_id,line.line_id))
            conn.execute("""INSERT INTO bidprep.quote_lines(company_id,quote_id,price_line_id,unit_cost,brand,notes,page,conformity,confirmed_at)
              VALUES(%s,%s,%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN now() ELSE NULL END)""",
                         (cid,row["id"],line.line_id,line.unit_cost,line.brand,line.notes,line.page,line.conformity,line.confirmed))
        audit(conn,cid,"quote_entered",row["id"])
        return row


@router.post("/rfqs/{rfq_id}/quotes/import", status_code=201)
def import_supplier_quote(rfq_id: UUID, body: QuoteImport, company=Depends(access)):
    preview = preview_quotes(rfq_id, SpreadsheetPreview(version_id=body.version_id), company)
    with tenant(company["id"]) as conn:
        lines = conn.execute("""SELECT price_line_id,snapshot->>'number' AS number FROM bidprep.rfq_lines
            WHERE company_id=%s AND rfq_id=%s""", (company["id"], rfq_id)).fetchall()
    line_by_article = {row["number"]: row["price_line_id"] for row in lines}
    counts = Counter(row.get("Article", "").strip() for row in preview["rows"])
    suggestions = []
    for row in preview["rows"]:
        number = row.get("Article", "").strip()
        price = row.get("Prix unitaire HT", "").strip().replace(",", ".")
        if counts[number] != 1 or number not in line_by_article or not re.fullmatch(r"\d{1,12}(?:\.\d{1,4})?", price):
            continue
        page = row.get("Page") if preview["source"]["filename"].lower().endswith(".pdf") else None
        suggestions.append(QuoteLine(line_id=line_by_article[number], unit_cost=Decimal(price), page=page))
    if not suggestions:
        raise HTTPException(422, "Aucune ligne ne correspond sans ambiguïté aux articles demandés.")
    result = quote_supplier(rfq_id, Quote(contact_id=body.contact_id, document_version_id=body.version_id,
                            currency=body.currency, expires_on=body.expires_on, lead_days=body.lead_days,
                            lines=suggestions), company)
    return {**result, "imported": len(suggestions), "unmatched": len(preview["rows"]) - len(suggestions)}


@router.post("/rfqs/{rfq_id}/quotes/{quote_id}/lines/{line_id}/confirm")
def confirm_quote_line(rfq_id: UUID, quote_id: UUID, line_id: UUID, body: QuoteConfirmation | None = None,
                       company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        one(conn,"SELECT id FROM bidprep.supplier_quotes WHERE company_id=%s AND rfq_id=%s AND id=%s",(cid,rfq_id,quote_id))
        one(conn,"""UPDATE bidprep.quote_lines SET confirmed_at=now(),conformity=COALESCE(%s,conformity)
                   WHERE company_id=%s AND quote_id=%s AND price_line_id=%s RETURNING price_line_id""",
            (body.conformity if body else None,cid,quote_id,line_id))
        audit(conn,cid,"confirm_quote_line",line_id)
        return {"confirmed":True}


@router.post("/rfqs/{rfq_id}/quotes/{quote_id}/lines/{line_id}/use-cost")
def use_quote_cost(rfq_id: UUID, quote_id: UUID, line_id: UUID, company=Depends(access)):
    cid=company["id"]
    with tenant(cid) as conn:
        lock_company(conn,cid)
        rfq=rfq_row(conn,cid,rfq_id)
        row=one(conn,"""SELECT l.unit_cost,l.conformity,l.confirmed_at,l.page,q.currency,q.expires_on,q.document_version_id,
               r.snapshot,p.quantity,p.unit,p.designation
          FROM bidprep.supplier_quotes q JOIN bidprep.quote_lines l ON l.company_id=q.company_id AND l.quote_id=q.id
          JOIN bidprep.rfq_lines r ON r.company_id=q.company_id AND r.rfq_id=q.rfq_id AND r.price_line_id=l.price_line_id
          JOIN bidprep.price_lines p ON p.company_id=l.company_id AND p.id=l.price_line_id
          WHERE q.company_id=%s AND q.rfq_id=%s AND q.id=%s AND l.price_line_id=%s""",(cid,rfq_id,quote_id,line_id))
        if (not row["confirmed_at"] or row["conformity"]!="conforming" or row["currency"]!="MAD"
                or not row["expires_on"] or row["expires_on"]<today()):
            raise HTTPException(409,"Utilisez un prix confirmé, conforme, valable et libellé en MAD.")
        if (row["quantity"]!=Decimal(row["snapshot"]["quantity"]) or row["unit"]!=row["snapshot"]["unit"]
                or row["designation"]!=row["snapshot"]["designation"]):
            raise HTTPException(409,"Le bordereau a changé depuis la demande de prix.")
        conn.execute("UPDATE bidprep.price_lines SET unit_cost=%s,source=source || %s WHERE company_id=%s AND room_id=%s AND id=%s",
                     (row["unit_cost"],Jsonb({"unit_cost_source":{"quote_id":str(quote_id),"page":row["page"],
                      "version_id":str(row["document_version_id"]) if row["document_version_id"] else None}}),cid,rfq["room_id"],line_id))
        touch(conn,cid,rfq["room_id"])
        audit(conn,cid,"apply_quote_cost",line_id)
        return {"unit_cost":str(row["unit_cost"])}


def reserve_export(conn, cid, export_id, target, key):
    existing = conn.execute("SELECT target_id FROM bidprep.audit_events WHERE company_id=%s AND action=%s AND operation_key=%s",
                            (cid, export_id, key)).fetchone()
    if existing:
        if existing["target_id"] != target:
            raise HTTPException(409, "Cette clé a déjà été utilisée pour un autre dossier.")
        return
    count = conn.execute("""SELECT count(*) AS n FROM bidprep.audit_events
       WHERE company_id=%s AND action LIKE 'export_%%' AND created_at>=now()-interval '24 hours'""", (cid,)).fetchone()["n"]
    if count >= limit("EXPORTS_PER_DAY", 30):
        raise HTTPException(429, "Quota quotidien d’exports atteint.")
    audit(conn, cid, export_id, target, key)


@router.post("/rfqs/{rfq_id}/export")
def export_rfq(rfq_id: UUID, key: KEY, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn,cid)
        data = rfq_data(conn,cid,rfq_id)
        reserve_export(conn,cid,"export_rfq",rfq_id,key)
        rows = [["Article","Désignation","Quantité","Unité","Prix unitaire HT","Délai"]]
        rows.extend([entry["snapshot"].get(k) for k in ("number","designation","quantity","unit")] for entry in data["lines"])
        entries = [("demande.txt", data["text"]), ("demande.pdf", pdf("Demande de prix",data["text"].splitlines())),
                   ("lignes.xlsx",xlsx(rows))]
        return attachment(zip_entries(entries),"demande-de-prix.zip","application/zip")


@router.post("/rooms/{room_id}/pricing/export")
def export_pricing(room_id: UUID, key: KEY, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn,cid)
        data=room_data(conn,cid,room_id)
        if not data["pricing"]["complete"]:
            raise HTTPException(409,"Terminez le chiffrage avant l’export.")
        reserve_export(conn,cid,"export_pricing",room_id,key)
        return attachment(zip_entries(pricing_files(data)),"chiffrage-non-signe.zip","application/zip")


def pricing_files(data):
    totals = data["pricing"]
    rows = [["Article","Désignation","Quantité","Unité","Prix unitaire HT","TVA (%)"]]
    rows.extend([line.get(k) for k in ("number","designation","quantity","unit","unit_price","vat")] for line in data["lines"])
    ending = [["Total HT",totals["ht"]],["TVA",totals["vat"]],["Total TTC",totals["ttc"]]]
    text = [NOTICE, f"Consultation {data['room']['reference']}", "Document non signé",
            *[" · ".join(str(value or "—") for value in row) for row in rows[1:]],
            *[f"{title} · {value} MAD" for title,value in ending]]
    return [("bordereau-non-signe.xlsx",xlsx([*rows,*ending])),("bordereau-non-signe.pdf",pdf("Bordereau de prix",text))]


@router.post("/rooms/{room_id}/export")
def export_pack(room_id: UUID, key: KEY, company=Depends(access)):
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn,cid)
        data = room_data(conn,cid,room_id)
        require_current_analysis(conn, company, data)
        if data["room"]["readiness"] != "ready":
            raise HTTPException(409,"Relancez le contrôle et approuvez le dossier avant l’export.")
        reserve_export(conn,cid,"export_pack",room_id,key)
        phase3 = bool(data["room"].get("analysis_revision"))
        grouped = [item for item in data["items"] if item["stage"]=="submission" and item["document_version_id"]
                   and not item["source"].get("guidance") and item["source"].get("applicable") is not False
                   and not item["source"].get("exempt") and item["confirmation"]=="reviewed"
                   and item["document_status"] in {"valid","expiring"}]
        organized = bool(grouped) and all(item["source"].get("envelope") in {"administratif","technique","financier"} for item in grouped)
        def member(name,envelope):
            if phase3:
                folder = {"administratif":"01-administratif","technique":"02-technique","financier":"03-financier"}.get(envelope,"04-justificatifs")
                return f"{folder}/{name}"
            return f"{envelope}/{name}" if organized else name

        entries = [(member(name,"financier"),content) for name,content in pricing_files(data)]
        used = sum(len(content) for _,content in entries)
        manifest = {"reference": data["room"]["reference"], "lot": data["room"]["lot"] or None,
                    "notice": NOTICE, "layout": "Classement indicatif selon les enveloppes citées." if organized else
                    "Dossier à classer selon les enveloppes du RC.",
                    "pieces": [], "drafts": [], "audit": data["audit"]}
        exported_versions = {}

        def export_evidence(version_id, label, envelope, source):
            nonlocal used
            key = str(version_id)
            name = exported_versions.get(key) if phase3 else None
            if name is None:
                row = clean_binary(conn,cid,version_id,encrypt_key())
                used += len(row["content"])
                if used > limit("PACK_MIB",40)*1024*1024:
                    raise HTTPException(413,"Le dossier dépasse la taille d’export autorisée.")
                name = member(f"{label}-{safe_filename(row['filename'])[:110]}",envelope)
                entries.append((name,bytes(row["content"])))
                exported_versions[key] = name
            manifest["pieces"].append({"filename":name,"source":source,"acquisition":"Fourni par l’entreprise"})

        for index,item in enumerate(grouped,1):
            export_evidence(item["document_version_id"], f"piece-{index:03}", item["source"].get("envelope"), item["source"])
        for item in data["items"]:
            for index,version in enumerate(item.get("reference_versions") or [],1):
                export_evidence(version, f"reference-{str(item['id'])[:8]}-{index:02}", None, item["source"])
        for line in data["lines"]:
            if not line["technical_version_id"] or not line["technical_reviewed"]:
                continue
            export_evidence(line["technical_version_id"], f"fiche-{line['number']}", "technique", line["source"])
        seen_drafts = set()
        for draft in data["drafts"]:
            name=f"brouillons/document-non-signe-{draft['id']}.docx"
            draft_key = (draft["item_id"],draft["document_kind"],draft["official_filename"])
            if phase3 and draft_key in seen_drafts:
                continue
            seen_drafts.add(draft_key)
            if phase3 and draft["approved_at"]:
                name = member(f"document-relu-non-signe-{draft['id']}.docx",
                              "technique" if draft["document_kind"]=="technical_memo" else "administratif")
            if draft["official_filename"]:
                content=official_content(conn,draft_at(conn,cid,room_id,draft["id"]))
            else:
                content=docx(draft_lines(draft), structured=True)
            used += len(content)
            if used > limit("PACK_MIB",40)*1024*1024:
                raise HTTPException(413,"Le dossier dépasse la taille d’export autorisée.")
            entries.append((name,content))
            manifest["drafts"].append({"filename":name,"source":draft["provenance"],"reviewed":bool(draft["approved_at"])})
        if phase3 and data["sections"]:
            name = member("proposition-technique-relue.docx","technique")
            approved = {section["section"]:section["content"] for section in data["sections"] if section["approved_at"]}
            lines = ["# Proposition technique", f"Consultation {manifest['reference']} · Lot {manifest['lot'] or 'unique'}",
                     "Document relu par l’entreprise. Vérification finale et signature à effectuer."]
            for key,title in workspace.SECTIONS.items():
                if key in approved:
                    lines.extend(["## " + title, *approved[key].splitlines()])
            entries.append((name,docx(lines,structured=True)))
            manifest["proposal"] = {"filename":name,"sections":list(approved)}
        if phase3:
            manifest["layout"] = "Enveloppes de travail. Contrôlez le classement final selon le RC."
            manifest["index"] = [name for name,_ in entries]
            entries.append(("00-index/liste-des-documents.pdf",pdf("Index du dossier",[
                f"{manifest['reference']} · Lot {manifest['lot'] or 'unique'}", NOTICE,*manifest["index"],
            ])))
        entries.extend([
            ("manifest.json",json.dumps(manifest,ensure_ascii=False,indent=2)),
            ("controle.pdf",pdf("Contrôle du dossier", [NOTICE, manifest["layout"], *[
                issue["severity"] + " · " + issue["message"] + " · " +
                " ".join(str(issue["source"].get(key) or "") for key in ("filename","article","pages")) if issue.get("source")
                else issue["severity"] + " · " + issue["message"] for issue in data["audit"]
            ]])),
        ])
        return attachment(zip_entries(entries),"dossier-a-verifier-et-deposer.zip","application/zip")


@router.get("/notifications")
def notifications(offset: int = Query(0,ge=0), size: int = Query(40,ge=1,le=100), company=Depends(access)):
    with tenant(company["id"]) as conn:
        return conn.execute("""SELECT id,kind,payload,seen_at,created_at FROM bidprep.notifications
           WHERE company_id=%s ORDER BY created_at DESC,id LIMIT %s OFFSET %s""", (company["id"],size,offset)).fetchall()


@router.put("/notifications/{notification_id}/seen")
def mark_notification(notification_id: UUID, company=Depends(access)):
    cid=company["id"]
    with tenant(cid) as conn:
        return one(conn,"""UPDATE bidprep.notifications SET seen_at=COALESCE(seen_at,now())
            WHERE company_id=%s AND id=%s RETURNING id,seen_at""", (cid,notification_id))


@router.get("/preferences")
def preferences(company=Depends(access)):
    with tenant(company["id"]) as conn:
        rows = conn.execute("""SELECT kind,enabled,language,quiet_start,quiet_end,email_enabled,whatsapp_enabled FROM bidprep.notification_preferences
                            WHERE company_id=%s""", (company["id"],)).fetchall()
        return {kind:next((row for row in rows if row["kind"]==kind),{"enabled":True,"language":"fr"}) for kind in ALERTS}


@router.put("/preferences/{kind}")
def preference(kind: Literal["deadline","expiry","blockers","rfq_due","quote_expiry"], body: Preference, company=Depends(access)):
    if (body.quiet_start is None) != (body.quiet_end is None):
        raise HTTPException(422,"Renseignez les deux bornes d’heures calmes.")
    if ((body.email_enabled and not company.get("channel_email")) or
            (body.whatsapp_enabled and not company.get("channel_whatsapp"))):
        raise HTTPException(409,"Activez d’abord le canal dans les préférences de l’entreprise.")
    cid=company["id"]
    with tenant(cid) as conn:
        return one(conn,"""INSERT INTO bidprep.notification_preferences
             (company_id,kind,enabled,language,quiet_start,quiet_end,email_enabled,whatsapp_enabled)
           VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(company_id,kind) DO UPDATE SET enabled=excluded.enabled,
           language=excluded.language,quiet_start=excluded.quiet_start,quiet_end=excluded.quiet_end,
           email_enabled=excluded.email_enabled,whatsapp_enabled=excluded.whatsapp_enabled
           RETURNING kind,enabled,language,quiet_start,quiet_end,email_enabled,whatsapp_enabled""",
           (cid,kind,body.enabled,body.language,body.quiet_start,body.quiet_end,body.email_enabled,body.whatsapp_enabled))
