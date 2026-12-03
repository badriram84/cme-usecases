"""Relative dates in a request are resolved in plain Python before the model sees the text: "until Friday" becomes "until 2026-12-04".
The model then only copies an ISO date. Weekday names mean the next such day after today."""
import datetime as dt
import re

_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _next(today: dt.date, name: str) -> dt.date:
    return today + dt.timedelta(days=(_DAYS.index(name) - today.weekday() - 1) % 7 + 1)


def resolve_dates(text: str, today: dt.date, event_date: dt.date | None = None) -> str:
    eom = (today.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    subs = [(r"\bfor (?:one|1) week\b", f"until {today + dt.timedelta(days=7)}"), (r"\bfor (?:two|2) weeks\b", f"until {today + dt.timedelta(days=14)}"),
            (r"\b(?:until|through|till) the end of the month\b", f"until {eom}"), (r"\b(?:until|through|till) christmas eve\b", f"until {today.year}-12-24"),
            (r"\b(?:until|through|till) tomorrow\b", f"until {today + dt.timedelta(days=1)}")]
    if event_date:
        subs.append((r"\b(?:until|through|till) the day before the event\b", f"until {event_date - dt.timedelta(days=1)}"))
    for pat, rep in subs:
        text = re.sub(pat, rep, text, flags=re.I)
    return re.sub(r"\b(until|through|till|by)\s+(?:next\s+)?(" + "|".join(_DAYS) + r")\b", lambda m: f"{m.group(1)} {_next(today, m.group(2).lower())}", text, flags=re.I)
