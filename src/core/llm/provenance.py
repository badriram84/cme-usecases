"""Provenance: every value in a typed edit must trace to the request text (after normalization) or to the output of a Python resolver.
Generic: the use case passes resolvers (field name -> function(text) -> set of allowed values) for fields that are not plain words or numbers
in the text (for example a reason category from a phrase, or a date a resolver wrote into the text). Nothing here calls an LLM."""
import re
from dataclasses import dataclass

_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                                     "seventeen eighteen nineteen twenty".split())}
_TOKEN = re.compile(r"[a-z0-9]+(?:-[0-9]{2}-[0-9]{2})?")


def normalize(text: str) -> str:
    """Lower case, number words to digits, dashes and 'to'/'through' ranges to a space, one space between tokens. ISO dates stay whole."""
    t = text.lower()
    t = re.sub(r"\b(" + "|".join(_WORDS) + r")\b", lambda m: str(_WORDS[m.group(1)]), t)
    t = re.sub(r"(?<=\d)\s*[-–—]\s*(?=\d)(?!\d{2}-)", " ", t) if not re.search(r"\d{4}-\d{2}-\d{2}", t) else t
    return " ".join(_TOKEN.findall(t))


def tokens(text: str) -> set[str]:
    out = set(normalize(text).split())
    out.update(re.findall(r"\d{4}-\d{2}-\d{2}", text))      # an ISO date is one token even when ranges were split elsewhere
    out.update(re.findall(r"[a-z0-9]+", text.lower()))     # and the plain tokens (a range like 1-4 gives 1 and 4)
    return out


@dataclass(frozen=True)
class Untraced:
    index: int          # which edit
    field: str
    value: object

    def __str__(self):
        return f"edit {self.index + 1}: {self.field}={self.value!r}"


def check_provenance(edits: list, text: str, resolvers: dict | None = None, skip: tuple = ("op",)) -> list[Untraced]:
    """The values that do not trace. A value traces when its string form is a token of the normalized text, or `resolvers[field](text)`
    contains it (compared as strings, case-insensitive). A field with a resolver traces ONLY through its resolver, which may itself
    return the plain tokens it accepts. Booleans and None are flags, not values from the text, and are skipped."""
    toks, out, resolvers = tokens(text), [], resolvers or {}
    for i, e in enumerate(edits):
        for k, v in e.items():
            if k in skip or v is None or isinstance(v, bool):
                continue
            s = str(v).strip().lower()
            allowed = {str(a).lower() for a in resolvers[k](text)} if k in resolvers else toks
            if s not in allowed:
                out.append(Untraced(i, k, v))
    return out
