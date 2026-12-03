"""Deterministic ambiguity detector: for each edit type, the fields it needs and how each is resolved from the request text.
`analyse(text)` says which fields are missing or unknown. When the model asks a question although nothing is missing or unknown, the
question was not needed (escalate once to the mid tier); when something is missing, a question is the right answer."""
import re
from dataclasses import dataclass, field

from uc5_venue_studio.llm import resolvers as R

# edit type -> required fields. Each field is resolved by the function named in FIELD_RESOLVED.
REQUIRED = {"kill_range": ["section", "row", "seats", "reason"], "unkill_range": ["section", "row", "seats"],
            "hold_range": ["party", "section", "row", "seats", "release_date"], "release_hold": ["party_or_range"],
            "set_price_level": ["section", "row", "seats", "price_level"]}
_INTENT = [("release_hold", r"\b(release|free up|let go)\b"), ("unkill_range", r"\b(unkill|remove the kill|lift the kill|un-kill|reopen|put back on sale)\b"),
           ("hold_range", r"\b(hold|reserve|block off|set aside)\b"), ("set_price_level", r"\bprice level\b|\bmove .* to level\b|\blevel \d"),
           ("kill_range", r"\b(kill|take out of sale|pull)\b")]
_UNKNOWN_PARTY = re.compile(r"\bfor (?:the |a |an )?(?!(?:artist|promoter|sponsor|team|venue)s?\b)([a-z]+)\b(?: (?:\w+ )?(?:until|through|till|$))", re.I)
_PLURAL_SECTIONS = re.compile(r"\bsections\s+\d{3}\b")


@dataclass
class Gap:
    types: list = field(default_factory=list)
    missing: list = field(default_factory=list)     # (edit type, field)
    unknown: list = field(default_factory=list)     # values the text names that are not valid (a party that is not one of the five)

    @property
    def complete(self) -> bool:
        return bool(self.types) and not self.missing and not self.unknown

    def question(self) -> str:
        if self.unknown:
            return "I could not match " + ", ".join(self.unknown) + " to something I can edit. " + "Which artist, promoter, sponsor, team or venue is it for?"
        names = {"seats": "seat range", "release_date": "release date", "party": "party (artist, promoter, sponsor, team or venue)", "reason": "reason (camera, stage, sound, sightline or other)",
                 "party_or_range": "party or seat range", "price_level": "price level number"}
        fields = list(dict.fromkeys(names.get(f, f) for _, f in self.missing))
        return f"Please give the {', '.join(fields)}." if fields else "Which edit do you mean?"


def intents(text: str) -> list[str]:
    low = text.lower()
    out = [k for k, pat in _INTENT if re.search(pat, low)]
    if "release_hold" in out and "hold_range" in out:        # 'release the hold' is a release, not a new hold
        out.remove("hold_range")
    if "unkill_range" in out and "kill_range" in out:
        out.remove("kill_range")
    return out


def _field_ok(f: str, text: str) -> bool:
    return {"section": bool(R.sections(text)), "row": bool(R.rows(text)), "seats": R.has_seat_range(text), "reason": bool(R.reason_categories(text)),
            "party": bool(R.parties(text)), "release_date": bool(R.dates(text)), "price_level": bool(R.levels(text)),
            "party_or_range": bool(R.parties(text)) or (bool(R.sections(text)) and bool(R.rows(text)) and R.has_seat_range(text))}[f]


def analyse(text: str) -> Gap:
    """`text` is the request after date resolution (relative dates already ISO). Several edit types in one request are all checked."""
    g = Gap(types=intents(text))
    for t in g.types:
        for f in REQUIRED[t]:
            if not _field_ok(f, text):
                g.missing.append((t, f))
    if "hold_range" in g.types and not R.parties(text):
        m = _UNKNOWN_PARTY.search(text)
        if m:
            g.unknown.append(m.group(1))
    return g
