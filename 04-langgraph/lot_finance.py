"""Compare published lot amounts with the independently declared company limits."""

from currency import format_mad


def guarantee_financial_status(amount, limit):
    if amount is None:
        return "unknown"
    if amount == 0:
        return "not_required"
    if limit is None:
        return "capacity_unknown"
    return "within" if amount <= float(limit) else "above"


def guarantee_summary(amount, limit):
    status = guarantee_financial_status(amount, limit)
    if status == "unknown":
        return "Montant du cautionnement provisoire non établi."
    if status == "not_required":
        return "Cautionnement provisoire non exigé."
    label = f"Cautionnement provisoire de {format_mad(amount)}"
    if status == "capacity_unknown":
        return f"{label}. Plafond de cautionnement de l’entreprise non renseigné."
    position = "dans" if status == "within" else "au-dessus de"
    return f"{label}, {position} votre plafond de cautionnement de {format_mad(limit)}."


def lot_financial_status(lot, company):
    estimate = lot.get("estimate_mad")
    guarantee = lot.get("guarantee_mad")
    minimum = company.get("budget_min")
    maximum = company.get("budget_max")
    guarantee_limit = company.get("max_guarantee")
    budget = "unknown"
    if estimate is not None:
        if maximum is not None and estimate > float(maximum):
            budget = "above"
        elif minimum is not None and estimate < float(minimum):
            budget = "below"
        elif minimum is not None or maximum is not None:
            budget = "within"
    caution = guarantee_financial_status(guarantee, guarantee_limit)
    return {"budget_status": budget, "guarantee_status": caution}
