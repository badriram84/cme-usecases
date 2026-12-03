"""Deterministic text built from a card: the explainer fallback, and the lines code adds to every draft note."""
from core import llm

SAY = {"L1": "{advertiser} line {line_id} was booked for {booked_units} units and delivered {delivered_units}, a difference of {short_units}",
       "L2": "{advertiser} line {line_id} delivered {delivered_units} units against {booked_units} booked, and the invoice billed {short_units} fewer than delivered",
       "L3": "{advertiser} line {line_id} shows a difference of {short_units} units between the ad server and the verification vendor",
       "L4": "{advertiser} line {line_id} was invoiced on a different count than the order names, a difference of {short_units} units",
       "L6": "{advertiser} line {line_id} aired {short_units} spots outside the booked daypart",
       "L10": "{advertiser} line {line_id} was cancelled inside the notice period and no cancellation fee was invoiced",
       "L11": "{advertiser} line {line_id} was invoiced at a rate or commission that differs from the order",
       "L12": "An invoice line for {advertiser} has a missing or wrong order reference",
       "underpaid": "Invoice {invoice_id} was paid {gap_amount} less than billed",
       "overpaid": "Invoice {invoice_id} was paid {gap_amount} more than billed"}


def fill_card(template: str, card: dict) -> str:
    vals = card["values"]
    return llm.fill(template, {p: vals.get(p, "n/a") for p in llm.placeholders(template)})


def fallback_explanation(card: dict) -> str:
    """Plain sentences from the card: what disagrees, by how much, for which month, with the clause. Always passes the shown-text checks."""
    a, b = card["systems_disagree"] or ["one system", "another"]
    parts = [SAY.get(card["rule_code"], "{advertiser} line {line_id} has a gap")
             + " in {invoice_period}.",
             f"The {a} and the {b} do not agree." if a else "",
             "The amount at stake is {gap_amount}" + (", and it is " + ("not " if not card["recoverable"] else "") + "recoverable") + ".",
             "See {clause_id}, {section_ref}."]
    t = " ".join(p for p in parts if p)
    return fill_card(t, card)


def closing_lines(card: dict, cfg: dict) -> str:
    """Added by code to every draft note: the clause reference rendered from the card, then the DRAFT marker."""
    ref = fill_card(cfg["closing"]["clause_ref"], card)
    return f"{ref}\n{cfg['closing']['draft_marker']}"
