"""U1-4b Part 0: explainer fixes (template default): L2 bonus, L10 single money figure, L12 caveat, multi-month facts table."""
import pandas as pd

from test_uc1_explain import base_row, card as one_card
from uc1_ad_revenue.explain import cards as C, text as T


def _months(code="L1", n=3):
    rows = pd.concat([base_row(code, finding_id=f"F{i}", invoice_period=f"2027-0{i + 1}-01", gap_amt=100.0 * (i + 1)) for i in range(n)], ignore_index=True)
    mf = pd.DataFrame([{"case_key": "ORD-1001-01", "gap_code": code, "invoice_period": f"2027-0{i + 1}-01", "booked": 1000.0, "delivered": 900.0,
                        "billed": 900.0, "billable": 900.0, "gap": 100.0 * (i + 1)} for i in range(n)])
    return rows, mf


def test_multi_month_table_and_text():
    rows, mf = _months()
    c = C.build_card(rows, None, month_facts=mf)
    assert len(c["month_table"]) == 3 and c["month_table"][0]["period"] and c["month_table"][2]["gap"] == "$300.00"
    assert c["values"]["n_months"] == "3"
    t = T.fallback_explanation(c)
    assert "in 3 months" in t and "$600.00" in t and "table" in t


def test_l2_bonus_from_orders():
    c = C.build_card(base_row("L2", bonus_units=250.0))
    assert c["values"]["booked_plus_bonus"] == "1,250"
    assert C.build_card(base_row("L2"))["values"]["booked_plus_bonus"] == "1,000"


def test_l10_money_figure_once():
    c = one_card("L10")
    t = T.fallback_explanation(c)
    assert t.count("$700.00") == 1


def test_l12_caveat_only_when_inferred():
    caveat = "Matched by elimination. Please confirm the order reference."
    assert caveat in T.fallback_explanation(C.build_card(base_row("L12", inferred_match=True)))
    assert caveat not in T.fallback_explanation(C.build_card(base_row("L12", inferred_match=False)))
    assert caveat not in T.fallback_explanation(C.build_card(base_row("L1", inferred_match=True)))
