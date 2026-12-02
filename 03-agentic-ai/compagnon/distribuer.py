# =====================================================================
# COMPAGNON — distribution du digest via MCP canaux (local, déterministe).
# Lit digests 'compose' + opt-in, appelle envoyer_whatsapp / envoyer_email,
# met à jour digests.statut_envoi et messages.
# =====================================================================
from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row
from digest_presentation import render_digest, whatsapp_variables

_ROOT = Path(__file__).resolve().parents[2]
_ENV = _ROOT / "02-backend" / ".env"
_MCP_URL = os.environ.get("CANAUX_MCP_URL", "http://127.0.0.1:8204/mcp")
_MCP_API_KEY = os.environ.get("CANAUX_MCP_API_KEY", "sou9na-mcp-2026")


def _load_env() -> None:
    if not _ENV.exists():
        return
    for line in _ENV.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


_load_env()


def _conn():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


class McpSession:
    def __init__(self, url: str):
        self.url = url
        self.headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                    "X-API-Key": _MCP_API_KEY}
        self.sid = None

    def init(self) -> None:
        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                           "clientInfo": {"name": "compagnon-distrib", "version": "1.0"}}}
        req = urllib.request.Request(self.url, data=json.dumps(init).encode(), headers=self.headers, method="POST")
        with urllib.request.urlopen(req, timeout=20) as r:
            self.sid = r.headers.get("mcp-session-id")
            r.read()
        notif = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        req = urllib.request.Request(self.url, data=json.dumps(notif).encode(),
                                    headers={**self.headers, "mcp-session-id": self.sid}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                r.read()
        except Exception:
            pass

    def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": tool, "arguments": args}}
        req = urllib.request.Request(self.url, data=json.dumps(call).encode(),
                                    headers={**self.headers, "mcp-session-id": self.sid}, method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode()
        # parse SSE-ish response
        for line in raw.splitlines():
            if line.startswith("data:"):
                obj = json.loads(line[5:].strip())
                content = obj.get("result", {}).get("content", [])
                if content:
                    return json.loads(content[0].get("text", "{}"))
        return {"succes": False, "erreur": "pas de réponse MCP"}


def distribuer(date_cible: str, company: str | None = None) -> dict[str, Any]:
    session = McpSession(_MCP_URL)
    session.init()

    with _conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM digests WHERE jour = %s AND statut_envoi = 'compose'"
            + (" AND company_id = %s" if company else ""),
            (date_cible, company) if company else (date_cible,),
        )
        digests = cur.fetchall()

    envois_wa = envois_email = echecs = hitl = 0
    for dg in digests:
        company_id = dg["company_id"]
        with _conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT * FROM company_matching_profiles WHERE company_id = %s", (company_id,))
            ent = cur.fetchone()
        if not ent or ent.get("statut") == "suspendu":
            continue

        optin = ent.get("canaux_optin") or {}
        contenu_fr = dg.get("contenu_fr") or {}
        if isinstance(contenu_fr, str):
            contenu_fr = json.loads(contenu_fr)
        variables = render_digest(ent.get('nom') or company_id, date_cible, contenu_fr)
        dashboard = urlsplit(variables["lien_dashboard"])
        whatsapp_enabled = os.getenv("SOU9NA_DAILY_WHATSAPP", "").lower() in {"1", "true"}
        send_whatsapp = whatsapp_enabled and optin.get("whatsapp") and ent.get("whatsapp")
        send_email = optin.get("email") and ent.get("email")
        if (send_whatsapp or send_email) and (
            dashboard.scheme != "https" or dashboard.hostname in {"localhost", "127.0.0.1", "::1"}
        ):
            raise RuntimeError("SOU9NA_DASHBOARD_URL doit être une adresse HTTPS accessible aux clients")

        # HITL count from verdicts
        with _conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT count(*) AS n FROM verdicts WHERE company_id = %s AND verdict = 'A_ETUDIER'", (company_id,))
            hitl += cur.fetchone()["n"]

        statut_final = "envoye"
        if send_whatsapp:
            ref = f"{company_id}|{date_cible}|whatsapp"
            try:
                res = session.call("envoyer_whatsapp", {
                    "appelant": "COMPAGNON",
                    "destinataire": ent["whatsapp"],
                    "nom_gabarit": "digest_decisions",
                    "variables": whatsapp_variables(variables["nom_client"], date_cible, contenu_fr),
                    "ref": ref,
                })
                if res.get("succes"):
                    envois_wa += 1
                else:
                    echecs += 1
                    statut_final = "echec"
                _log_message(company_id, "whatsapp", res.get("succes", False))
            except Exception as e:
                echecs += 1
                statut_final = "echec"
                _log_message(company_id, "whatsapp", False, str(e))
        # Email
        if send_email:
            ref = f"{company_id}|{date_cible}|email"
            try:
                res = session.call("envoyer_email", {
                    "appelant": "COMPAGNON",
                    "destinataire": ent["email"],
                    "nom_gabarit": "digest",
                    "variables": variables,
                    "ref": ref,
                })
                if res.get("succes"):
                    envois_email += 1
                else:
                    echecs += 1
                    statut_final = "echec"
                _log_message(company_id, "email", res.get("succes", False))
            except Exception as e:
                echecs += 1
                statut_final = "echec"
                _log_message(company_id, "email", False, str(e))

        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE digests SET statut_envoi = %s, envoye_le = CASE WHEN %s = 'envoye' THEN now() ELSE envoye_le END "
                "WHERE company_id = %s AND jour = %s",
                (statut_final, statut_final, company_id, date_cible),
            )
            conn.commit()

    return {
        "date": date_cible,
        "envois_whatsapp": envois_wa,
        "envois_email": envois_email,
        "echecs": echecs,
        "hitl_declenches": hitl,
    }


def _log_message(company_id: str, canal: str, succes: bool, erreur: str = "") -> None:
    statut = "envoye" if succes else "echec"
    with _conn() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO messages (company_id, canal, type, template, direction, langue, statut_envoi, cree_le) "
            "VALUES (%s, %s, 'gabarit', 'digest', 'sortant', 'fr', %s, now())",
            (company_id, canal, statut),
        )
        conn.commit()


if __name__ == "__main__":
    d = sys.argv[1] if len(sys.argv) > 1 else date.today().isoformat()
    print(json.dumps(distribuer(d), indent=2, ensure_ascii=False))
