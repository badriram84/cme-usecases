"""config/uc1/explain_fields.yaml: the facts an explanation must use per rule, the guidance line, the fallback template and the deterministic next step."""
from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml

from core import llm
from uc1_ad_revenue.explain.config import ROOT

BASE = ("gap_amount", "invoice_period", "line_id", "advertiser", "clause_id", "section_ref", "months", "n_months", "invoice_id")   # always on a card when known


@lru_cache(maxsize=2)
def _load(path: str) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def load_fields(path=None) -> dict:
    return _load(str(path or ROOT / "config" / "uc1" / "explain_fields.yaml"))


def required(card: dict, ef: dict | None = None) -> list[str]:
    """The rule's required fields this card carries. An entry "a|b" stays if either is present; a multi-month case is asked for its months."""
    ef, v = ef or load_fields(), card["values"]
    out = [f for f in ef["rules"].get(card["rule_code"], {}).get("fields", []) if any(a in v for a in f.split("|"))]
    if card["n_findings"] > 1 and "months" in v:
        out = ["gap_amount", "n_months", "months"]
    return out


def explain_must(card: dict) -> list[str]:
    """The money figure every explanation states. gap_amount, difference (payments) and fee_amount (L10) are the same figure under three names."""
    return ["gap_amount|difference|fee_amount"]


def alt_names(entries: list[str], card: dict) -> list[str]:
    """Placeholder names the model is told about for the entries (every alternative the card carries)."""
    return [a for e in entries for a in e.split("|") if a in card["values"]]


def guidance(card: dict, ef: dict | None = None) -> str:
    """One line per rule; a multi-month case has no per-month facts on its card, so it gets the multi-month line instead."""
    ef = ef or load_fields()
    return ef["multi_month_guidance"] if card["n_findings"] > 1 else ef["rules"].get(card["rule_code"], {}).get("guidance", "")


def fill_all(template: str, card: dict, extra: dict | None = None) -> str | None:
    """Fill a template from the card's values; None when it names a field the card does not carry."""
    vals = {**card["values"], **(extra or {})}
    need = llm.placeholders(template)
    return llm.fill(template, vals) if all(p in vals for p in need) else None


def fallback_body(card: dict, ef: dict | None = None) -> str:
    ef = ef or load_fields()
    rule = ef["rules"].get(card["rule_code"], {})
    t = None if card["n_findings"] > 1 else fill_all(rule.get("fallback", ""), card)
    return t or fill_all(ef["multi_month_fallback"], card, {"rule_label": card["rule_label"]}) or "A gap was found on this case. The money at stake is " + card["values"]["gap_amount"] + "."


def next_action(card: dict, ef: dict | None = None) -> str:
    """The fixed closing line, rendered by code from the rule's template and the card; a generic line when the card lacks a field it names."""
    ef = ef or load_fields()
    t = fill_all(ef["rules"].get(card["rule_code"], {}).get("next_action", ""), card)
    return t or "Next step: review the evidence rows and decide with the account owner."


def caveat(card: dict, ef: dict | None = None) -> str:
    """A fixed line added by code (never the model): an L12 line matched by elimination must be confirmed by a person."""
    ef = ef or load_fields()
    return ef["labels"]["inferred_caveat"] if card.get("inferred_match") else ""


def example_text(card: dict, ef: dict | None = None) -> str:
    """The per-card example shown to the model: the rule's own fallback sentences written with placeholders (only ones this card has)."""
    ef = ef or load_fields()
    t = ef["rules"].get(card["rule_code"], {}).get("fallback", "")
    if card["n_findings"] > 1 or any(p not in card["values"] for p in llm.placeholders(t)):
        t = ef["multi_month_fallback"].replace("{rule_label}", card["rule_label"])
    return t
