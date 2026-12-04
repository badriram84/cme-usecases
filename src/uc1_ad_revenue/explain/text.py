"""Deterministic text built from a card: the explainer fallback, and the lines code adds to every draft note."""
from core import llm
from uc1_ad_revenue.explain import fields

def _join(*parts: str) -> str:
    return " ".join(p for p in parts if p)


def fill_card(template: str, card: dict) -> str:
    vals = card["values"]
    return llm.fill(template, {p: vals.get(p, "n/a") for p in llm.placeholders(template)})


def fallback_explanation(card: dict) -> str:
    """The rule's fallback sentences (from its required fields), the clause line, then the fixed next step. Always passes the shown-text checks."""
    return _join(fields.fallback_body(card), fill_card("See {clause_id}, {section_ref}.", card), fields.caveat(card), fields.next_action(card))


def shown_explanation(raw_filled: str, card: dict) -> str:
    """A model text after placeholder filling, with the fixed next step added by code."""
    return _join(raw_filled.rstrip(), fields.caveat(card), fields.next_action(card))


def closing_lines(card: dict, cfg: dict) -> str:
    """Added by code to every draft note: the clause reference rendered from the card, then the DRAFT marker."""
    ref = fill_card(cfg["closing"]["clause_ref"], card)
    return f"{ref}\n{cfg['closing']['draft_marker']}"
