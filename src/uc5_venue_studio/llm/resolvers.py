"""Python resolvers for the edit fields: what the request text says about each field, with no model involved. Used by the provenance
check (a value must be in the resolver's output) and by the ambiguity detector (an empty output means the field is missing)."""
import re

from core.llm.provenance import normalize

PARTIES = ("artist", "promoter", "sponsor", "team", "venue")
REASONS = {"camera": r"camera|filming|broadcast", "stage": r"stage|riser|catwalk|extension", "sound": r"sound|speaker|audio|mixing|mixer|monitor desk|\bfoh\b",
           "sightline": r"sight ?line|obstruct|blocked view|view is blocked|lighting rig|rigging"}
_REASON_CLAUSE = re.compile(r"\b(because|due to|since|reason|for the|for a|for an|as the|as a)\b|\bfor\s+\w+", re.I)


def sections(text: str) -> set[str]:
    return set(re.findall(r"(?<![\d-])\d{3}(?![\d-])", text))


def rows(text: str) -> set[str]:
    r = re.findall(r"\brows?\s+([A-Za-z])\b", text, re.I) + re.findall(r"\b\d{3}\s+([A-Za-z])\s+\d", text)
    return {x.upper() for x in r}


def seat_numbers(text: str) -> set[int]:
    """Seat numbers the text gives: every number that is not a section (3 digits) or part of an ISO date, plus 1 for 'first N seats'."""
    t = re.sub(r"\d{4}-\d{2}-\d{2}", " ", normalize(text))
    nums = {int(x) for x in re.findall(r"(?<!\d)\d{1,2}(?!\d)", t)}
    if re.search(r"\bfirst\b", t):
        nums.add(1)
    return nums


def has_seat_range(text: str) -> bool:
    t = re.sub(r"\d{4}-\d{2}-\d{2}", " ", normalize(text))
    return bool(re.search(r"\bseats?\s+\d{1,2}\b", t) or re.search(r"\b\d{3}\s+[a-z]\s+\d{1,2}\b", t) or re.search(r"\bfirst\s+\d{1,2}\b", t))


def parties(text: str) -> set[str]:
    return {p for p in PARTIES if re.search(rf"\b{p}s?\b", text, re.I)}


def dates(text: str) -> set[str]:
    return set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", text))


def levels(text: str) -> set[int]:
    return {int(x) for x in re.findall(r"\blevel\s+(\d{1,2})\b", normalize(text))}


def reason_categories(text: str) -> set[str]:
    """Categories the text names. Empty when the text states no reason at all; {'other'} when it states one that is none of the four."""
    hit = {k for k, pat in REASONS.items() if re.search(pat, text, re.I)}
    if hit:
        return hit
    return {"other"} if _REASON_CLAUSE.search(text) else set()


def reason_values(text: str) -> set[str]:
    """What a kill reason may be for provenance: the named categories, or 'other' for any stated reason that is none of them."""
    r = reason_categories(text)
    return r if r else set()


def status_values(text: str) -> set[str]:
    """A kill is confirmed unless the text says it is tentative."""
    return {"confirmed"} | ({"pending"} if re.search(r"\b(pending|tentative|provisional|unconfirmed|maybe)\b", text, re.I) else set())


def provenance_resolvers() -> dict:
    return {"section": sections, "row": rows, "seat_from": seat_numbers, "seat_to": seat_numbers, "party": parties, "release_date": dates,
            "price_level": levels, "reason": reason_values,
            "status": status_values}
