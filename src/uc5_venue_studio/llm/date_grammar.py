"""Date grammar for plain-English edits. The model gives only the words ("until next Friday"); this module computes the date. No model value is
ever used. `parse_date(phrase, today, event_date)` -> date or None (unparseable: the tool asks). `date_candidates(text, ...)` -> every date
the grammar finds in a request (used by the independent provenance re-check).
Covered: until / till / til / through / by / before + weekday ("Friday", "next Friday"), tomorrow, end of week / month, event day (and the day
before it), explicit dates (Dec 12, 12 Dec, December 12th, 12/12, 12/12/2026, 2026-12-12) and "for N days/weeks" ("for two weeks" or just "two weeks"; N may be a number word up to twenty).
Choices (config/uc5/edit_resolvers.yaml `dates`): a bare weekday is its next occurrence after today; "next <weekday>" is that weekday in the
following Mon-Sun week; "before X" is the day before X; the week ends on `week_end`; m/d is month first; a date without a year is its next occurrence."""
import datetime as dt
import re

from core.llm.provenance import _WORDS, normalize
from uc5_venue_studio.configs import load_edit_resolvers

_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_MON = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_LEAD = r"(?:(until|till|til|through|by|before)\s+)?"
_WD = "|".join(_DAYS)
_UNITS = {"day": 1, "week": 7}
_NUMWORDS = "|".join(w for w in _WORDS if w != "zero")


def _cfg() -> dict:
    return load_edit_resolvers().get("dates", {"week_end": "sunday"})


def _weekday_after(today: dt.date, name: str) -> dt.date:
    return today + dt.timedelta(days=(_DAYS.index(name) - today.weekday() - 1) % 7 + 1)


def _weekday_next_week(today: dt.date, name: str) -> dt.date:
    return today - dt.timedelta(days=today.weekday()) + dt.timedelta(days=7 + _DAYS.index(name))


def _on_or_after(today: dt.date, month: int, day: int) -> dt.date | None:
    for year in (today.year, today.year + 1):
        try:
            d = dt.date(year, month, day)
        except ValueError:
            return None
        if d >= today:
            return d
    return None


_NAMED_DATES = _cfg().get("named_dates", {})
_NAMED = "|".join(sorted(map(re.escape, _NAMED_DATES), key=len, reverse=True)) or "(?!)"


def _named(today: dt.date, name: str) -> dt.date | None:
    m, d = _NAMED_DATES[name.lower()]
    return _on_or_after(today, m, d)


def _explicit(y, m, d):
    try:
        return dt.date(int(y), int(m), int(d))
    except ValueError:
        return None


def _num(x: str) -> int:
    return int(normalize(x).split()[0])


def _rules(today: dt.date, event: dt.date | None):
    """[(regex, fn(match) -> date|None)] in priority order; every regex may start with a lead word."""
    eow = _DAYS.index(_cfg().get("week_end", "sunday"))
    eom = (today.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    r = [(rf"{_LEAD}(\d{{4}})-(\d{{2}})-(\d{{2}})", lambda m: _explicit(m[2], m[3], m[4])),
         (rf"{_LEAD}{_MON}\.?\s+{_DAY}(?:,?\s+(\d{{4}}))?", lambda m: _explicit(m[4], _MONTHS[m[2][:3].lower()], m[3]) if m[4] else _on_or_after(today, _MONTHS[m[2][:3].lower()], int(m[3]))),
         (rf"{_LEAD}(?:the\s+)?{_DAY}\s+(?:of\s+)?{_MON}\.?(?:,?\s+(\d{{4}}))?", lambda m: _explicit(m[4], _MONTHS[m[3][:3].lower()], m[2]) if m[4] else _on_or_after(today, _MONTHS[m[3][:3].lower()], int(m[2]))),
         (rf"{_LEAD}(\d{{1,2}})/(\d{{1,2}})/(\d{{4}})", lambda m: _explicit(m[4], m[2], m[3])),
         (rf"{_LEAD}(\d{{1,2}})/(\d{{1,2}})(?![\d/])", lambda m: _on_or_after(today, int(m[2]), int(m[3]))),
         (rf"{_LEAD}(?:the\s+)?({_NAMED})(?:\s+(?:of\s+)?(\d{{4}}))?", lambda m: _named(today, m[2])),
         (rf"{_LEAD}(?:the\s+)?end of (?:the\s+)?month", lambda m: eom),
         (rf"{_LEAD}(?:the\s+)?end of (?:the\s+)?week", lambda m: today + dt.timedelta(days=(eow - today.weekday()) % 7)),
         (rf"{_LEAD}tomorrow", lambda m: today + dt.timedelta(days=1)),
         (rf"{_LEAD}next ({_WD})", lambda m: _weekday_next_week(today, m[2].lower())),
         (rf"{_LEAD}({_WD})", lambda m: _weekday_after(today, m[2].lower())),
         (rf"(?:for\s+)?(\d+|{_NUMWORDS}|a)\s+(day|week)s?", lambda m: today + dt.timedelta(days=(1 if m[1].lower() == "a" else _num(m[1])) * _UNITS[m[2].lower()]))]
    if event:
        r = [(rf"{_LEAD}(?:the\s+)?day before (?:the\s+)?(?:event|show|game|concert)", lambda m: event - dt.timedelta(days=1)),
             (rf"{_LEAD}(?:the\s+)?(?:day of (?:the\s+)?(?:event|show|game|concert)|event day|event date|show day|show date)", lambda m: event)] + r
    return r


def _compiled(today, event):
    return [(re.compile(rf"\b{p}\b" if not p.endswith("(?![\\d/])") else rf"\b{p}", re.I), fn) for p, fn in _rules(today, event)]


def _apply(m, fn) -> dt.date | None:
    d = fn(m)
    if d and (m[1] or "").lower() == "before":
        d -= dt.timedelta(days=1)
    return d


def parse_date(phrase: str, today: dt.date, event_date: dt.date | None = None) -> dt.date | None:
    """The date the words give, or None. The first rule that matches anywhere in `phrase` wins (rules are ordered most specific first)."""
    for pat, fn in _compiled(today, event_date):
        m = pat.search(phrase or "")
        if m:
            return _apply(m, fn)
    return None


def date_candidates(text: str, today: dt.date, event_date: dt.date | None = None) -> set[str]:
    """Every date any rule finds in the text, as ISO strings (an upper bound for what a release date may be)."""
    out = set()
    for pat, fn in _compiled(today, event_date):
        for m in pat.finditer(text or ""):
            d = _apply(m, fn)
            if d:
                out.add(d.isoformat())
    return out
