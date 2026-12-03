"""Coverage check: did a text use the facts a reader needs? Generic: no use-case names. `required` is a list of field names; an entry "a|b" is met by
either name. `must` names fields that are always needed. With min_extra=None every required field must be used; otherwise the `must` fields plus at
least min_extra other required fields. A check returns error strings; empty = pass."""
import re

from core.llm.render import placeholders


def _met(entry: str, used) -> bool:
    return any(a in used for a in entry.split("|"))


def coverage_errors(used, required, must=(), min_extra=None) -> list[str]:
    """`used`: the set of field names the text uses (placeholders of a model text, or `rendered_fields` of a shown text)."""
    errs = [f"coverage: missing required field {m}" for m in must if not _met(m, used)]
    alts = {a for m in must for a in m.split("|")}
    rest = [r for r in required if not set(r.split("|")) & alts]          # a field that is only another name for a must field is not an extra
    miss = [r for r in rest if not _met(r, used)]
    if min_extra is None:
        errs += [f"coverage: missing required field {r}" for r in miss]
    elif len(rest) - len(miss) < min(min_extra, len(rest)):
        errs.append(f"coverage: needs {min(min_extra, len(rest))} more required fields, used {len(rest) - len(miss)} (missing {', '.join(miss)})")
    return errs


def used_fields(raw: str) -> set:
    return set(placeholders(raw))


def rendered_fields(text: str, values: dict) -> set:
    """Fields of the card whose rendered value appears in an already shown text (whole value, not part of a longer number)."""
    return {k for k, v in values.items() if isinstance(v, str) and v and re.search(r"(?<![\w$.,])" + re.escape(v) + r"(?![\w,]*\d|\.\d)", text)}
