"""Number and date normalisation for text copied off an invoice: '$1,234.50', 'USD 1,234.50', '-1,234.50', '12%', '03 Feb 2027', '2027-02-03', '2/3/27' (month/day/year)."""
import re
from datetime import date, datetime

_MONEY = re.compile(r"^\(?-?\s*(?:USD\s*)?\$?\s*-?\s*[\d,]*\.?\d+\)?\s*(?:CPM|/CPM|%)?$", re.I)
DATE_FORMATS = ("%Y-%m-%d", "%d %b %Y", "%m/%d/%y", "%m/%d/%Y")


def number(raw: str) -> float:
    """Float from a copied amount, rate, unit count or percent. Raises ValueError when it is not a plain number."""
    s = str(raw).strip()
    if not _MONEY.match(s):
        raise ValueError(f"not a number: {raw!r}")
    neg = "-" in s or s.startswith("(")
    v = float(re.sub(r"[^\d.]", "", s))
    return -v if neg else v


def day(raw: str) -> date:
    s = str(raw).strip()
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    raise ValueError(f"not a date: {raw!r}")


def clock(raw: str):
    return datetime.strptime(str(raw).strip(), "%H:%M:%S").time()


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def percent(raw: str) -> float:
    """The percent in a copied commission string: '15%', '(0%)', '15% agency commission'."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", str(raw))
    if not m:
        raise ValueError(f"not a percent: {raw!r}")
    return float(m.group(1))
