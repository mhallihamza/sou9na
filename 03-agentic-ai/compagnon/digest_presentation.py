"""Render the daily decision brief shared by email and dry-run previews."""
from datetime import date
from html import escape
from urllib.parse import quote, urlsplit, urlunsplit

from currency import format_mad

_LABELS = {"GO": "À préparer", "A_ETUDIER": "À étudier", "NO_GO": "À écarter"}
_COLORS = {"GO": "#19604a", "A_ETUDIER": "#885300", "NO_GO": "#a12f28"}


def _money(value) -> str:
    if value is None:
        return "À confirmer"
    return format_mad(value)


def _deadline(item: dict) -> str:
    if not item.get("remise"):
        return "À confirmer"
    deadline = date.fromisoformat(item["remise"]).strftime("%d/%m/%Y")
    return f"{deadline} à {item['heure_remise']}" if item.get("heure_remise") else deadline


def _links(item: dict, dashboard: str) -> tuple[str, str]:
    parsed = urlsplit(dashboard)
    detail = urlunsplit((parsed.scheme, parsed.netloc, "/offres", "reference=" + quote(str(item["reference"]), safe=""), ""))
    source = item.get("source_url") or ""
    try:
        upstream = urlsplit(source)
    except ValueError:
        return detail, ""
    return detail, source if upstream.scheme in {"http", "https"} and upstream.hostname else ""


def render_digest(company: str, day: str, content: dict) -> dict[str, str]:
    dashboard = content["lien_dashboard"]
    parsed = urlsplit(dashboard)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("URL du tableau de bord invalide")
    items = content.get("top_matchs", [])
    cards = []
    for item in items:
        ref = str(item.get("reference_officielle") or item["reference"])
        label = _LABELS.get(item.get("verdict"), "À étudier")
        color = _COLORS.get(item.get("verdict"), _COLORS["A_ETUDIER"])
        scope = f" · Lot {item['lot_number']}" if item.get("lot_number") else ""
        detail, upstream = _links(item, dashboard)
        buyer = " · ".join(str(item[key]) for key in ("organisme", "region") if item.get(key))
        risks = [str(r) for r in item.get("risques", []) if r][:2]
        citation = item.get("citation") or {}
        source = " · ".join(str(citation[k]) for k in ("reference", "article", "pages") if citation.get(k))
        note = item.get("decision_reason") or citation.get("constat") or ""
        points = "".join(f"<li>{escape(r)}</li>" for r in risks)
        risks_html = f'<ul style="padding-left:20px">{points}</ul>' if points else ""
        facts = [
            ("Clôture", _deadline(item)),
            ("Estimation", _money(item.get("estimate_mad"))),
            ("Caution provisoire", "Non exigée" if item.get("guarantee_mad") == 0 else _money(item.get("guarantee_mad"))),
            ("Exécution", item.get("execution") or "À confirmer"),
        ]
        facts_html = "".join(f'<tr><th scope="row" align="left" style="padding:5px 12px 5px 0;color:#52635b">{label}</th>'
                             f'<td style="padding:5px 0">{escape(value)}</td></tr>' for label, value in facts)
        cards.append(f"""
          <table role="presentation" width="100%" style="background:#fff;border:1px solid #d6e4dc;border-radius:12px;margin:0 0 14px">
            <tr><td style="padding:20px">
              <p style="margin:0;color:{color};font-size:13px"><strong>{escape(label + scope)}</strong> · {escape(ref)}</p>
              <h2 style="font-size:18px;margin:8px 0">{escape(str(item["objet"]))}</h2>
              {f'<p style="margin:0 0 10px;color:#52635b;font-size:13px">{escape(buyer)}</p>' if buyer else ''}
              <table width="100%" style="font-size:13px">{facts_html}</table>
              {f'<p>{escape(str(note))}</p>' if note else ''}
              {risks_html}
              {f'<p style="color:#52635b;font-size:12px">{escape(source)}</p>' if source else ''}
              <p style="margin:14px 0 0"><a href="{escape(detail)}" style="color:#17654b;font-weight:bold">Ouvrir le dossier CapMarchés →</a></p>
              {f'<p style="margin:8px 0 0"><a href="{escape(upstream)}" style="color:#17654b">Voir l’annonce sur le portail source ↗</a></p>' if upstream else ''}
            </td></tr>
          </table>""")
    counts = content.get("verdicts", {})
    summary = " · ".join(f"{counts.get(key, 0)} {label}" for key, label in
                         (("go", "à préparer"), ("a_etudier", "à étudier"), ("no_go", "à écarter")))
    display_day = date.fromisoformat(day).strftime("%d/%m/%Y")
    return {
        "nom_client": company,
        "nb_appels_offres": str(len(items)),
        "lien_dashboard": dashboard,
        "sujet": f"CapMarchés — {len(items)} dossiers dans votre synthèse du {display_day}",
        "corps_html": f"""<div lang="fr" style="background:#f1f5f2;padding:24px;font-family:Arial,sans-serif;color:#163526">
          <div style="max-width:620px;margin:auto">
            <div style="background:#173e31;color:#fff;border-radius:12px;padding:24px">
              <p style="margin:0;font-weight:bold">CapMarchés</p>
              <h1 style="font-size:25px;margin:8px 0">Votre synthèse du {display_day}</h1>
              <p style="margin:0">{escape(company)} · {escape(summary)}</p>
            </div>
            <div style="margin:18px 0">{''.join(cards) or '<p>Aucun dossier ouvert et documenté dans cette sélection.</p>'}</div>
            <p><a href="{escape(dashboard)}" style="background:#173e31;color:#fff;border-radius:8px;padding:12px 18px;display:inline-block;text-decoration:none">Ouvrir CapMarchés</a></p>
          </div>
        </div>""",
    }


def whatsapp_variables(company: str, day: str, content: dict) -> dict[str, str]:
    items = content.get("top_matchs", [])
    priority = next((item for verdict in ("GO", "A_ETUDIER")
                     for item in items if item.get("verdict") == verdict), None)
    priority_text = "Aucun dossier à engager"
    if priority:
        ref = priority.get("reference_officielle") or priority["reference"]
        lot = f" · Lot {priority['lot_number']}" if priority.get("lot_number") else ""
        priority_text = f"{ref}{lot} · {_LABELS[priority['verdict']]} · Clôture {_deadline(priority)}"
    counts = content.get("verdicts", {})
    return {
        "jour": date.fromisoformat(day).strftime("%d/%m/%Y"),
        "nom_client": " ".join(company.split()),
        "a_preparer": str(counts.get("go", 0)),
        "a_etudier": str(counts.get("a_etudier", 0)),
        "a_ecarter": str(counts.get("no_go", 0)),
        "priorite": " ".join(priority_text.split()),
        "lien_dashboard": content["lien_dashboard"],
    }


# Meta template `digest_decisions` (fr). Keep the order aligned with gabarits.py.
WHATSAPP_BODY = (
    "📋 *CapMarchés | Synthèse du {{1}}*\n"
    "Bonjour {{2}}, voici vos décisions du jour.\n\n"
    "🟢 *À préparer* · {{3}}\n"
    "🟡 *À étudier* · {{4}}\n"
    "🔴 *À écarter* · {{5}}\n\n"
    "📌 *À regarder en premier*\n"
    "{{6}}\n\n"
    "🔗 *Dossiers et pièces officielles*\n"
    "{{7}}\n"
    "CapMarchés"
)
