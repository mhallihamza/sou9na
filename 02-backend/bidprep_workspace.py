"""Adapt the existing official analysis to a lot preparation workspace."""
from decimal import Decimal
from bidprep_rules import ADMIN_HEADINGS

SECTIONS = {
    "understanding": "Compréhension du marché",
    "methodology": "Méthodologie",
    "technical": "Approche technique",
    "planning": "Programme d’exécution",
    "team": "Moyens humains",
    "equipment": "Matériel et moyens techniques",
    "quality": "Assurance qualité",
    "safety": "Santé et sécurité",
    "references": "Références professionnelles",
    "other": "Autres exigences du marché",
}


def available(conn):
    return conn.execute("""SELECT to_regclass('bidprep.proposal_sections') IS NOT NULL
        AND to_regclass('tender_analysis.sources') IS NOT NULL AS enabled""").fetchone()["enabled"]


def official_items(facts, lot):
    from tender_analysis import folded

    guarantee = next((row for row in facts["requirements"]
                      if row.get("field") == "guarantee_mad" and row["lot"] == lot), None)
    seen = set()
    for row in facts["requirements"]:
        if row["lot"] not in (None, lot) or (row.get("informational") and not row.get("exempt")):
            continue
        if row.get("field") and row["field"] not in {"guarantee_mad", "execution"}:
            continue
        if guarantee and row["lot"] is None and row.get("field") == "guarantee_mad":
            continue
        kind = row.get("document_type")
        category = row["category"]
        identity = (category, kind, row.get("stage"), folded(row["original"]))
        if identity in seen:
            continue
        seen.add(identity)
        stage = {"submission": "submission", "award": "after_selection"}.get(row.get("stage"), "unclassified")
        if category == "technical" or row.get("field") == "guarantee_mad":
            stage = "submission"
        per_line = row["description"] == "Documentation technique par article"
        if per_line or row["description"] == "Dépôt électronique des offres":
            stage = "submission"
        area = "technical" if category == "technical" or per_line else "administrative"
        section = "technical" if category == "technical" and not kind else None
        if row.get("field") == "execution":
            section = "planning"
        title = "Caution provisoire" if row.get("field") == "guarantee_mad" else row["description"]
        if category == "submission" and title in {"Présentation des dossiers des concurrents et pièces justificatives à fournir",
                                                   "Dépôt des plis des concurrents"}:
            title = row["original"][:108].rstrip() + ("…" if len(row["original"]) > 108 else "")
        heading = row["description"] if folded(row["description"]) in ADMIN_HEADINGS else None
        yield {
            "key": "analysis:" + row["key"],
            "title": title,
            "requirement": row["original"],
            "stage": stage,
            "source": {**row["source"], "initial_stage": stage, "area": area, "section": section,
                       "category": category, "document_type": kind, "lot": row["lot"], "section_heading": heading,
                       "mandatory": False if row.get("field") == "execution" else row["mandatory"],
                       "exempt": bool(row.get("exempt")), "check": "line_technical" if per_line else
                       kind if kind in {"authority", "guarantee"} else None,
                       "reference_threshold": row.get("reference_threshold"), "qualification_codes": row.get("qualification_codes"),
                       "envelope": "technique" if area == "technical" else "administratif"},
        }


def sections_status(items, sections):
    approved = {row["section"] for row in sections if row["approved_at"]}
    for item in items:
        source = item["source"]
        if source.get("section"):
            item["section_approved"] = source["section"] in approved


def progress(items, audit):
    mandatory = [item for item in items if item["stage"] != "after_selection" and
                 not item["source"].get("exempt") and not item["source"].get("guidance")
                 and item["source"].get("applicable") is not False and item["source"].get("mandatory", True) is True]
    unresolved = {issue.get("item_id") for issue in audit if issue["severity"] == "blocker"}
    return {"completed": sum(str(item["id"]) not in unresolved for item in mandatory), "total": len(mandatory)}


def line_amount(line):
    if line["quantity"] is None or line["unit_price"] is None:
        return None
    from bidprep_rules import round_money
    return str(round_money(Decimal(line["quantity"]) * Decimal(line["unit_price"])))
