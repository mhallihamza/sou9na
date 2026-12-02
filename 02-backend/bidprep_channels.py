"""Closed supplier delivery adapter. No caller-selectable tool or template."""
import asyncio
import hmac
from html import escape
import json
import os
from time import time
from urllib.parse import urlsplit


def available():
    return os.getenv("SOU9NA_BIDPREP_RFQ_EMAIL") == "1" and _configured()


def _configured():
    return bool(os.getenv("MCP_CANAUX_URL") and os.getenv("MCP_AUTH_TOKEN")
                and len(os.getenv("SOU9NA_BIDPREP_CHANNEL_KEY","")) >= 32)


def alert_link(channel):
    from app.config import APP_URL

    url = urlsplit(APP_URL or "")
    if (_configured() and os.getenv("SOU9NA_BIDPREP_ALERTS_" + channel.upper()) == "1"
            and url.scheme == "https" and url.hostname and not url.username
            and url.hostname not in {"localhost","127.0.0.1","::1"}):
        return APP_URL.rstrip("/") + "/preparation?view=alerts"
    return None


def _send(tool, template, destination, variables, reference):
    from regisseur.client_mcp import ClientMCPRegisseur

    client = ClientMCPRegisseur()
    client.mcp_url = os.environ["MCP_CANAUX_URL"].rstrip("/")
    client.mcp_token = os.environ["MCP_AUTH_TOKEN"]
    timestamp=int(time())
    payload=json.dumps([tool,template,destination,variables,reference,timestamp],sort_keys=True,ensure_ascii=False,separators=(",",":"))
    proof=hmac.digest(os.environ["SOU9NA_BIDPREP_CHANNEL_KEY"].encode(),payload.encode(),"sha256").hex()
    result = asyncio.run(asyncio.wait_for(client._appel_distant(tool, {
        "appelant": "PREPARATION", "destinataire": destination, "nom_gabarit": template,
        "variables": variables, "ref":reference, "authorization_proof":f"{timestamp}.{proof}",
    }), timeout=20))
    if not result.get("succes"):
        return None
    detail = result.get("resultat")
    return str(detail.get("messageId") or detail.get("id") or reference)[:180] if isinstance(detail, dict) else reference


def _html(subject, text, language):
    direction = "rtl" if language == "ar" else "ltr"
    return f'<div dir="{direction}"><h1>{escape(subject)}</h1><p>' + "<br/>".join(escape(line) for line in text.splitlines()) + "</p></div>"


def send_rfq_email(*, email, language, text, reference):
    subject = "طلب عرض أسعار" if language == "ar" else "Demande de prix"
    return _send("envoyer_email","preparation_demande_prix_"+language,email,
                 {"sujet":subject,"corps_html":_html(subject,text,language)},reference)


def send_alert(channel, destination, language, count, link, reference):
    if channel == "whatsapp":
        return _send("envoyer_whatsapp","preparation_alertes_wa_"+language,destination,
                     {"nb_alertes":str(count),"lien_dashboard":link},reference)
    subject = "تذكيرات التحضير" if language == "ar" else "Rappels de préparation"
    text = f"{count} · {link}"
    return _send("envoyer_email","preparation_alertes_email_"+language,destination,
                 {"sujet":subject,"corps_html":_html(subject,text,language)},reference)
