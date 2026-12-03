"""Number and date formatting for card values (text only: the model never sees a figure)."""
from datetime import date

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def money(x) -> str:
    return f"${abs(float(x)):,.2f}"


def units(x) -> str:
    return f"{float(x):,.0f}"


def month_label(iso: str) -> str:
    d = date.fromisoformat(str(iso)[:10])
    return f"{MONTHS[d.month - 1]} {d.year}"
