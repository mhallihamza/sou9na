"""Pont FastAPI -> RÉGISSEUR.

FastAPI est le point d'entrée : il ne fait que mettre un job en file.
Le vrai travail appartient au RÉGISSEUR (A2A), puis à ses agents
INSPECTEUR / COMPAGNON / JUGE. Aucun pipeline local n'est lancé ici.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import psycopg

# Charger .env avant d'importer les modules DB. Le token A2A et les URLs
# d'agents vivent dans le .env du RÉGISSEUR : on charge les deux fichiers.
_ROOT = Path(__file__).resolve().parents[1]
for _env_path in (_ROOT / "02-backend" / ".env",
                  _ROOT / "04-langgraph" / "regisseur" / ".env"):
    if not _env_path.is_file():
        continue
    for _line in _env_path.read_text(encoding="utf-8-sig").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _key, _value = _line.split("=", 1)
            os.environ.setdefault(_key.strip(), _value.strip())

from daily_jobs import claim, finish, mark_init  # noqa: E402
from app import db  # noqa: E402
import db_cps  # noqa: E402

ROOT = _ROOT


def _resolve_mode(job: dict) -> str:
    """auto = premier remplissage (full) si la base est encore pauvre."""
    mode = (job.get("mode") or "auto").strip()
    if mode != "auto":
        return mode
    try:
        count = db_cps.query("SELECT count(*) AS n FROM public.tenders")[0]["n"]
    except Exception:
        count = 0
    return "full" if count < 1000 else "incremental"


def _mode_regisseur(mode: str) -> tuple[str, str]:
    """(mode de gate, consigne de collecte pour INSPECTEUR)."""
    if mode == "full":
        return "backfill", "full"
    if mode == "none":
        return "cron", "none"
    return "cron", "incremental"


def _appeler_regisseur(job: dict, request_id: str) -> dict:
    mode_gate, collecte_defaut = _mode_regisseur(_resolve_mode(job))
    manual = bool(job["batch_id"])
    collecte = (job.get("collecte") or "auto").strip()
    if collecte == "auto":
        collecte = collecte_defaut
    date = job["run_date"].isoformat()
    company = job["company_id"]
    url = os.getenv("A2A_REGISSEUR_URL", "http://127.0.0.1:8100").rstrip("/")
    token = os.getenv("A2A_TOKEN", "")
    timeout = float(os.getenv("A2A_REGISSEUR_TIMEOUT", "3600"))

    charge = {
        "jsonrpc": "2.0",
        "id": str(uuid.uuid4()),
        "method": "message/send",
        "params": {"message": {"role": "user", "parts": [{
            "kind": "data",
            "data": {
                "mode": mode_gate,
                "date": date,
                "company_id": company,
                "request_id": request_id,
                "run_id": f"run-{date}-{mode_gate}-{uuid.uuid4().hex[:6]}",
                "source": "admin" if manual else "cron",
                "sans_rapport": manual,
                "collecte": collecte,
            },
        }]}},
    }
    en_tete = {"Content-Type": "application/json", "X-Correlation-ID": request_id}
    if token:
        en_tete["X-Internal-Token"] = token

    requete = urllib.request.Request(
        url + "/", data=json.dumps(charge).encode("utf-8"),
        headers=en_tete, method="POST")
    with urllib.request.urlopen(requete, timeout=timeout) as reponse:
        corps = json.loads(reponse.read().decode("utf-8"))
    if "error" in corps:
        raise RuntimeError(f"RÉGISSEUR : {corps['error']}")

    try:
        rapport = corps["result"]["artifacts"][0]["parts"][0]["data"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"réponse A2A illisible : {str(corps)[:300]}") from exc
    return rapport


def run_job(job: dict) -> None:
    logging.info("Daily workflow %s — %s — délégation au RÉGISSEUR",
                 job.get("run_date"), job.get("company_id"))
    exc: Exception | None = None
    rapport: dict = {}
    started = time.monotonic()
    request_id = None
    try:
        request_id = str(db.start_request(
            job["batch_id"] or f"cron-{job['run_date']}", "system"
        ))
        db.execute("UPDATE lg_requests SET route = %s WHERE id = %s",
                   ("pipeline_manual" if job["batch_id"] else "pipeline", request_id))
    except Exception:
        logging.exception("Impossible d'ouvrir la trace du run")
    try:
        rapport = _appeler_regisseur(job, request_id or str(uuid.uuid4()))
        if rapport.get("statut") != "cloture" or rapport.get("erreurs"):
            raise RuntimeError(f"Run {rapport.get('statut')} : {rapport.get('erreurs')}")
        logging.info("RÉGISSEUR terminé : %s", json.dumps(rapport.get("rapport", {}),
                                                          ensure_ascii=False)[:1500])
        exit_code = 0
    except (urllib.error.URLError, OSError, RuntimeError, ValueError, TimeoutError) as erreur:
        exc = erreur
        logging.exception("Workflow RÉGISSEUR en échec : %s", erreur)
        exit_code = 1

    try:
        if not job["batch_id"]:
            mark_init(job["company_id"], "ready" if exit_code == 0 else "error",
                      None if exit_code == 0 else str(exc))
    except Exception:                                # noqa: BLE001
        logging.exception("Impossible de mettre à jour init_status")

    try:
        if request_id:
            usage = {"in": 0, "out": 0}
            for mesure in rapport.get("mesures", []):
                tokens = mesure.get("usage") or {}
                for key in usage:
                    usage[key] += int(tokens.get(key) or 0)
                detail = f"{mesure['status']}: {mesure['etape']}"
                if tokens:
                    detail += f" · {tokens.get('in', 0)} in / {tokens.get('out', 0)} out"
                db.log_agent(request_id, mesure["agent"], mesure["duration_s"], detail)
            db.log_agent(request_id, "regisseur", time.monotonic() - started,
                         "ok: run terminé" if not exc else f"error: {str(exc)[:260]}")
            db.finalize_request(
                request_id, route="pipeline_manual" if job["batch_id"] else "pipeline",
                outcome="ok" if not exc else "error",
                error=str(exc)[:300] if exc else None, llm_usage=usage,
            )
    except Exception:                                # noqa: BLE001
        logging.exception("Impossible d'écrire la trace du run")

    while True:
        try:
            finish(job, exit_code)
            return
        except psycopg.OperationalError:
            logging.exception("Unable to record workflow outcome, retrying")
            time.sleep(5)


def main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    next_preparation_check = 0.0
    while True:
        if time.monotonic() >= next_preparation_check:
            next_preparation_check = time.monotonic() + 60
            try:
                from bidprep_alerts import tick
                tick()
            except Exception:
                logging.error("Preparation reminders unavailable")
        try:
            job = claim()
        except psycopg.OperationalError:
            logging.exception("Unable to query daily jobs")
            job = None
        if job:
            run_job(job)
        else:
            time.sleep(5)


if __name__ == "__main__":
    main()
