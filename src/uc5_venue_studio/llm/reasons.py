"""Kill reasons: free text -> the reason list, through the synonym table in config/uc5/edit_resolvers.yaml. A reason the table does not know
resolves to nothing, so the tool asks instead of guessing (a literal "other" or "(other)" names the 'other' category)."""
import re

from uc5_venue_studio.configs import load_edit_resolvers


def _phrase(p: str) -> str:
    return r"\b" + r"[\s-]+".join(re.escape(w) for w in p.split()) + r"s?\b"


def _compiled():
    cfg = load_edit_resolvers()
    syn = {k: re.compile("|".join(_phrase(p) for p in v), re.I) for k, v in cfg["reason_synonyms"].items()}
    other = re.compile(r"\bother\b(?!\s+(?:" + "|".join(cfg["other_literal_not_before"]) + r")\b)", re.I)
    return syn, other


_SYN, _OTHER = _compiled()


def reason_categories(text: str) -> set[str]:
    """Categories the text names; empty when it states no reason the table knows."""
    hit = {k for k, pat in _SYN.items() if pat.search(text)}
    if not hit and _OTHER.search(text):
        hit.add("other")
    return hit
