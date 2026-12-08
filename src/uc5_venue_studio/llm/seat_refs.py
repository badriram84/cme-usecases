"""Section, row and seat references in request text, following the seat map's naming: sections "116" or floor "F2" (also written "sec 116",
"section 116"), rows as letters (F, J, AA) or numbers, seat ranges. Patterns come from config/uc5/edit_resolvers.yaml."""
import re

from core.llm.provenance import normalize
from uc5_venue_studio.configs import load_edit_resolvers

_CFG = load_edit_resolvers()
_SEC = "(?:" + "|".join(_CFG["section_codes"]) + ")"
_ROW = "(?:" + "|".join(_CFG["row_labels"]) + ")"
_WORDS = "|".join(_CFG["section_words"])
_STOP = set(_CFG["row_stopwords"])
_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
_SEC_WORD = re.compile(rf"\b(?:{_WORDS})\.?\s*#?\s*({_SEC})\b", re.I)
_SEC_BARE = re.compile(rf"(?<![\w-])({_SEC})(?![\w-])", re.I)
_ROW_WORD = re.compile(rf"\brows?\s+({_ROW})\b(?:\s*(?:,|and|&)\s*({_ROW})\b)?", re.I)
_ROW_AFTER_SEC = re.compile(rf"(?<![\w-])(?:{_SEC})[\s,/-]+({_ROW})[\s,/-]+(?:\d|seats?\b)")      # "116 F 5-8", "210 F seats 3-6", "214 g seat 7"


def _clean_row(r: str | None) -> str | None:
    if not r or (len(r) == 2 and r.isalpha() and r.lower() in _STOP):
        return None
    return r.upper()


def sections(text: str) -> set[str]:
    t = _ISO.sub(" ", text)
    out = {m.upper() for m in _SEC_WORD.findall(t)}
    out |= {m.upper() for m in _SEC_BARE.findall(t) if re.fullmatch(r"\d{3}|[Ff]\d{1,2}", m)}
    return out


def rows(text: str) -> set[str]:
    t = _ISO.sub(" ", text)
    found = [r for m in _ROW_WORD.finditer(t) for r in m.groups()] + _ROW_AFTER_SEC.findall(t)
    return {r for r in (_clean_row(x) for x in found) if r}


def _strip_refs(text: str) -> str:
    t = _ISO.sub(" ", text)
    t = _SEC_WORD.sub(" ", t)
    t = re.sub(r"(?<![\w-])(?:\d{3}|[Ff]\d{1,2})(?![\w-])", " ", t)
    return re.sub(r"\brows?\s+\d{1,2}\b", " ", t)


def seat_numbers(text: str) -> set[int]:
    """Seat numbers the text gives: every 1-2 digit number that is not a section, an ISO date or a numeric row label, plus 1 for 'first N seats'."""
    t = normalize(_strip_refs(text))
    nums = {int(x) for x in re.findall(r"(?<!\d)\d{1,2}(?!\d)", t)}
    if re.search(r"\bfirst\b", t):
        nums.add(1)
    return nums


def has_seat_range(text: str) -> bool:
    t = normalize(_ISO.sub(" ", text))
    return bool(re.search(r"\bseats?\s+\d{1,2}\b", t) or re.search(rf"\b(?:\d{{3}}|f\d{{1,2}})\s+[a-z]{{1,2}}\s+\d{{1,2}}\b", t)
                or re.search(r"\bfirst\s+\d{1,2}\b", t) or re.search(r"\brows?\s+[a-z0-9]{1,2}\s+\d{1,2}\b", t))
