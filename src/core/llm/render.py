"""Placeholder rendering for model-written text. The model returns JSON {"text": "..."} with placeholders such as {current_price}; Python fills
them from a card of values it computed. The model never writes a number: a placeholder that is not on the card, or any digit outside a
placeholder, fails the check, and the caller shows its deterministic template instead. Generic: no use-case names here."""
import re

from core.llm.calls import parse_json

_PH = re.compile(r"\{([A-Za-z_]\w*)\}")


def placeholders(text: str) -> list[str]:
    return _PH.findall(text)


def parse_text_reply(raw: str) -> str:
    """The "text" of a {"text": "..."} reply. Raises ValueError when the reply is not that shape or the text is empty."""
    obj = parse_json(raw)
    t = obj.get("text") if isinstance(obj, dict) else None
    if not isinstance(t, str) or not t.strip():
        raise ValueError('the reply must be {"text": "..."}')
    return t.strip()


def check_template(text: str, allowed) -> list[str]:
    """Errors (empty = fine): placeholders not in `allowed`, a digit written by the model, braces that are not a placeholder."""
    errs = [f"placeholder not on the card: {{{p}}}" for p in dict.fromkeys(placeholders(text)) if p not in allowed]
    bare = _PH.sub(" ", text)
    if re.search(r"\d", bare):
        errs.append("the text contains a digit")
    if "{" in bare or "}" in bare:
        errs.append("stray brace")
    return errs


def fill(text: str, values: dict[str, str]) -> str:
    """Replace each {name} with values[name]. Call check_template first: an unknown name raises KeyError."""
    return _PH.sub(lambda m: values[m.group(1)], text)


def banned_hits(text: str, phrases) -> list[str]:
    """The banned claims (whole phrases, any case, any spacing) that the text contains."""
    return [p for p in phrases if re.search(r"\b" + r"\s+".join(re.escape(w) for w in p.split()) + r"\b", text, re.I)]
