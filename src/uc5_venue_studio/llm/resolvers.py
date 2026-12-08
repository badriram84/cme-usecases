"""Python resolvers for the edit fields: what the request text says about each field, with no model involved. Normalizers and validators only:
edit_verify uses them to check a model value against its source; the independent provenance re-check (eval, app) uses them on the whole
request. They never decide whether to ask or to apply."""
import datetime as dt
import re

from core.llm.provenance import normalize

from uc5_venue_studio.llm.date_grammar import date_candidates
from uc5_venue_studio.llm.reasons import reason_categories  # noqa: F401
from uc5_venue_studio.llm.seat_refs import has_seat_range, rows, seat_numbers, sections  # noqa: F401

CATEGORIES = ("camera", "stage", "sound", "sightline", "other")      # the reason enum of the engine schema
PARTIES = ("artist", "promoter", "sponsor", "team", "venue")


def parties(text: str) -> set[str]:
    return {p for p in PARTIES if re.search(rf"\b{p}s?\b", text, re.I)}


def dates(text: str, today=None, event_date=None) -> set[str]:
    """Every date the grammar finds in the text (ISO strings)."""
    return date_candidates(text, today or dt.date.today(), event_date)


def levels(text: str) -> set[int]:
    return {int(x) for x in re.findall(r"\blevel\s+(\d{1,2})\b", normalize(text))}


def reason_values(text: str) -> set[str]:
    """What a kill reason may be for provenance: the named categories, or 'other' for any stated reason that is none of them."""
    return reason_categories(text) | {"other"}      # "other" is the fallback for a stated reason the table does not know (edit_verify keeps the words as a note)


def status_values(text: str) -> set[str]:
    """A kill is confirmed unless the text says it is tentative."""
    return {"confirmed"} | ({"pending"} if re.search(r"\b(pending|tentative|provisional|unconfirmed|maybe)\b", text, re.I) else set())


def provenance_resolvers(today=None, event_date=None) -> dict:
    return {"section": sections, "row": rows, "seat_from": seat_numbers, "seat_to": seat_numbers, "party": parties,
            "release_date": lambda t: dates(t, today, event_date),
            "price_level": levels, "reason": reason_values,
            "status": status_values}
