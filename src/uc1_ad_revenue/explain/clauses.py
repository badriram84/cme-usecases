"""Clause check: any clause the text mentions must be the card's clause_id. Otherwise the case is labelled "needs human"."""
import re

_ID = re.compile(r"\b[A-Z]{1,5}-[A-Z]{2,5}-\d+\b")


def clause_errors(raw: str, rendered: str, card: dict, library: list[dict]) -> list[str]:
    """Errors (empty = fine). `raw` is the model text with placeholders, `rendered` the filled text. A clause-looking id in the model's own words,
    or another library clause (id or section reference) in the rendered text, is a clause the card did not name."""
    own = card["clause"]["clause_id"]
    errs = [f"clause not on the card: {m}" for m in dict.fromkeys(_ID.findall(raw)) if m != own]
    for c in library:
        if c["clause_id"] == own:
            continue
        if re.search(re.escape(c["clause_id"]), rendered) or re.search(r"\b" + re.escape(c["section_ref"]) + r"\b", rendered):
            errs.append(f"clause not on the card: {c['clause_id']}")
    return list(dict.fromkeys(errs))
