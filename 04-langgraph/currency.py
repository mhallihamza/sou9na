"""Display Moroccan-dirham amounts in decision explanations and exports."""


def format_mad(value):
    whole, decimals = f"{value:,.2f}".split(".")
    decimals = decimals.rstrip("0")
    return whole.replace(",", "\u202f") + (f",{decimals}" if decimals else "") + "\u00a0MAD"
