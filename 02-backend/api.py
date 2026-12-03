# =====================================================================
# API Soukna : webhook WhatsApp (format Meta) + REST du dashboard.
# Auth : token HMAC signé (AUTH_SECRET), rôles admin / entreprise.
# =====================================================================
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field
from starlette.requests import Request

from app import config, db, monitoring
from app.graph import build_graph
from app.tools import emailer, seed_data, whatsapp

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "04-langgraph" / "inspecteur"))

from immediate_pipeline import calculer_maintenant, recalculer_decisions
from dashboard_api import routeur as dashboard_router
from daily_jobs import enqueue, enqueue_manual, list_companies as list_daily_companies, manual_status, mark_init

app = FastAPI(title="Soukna Workflow API", version="1.1.0")

_logger = logging.getLogger(__name__)


def _debug_errors() -> bool:
    """Détails d'erreur exposés au client uniquement en mode debug explicite."""
    return os.getenv("SOU9NA_DEBUG", os.getenv("DEBUG", "")).strip().lower() in {
        "1", "true", "yes", "oui",
    }


def _is_production() -> bool:
    env = (os.getenv("SOU9NA_ENV") or os.getenv("APP_ENV")
           or os.getenv("ENV") or "").strip().lower()
    return env in {"production", "prod"}


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """500 générique (CORS conservé) : le détail reste côté serveur.

    Un request_id permet de rapprocher la réponse client du log serveur.
    Les détails ne sont renvoyés que si un flag DEBUG-like est activé.
    """
    request_id = getattr(request.state, "correlation_id", None) or str(uuid.uuid4())
    _logger.error(
        "Unhandled error request_id=%s path=%s: %s: %s",
        request_id, request.url.path, type(exc).__name__, exc,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    contenu: dict[str, Any] = {"detail": "Internal server error", "request_id": request_id}
    if _debug_errors():
        contenu["detail"] = f"erreur serveur : {type(exc).__name__}: {str(exc)[:200]}"
    response = JSONResponse(status_code=500, content=contenu, headers={"X-Correlation-ID": request_id})
    _attach_http_trace(request, response, request_id)
    return response


def _attach_http_trace(request: Request, response: Response, request_id: str) -> None:
    route = getattr(request.scope.get("route"), "path", None)
    if (
        not config.DATABASE_URL or not route or request.method == "OPTIONS"
        or route in {"/health", "/run/{batch_id}"}
        or route.startswith(("/observability", "/monitoring"))
    ):
        return
    started = getattr(request.state, "trace_started", time.monotonic())
    duration_ms = round((time.monotonic() - started) * 1000)

    def record() -> None:
        try:
            db.record_http_request(
                request_id, f"{request.method} {route}", response.status_code, duration_ms,
            )
        except Exception:
            _logger.warning("HTTP telemetry write failed for %s", request_id)

    tasks = BackgroundTasks()
    if response.background:
        tasks.add_task(response.background)
    tasks.add_task(record)
    response.background = tasks


@app.middleware("http")
async def trace_http_requests(request: Request, call_next):
    request_id = str(uuid.uuid4())
    request.state.correlation_id = request_id
    request.state.trace_started = time.monotonic()
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = request_id
    _attach_http_trace(request, response, request_id)
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Correlation-ID"],
)

app.include_router(dashboard_router)

from bidprep_api import router as preparation_router  # noqa: E402

app.include_router(preparation_router)

from tender_analysis_api import router as tender_analysis_router  # noqa: E402

app.include_router(tender_analysis_router)

GRAPH = build_graph()


@app.on_event("startup")
def startup() -> None:
    try:
        db.init_db()
        # Référentiel secteurs : seed idempotent à chaque démarrage.
        n_secteurs = db.sectors_ensure(seed_data.SECTORS)
        print(f"[soukna] secteurs référentiel OK ({n_secteurs})")
        # Source historique : enregistrée dans le registre si la table
        # est vide (le portail national devient une source pilotable
        # depuis la console comme les autres).
        if not db.sources_list():
            db.sources_upsert(
                name="Portail national des marchés publics",
                base_url=config.PORTAL_BASE,
                kind="portal_html",
                adapter="marchespublics",
                cadence_hours=24,
            )
            print("[soukna] source historique enregistrée dans le registre")
        # Seed du compte admin en base (table users) si vide : les
        # credentials dashboard vivent en DB, l'env ne sert qu'au bootstrap.
        if config.ADMIN_PASSWORD and config.ADMIN_PASSWORD != "admin123" and db.count_users() == 0:
            db.create_user(
                config.ADMIN_USERNAME,
                _hash_password(config.ADMIN_PASSWORD),
                role="admin",
            )
            print(f"[soukna] admin user créé en base : {config.ADMIN_USERNAME}")
    except Exception as exc:  # Supabase indisponible : l'API reste debout
        print(f"[soukna] init_db warning: {exc}")


# -----------------------------------------------------------------------
# Auth (token HMAC : payload_b64.signature)
# -----------------------------------------------------------------------

def _sign(payload: dict[str, Any]) -> str:
    body = json.dumps(payload, separators=(",", ":"))
    b64 = base64.urlsafe_b64encode(body.encode()).decode().rstrip("=")
    sig = hmac.new(config.AUTH_SECRET.encode(), b64.encode(), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def _verify(token: str) -> dict[str, Any] | None:
    try:
        b64, sig = token.rsplit(".", 1)
        expected = hmac.new(config.AUTH_SECRET.encode(), b64.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        padding = "=" * (-len(b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(b64 + padding))
        if not isinstance(payload, dict) or not float(payload.get("exp", 0)) > time.time():
            return None
        return payload
    except (ValueError, KeyError, TypeError):
        return None


_bearer = HTTPBearer(auto_error=False)


def _check(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict[str, Any]:
    if creds is None:
        raise HTTPException(401, "Token manquant")
    payload = _verify(creds.credentials)
    if not payload:
        raise HTTPException(401, "Token invalide ou expiré")
    return payload


def require_admin(payload: dict[str, Any] = Depends(_check)) -> dict[str, Any]:
    if payload.get("role") != "admin":
        raise HTTPException(403, "Réservé au rôle admin")
    return payload


def require_entreprise(payload: dict[str, Any] = Depends(_check)) -> dict[str, Any]:
    if payload.get("role") != "entreprise":
        raise HTTPException(403, "Réservé au rôle entreprise")
    company_id = payload.get("company_id")
    if not isinstance(company_id, str) or not company_id:
        raise HTTPException(401, "Entreprise introuvable")
    company = db.get_company(company_id)
    if not company:
        raise HTTPException(401, "Entreprise introuvable")
    if company.get("status") == "suspended":
        raise HTTPException(403, "Compte entreprise indisponible")
    if payload.get("account_version", 0) != company.get("account_session_version", 0):
        raise HTTPException(401, "Session expirée")
    return company


def _hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def _hash_new_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)
    return f"pbkdf2_sha256${salt.hex()}${digest.hex()}"


def _password_matches(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    if not encoded.startswith("pbkdf2_sha256$"):
        return hmac.compare_digest(encoded, _hash_password(password))
    try:
        _, salt, digest = encoded.split("$")
        expected = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000)
        return hmac.compare_digest(expected.hex(), digest)
    except ValueError:
        return False


def _public_company(company: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in company.items() if k not in {"password_hash", "account_session_version"}}


class LoginBody(BaseModel):
    username: str | None = None
    email: str | None = None
    password: str


class CompanyBody(BaseModel):
    name: str
    email: str
    phone: str | None = None
    password: str | None = None
    sectors: list[str] = []
    keywords: list[str] = []
    regions: list[str] = []
    size: str = "pme"
    plan: str = "decouverte"
    channel_whatsapp: bool = False
    channel_email: bool = False


class CompanyAdminPatch(BaseModel):
    plan: str | None = None    # decouverte | pro | business
    status: str | None = None  # active | suspended


class ConfigPatch(BaseModel):
    portal_enabled: bool | None = None
    llm_enabled: bool | None = None
    kill_switch: bool | None = None


class SourceBody(BaseModel):
    name: str
    base_url: str
    kind: str = "portal_html"      # portal_html | rss | api_json
    adapter: str = "marchespublics"  # marchespublics | generic_rss
    cadence_hours: int = 24
    enabled: bool = True


class SourcePatch(BaseModel):
    name: str | None = None
    base_url: str | None = None
    kind: str | None = None
    adapter: str | None = None
    cadence_hours: int | None = None
    enabled: bool | None = None


class WaitlistNoteBody(BaseModel):
    admin_note: str


class CompanyPDF(BaseModel):
    filename: str = Field(min_length=1, max_length=180)
    content_base64: str = Field(max_length=2_796_204)


class CompanyDocumentDetails(BaseModel):
    document_type: Literal["cnss", "fiscal", "rc", "ice", "qualification", "certification",
                           "reference", "authority", "financial", "insurance", "other"]
    issued_on: date | None = None
    expires_on: date | None = None


class CompanyDocumentUpload(CompanyPDF, CompanyDocumentDetails):
    pass


COMPANY_DOCUMENT_FIELDS = "sha256, filename, document_type, issued_on, expires_on, uploaded_at"
COMPANY_DOCUMENT_HEADERS = {"Cache-Control": "private, no-store"}


def _validate_company_document_dates(details: CompanyDocumentDetails) -> None:
    if details.issued_on and details.expires_on and details.expires_on < details.issued_on:
        raise HTTPException(422, "La date d’expiration précède la date de délivrance.")


def _decode_company_pdf(document: CompanyPDF) -> tuple[str, str, bytes]:
    filename = document.filename.strip()
    try:
        pdf = base64.b64decode(document.content_base64, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(422, "Fichier PDF invalide.") from exc
    if (not filename.lower().endswith(".pdf") or not pdf.startswith(b"%PDF-")
            or len(pdf) > 2_097_152 or any(c in filename for c in "/\\") or not filename.isprintable()):
        raise HTTPException(422, "Chaque pièce doit être un PDF de 2 Mio maximum.")
    return hashlib.sha256(pdf).hexdigest(), filename, pdf


class OnboardingBody(BaseModel):
    password: str
    company_name: str
    sector: str
    cities: list[str] = []
    keywords: list[str] = []
    size: str = "pme"
    whatsapp: str | None = None
    lang: str = "fr"
    # Profil étendu optionnel (enrichit le matching)
    budget_min: float | None = None
    budget_max: float | None = None
    max_guarantee: int | None = Field(default=None, ge=0, le=2_147_483_647)
    certifications: list[str] = []
    company_documents: list[CompanyPDF] = Field(default_factory=list, max_length=3)
    qualification: str | None = None
    experience_years: int | None = None
    ice: str | None = None
    rc: str | None = None
    if_fiscal: str | None = None
    website: str | None = None
    linkedin: str | None = None
    prefers_types: list[str] = []


class ProfilePatch(BaseModel):
    name: str | None = None
    sectors: list[str] | None = None
    keywords: list[str] | None = None
    regions: list[str] | None = None
    size: str | None = None
    channel_whatsapp: bool | None = None
    channel_email: bool | None = None
    max_guarantee: int | None = Field(default=None, ge=0, le=2_147_483_647)
    alert_min_score: int | None = None
    # Profil étendu (optionnel — enrichit le scoring LLM)
    budget_min: float | None = None
    budget_max: float | None = None
    certifications: list[str] | None = None
    qualification: str | None = None
    experience_years: int | None = None
    references_projets: list[dict[str, Any]] | None = None
    ice: str | None = Field(default=None, max_length=32)
    rc: str | None = Field(default=None, max_length=64)
    if_fiscal: str | None = Field(default=None, max_length=32)
    cnss_number: str | None = Field(default=None, max_length=32)
    website: str | None = None
    linkedin: str | None = None
    prefers_types: list[str] | None = None


class MatchPatch(BaseModel):
    saved: bool | None = None
    status: str | None = None   # study | prep | submitted | new
    note: str | None = None


class TenderBody(BaseModel):
    """Création manuelle d'un tender par l'admin (upsert par reference)."""
    reference: str
    organisme: str = "Inconnu"
    objet: str | None = None
    secteur: str = "autre"
    region: str = "autre"
    montant_mad: float | None = None
    caution_mad: float | None = None
    lots: list[Any] = []
    qualifications_exigees: list[Any] = []
    delai_jours: int | None = None
    date_publication: str | None = None
    date_remise: str | None = None
    date_collecte: str | None = None
    statut: str = "ouvert"
    source: str = "manuel"
    source_url: str | None = None
    offer_type: str | None = None


def _iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        raise HTTPException(400, f"Date invalide : {value}")


def _email_bloque(email: str, wid: str | None = None) -> bool:
    """Un compte ADMIN préexistant ne bloque pas l'onboarding d'une fiche
    waitlist du même email : on réutilise l'identité sans toucher à son rôle.
    Les comptes 'entreprise' restent, eux, des doublons interdits."""
    utilisateur = db.get_user_by_email((email or "").strip().lower())
    if utilisateur and utilisateur.get("role") == "admin":
        return False
    return db.email_taken(email, exclude_waitlist_id=wid)


def _activer_matching(company: dict[str, Any], body: OnboardingBody) -> str:
    """Active le matching sur le compte créé pendant l’onboarding."""
    cle = str(company["id"])
    try:
        budget = float(body.budget_max or 0)
        capacite = budget if 0 < budget < float("inf") else None
    except (TypeError, ValueError):
        capacite = None
    db.execute(
        """UPDATE companies SET matching_enabled=true, capacite_mad=%s
           WHERE id=%s""",
        (capacite, cle),
    )
    return cle


@app.post("/auth/login")
def login(body: LoginBody) -> dict[str, Any]:
    exp = time.time() + config.TOKEN_TTL_HOURS * 3600
    # Le formulaire n'a qu'un champ : username sert aussi d'email entreprise.
    email = (body.email or body.username or "").strip()

    # 1) Users dashboard (table users, rôles en base).
    if email:
        user = db.get_user_by_email(email) or (db.get_user_by_email(email.lower()) if email != email.lower() else None)
        if user and _password_matches(body.password, user.get("password_hash")):
            role = user.get("role")
            if role not in {"admin", "entreprise"} or (role == "admin" and body.password == "admin123"):
                raise HTTPException(403, "Compte indisponible")
            claims = {"role": role, "sub": email, "exp": exp}
            if role == "entreprise":
                companies = db.query(
                    "SELECT * FROM companies WHERE lower(email) = %s",
                    (email.strip().lower(),),
                )
                if len(companies) != 1 or companies[0]["status"] == "suspended":
                    raise HTTPException(403, "Compte entreprise indisponible")
                claims["company_id"] = str(companies[0]["id"])
                claims["account_version"] = companies[0].get("account_session_version", 0)
            return {"token": _sign(claims), "role": role}

    # 2) Repli admin via .env (bootstrap avant premier seed).
    if config.ADMIN_PASSWORD and config.ADMIN_PASSWORD != "admin123" \
            and body.username and body.username == config.ADMIN_USERNAME \
            and body.password == config.ADMIN_PASSWORD:
        return {"token": _sign({"role": "admin", "sub": body.username, "exp": exp}),
                "role": "admin"}

    # 3) Entreprises (table companies).
    if email:
        rows = db.query("SELECT * FROM companies WHERE lower(email) = %s", (email.lower(),))
        if len(rows) == 1 and _password_matches(body.password, rows[0].get("password_hash")):
            company = rows[0]
            if company.get("status") == "suspended":
                raise HTTPException(403, "Compte suspendu — contactez Soukna")
            return {
                "token": _sign({
                    "role": "entreprise",
                    "sub": email,
                    "company_id": str(company["id"]),
                    "account_version": company.get("account_session_version", 0),
                    "exp": exp,
                }),
                "role": "entreprise",
            }
    raise HTTPException(401, "Identifiants invalides")


# -----------------------------------------------------------------------
# Webhook WhatsApp (format Meta Cloud API)
# -----------------------------------------------------------------------

def extract_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {}) or {}
            contacts = value.get("contacts") or [{}]
            name = (contacts[0].get("profile") or {}).get("name", "")
            for msg in value.get("messages") or []:
                out.append({
                    "message_id": msg.get("id", ""),
                    "sender": msg.get("from", ""),
                    "text": (msg.get("text") or {}).get("body", ""),
                    "name": name,
                })
    return out


@app.get("/webhook")
def webhook_verify(
    hub_mode: str = Query("", alias="hub.mode"),
    hub_verify_token: str = Query("", alias="hub.verify_token"),
    hub_challenge: str = Query("", alias="hub.challenge"),
):
    if hub_mode == "subscribe" and hub_verify_token == config.WHATSAPP_VERIFY_TOKEN:
        return int(hub_challenge or 0)
    raise HTTPException(403, "verify token invalide")


async def process_incoming(msg: dict[str, str]) -> None:
    # Mémoire de conversation persistée : les 10 derniers messages du
    # numéro alimentent le contexte (orchestrator, faq, response).
    history = db.chat_history(msg.get("sender", ""), limit=10)
    state: dict[str, Any] = {
        "message": msg["text"],
        "sender_phone": msg["sender"],
        "sender_name": msg.get("name", ""),
        "message_id": msg["message_id"],
        "history": history,
    }
    try:
        result = await GRAPH.ainvoke(state)
        request_id = result.get("request_id")
        # Persistance de l'échange (sauf doublons/événements ignorés)
        if result.get("route") not in {"duplicate_message", "ignored_event"}:
            db.chat_save(msg.get("sender", ""), "user", msg["text"],
                         result.get("intent"))
            db.chat_save(msg.get("sender", ""), "assistant",
                         result.get("reply_text", ""), result.get("intent"))
        if request_id:
            db.finalize_request(
                request_id, route=result.get("route", "?"), outcome="ok",
                llm_usage=result.get("llm_usage"),
            )
    except Exception as exc:
        try:
            rid = db.start_request(
                msg.get("message_id") or f"err-{uuid.uuid4()}", msg.get("sender", ""),
            )
            db.finalize_request(rid, route="error", outcome="error", error=str(exc)[:300])
        except Exception:
            pass


_WEBHOOK_SECRET_WARNED = False


def _verify_meta_signature(raw_body: bytes, signature_header: str | None) -> bool:
    """Vérifie X-Hub-Signature-256 (Meta signe le corps brut avec l'App Secret).

    Secret vide : toléré hors production (avec un avertissement unique),
    refusé en production. Sinon, signature absente/invalide => False.
    """
    global _WEBHOOK_SECRET_WARNED
    secret = config.WHATSAPP_APP_SECRET
    if not secret:
        if _is_production():
            return False
        if not _WEBHOOK_SECRET_WARNED:
            print("[webhook] WARN WHATSAPP_APP_SECRET absent : signature non vérifiée "
                  "(dev local uniquement)", flush=True)
            _WEBHOOK_SECRET_WARNED = True
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(
        secret.encode("utf-8"), raw_body, hashlib.sha256,
    ).hexdigest()
    provided = signature_header[len("sha256="):].strip()
    return hmac.compare_digest(expected, provided)


@app.post("/webhook")
async def webhook(request: Request, tasks: BackgroundTasks) -> dict[str, bool]:
    raw_body = await request.body()
    if not _verify_meta_signature(raw_body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(403, "signature webhook invalide")
    try:
        payload = json.loads(raw_body)
    except (ValueError, TypeError):
        return {"received": True}  # corps non-JSON : rien à traiter
    for msg in extract_messages(payload):
        if msg["text"]:
            tasks.add_task(process_incoming, msg)
    return {"received": True}


# -----------------------------------------------------------------------
# Pipeline (admin)
# -----------------------------------------------------------------------

async def _execute_pipeline() -> dict[str, Any]:
    """Exécute le graphe pipeline complet et trace le run en base."""
    run_id = db.start_pipeline_run()
    try:
        result = await GRAPH.ainvoke({
            "run_pipeline": True,
            "sender_phone": "system",
            "message_id": f"pipeline-{uuid.uuid4()}",
        })
        matches = result.get("matches") or []
        db.finish_pipeline_run(
            run_id,
            source_mode=result.get("source_mode", "?"),
            ingested=result.get("ingested", 0),
            matched=len(matches),
            verdicted=len(matches),
            digests=len(result.get("delivered") or []),
        )
        request_id = result.get("request_id")
        if request_id:
            db.finalize_request(request_id, route="pipeline", outcome="ok",
                                llm_usage=result.get("llm_usage"))
        return {
            "status": "ok",
            "source_mode": result.get("source_mode"),
            "ingested": result.get("ingested", 0),
            "matches": len(matches),
            "digests": len(result.get("delivered") or []),
        }
    except Exception as exc:
        db.finish_pipeline_run(
            run_id, source_mode="?", ingested=0, matched=0, verdicted=0,
            digests=0, status="error", error=str(exc)[:300],
        )
        raise HTTPException(500, str(exc)[:300]) from exc


async def _pipeline_keepalive(stop: "asyncio.Event") -> None:
    """Ping /health toutes les 60 s pendant le pipeline de fond.

    Render Free éteint l'instance après ~15 min sans requête entrante :
    un pipeline de fond de 30-60 min serait tué à mi-course. Le ping
    local maintient l'instance éveillée jusqu'à la fin du run.
    """
    import os

    import requests as _requests

    port = os.getenv("PORT", "8000")
    url = f"http://127.0.0.1:{port}/health"
    while not stop.is_set():
        try:
            await asyncio.to_thread(_requests.get, url, timeout=5)
        except Exception:
            pass  # pas critique : on retente au prochain cycle
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except asyncio.TimeoutError:
            pass


async def _pipeline_background_task() -> None:
    """Exécute le pipeline hors requête HTTP (déclencheur cron externe).

    Jamais d'HTTPException ici : tout est journalisé via pipeline_runs
    (statut error) — le déclencheur externe n'est plus connecté de toute
    façon. Le run reste traçable dans la console admin.
    """
    stop = asyncio.Event()
    keepalive = asyncio.create_task(_pipeline_keepalive(stop))
    try:
        await _execute_pipeline()
    except Exception:
        pass  # déjà journalisé (pipeline_runs, status=error) par _execute_pipeline
    finally:
        stop.set()
        keepalive.cancel()


def require_cron_secret(request: Request) -> None:
    secret = config.CRON_SECRET
    if not secret:
        raise HTTPException(503, "CRON_SECRET non configuré")
    provided = request.headers.get("X-Cron-Secret", "")
    if not hmac.compare_digest(provided.encode(), secret.encode()):
        raise HTTPException(403, "secret cron invalide")


@app.post("/cron/run", status_code=202)
def cron_run(request: Request,
             mode: str = Query("auto", pattern="^(auto|full|incremental|none)$"),
             company: str | None = Query(None, description="ID précis, ou 'all' pour toute l'entreprise"),
             batch_size: int | None = Query(None, ge=1, le=5000),
             offset: int = Query(0, ge=0)) -> dict[str, Any]:
    require_cron_secret(request)
    selection = (company or os.getenv("SOU9NA_CRON_COMPANY", "all")).strip()
    taille = batch_size or int(os.getenv("SOU9NA_BATCH_SIZE", "1000"))

    if selection.lower() in ("", "all", "*"):
        companies = list_daily_companies(limit=taille, offset=offset)
        if not companies:
            raise HTTPException(404, "aucune entreprise éligible (SOU9NA_COMPANY_STATUSES)")
        # Une seule collecte du portail par batch : les autres runs réutilisent
        # les avis déjà en base (collecte=none) mais scoring + JUGE par société.
        jobs = [enqueue(c, mode, "auto" if i == 0 else "none")
                for i, c in enumerate(companies)]
        return {
            "count": len(jobs),
            "companies": companies,
            "jobs": jobs,
            "batch_size": taille,
            "offset": offset,
            "has_more": len(companies) == taille,
        }

    job = enqueue(selection, mode, "auto")
    return {"count": 1, "companies": [selection], "jobs": [job],
            "batch_size": taille, "offset": offset, "has_more": False}


async def _scrape_background_task(db_url: str | None = None, max_pages: int = 622,
                                  out: str = "offers_clean.json") -> None:
    """Lance le scrape (scrape -> JSON propre -> DB) hors requête HTTP.

    Garde l'instance éveillée (keepalive) pendant le run long (~1 h)
    pour éviter l'arrêt Render Free après 15 min d'inactivité.
    """
    stop = asyncio.Event()
    keepalive = asyncio.create_task(_pipeline_keepalive(stop))
    try:
        await asyncio.to_thread(_run_scrape_pipeline, db_url, max_pages, out)
    except Exception:
        pass
    finally:
        stop.set()
        keepalive.cancel()


@app.post("/cron/scrape")
async def cron_scrape(request: Request) -> dict[str, Any]:
    """Déclencheur cron externe (cron-job.org) pour le scraper du portail.

    - Header `X-Cron-Secret`.
    - CRON_SECRET vide => 503.
    - Répond immédiatement ; exécution en tâche de fond (durée ~1 h).
    - À planifier à 07:30 (heure du Maroc) : le portail ouvre à 07:30.
    """
    if not config.CRON_SECRET:
        raise HTTPException(503, "CRON_SECRET non configuré")
    provided = request.headers.get("X-Cron-Secret", "")
    if not hmac.compare_digest(provided, config.CRON_SECRET):
        raise HTTPException(403, "secret cron invalide")
    if _SCRAPE_STATUS.get("state") == "running":
        return {"started": False, "reason": "scrape déjà en cours"}
    asyncio.get_running_loop().create_task(
        _scrape_background_task(config.DATABASE_URL, 622, "offers_clean.json"))
    return {"started": True, "mode": "cron", "schedule": "07:30 (Europe/Paris? Maroc UTC+1)"}


@app.post("/run", status_code=202)
def run_pipeline_endpoint(_user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    companies = list_daily_companies()
    if not companies:
        raise HTTPException(409, "Aucune entreprise éligible au matching.")
    batch_id, count, created = enqueue_manual(companies)
    return {"status": "queued" if created else "already_queued", "batch_id": batch_id, "count": count}


@app.get("/run/{batch_id}")
def manual_pipeline_status(batch_id: uuid.UUID,
                           _user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    status = manual_status(str(batch_id))
    if not status["total"]:
        raise HTTPException(404, "Exécution manuelle introuvable.")
    return status


@app.get("/api/sectors", include_in_schema=False)
@app.get("/sectors")
def list_sectors() -> list[dict[str, Any]]:
    """Référentiel secteurs FR/AR (public : utilisé par l'onboarding)."""
    return db.sectors_list()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "soukna-workflow"}


# -----------------------------------------------------------------------
# Dashboard : profil, opportunités, digests (entreprise)
# -----------------------------------------------------------------------

@app.get("/api/profile", include_in_schema=False)
@app.get("/profile")
def get_profile(response: Response, company: dict[str, Any] = Depends(require_entreprise)) -> dict[str, Any]:
    response.headers.update(COMPANY_DOCUMENT_HEADERS)
    return _public_company(company)


class AccountPassword(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)


class AccountCredentials(AccountPassword):
    phone: str | None = Field(default=None, max_length=40)
    new_password: str | None = Field(default=None, min_length=12, max_length=256)


class AccountEmail(AccountPassword):
    email: str = Field(max_length=254)
    language: Literal["fr", "ar"] = "fr"


class AccountEmailCode(BaseModel):
    code: str = Field(pattern=r"^[0-9]{6}$")


class DigestChannels(BaseModel):
    channel_email: bool
    channel_whatsapp: bool


@app.exception_handler(RequestValidationError)
async def validate_account_request(request: Request, exc: RequestValidationError):
    if request.url.path.startswith("/api/account/"):
        return JSONResponse(status_code=422, content={"detail": "Vérifiez les champs du formulaire."})
    return await request_validation_exception_handler(request, exc)


@contextmanager
def _locked_account(company: dict[str, Any]):
    conn = db.connect()
    try:
        with conn.transaction():
            row = conn.execute("SELECT * FROM companies WHERE id=%s FOR UPDATE", (company["id"],)).fetchone()
            if (not row or row["status"] == "suspended" or
                    row.get("account_session_version", 0) != company.get("account_session_version", 0)):
                raise HTTPException(401, "Session expirée")
            yield conn, row
    finally:
        db.putconn(conn)


def _account_user(conn, account):
    if not account.get("email"):
        return None
    users = conn.execute("SELECT * FROM users WHERE lower(email)=%s FOR UPDATE",
                         (account["email"].lower(),)).fetchall()
    if len(users) > 1 or (users and users[0]["role"] != "entreprise"):
        raise HTTPException(409, "Identité du compte ambiguë.")
    return users[0] if users else None


def _confirm_account_password(conn, account, password):
    user = _account_user(conn, account)
    if not _password_matches(password, (user or account).get("password_hash")):
        raise HTTPException(403, "Mot de passe actuel incorrect.")
    return user


def _account_phone(value: str) -> str | None:
    phone = re.sub(r"[\s().-]", "", value)
    if not phone:
        return None
    if phone.startswith("00"):
        phone = "+" + phone[2:]
    elif re.fullmatch(r"0[5-7][0-9]{8}", phone):
        phone = "+212" + phone[1:]
    elif re.fullmatch(r"212[0-9]{9}", phone):
        phone = "+" + phone
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", phone):
        raise HTTPException(422, "Numéro invalide. Utilisez le format international +212…")
    return phone


@app.patch("/api/account/credentials")
def update_account_credentials(body: AccountCredentials, company: dict[str, Any] = Depends(require_entreprise)):
    phone = _account_phone(body.phone) if body.phone is not None else None
    if body.new_password is not None and body.new_password == body.current_password:
        raise HTTPException(422, "Choisissez un nouveau mot de passe différent.")
    try:
        with _locked_account(company) as (conn, account):
            user = _confirm_account_password(conn, account, body.current_password)
            account_id = account["id"]
            if body.phone is not None and phone != account.get("phone"):
                if phone:
                    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"company-phone:{phone}",))
                    taken = conn.execute("""SELECT 1 FROM companies WHERE id<>%s
                        AND regexp_replace(phone,'[^0-9]','','g')=ANY(%s) LIMIT 1""",
                        (account_id, [phone[1:], "00"+phone[1:], *(["0"+phone[4:]] if phone.startswith("+212") else [])])).fetchone()
                    if taken:
                        raise HTTPException(409, "Ce numéro est déjà utilisé.")
                conn.execute("UPDATE companies SET phone=%s, channel_whatsapp=false WHERE id=%s", (phone, account_id))
            if body.new_password is not None:
                digest = _hash_new_password(body.new_password)
                if user:
                    conn.execute("UPDATE users SET password_hash=%s WHERE id=%s", (digest, user["id"]))
                conn.execute("""UPDATE companies SET password_hash=%s,
                                account_session_version=account_session_version+1 WHERE id=%s""",
                             (None if user else digest, account_id))
                conn.execute("DELETE FROM company_email_changes WHERE company_id=%s", (account_id,))
            return {"sign_in_required": body.new_password is not None}
    except UniqueViolation as exc:
        raise HTTPException(409, "Ce numéro est déjà utilisé.") from exc


def _email_change_proof(company_id, email: str, code: str) -> str:
    return hmac.new(config.AUTH_SECRET.encode(), f"email-change:{company_id}:{email}:{code}".encode(), hashlib.sha256).hexdigest()


def _check_email_available(conn, account_id, email):
    taken = conn.execute("""SELECT 1 FROM companies WHERE lower(email)=%s AND id<>%s
                         UNION ALL SELECT 1 FROM users WHERE lower(email)=%s LIMIT 1""",
                         (email, account_id, email)).fetchone()
    if taken:
        raise HTTPException(409, "Cette adresse est déjà utilisée.")


@app.post("/api/account/email/request")
def request_account_email(body: AccountEmail, company: dict[str, Any] = Depends(require_entreprise)):
    email = body.email.strip().lower()
    if not re.fullmatch(r"[^\s@<>]+@[^\s@<>.]+(?:\.[^\s@<>.]+)+", email):
        raise HTTPException(422, "Adresse électronique invalide.")
    code = f"{secrets.randbelow(1000000):06}"
    with _locked_account(company) as (conn, account):
        account_id = account["id"]
        existing = conn.execute("""SELECT 1 FROM company_email_changes WHERE company_id=%s
                                   AND requested_at > now()-interval '1 minute'""", (account_id,)).fetchone()
        if existing:
            raise HTTPException(429, "Patientez une minute avant de demander un autre code.")
        _confirm_account_password(conn, account, body.current_password)
        if email == (account.get("email") or "").lower():
            raise HTTPException(422, "Cette adresse est déjà utilisée pour votre compte.")
        _check_email_available(conn, account_id, email)
        conn.execute("""INSERT INTO company_email_changes(company_id,email,proof,expires_at)
                      VALUES(%s,%s,%s,now()+interval '10 minutes')
                      ON CONFLICT(company_id) DO UPDATE SET email=excluded.email,proof=excluded.proof,
                      expires_at=excluded.expires_at,requested_at=now(),attempts=0""",
                     (account_id, email, _email_change_proof(account_id, email, code)))
    ar = body.language == "ar"
    ok, _ = emailer.send_email(email, "CapMarchés — رمز تأكيد البريد" if ar else "CapMarchés — Confirmation de votre adresse",
                              f"رمز التأكيد: {code}. صالح لعشر دقائق." if ar else f"Votre code de confirmation est {code}. Il expire dans 10 minutes.")
    if not ok:
        raise HTTPException(503, "Impossible d’envoyer le code. Réessayez dans une minute.")
    return {"email": email}


@app.post("/api/account/email/confirm")
def confirm_account_email(body: AccountEmailCode, company: dict[str, Any] = Depends(require_entreprise)):
    try:
        with _locked_account(company) as (conn, account):
            account_id = account["id"]
            pending = conn.execute("""SELECT email,proof FROM company_email_changes WHERE company_id=%s
                                     AND expires_at>now() AND attempts<5""", (account_id,)).fetchone()
            if not pending:
                raise HTTPException(422, "Code expiré ou nombre maximal d’essais atteint.")
            email = pending["email"]
            valid = hmac.compare_digest(pending["proof"], _email_change_proof(account_id, email, body.code))
            if valid:
                _check_email_available(conn, account_id, email)
                user = _account_user(conn, account)
                if user:
                    conn.execute("UPDATE users SET email=%s WHERE id=%s", (email, user["id"]))
                conn.execute("""UPDATE companies SET email=%s,channel_email=false,
                              account_session_version=account_session_version+1 WHERE id=%s""", (email, account_id))
                conn.execute("DELETE FROM company_email_changes WHERE company_id=%s", (account_id,))
            else:
                conn.execute("UPDATE company_email_changes SET attempts=attempts+1 WHERE company_id=%s", (account_id,))
    except UniqueViolation as exc:
        raise HTTPException(409, "Cette adresse est déjà utilisée.") from exc
    if not valid:
        raise HTTPException(422, "Code incorrect.")
    return {"sign_in_required": True}


@app.put("/api/account/digest-channels")
def update_digest_channels(body: DigestChannels, company: dict[str, Any] = Depends(require_entreprise)):
    with _locked_account(company) as (conn, account):
        if (body.channel_email and not account.get("email")) or (body.channel_whatsapp and not account.get("phone")):
            raise HTTPException(422, "Ajoutez les coordonnées du canal avant de l’activer.")
        conn.execute("UPDATE companies SET channel_email=%s,channel_whatsapp=%s WHERE id=%s",
                     (body.channel_email, body.channel_whatsapp, account["id"]))
    return body


@app.patch("/api/profile", include_in_schema=False)
@app.patch("/profile")
def patch_profile(patch: ProfilePatch, response: Response,
                  company: dict[str, Any] = Depends(require_entreprise)) -> dict[str, Any]:
    response.headers.update(COMPANY_DOCUMENT_HEADERS)
    company_id = str(company["id"])
    if any(v is not None for v in (patch.name, patch.sectors, patch.keywords,
                                   patch.regions, patch.size, patch.alert_min_score)):
        db.update_company_profile(
            company_id,
            name=patch.name,
            sectors=patch.sectors,
            keywords=patch.keywords,
            regions=patch.regions,
            size=patch.size,
            alert_min_score=patch.alert_min_score,
        )
    if patch.channel_whatsapp is not None or patch.channel_email is not None:
        db.set_channel_prefs(
            company_id,
            patch.channel_whatsapp if patch.channel_whatsapp is not None
            else bool(company["channel_whatsapp"]),
            patch.channel_email if patch.channel_email is not None
            else bool(company["channel_email"]),
        )
    ext = {k: getattr(patch, k) for k in db.PROFILE_EXT_FIELDS if getattr(patch, k, None) is not None}
    ext.update({key: getattr(patch, key) for key in db.PROFILE_NULLABLE_FIELDS & patch.model_fields_set})
    if ext:
        db.update_company_profile_ext(company_id, ext)
    saved = db.get_company(company_id) or company
    matching_fields = {"sectors", "regions", "budget_min", "budget_max", "max_guarantee",
                       "qualification", "certifications"}
    if saved.get("matching_enabled") and matching_fields.intersection(patch.model_fields_set):
        try:
            recalculer_decisions(saved["company_id"], datetime.now(ZoneInfo("Africa/Casablanca")).date().isoformat())
        except Exception as exc:
            logging.getLogger(__name__).exception("Profile matching refresh failed for %s", company_id)
            raise HTTPException(503, "Profil enregistré. Le recalcul des décisions a échoué. Réessayez d’enregistrer.") from exc
    return _public_company(saved)


@app.get("/api/profile/documents")
def list_profile_documents(response: Response,
                           company: dict[str, Any] = Depends(require_entreprise)) -> list[dict[str, Any]]:
    response.headers.update(COMPANY_DOCUMENT_HEADERS)
    return db.query(
        f"""SELECT {COMPANY_DOCUMENT_FIELDS} FROM public.company_documents
            WHERE company_id = %s ORDER BY uploaded_at DESC, sha256""",
        (str(company["id"]),),
    )


@app.post("/api/profile/documents", status_code=201)
def upload_profile_document(body: CompanyDocumentUpload, response: Response,
                            company: dict[str, Any] = Depends(require_entreprise)) -> dict[str, Any]:
    from bidprep_api import existing_vault_document, lock_company, tenant

    _validate_company_document_dates(body)
    digest, filename, pdf = _decode_company_pdf(body)
    cid = company["id"]
    with tenant(cid) as conn:
        lock_company(conn, cid)
        if (conn.execute("SELECT to_regclass('bidprep.document_versions') AS table_name").fetchone()["table_name"]
                and existing_vault_document(conn, cid, digest)):
            raise HTTPException(409, "Ce fichier figure déjà dans votre coffre-fort et apparaît dans le profil.")
        saved = conn.execute(f"""INSERT INTO public.company_documents
                (company_id, sha256, filename, pdf, document_type, issued_on, expires_on)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (company_id, sha256) DO NOTHING
            RETURNING {COMPANY_DOCUMENT_FIELDS}""",
            (cid, digest, filename, pdf, body.document_type, body.issued_on, body.expires_on)).fetchone()
    if not saved:
        raise HTTPException(409, "Ce PDF est déjà déposé. Modifiez sa catégorie ou ses dates dans la liste.")
    response.headers.update(COMPANY_DOCUMENT_HEADERS)
    return saved


@app.patch("/api/profile/documents/{digest}")
def update_profile_document(digest: str, body: CompanyDocumentDetails, response: Response,
                            company: dict[str, Any] = Depends(require_entreprise)) -> dict[str, Any]:
    _validate_company_document_dates(body)
    rows = db.query(
        f"""UPDATE public.company_documents
            SET document_type = %s, issued_on = %s, expires_on = %s
            WHERE company_id = %s AND sha256 = %s RETURNING {COMPANY_DOCUMENT_FIELDS}""",
        (body.document_type, body.issued_on, body.expires_on, str(company["id"]), digest),
    )
    if not rows:
        raise HTTPException(404, "Pièce introuvable.")
    response.headers.update(COMPANY_DOCUMENT_HEADERS)
    return rows[0]


@app.get("/api/profile/documents/{digest}")
def download_profile_document(digest: str, company: dict[str, Any] = Depends(require_entreprise)) -> Response:
    rows = db.query(
        "SELECT filename, pdf FROM public.company_documents WHERE company_id = %s AND sha256 = %s",
        (str(company["id"]), digest),
    )
    if not rows:
        raise HTTPException(404, "Pièce introuvable.")
    return Response(
        content=bytes(rows[0]["pdf"]),
        media_type="application/pdf",
        headers={
            **COMPANY_DOCUMENT_HEADERS,
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(rows[0]['filename'], safe='')}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.delete("/api/profile/documents/{digest}", status_code=204)
def delete_profile_document(digest: str, company: dict[str, Any] = Depends(require_entreprise)) -> Response:
    if not db.execute(
        "DELETE FROM public.company_documents WHERE company_id = %s AND sha256 = %s",
        (str(company["id"]), digest),
    ):
        raise HTTPException(404, "Pièce introuvable.")
    return Response(status_code=204, headers=COMPANY_DOCUMENT_HEADERS)


@app.get("/opportunities")
def get_opportunities(
    min_score: int = 0,
    limit: int = 100,
    type: str | None = None,       # appel_offres | bon_commande | consultation
    sector: str | None = None,
    city: str | None = None,
    new_since_hours: int | None = None,   # "nouveau pour vous" = first_seen récent
    company: dict[str, Any] = Depends(require_entreprise),
) -> list[dict[str, Any]]:
    return db.matches_for_company(
        str(company["id"]), min_score=min_score, limit=limit,
        opp_type=type, sector=sector, city=city,
        new_since_hours=new_since_hours)


# -----------------------------------------------------------------------
# Tenders (offres brutes scrapées du portail national)
# -----------------------------------------------------------------------

@app.get("/api/public/tenders/filters")
def get_public_tender_filters() -> dict[str, list[str]]:
    return db.public_tender_filters()


@app.get("/api/public/tenders")
def get_public_tenders(
    q: str | None = Query(None, max_length=120),
    sector: str | None = Query(None, max_length=80),
    region: str | None = Query(None, max_length=80),
    offer_type: Literal["appel_offres", "consultation", "bon_de_commande"] | None = None,
    date_to: date | None = None,
    sort: Literal["relevance", "recent", "deadline"] = "relevance",
    limit: int = Query(12, ge=1, le=24),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    rows = db.public_tenders_list(
        q=q.strip() if q else None,
        sector=sector.strip() if sector else None,
        region=region.strip() if region else None,
        offer_type=offer_type, date_to=date_to, sort=sort, limit=limit + 1, offset=offset,
    )
    items = []
    for row in rows[:limit]:
        try:
            source = urlsplit(row.get("source_url") or "")
            safe_source = (
                source.scheme == "https"
                and source.hostname in {"marchespublics.gov.ma", "www.marchespublics.gov.ma",
                                        "aomaroc.com", "www.aomaroc.com"}
                and not source.username and not source.password
            )
        except ValueError:
            safe_source = False
        items.append({
            **{key: row.get(key) for key in (
                "reference", "objet", "organisme", "secteur", "region", "offer_type",
                "date_remise", "heure_remise",
            )},
            "source_url": row.get("source_url") if safe_source else None,
        })
    return {"items": items, "has_more": len(rows) > limit, "offset": offset, "limit": limit}


@app.get("/tenders")
def get_tenders(
    sector: str | None = None,
    region: str | None = None,
    statut: str | None = None,
    offer_type: str | None = None,
    min_amount: float | None = None,
    q: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    min_score: int | None = Query(None, ge=0, le=100),
    max_score: int | None = Query(None, ge=0, le=100),
    company_id: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _payload: dict[str, Any] = Depends(_check),
) -> dict[str, Any]:
    if _payload.get("role") != "admin":
        company = require_entreprise(_payload)
        scope = str(company.get("company_id") or company["id"])
        if company_id is not None and company_id != scope:
            raise HTTPException(403, "Accès refusé à cette entreprise")
        company_id = scope
    if min_score is not None and max_score is not None and min_score > max_score:
        raise HTTPException(422, "Le score minimal dépasse le score maximal")
    filtres = dict(sector=sector, region=region, statut=statut,
                   offer_type=offer_type, min_amount=min_amount, q=q,
                   date_from=date_from, date_to=date_to, min_score=min_score,
                   max_score=max_score, company_id=company_id)
    items = db.tenders_list(**filtres, limit=limit, offset=offset)
    total = db.tenders_count(**filtres)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@app.post("/tenders")
def create_tender(body: TenderBody,
                  _user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    if body.offer_type is not None and body.offer_type not in (
        "appel_offres", "consultation", "bon_de_commande"
    ):
        raise HTTPException(400, "offer_type invalide")
    if not body.reference.strip():
        raise HTTPException(400, "reference obligatoire")
    payload = body.model_dump()
    payload["reference"] = body.reference.strip()
    for key in ("date_publication", "date_remise", "date_collecte"):
        payload[key] = _iso_date(payload[key])
    payload["date_collecte"] = payload["date_collecte"] or date.today()
    return db.tenders_create(payload)


@app.get("/tenders/{reference:path}/cps-status")
def get_tender_cps_status(reference: str,
                          _payload: dict[str, Any] = Depends(_check)) -> dict[str, Any]:
    # lecture seule : statut + compteurs, jamais le texte brut
    if not db.tenders_get(reference):
        raise HTTPException(404, "Tender introuvable")
    return db.cps_status(reference)


@app.get("/tenders/{reference:path}")
def get_tender(reference: str, _payload: dict[str, Any] = Depends(_check)) -> dict[str, Any]:
    row = db.tenders_get(reference)
    if not row:
        raise HTTPException(404, "Tender introuvable")
    return row


@app.post("/internal/cps/{document_id}/ready")
async def mark_cps_ready(document_id: int, request: Request) -> dict[str, Any]:
    """Signal Ouchen : un document CPS a été vectorisé -> statut 'ready'."""
    if not config.CRON_SECRET:
        raise HTTPException(503, "CRON_SECRET non configuré")
    provided = request.headers.get("X-Cron-Secret", "") or request.headers.get("X-Service-Secret", "")
    if not hmac.compare_digest(provided, config.CRON_SECRET):
        raise HTTPException(403, "secret service invalide")
    db.tender_document_mark_ready(document_id)
    return {"document_id": document_id, "statut": "ready"}


@app.post("/admin/tenders/{reference:path}/cps-ready")
def mark_tender_cps_ready(reference: str,
                          _user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    doc = db.tender_document_by_reference(reference)
    if not doc:
        raise HTTPException(404, "Aucun document CPS pour ce tender")
    db.tender_document_mark_ready(doc["id"])
    return {"reference": reference, "document_id": doc["id"], "statut": "ready"}


@app.post("/admin/tenders/sync")
def sync_tenders(_user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return db.sync_tenders_to_opportunities()


# -----------------------------------------------------------------------
# Scrape pipeline (scrape -> JSON propre -> DB)
# -----------------------------------------------------------------------

_SCRAPE_STATUS: dict[str, Any] = {"state": "idle", "started_at": None,
                                  "finished_at": None, "error": None,
                                  "result": None}


def _run_scrape_pipeline(db_url: str | None, max_pages: int, out: str) -> None:
    import subprocess, sys
    from pathlib import Path
    here = Path(__file__).resolve().parent / "scripts"
    py = sys.executable
    _SCRAPE_STATUS.update({"state": "running", "started_at": time.time(),
                           "finished_at": None, "error": None, "result": None})
    try:
        r1 = subprocess.run([py, str(here / "scrape_to_json.py"),
                             "--out", out, "--max-pages", str(max_pages)],
                            capture_output=True, text=True)
        if r1.returncode != 0:
            raise RuntimeError(f"scrape step failed: {r1.stderr[-500:]}")
        cmd = [py, str(here / "json_to_db.py"), "--in", out]
        if db_url:
            cmd += ["--db-url", db_url]
        r2 = subprocess.run(cmd, capture_output=True, text=True)
        if r2.returncode != 0:
            raise RuntimeError(f"import step failed: {r2.stderr[-500:]}")
        _SCRAPE_STATUS.update({"state": "done", "finished_at": time.time(),
                               "result": {"scrape_stdout": r1.stdout[-1000:],
                                          "import_stdout": r2.stdout[-1000:]}})
    except Exception as exc:
        _SCRAPE_STATUS.update({"state": "error", "finished_at": time.time(),
                               "error": str(exc)[:500]})


@app.post("/admin/scrape")
def trigger_scrape(
    background_tasks: BackgroundTasks,
    max_pages: int = Query(622, ge=1, le=5000),
    out: str = "offers_clean.json",
    db_url: str | None = None,
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    if _SCRAPE_STATUS.get("state") == "running":
        raise HTTPException(409, "Un scrape est déjà en cours")
    background_tasks.add_task(_run_scrape_pipeline, db_url, max_pages, out)
    return {"status": "started", "max_pages": max_pages, "out": out}


@app.get("/admin/scrape/status")
def scrape_status(_user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    st = dict(_SCRAPE_STATUS)
    for k in ("started_at", "finished_at"):
        if st.get(k) is not None:
            st[k] = datetime.fromtimestamp(st[k]).isoformat()
    return st


@app.get("/digests")
def get_digests(company: dict[str, Any] = Depends(require_entreprise)) -> list[dict[str, Any]]:
    return db.digests_for_company(str(company["id"]))


@app.get("/company/stats")
def company_stats(company: dict[str, Any] = Depends(require_entreprise)) -> dict[str, Any]:
    stats = db.company_stats(str(company["id"]))
    stats["alert_min_score"] = company.get("alert_min_score") or 70
    stats["new_today"] = db.query(
        "SELECT count(*) AS n FROM matches m JOIN opportunities o ON o.id = m.opportunity_id "
        "WHERE m.company_id = %s AND o.first_seen_at > now() - interval '24 hours'",
        (str(company["id"]),))[0]["n"]
    return stats


@app.get("/notifications")
def notifications(company: dict[str, Any] = Depends(require_entreprise)) -> list[dict[str, Any]]:
    return db.notifications_for_company(str(company["id"]))


@app.patch("/matches/{match_id}")
def patch_match(match_id: str, patch: MatchPatch,
                company: dict[str, Any] = Depends(require_entreprise)) -> dict[str, Any]:
    if patch.status is not None and patch.status not in {"new", "study", "prep", "submitted"}:
        raise HTTPException(422, "status invalide (new|study|prep|submitted)")
    row = db.update_match(
        match_id, str(company["id"]),
        saved=patch.saved, status=patch.status, note=patch.note,
    )
    if not row:
        raise HTTPException(404, "Match introuvable pour cette entreprise")
    return row


# -----------------------------------------------------------------------
# Dashboard : administration (admin)
# -----------------------------------------------------------------------

@app.get("/companies")
def list_companies(_user: dict[str, Any] = Depends(require_admin)) -> list[dict[str, Any]]:
    return [_public_company(c) for c in db.list_companies()]


@app.post("/companies")
def create_company(body: CompanyBody,
                   _user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    company = db.upsert_company(
        name=body.name,
        email=body.email,
        phone=body.phone,
        password_hash=_hash_password(body.password) if body.password else None,
        sectors=body.sectors,
        keywords=body.keywords,
        regions=body.regions,
        size=body.size,
    )
    db.set_channel_prefs(str(company["id"]), body.channel_whatsapp, body.channel_email)
    if body.plan != "decouverte":
        db.update_company_admin(str(company["id"]), plan=body.plan)
    return _public_company(db.get_company(str(company["id"])) or company)


@app.patch("/companies/{company_id}")
def patch_company(company_id: str, patch: CompanyAdminPatch,
                  _user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    if patch.plan is not None and patch.plan not in {"decouverte", "pro", "business"}:
        raise HTTPException(422, "plan invalide (decouverte|pro|business)")
    if patch.status is not None and patch.status not in {"active", "suspended"}:
        raise HTTPException(422, "status invalide (active|suspended)")
    row = db.update_company_admin(company_id, plan=patch.plan, status=patch.status)
    if not row:
        raise HTTPException(404, "Entreprise introuvable")
    return _public_company(row)


@app.get("/admin/config")
def get_admin_config(_user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return {
        "portal_enabled": bool(config.PORTAL_ENABLED),
        "llm_enabled": bool(config.LLM_ENABLED),
        "kill_switch": bool(config.KILL_SWITCH),
        "llm_key_present": config.llm_key_present(),
        "email_ready": config.email_ready(),
        "whatsapp_ready": bool(config.WHATSAPP_TOKEN and config.WHATSAPP_PHONE_NUMBER_ID),
    }


@app.patch("/admin/config")
def patch_admin_config(patch: ConfigPatch,
                       _user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Interrupteurs runtime (sans redémarrage, non persistés en base)."""
    if patch.portal_enabled is not None:
        config.PORTAL_ENABLED = patch.portal_enabled
    if patch.llm_enabled is not None:
        config.LLM_ENABLED = patch.llm_enabled
    if patch.kill_switch is not None:
        config.KILL_SWITCH = patch.kill_switch
    return get_admin_config()


@app.get("/observability")
def observability(
    hours: float = 24,
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    return {
        "requests": db.requests_since(hours),
        "logs": db.logs_since(hours),
    }


@app.get("/observability/summary")
def observability_summary(
    hours: float = 24,
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Agrégats pour l'onglet Observabilité : agents, latences, pipeline."""
    requests = db.request_stats(hours)
    agents = db.agent_stats(hours)
    last_run = db.query(
        "SELECT * FROM pipeline_runs ORDER BY started_at DESC LIMIT 1"
    )
    return {
        "window_hours": hours,
        "requests": requests,
        "agents": agents,
        "last_pipeline_run": last_run[0] if last_run else None,
        "counts": db.query(
            """
            SELECT (SELECT count(*) FROM companies) AS companies,
                   (SELECT count(*) FROM companies WHERE status = 'active') AS companies_active,
                   (SELECT count(*) FROM companies WHERE plan IN ('pro','business')) AS companies_paying,
                   (SELECT count(*) FROM opportunities) AS opportunities,
                   (SELECT count(*) FROM matches) AS matches,
                   (SELECT count(*) FROM digests) AS digests,
                   (SELECT count(*) FROM waitlist) AS waitlist
            """
        )[0],
    }


# -----------------------------------------------------------------------
# Sources multiples (console admin : registre piloté à chaud)
# -----------------------------------------------------------------------

@app.get("/admin/sources")
def admin_sources_list(_user: dict[str, Any] = Depends(require_admin)) -> list[dict[str, Any]]:
    return db.sources_list()


@app.post("/admin/sources")
def admin_add_source(body: SourceBody,
                     _user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    if body.kind not in {"portal_html", "rss", "api_json"}:
        raise HTTPException(422, "kind invalide (portal_html | rss | api_json)")
    if body.adapter not in {"marchespublics", "generic_rss"}:
        raise HTTPException(422, "adaptateur inconnu (marchespublics | generic_rss)")
    if not body.base_url.startswith(("http://", "https://")):
        raise HTTPException(422, "base_url doit commencer par http(s)://")
    return db.sources_upsert(**body.model_dump())


@app.patch("/admin/sources/{source_id}")
def admin_patch_source(source_id: str, patch: SourcePatch,
                       _user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    current = db.sources_list()
    row = next((s for s in current if str(s["id"]) == source_id), None)
    if not row:
        raise HTTPException(404, "Source introuvable")
    data = {k: getattr(patch, k) for k in ("name", "base_url", "kind", "adapter",
                                           "cadence_hours", "enabled")
            if getattr(patch, k, None) is not None}
    if data.get("kind") and data["kind"] not in {"portal_html", "rss", "api_json"}:
        raise HTTPException(422, "kind invalide")
    if data.get("adapter") and data["adapter"] not in {"marchespublics", "generic_rss"}:
        raise HTTPException(422, "adaptateur inconnu")
    if "enabled" in data:
        db.sources_set_enabled(source_id, bool(data.pop("enabled")))
    if data:
        merged = {**{k: row.get(k) for k in ("name", "base_url", "kind", "adapter",
                                             "cadence_hours")}, **data}
        db.sources_upsert(**merged, source_id=source_id)
    updated = [s for s in db.sources_list() if str(s["id"]) == source_id]
    return updated[0] if updated else row


@app.delete("/admin/sources/{source_id}")
def admin_delete_source(source_id: str,
                        _user: dict[str, Any] = Depends(require_admin)) -> dict[str, bool]:
    return {"deleted": db.sources_delete(source_id) > 0}


@app.post("/admin/sources/{source_id}/test")
def admin_test_source(source_id: str,
                      _user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Harvest immédiat d'une seule source : vérifie le scraper à chaud."""
    row = next((s for s in db.sources_list() if str(s["id"]) == source_id), None)
    if not row:
        raise HTTPException(404, "Source introuvable")
    from app.tools.scrapers import get_adapter
    adapter = get_adapter(row.get("adapter", ""))
    if adapter is None:
        raise HTTPException(422, "adaptateur inconnu")
    try:
        items = adapter(dict(row)) or []
        db.sources_update_status(source_id, f"ok items={len(items)} (test)")
        return {"ok": True, "items": len(items),
                "sample": [{"title": i.get("title"), "type": i.get("opportunity_type")}
                           for i in items[:3]]}
    except Exception as exc:
        db.sources_update_status(source_id, f"failed {type(exc).__name__}: {str(exc)[:120]}")
        raise HTTPException(502, f"échec du harvest : {type(exc).__name__}: {str(exc)[:160]}")


@app.get("/monitoring/report")
def monitoring_report(_user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Rapport de santé complet de l'agent de monitoring.

    Les alertes (email/WhatsApp) ne sont envoyées que par la tâche
    planifiée (scripts/monitor.py) — pas par la consultation du rapport.
    """
    report = monitoring.run_checks()
    report["last_alert"] = db.get_state("monitoring_alert")
    return report


@app.get("/observability/requests/{request_id}/logs")
def observability_trace(
    request_id: str,
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Trace détaillée d'une requête : étapes agent par agent."""
    rows = db.query(
        "SELECT id, message_id, sender_phone, route, outcome, error, "
        "started_at, finished_at, latency_ms FROM lg_requests WHERE id = %s",
        (request_id,),
    )
    if not rows:
        raise HTTPException(404, "Requête introuvable")
    return {"request": rows[0], "steps": db.logs_for_request(request_id)}


# -----------------------------------------------------------------------
# Parcours client : waitlist → invitation → onboarding → essai 14 jours
# -----------------------------------------------------------------------

INVITE_DAYS = 7  # durée de validité du lien d'invitation
TRIAL_DAYS = 14


def _invite_email_html(company_name: str, link: str, lang: str) -> tuple[str, str]:
    """Email d'invitation court, dans la langue du client, un seul bouton."""
    if lang == "ar":
        subject = "فعّل حسابك على CapMarchés"
        html = f"""
        <div style="font-family:Arial,sans-serif;direction:rtl;text-align:right;max-width:520px;margin:auto;padding:24px;background:#fffdf9;border:1px solid #dcd6cb;border-radius:12px">
          <h2 style="color:#0f1e2e;margin:0 0 8px">مرحباً {company_name}،</h2>
          <p style="color:#66717b;font-size:14px;line-height:1.6">
            تمت دعوتك للانضمام إلى CapMarchés، منصة ذكاء طلبات العروض العمومية بالمغرب.
            اضغط على الزر لتأكيد ملف شركتك والبدء في تجربتك المجانية (14 يوماً).
          </p>
          <p style="text-align:center;margin:28px 0">
            <a href="{link}" style="background:#1f6b52;color:#fff;padding:12px 28px;border-radius:8px;text-decoration:none;font-weight:bold;font-size:14px">الدخول إلى CapMarchés</a>
          </p>
          <p style="color:#66717b;font-size:12px">هذا الرابط صالح لمدة {INVITE_DAYS} أيام ولمرة واحدة. إذا لم تطلب هذا الدعوة، تجاهل هذه الرسالة.</p>
        </div>"""
    else:
        subject = "Votre accès CapMarchés — activez votre compte"
        html = f"""
        <div style="font-family:Arial,sans-serif;max-width:520px;margin:auto;padding:24px;background:#fffdf9;border:1px solid #dcd6cb;border-radius:12px">
          <h2 style="color:#0f1e2e;margin:0 0 8px">Bonjour {company_name},</h2>
          <p style="color:#66717b;font-size:14px;line-height:1.6">
            Vous êtes invité à rejoindre CapMarchés, l'intelligence des marchés publics
            au Maroc. Cliquez sur le bouton pour confirmer le profil de votre
            entreprise et démarrer votre essai gratuit (14 jours).
          </p>
          <p style="text-align:center;margin:28px 0">
            <a href="{link}" style="background:#1f6b52;color:#fff;padding:12px 28px;border-radius:8px;text-decoration:none;font-weight:bold;font-size:14px">Accéder à CapMarchés</a>
          </p>
          <p style="color:#66717b;font-size:12px">Ce lien est valable {INVITE_DAYS} jours et à usage unique. Si vous n'êtes pas à l'origine de cette demande, ignorez ce message.</p>
        </div>"""
    return subject, html


def _invite_wa_text(company_name: str, link: str, lang: str) -> str:
    """Message WhatsApp d'invitation, dans la langue du client, lien unique."""
    if lang == "ar":
        return (
            f"مرحباً {company_name} 👋\n\n"
            "تمت دعوتك للانضمام إلى CapMarchés، منصة ذكاء طلبات العروض العمومية بالمغرب.\n"
            f"فعّل حسابك من هنا (الرابط صالح {INVITE_DAYS} أيام ولمرة واحدة) :\n{link}"
        )
    return (
        f"Bonjour {company_name} 👋\n\n"
        "Vous êtes invité à rejoindre CapMarchés, l'intelligence des marchés publics au Maroc.\n"
        f"Activez votre compte ici (lien valable {INVITE_DAYS} jours, usage unique) :\n{link}"
    )


def _notify_activation(wid: str, client_email: str, trial_days: int) -> None:
    """Nouvelle opération d'information : quand un client active son compte
    (fin d'onboarding), l'admin émetteur reçoit un email et le propriétaire
    un WhatsApp (numéro d'alerte MON_ALERT_WHATSAPP, même canal que le
    monitoring). Échec d'un canal = silencieux, jamais bloquant."""
    row = db.waitlist_row(wid)
    if not row:
        return
    to_admin = (row.get("invited_by") or "").strip()  # email de l'admin émetteur
    if config.email_ready() and to_admin:
        subject = f"CapMarchés — client activé : {row['company_name']}"
        html = f"""
        <div style="font-family:Arial,sans-serif;max-width:520px;margin:auto;padding:24px;background:#fffdf9;border:1px solid #dcd6cb;border-radius:12px">
          <h2 style="color:#0f1e2e;margin:0 0 8px">Nouveau client activé 🎉</h2>
          <p style="color:#66717b;font-size:14px;line-height:1.6">
            <b>{row['company_name']}</b> vient d'activer son compte CapMarchés ({client_email}).<br>
            Essai gratuit de {trial_days} jours démarré — l'onboarding est terminé.
          </p>
        </div>"""
        emailer.send_email_html(to_admin, subject, html)
    owner_wa = config.MON_ALERT_WHATSAPP
    if owner_wa:
        whatsapp.send_whatsapp(
            owner_wa,
            f"✅ Nouveau client activé sur CapMarchés\n"
            f"Entreprise : {row['company_name']}\nEmail : {client_email}\n"
            f"Essai gratuit démarré ({trial_days} jours).",
        )


def _notify_admin_invite(row: dict[str, Any], client_email: str,
                         email_sent: bool, wa_sent: bool,
                         admin_email: str) -> None:
    """Quand l'admin invite un client, l'admin reçoit la confirmation sur
    ses DEUX canaux : email (MON_ALERT_EMAIL ou ADMIN_USERNAME) et
    WhatsApp (MON_ALERT_WHATSAPP). Échec d'un canal = silencieux."""
    company = row.get("company_name", "?")
    canaux_client = "+".join(
        c for c, ok in (("email", email_sent), ("whatsapp", wa_sent)) if ok
    ) or "aucun (lien à copier manuellement)"

    to_admin = (config.MON_ALERT_EMAIL or admin_email or
                config.ADMIN_USERNAME).strip()
    if config.email_ready() and to_admin:
        subject = f"CapMarchés — invitation envoyée : {company}"
        html = f"""
        <div style="font-family:Arial,sans-serif;max-width:520px;margin:auto;padding:24px;background:#fffdf9;border:1px solid #dcd6cb;border-radius:12px">
          <h2 style="color:#0f1e2e;margin:0 0 8px">Invitation envoyée ✉️</h2>
          <p style="color:#66717b;font-size:14px;line-height:1.6">
            <b>{company}</b> ({client_email}) vient d'être invité.<br>
            Canaux reçus par le client : <b>{canaux_client}</b>.<br>
            Le lien d'invitation expire dans {INVITE_DAYS} jours (usage unique).
          </p>
        </div>"""
        emailer.send_email_html(to_admin, subject, html)

    owner_wa = config.MON_ALERT_WHATSAPP
    if owner_wa:
        whatsapp.send_whatsapp(
            owner_wa,
            f"✉️ Invitation CapMarchés envoyée\n"
            f"Entreprise : {company}\nClient : {client_email}\n"
            f"Canaux : {canaux_client} · expire dans {INVITE_DAYS} jours.",
        )


def _do_invite(wid: str, admin_email: str) -> dict[str, Any]:
    """Logique partagée inviter / renvoyer : email + WhatsApp + statut."""
    row = db.waitlist_row(wid)
    if not row:
        raise HTTPException(404, "Ligne d'attente introuvable")
    email = (row["email"] or "").strip().lower()
    lang = row.get("lang") or "fr"
    phone = (row.get("whatsapp") or "").strip()

    if row["status"] == "active":
        raise HTTPException(409, "Ce client est déjà actif — aucune nouvelle invitation.")
    if _email_bloque(email, wid):
        raise HTTPException(
            409, "Un compte existe déjà pour cet email — invitation impossible (pas de doublon)."
        )

    # 1. Lien d'invitation à usage unique, partagé par les deux canaux.
    token = db.create_invite_token(wid, email, days=INVITE_DAYS, created_by=admin_email)
    link = f"{config.APP_URL}/onboarding?token={token}"

    # 2. Email d'invitation dans la langue du client.
    subject, html = _invite_email_html(row["company_name"], link, lang)
    email_sent, email_detail = emailer.send_email_html(email, subject, html)

    # 3. WhatsApp : même lien à usage unique, si un numéro est connu.
    wa_sent, wa_detail = False, "whatsapp_no_phone"
    if phone:
        wa_sent, wa_detail = whatsapp.send_whatsapp(
            phone, _invite_wa_text(row["company_name"], link, lang)
        )

    # 4. Profil entreprise pré-rempli (aucun canal envoyé ⇒ statut inchangé).
    if email_sent or wa_sent:
        # Le téléphone n'est pas posé ici : `companies.phone` est unique et
        # un même numéro peut servir à plusieurs fiches waitlist. Il sera
        # renseigné à l'onboarding, quand le profil est réellement confirmé.
        company = db.upsert_company(
            name=row["company_name"], email=email, phone=None,
            sectors=[row["sector"]] if row.get("sector") else [],
            keywords=[], regions=[],
            size=row.get("company_size") or "pme",
        )
        db.execute(
            "UPDATE companies SET lang = %s, owner_email = %s, waitlist_id = %s, "
            "plan = 'trial' WHERE id = %s",
            (lang, email, wid, str(company["id"])),
        )
        db.waitlist_update(
            wid, status="invited", invited_at=db.utcnow(), invited_by=admin_email
        )
        canaux = "+".join(c for c, ok in (("email", email_sent), ("whatsapp", wa_sent)) if ok)
        db.audit(admin_email, "invite", wid, f"invitation via {canaux} → {email}")
        _notify_admin_invite(row, email, email_sent, wa_sent, admin_email)

    return {
        "row": db.waitlist_row(wid),
        "email_sent": email_sent,
        "email_detail": email_detail,
        "wa_sent": wa_sent,
        "wa_detail": wa_detail,
        # lien visible seulement si AUCUN canal n'a fonctionné (copie manuelle)
        "link": link if not (email_sent or wa_sent) else None,
    }


@app.get("/admin/waitlist")
def admin_waitlist(
    status: str = "",
    q: str = "",
    sector: str = "",
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    rows = db.waitlist_list(
        status=status or None, q=q or None, sector=sector or None
    )
    return {"counts": db.waitlist_counts(), "rows": rows,
            "sectors": db.waitlist_sectors()}


@app.post("/admin/waitlist/{wid}/invite")
def admin_waitlist_invite(
    wid: str, _user: dict[str, Any] = Depends(require_admin)
) -> dict[str, Any]:
    return _do_invite(wid, _user.get("sub", "admin"))


@app.post("/admin/waitlist/{wid}/resend")
def admin_waitlist_resend(
    wid: str, _user: dict[str, Any] = Depends(require_admin)
) -> dict[str, Any]:
    """Renvoi : nouveau lien à usage unique (l'ancien reste valable jusqu'à
    expiration, celui-ci remplace l'invitation en cours)."""
    return _do_invite(wid, _user.get("sub", "admin"))


@app.get("/admin/waitlist/{wid}/link")
def admin_waitlist_link(
    wid: str, _user: dict[str, Any] = Depends(require_admin)
) -> dict[str, Any]:
    """Lien de connexion à usage unique, jamais envoyé — pour WhatsApp."""
    row = db.waitlist_row(wid)
    if not row:
        raise HTTPException(404, "Ligne introuvable")
    if _email_bloque((row["email"] or "").strip().lower(), wid):
        raise HTTPException(409, "Un compte existe déjà pour cet email.")
    token = db.create_invite_token(wid, row["email"], days=INVITE_DAYS,
                                   created_by=_user.get("sub", "admin"))
    db.audit(_user.get("sub", "admin"), "copy_link", wid, "lien généré (WhatsApp)")
    return {"link": f"{config.APP_URL}/onboarding?token={token}"}


@app.post("/admin/waitlist/{wid}/reject")
def admin_waitlist_reject(
    wid: str, _user: dict[str, Any] = Depends(require_admin)
) -> dict[str, Any]:
    row = db.waitlist_update(wid, status="rejected")
    if not row:
        raise HTTPException(404, "Ligne introuvable")
    db.audit(_user.get("sub", "admin"), "reject", wid)
    return row


@app.post("/admin/waitlist/{wid}/restore")
def admin_waitlist_restore(
    wid: str, _user: dict[str, Any] = Depends(require_admin)
) -> dict[str, Any]:
    row = db.waitlist_update(wid, status="pending")
    if not row:
        raise HTTPException(404, "Ligne introuvable")
    db.audit(_user.get("sub", "admin"), "restore", wid)
    return row


@app.patch("/admin/waitlist/{wid}/note")
def admin_waitlist_note(
    wid: str, body: WaitlistNoteBody,
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    row = db.waitlist_update(wid, admin_note=body.admin_note)
    if not row:
        raise HTTPException(404, "Ligne introuvable")
    db.audit(_user.get("sub", "admin"), "note", wid, body.admin_note[:200])
    return row


@app.get("/onboarding/{token}")
def onboarding_prefill(token: str) -> dict[str, Any]:
    """Données pré-remplies pour le lien d'invitation (public, sans secret)."""
    inv = db.consume_invite_token(token)
    if not inv:
        raise HTTPException(410, "Ce lien d'invitation est expiré ou déjà utilisé.")
    row = db.waitlist_row(str(inv["waitlist_id"]))
    if not row:
        raise HTTPException(404, "Inscription introuvable")
    return {
        "email": row["email"],
        "lang": row.get("lang") or "fr",
        "prefill": {
            "company_name": row["company_name"],
            "sector": row.get("sector") or "",
            "cities": [],
            "keywords": [],
            "size": row.get("company_size") or "pme",
            "whatsapp": row.get("whatsapp") or "",
        },
    }


@app.post("/onboarding/{token}")
def onboarding_confirm(token: str, body: OnboardingBody,
                       background_tasks: BackgroundTasks) -> dict[str, Any]:
    """Le client définit son mot de passe et confirme son profil.
    L'essai de 14 jours démarre à cet instant précis."""
    inv = db.consume_invite_token(token)
    if not inv:
        raise HTTPException(410, "Ce lien d'invitation est expiré ou déjà utilisé.")
    email = (inv["email"] or "").strip().lower()
    if len(body.password) < 8:
        raise HTTPException(422, "Le mot de passe doit contenir au moins 8 caractères.")
    if _email_bloque(email, str(inv["waitlist_id"])):
        raise HTTPException(409, "Un compte existe déjà pour cet email.")
    if len(body.keywords) > 15:
        raise HTTPException(422, "15 mots-clés maximum.")
    pieces = [_decode_company_pdf(document) for document in body.company_documents]
    if pieces and not db.query("SELECT to_regclass('public.company_documents') AS table_name")[0]["table_name"]:
        raise HTTPException(503, "Le dépôt de pièces est temporairement indisponible.")
    lang = "ar" if body.lang == "ar" else "fr"

    wid = str(inv["waitlist_id"])
    # Le formulaire affiche des libellés FR ; la base métier utilise des codes
    # stables (it / casa-settat) pour rester alignée avec `entreprises`.
    secteur = "it" if body.sector.strip().lower() in ("informatique", "it") else body.sector
    regions = ["casa-settat" if c.strip().lower() == "casablanca" else c
               for c in body.cities]
    # Compte client (mot de passe choisi par le client, jamais généré ni envoyé).
    # Un compte admin préexistant (cas du demo) est réutilisé sans changer son
    # rôle : on ne écrase ni ses droits ni son mot de passe.
    utilisateur = db.get_user_by_email(email)
    if utilisateur is None:
        db.create_user(email, _hash_new_password(body.password), role="entreprise")
    else:
        db.audit(email, "onboarding_existing_user", wid,
                 f"compte {utilisateur.get('role')} conservé, mot de passe inchangé")
    company = db.upsert_company(
        name=body.company_name, email=email, phone=body.whatsapp or None,
        sectors=[secteur] if secteur else [],
        keywords=body.keywords, regions=regions,
        size=body.size or "pme",
    )
    db.activate_trial_company(str(company["id"]), waitlist_id=wid,
                              owner_email=email, lang=lang, trial_days=TRIAL_DAYS)
    # Canaux de livraison : email toujours actif, WhatsApp si numéro fourni.
    db.set_channel_prefs(str(company["id"]), bool(body.whatsapp), True)
    # Profil étendu optionnel (budget, certifications, qualification…)
    ext = {k: getattr(body, k) for k in db.PROFILE_EXT_FIELDS
           if getattr(body, k, None) not in (None, [])}
    if ext:
        db.update_company_profile_ext(str(company["id"]), ext)
    for digest, filename, pdf in pieces:
        db.execute(
            """INSERT INTO public.company_documents (company_id, sha256, filename, pdf)
               VALUES (%s, %s, %s, %s) ON CONFLICT (company_id, sha256) DO NOTHING""",
            (str(company["id"]), digest, filename, pdf),
        )
    db.waitlist_update(wid, status="active", activated_at=db.utcnow())
    db.mark_token_used(token)
    db.audit(email, "activate", wid,
             f"essai démarré ({TRIAL_DAYS} jours), entreprise {company['id']}")
    # Nouvelle opération : informer l'admin de l'activation du client.

    # Rattrapage immédiat : l'entreprise inscrite à 11h ne doit pas attendre
    # 8h le lendemain. On score TOUTES les offres ouvertes déjà collectées,
    # localement (aucun appel plateforme, dont la fenêtre n'est pas fermée).
    cle_scoring = _activer_matching(company, body)
    mark_init(cle_scoring, "running")
    background_tasks.add_task(_initial_analysis, cle_scoring)
    background_tasks.add_task(_notify_activation, wid, email, TRIAL_DAYS)

    exp = time.time() + config.TOKEN_TTL_HOURS * 3600
    return {
        "token": _sign({"role": "entreprise", "sub": email,
                        "company_id": str(company["id"]), "exp": exp}),
        "role": "entreprise",
        "company_id": str(company["id"]),
        "scoring_company_id": cle_scoring,
    }


def _initial_analysis(company_id: str) -> None:
    try:
        rapport = calculer_maintenant(company_id, avec_distribution=False)
        if rapport.get("statut") in ("ok", "aucune_offre"):
            mark_init(company_id, "ready")
        else:
            mark_init(company_id, "error", rapport.get("erreur"))
    except Exception as exc:
        mark_init(company_id, "error", type(exc).__name__)


@app.post("/companies/{company_id}/score-now")
def score_now(company_id: str,
              _user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Rattrapage manuel : scores/verdicts/digest immédiats, sans plateforme.

    Pratique lorsqu'une entreprise s'inscrit après la collecte du matin : le
    RÉGISSEUR n'a pas besoin de ré Scanner le portail ni d'attendre 8h.
    """
    rapport = calculer_maintenant(company_id, date.today().isoformat(), True)
    if rapport.get("statut") == "echec":
        raise HTTPException(500, rapport.get("erreur") or "score immédiat en échec")
    return rapport


@app.get("/stats")
def stats(_user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    counts = db.query(
        """
        SELECT (SELECT count(*) FROM companies) AS companies,
               (SELECT count(*) FROM opportunities) AS opportunities,
               (SELECT count(*) FROM matches) AS matches,
               (SELECT count(*) FROM digests) AS digests
        """
    )[0]
    recent = db.query(
        """
        SELECT count(*) AS total,
               count(*) FILTER (WHERE outcome = 'error') AS errors
        FROM lg_requests WHERE started_at > now() - INTERVAL '24 hours'
        """
    )[0]
    last_run = db.query(
        "SELECT * FROM pipeline_runs ORDER BY started_at DESC LIMIT 1"
    )
    return {"counts": counts, "last_24h": recent, "last_run": last_run[0] if last_run else None}
