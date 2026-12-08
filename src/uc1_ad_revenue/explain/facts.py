"""Extra card facts per rule (U1-4a.4). Pure Python over the finding's evidence and the order columns of the case base (sql/uc1/cards/10_case_base.sql);
every value is formatted as text here and nothing is estimated: sums, differences and look-ups of values the rules computed, or config."""
from datetime import date, timedelta
from functools import lru_cache

import pandas as pd
import yaml

from uc1_ad_revenue.explain import fields as F
from uc1_ad_revenue.explain.config import ROOT
from uc1_ad_revenue.explain.fmt import MONTHS, money, units


@lru_cache(maxsize=1)
def _windows() -> dict:
    return yaml.safe_load((ROOT / "config" / "uc1" / "tolerance_bands.yaml").read_text(encoding="utf-8")).get("daypart_windows") or {}


def _date(x):
    return date.fromisoformat(str(x)[:10])


def full_date(x) -> str:
    d = _date(x)
    return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"


def rate(x) -> str:
    """A unit rate with at least 2 and at most 4 decimals."""
    t = f"{abs(float(x)):,.4f}".rstrip("0")
    return "$" + t + "0" * max(0, 2 - len(t.split(".")[1]))


def pct(x) -> str:
    return f"{abs(float(x)):.1f}%"


def _has(ev, k):
    return k in ev and ev[k] is not None and not (isinstance(ev[k], float) and pd.isna(ev[k]))


def extra_values(code: str, top, ev: dict, gap_amount: str, ef: dict | None = None) -> dict:
    """The rule's extra fields from one finding (top) and its evidence dict. Only fields whose inputs exist are returned."""
    ef = ef or F.load_fields()
    lab, out = ef["labels"], {}
    basis = lambda k: lab["basis"].get(str(ev[k]), str(ev[k]).replace("_", " "))  # noqa: E731
    if code == "L1":
        out["makegood_status"] = lab["makegood_status"]
        fe = top.get("flight_end")
        if fe is not None and not pd.isna(fe):
            out["makegood_deadline"] = full_date(_date(fe) + timedelta(days=int(ef["params"]["makegood_window_days"])))
    elif code == "L2" and all(_has(ev, k) for k in ("booked_units", "billed_units", "billable_units")):
        bonus = top.get("bonus_units")          # from the orders template (silver_orders.bonus_units); none = no bonus
        bonus = 0.0 if bonus is None or pd.isna(bonus) else float(bonus)
        out.update(booked_plus_bonus=units(float(ev["booked_units"]) + bonus), billed_units=units(ev["billed_units"]),
                   excess_units=units(max(float(ev["billable_units"]) - float(ev["billed_units"]), 0)))
    elif code == "L3" and _has(ev, "controlling_count"):
        out["controlling_count_name"] = basis("controlling_count")
        for k, f in (("first_party_units", "count_1p"), ("third_party_units", "count_3p")):
            if _has(ev, k):
                out[f] = units(ev[k])
        if _has(ev, "gap_pct"):
            out["pct_gap"] = pct(ev["gap_pct"])
    elif code == "L4":
        for k, f in (("order_basis", "basis_in_contract"), ("invoice_basis", "basis_invoiced")):
            if _has(ev, k):
                out[f] = basis(k)
    elif code == "L6":
        if _has(ev, "off_daypart_spots"):
            out["spots_outside_window"] = units(ev["off_daypart_spots"])
        dp, w = top.get("booked_daypart"), _windows()
        if isinstance(dp, str) and dp:
            out["booked_window"] = dp.replace("_", " ") + (f" ({w[dp][0]}:00 to {w[dp][1]}:00)" if dp in w else "")
    elif code == "L10":
        for k, f in (("notice_required_days", "notice_days_required"), ("notice_given_days", "notice_days_given")):
            if _has(ev, k):
                out[f] = f"{int(float(ev[k]))}"
        if _has(ev, "fee_owed"):
            out["fee_amount"] = money(ev["fee_owed"])
    elif code == "L11":
        for k, f, fmt in (("gross_rate", "rate_contract", rate), ("rate_used", "rate_invoiced", rate),
                          ("commission_pct", "commission_contract", pct), ("commission_pct_used", "commission_invoiced", pct)):
            if _has(ev, k):
                out[f] = fmt(ev[k])
    elif code == "L12":
        if ev.get("invoice_id"):
            out["invoice_id"] = str(ev["invoice_id"])
        out["invoice_ref_given"] = str(ev.get("reference") or "").strip() or "(blank)"
        out["mapping_reason"] = lab["mapping_reason"].get(str(ev.get("reason")), str(ev.get("reason", "unmatched")).replace("_", " "))
        if isinstance(top.get("order_line_id"), str) and top.get("order_line_id"):
            out["likely_order_ref"] = top["order_line_id"]
    elif code == "L13":
        if ev.get("doc_file"):
            out["pdf_doc"] = str(ev["doc_file"])
        if _has(ev, "pdf_rate") and _has(ev, "rate_used"):
            out["pdf_rate"], out["billing_rate"] = rate(ev["pdf_rate"]), rate(ev["rate_used"])
        issues = [x for x in (("rate differs from billing" if _has(ev, "pdf_rate") else ""), (f"{int(ev['unmatched_spots'])} spot(s) not in the as-run log" if _has(ev, "unmatched_spots") else "")) if x]
        out["pdf_issue"] = " and ".join(issues)
    elif code in ("underpaid", "overpaid"):
        out["difference"] = gap_amount
        out["payment_terms_note"] = lab["payment_terms_note"][code]
    return out
