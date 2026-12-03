"""Python resolvers for the edit fields: what the request text says about each field, with no model involved. Used by the provenance
check (a value must be in the resolver's output) and by the ambiguity detector (an empty output means the field is missing)."""
import re

from core.llm.provenance import normalize

from uc5_venue_studio.llm.reasons import reason_categories  # noqa: F401
from uc5_venue_studio.llm.seat_refs import has_seat_range, rows, seat_numbers, sections  # noqa: F401

PARTIES = ("artist", "promoter", "sponsor", "team", "venue")


def parties(text: str) -> set[str]:
    return {p for p in PARTIES if re.search(rf"\b{p}s?\b", text, re.I)}


def dates(text: str) -> set[str]:
    return set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", text))


def levels(text: str) -> set[int]:
    return {int(x) for x in re.findall(r"\blevel\s+(\d{1,2})\b", normalize(text))}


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
