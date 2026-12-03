"""The two evaluation sets. Dev: 20 cases written before any run from generator truth (config/uc1/explain_dev.yaml: expected rule code, gap $ and clause_id),
used for prompt fixes. Gate: the next gate_size cases by priority once the dev cases are removed, never used for fixes, judged once."""
from pathlib import Path

import yaml

from uc1_ad_revenue.explain.config import ROOT


def load_dev(cfg: dict) -> list[dict]:
    return yaml.safe_load((ROOT / cfg["sets"]["dev_file"]).read_text(encoding="utf-8"))["cases"]


def resolve_dev(dev: list[dict], cards: list[dict], base) -> dict:
    """{dev id: card or None}. A dev case resolves to the case whose findings include its rule code on its order line + month (payment codes: invoice)."""
    by_card = {(c["case_key"], c["rule_code"]): c for c in cards}
    out = {}
    for d in dev:
        if d["code"] in ("underpaid", "overpaid"):
            m = base[(base["gap_code"] == d["code"]) & (base["invoice_id"] == d["invoice_id"])]
        else:
            m = base[(base["gap_code"] == d["code"]) & (base["order_line_id"] == d["order_line_id"])
                     & (base["invoice_period"].astype(str).str[:10] == d["invoice_period"])]
        out[d["id"]] = by_card.get((m.iloc[0]["case_key"], d["code"])) if len(m) else None
    return out


def select_gate(cards: list[dict], dev_cards: list[dict], n: int) -> list[dict]:
    """The next n cards by priority (cards is sorted high to low), skipping the dev cases."""
    skip = {(c["case_key"], c["rule_code"]) for c in dev_cards if c}
    return [c for c in cards if (c["case_key"], c["rule_code"]) not in skip][:n]
