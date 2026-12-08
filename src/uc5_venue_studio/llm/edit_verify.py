"""Code verifies and normalizes what the model extracted; it never asks the model and never guesses. For each field of each op:
  1. `source` must appear in the request (source_match: case, punctuation, plural and possessive endings ignored, words in order);
  2. `value` must follow from `source`: section / row / seats appear in it, the reason maps through the synonym table, the party is named,
     the level number is there; a release date is computed here from the source words (the model's date value is ignored);
  3. values are normalized: rows upper-case, sections canonical.
A field that fails any step is missing. A required field that is missing becomes a template question (`question`); verified ops go to the
engine, which alone decides whether they are allowed (unknown section or row -> M5). Resolvers are normalizers here, never gatekeepers."""
import datetime as dt
import re
from dataclasses import dataclass, field

from core.llm.provenance import normalize
from uc5_venue_studio.configs import load_edit_resolvers
from uc5_venue_studio.llm import resolvers as R
from uc5_venue_studio.llm.date_grammar import parse_date
from uc5_venue_studio.llm.edit_schema import op_specs
from uc5_venue_studio.llm.source_match import source_in_request

_ACCESSIBLE = re.compile(r"\b(accessible|ada|wheelchair)\b", re.I)


def squash(s: str) -> str:
    return " ".join(str(s).lower().split())


def _ints(source: str) -> set[int]:
    return {int(x) for x in re.findall(r"\d+", normalize(source))} | R.seat_numbers(source)


def _section(v, src, ctx):
    c = {s.upper() for s in R.sections(str(v))} or ({str(v).strip().upper()} if re.fullmatch(r"\d{3}|[Ff]\d{1,2}", str(v).strip()) else set())
    return next(iter(c)) if len(c) == 1 and c <= {s.upper() for s in R.sections(src)} else None


def _row(v, src, ctx):
    v = str(v).strip().upper()
    bare = " ".join(t for t in squash(src).replace("row ", "").split() if not re.fullmatch(r"\d{3}|f\d{1,2}|sec(?:tion)?", t, re.I)).upper()     # "105 J" -> "J"
    ok = v in R.rows(src) or (bare == v and re.fullmatch(r"[A-Z]{1,2}|\d{1,2}", v))
    return v if ok else None


def _seat(v, src, ctx):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n in _ints(src) else None


def _reason(v, src, ctx):
    """The value if the source names it; if the value is not a category at all ("camera position"), the one category the source names. A value that is a
    different category than the source names is a contradiction: no value."""
    c, v = R.reason_categories(src), str(v).lower()
    if v in c:
        return v
    return next(iter(c)) if len(c) == 1 and v not in R.CATEGORIES else None


def _party(v, src, ctx):
    return str(v).lower() if str(v).lower() in R.parties(src) else None


def _level(v, src, ctx):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n in _ints(src) else None


def _date(v, src, ctx):       # the model's value is ignored: the date is computed from its words
    d = parse_date(src, ctx["today"], ctx["event_date"])
    return d.isoformat() if d else None


def _status(v, src, ctx):
    return "pending" if str(v).lower() == "pending" and "pending" in R.status_values(src) else None


def _accessible(v, src, ctx):
    return True if v is True and _ACCESSIBLE.search(src) else None


VERIFIERS = {"section": _section, "row": _row, "seat_from": _seat, "seat_to": _seat, "reason": _reason, "party": _party, "price_level": _level,
             "release_date": _date, "status": _status, "accessible": _accessible}


@dataclass
class Verified:
    edits: list = field(default_factory=list)       # typed edits for the engine (plain values)
    sourced: list = field(default_factory=list)     # the same ops with the source words, for display and audit
    notes: list = field(default_factory=list)       # audit: a reason not in the synonym table became "other"; the source words are kept here
    missing: list = field(default_factory=list)     # (op index, field) required and not verified
    dropped: list = field(default_factory=list)     # (op index, field) optional and not verified (default used)

    @property
    def ok(self) -> bool:
        return bool(self.edits) and not self.missing

    def question(self) -> str:
        names = load_edit_resolvers()["field_names"]
        fields = list(dict.fromkeys(names.get(f, f) for _, f in self.missing))
        return f"Please give the {', '.join(fields)}." if fields else "Which edit do you mean?"


def verify_ops(ops: list, request: str, today: dt.date, event_date: dt.date | None = None) -> Verified:
    ctx, out, specs = {"today": today, "event_date": event_date}, Verified(), op_specs()
    for i, op in enumerate(ops):
        required, optional = specs[op["op"]]
        edit, srcs = {"op": op["op"]}, {"op": op["op"]}
        for f in required + optional:
            raw = op.get(f)
            val = None
            if isinstance(raw, dict) and source_in_request(raw.get("source", ""), request):
                val = VERIFIERS[f](raw.get("value"), raw["source"], ctx)
                if val is None and f == "reason" and str(raw.get("value", "")).strip() and not R.reason_categories(raw["source"]):      # descriptive, not a safety field: "other", the words kept as a note
                    val = "other"
                    out.notes.append(f"op {i + 1} reason: {squash(raw['source'])}")
            if val is None:
                (out.missing if f in required else out.dropped).append((i, f))
            else:
                edit[f], srcs[f] = val, {"value": val, "source": raw["source"]}
        if op["op"] == "release_hold":      # a party, or a full range; a field the model offered that did not verify must not widen the release
            full = {"section", "row", "seat_from", "seat_to"} <= edit.keys()
            if any(f in op and f not in edit for f in optional) or not ("party" in edit or full):
                out.missing.append((i, "party_or_range"))
        if "seat_from" in edit and "seat_to" in edit and edit["seat_from"] > edit["seat_to"]:      # 8-5 is the same seats as 5-8
            edit["seat_from"], edit["seat_to"] = edit["seat_to"], edit["seat_from"]
            srcs["seat_from"]["value"], srcs["seat_to"]["value"] = edit["seat_from"], edit["seat_to"]
        out.edits.append(edit)
        out.sourced.append(srcs)
    return out
