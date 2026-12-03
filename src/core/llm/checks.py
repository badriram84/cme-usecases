"""Deterministic checks on model-written text, shared by every feature that renders placeholders (UC1 explainer and draft note, UC5 explanations).
Generic: no use-case names. A check returns a list of error strings; empty = pass. The model never writes a number: these checks catch the
ways a sentence can still carry a claim that no card figure backs."""
import re

from core.llm.render import banned_hits, check_template, placeholders

# A sentence that compares (more than, short of, ahead of ...) must carry a figure from the card, or the comparison is unsupported.
COMPARATIVES = ("higher", "lower", "above", "below", "behind", "ahead", "more", "less", "short", "over")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z{\"])")


def sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.split(text.strip()) if s.strip()]


def comparison_errors(text: str, figures=None, words=COMPARATIVES) -> list[str]:
    """Each sentence with a comparative word must contain a placeholder for a card figure (`figures` = the figure placeholder names).
    With figures=None the text is already rendered: the sentence must then contain a digit."""
    pat = re.compile(r"\b(?:" + "|".join(map(re.escape, words)) + r")\b", re.I)
    errs = []
    for s in sentences(text):
        hit = pat.search(s)
        if not hit:
            continue
        has = bool(re.search(r"\d", s)) if figures is None else any(p in figures for p in placeholders(s))
        if not has:
            errs.append(f"comparison without a card figure: '{hit.group(0)}' in \"{s.strip()[:80]}\"")
    return errs


def banned_errors(text: str, phrases) -> list[str]:
    return [f"banned wording: {p}" for p in banned_hits(text, phrases)]


def render_errors(text: str, allowed) -> list[str]:
    return check_template(text, allowed)


def check_all(raw: str, allowed, figures, banned) -> dict[str, list[str]]:
    """The generic checks on the model's text with placeholders: render, banned claims, comparison. Keys are the check names."""
    return {"render": render_errors(raw, allowed), "banned": banned_errors(raw, banned), "comparison": comparison_errors(raw, figures)}
