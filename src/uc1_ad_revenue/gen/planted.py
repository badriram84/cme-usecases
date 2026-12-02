"""Planted revenue gaps L1..L12 (truth from generator parameters)."""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from core import gen as coregen
from uc1_ad_revenue.gen.common import (  # noqa: F401
    ADVERTISER_SUFFIX,
    AGENCY_NAMES,
    CONFIG_PATH,
    DAYPARTS,
    DAYPART_RATE,
    DECOY_COLUMNS,
    Dataset,
    PRODUCTS,
    PlantedGaps,
    REPO_ROOT,
    STATIONS,
    TABLES,
    TRUTH_COLUMNS,
    VENDOR,
    _amount,
    _dim,
    _fmt,
    _largest_remainder,
    _month_end,
    _month_starts,
    _net,
    _plain,
    _reprice,
    _select,
    load_gen_config,
    split_int,
)


def _plant_all(cfg, rng, lms, truth):
    total = sum(lm["billed_amount"] for lm in lms)
    budget_total = cfg["planted"]["target_pct"] / 100 * total
    weights = cfg["planted"]["weights"]
    dig = [lm for lm in lms if lm["line"]["channel"] != "linear" and _plain(lm)
           and lm["line"]["billing_basis"] != "currency"]
    lin = [lm for lm in lms if lm["line"]["channel"] == "linear" and _plain(lm)]
    plain_all = [lm for lm in lms if _plain(lm) and lm["line"]["billing_basis"] != "currency"]

    def price(lm, units):
        l = lm["line"]
        return _net(units, l["gross_rate"], l["rate_type"], l["comm"])

    def record(code, lm, gap, desc):
        truth.add(code, {"order_line_id": lm["line"]["order_line_id"],
                         "invoice_period": lm["ms"].isoformat()}, round(gap, 2), desc)

    # L1: under-delivery on a guaranteed line, no makegood
    cands = []
    for lm in dig:
        l = lm["line"]
        if l["guarantee_type"] != "guaranteed":
            continue
        f = float(rng.uniform(0.30, 0.55))
        d3 = int(round(lm["booked"] * (1 - f)))
        d1 = int(round(d3 / (1 - lm["u"])))
        bu = d1 if l["billing_basis"] == "1p" else d3
        cands.append({"lm": lm, "gap": price(lm, lm["booked"] - bu), "d3": d3, "d1": d1, "bu": bu, "f": f})
    for c in _select(cands, weights["L1"] * budget_total, rng):
        lm = c["lm"]
        lm.update(d3=c["d3"], d1=c["d1"], billed_units=c["bu"])
        _reprice(lm)
        record("L1", lm, c["gap"], f"Guaranteed line delivered {100 * (1 - c['f']):.0f}% of booked in "
               f"{_fmt(lm['ms'])}; no makegood scheduled")

    # L2: over-delivery not billed (billed at booked units)
    cands = []
    for lm in dig:
        l = lm["line"]
        if l["guarantee_type"] != "guaranteed":
            continue
        p = float(rng.uniform(1.15, 1.45))
        d3 = int(round(lm["booked"] * p))
        d1 = int(round(d3 / (1 - lm["u"])))
        basis_units = d1 if l["billing_basis"] == "1p" else d3
        cands.append({"lm": lm, "gap": price(lm, basis_units - lm["booked"]), "d3": d3, "d1": d1, "p": p})
    for c in _select(cands, weights["L2"] * budget_total, rng):
        lm = c["lm"]
        lm.update(d3=c["d3"], d1=c["d1"], billed_units=lm["booked"])
        _reprice(lm)
        record("L2", lm, c["gap"], f"Delivered {100 * c['p']:.0f}% of booked in {_fmt(lm['ms'])}; "
               "billed at booked units, over-delivery not billed")

    # L3: 1P vs 3P gap over 10% (1P inflated; 3P stays at the normal level)
    cands = []
    for lm in dig:
        if lm["line"]["billing_basis"] != "3p":      # a leak only where the controlling (billed) count is the lower one: 3P here
            continue
        g = float(rng.uniform(0.12, 0.25))
        d1 = int(round(lm["d3"] / (1 - g)))
        l = lm["line"]
        bu = d1 if l["billing_basis"] == "1p" else lm["d3"]
        cands.append({"lm": lm, "gap": price(lm, d1 - lm["d3"]), "d1": d1, "bu": bu, "g": g})
    for c in _select(cands, weights["L3"] * budget_total, rng):
        lm = c["lm"]
        lm.update(d1=c["d1"], billed_units=c["bu"])
        _reprice(lm)
        record("L3", lm, c["gap"], f"First-party count {100 * c['g']:.0f}% above third-party "
               f"in {_fmt(lm['ms'])}")

    # L4: billed on 1P when the order says 3P
    cands = [{"lm": lm, "gap": price(lm, lm["d1"] - lm["d3"])} for lm in dig
             if lm["line"]["billing_basis"] == "3p"]
    for c in _select(cands, weights["L4"] * budget_total, rng):
        lm = c["lm"]
        lm.update(basis_used="1p", billed_units=lm["d1"])
        _reprice(lm)
        record("L4", lm, c["gap"], f"Order says 3P but invoice used 1P count in {_fmt(lm['ms'])}")

    # L6: spots aired outside the booked daypart
    cands = []
    for lm in lin:
        k = max(1, int(round(lm["billed_units"] * float(rng.uniform(0.10, 0.35)))))
        cands.append({"lm": lm, "gap": price(lm, k), "k": k})
    for c in _select(cands, weights["L6"] * budget_total, rng):
        lm = c["lm"]
        lm["k_off"] = c["k"]
        record("L6", lm, c["gap"], f"{c['k']} spots aired outside booked daypart "
               f"{lm['line']['daypart']} in {_fmt(lm['ms'])}")

    # L10: cancellation inside the notice period. Candidates are the pre-built inside-notice
    # lines; the chosen ones are not billed a fee, the rest are billed it (normal behaviour).
    cands = []
    for lm in lms:
        l = lm["line"]
        if l["special"] != "cancel_inside" or lm["ms"] != date(l["stop"].year, l["stop"].month, 1):
            continue
        flight_days = (l["end_date"] - l["start_date"]).days + 1
        daily = _net(l["booked_units"], l["gross_rate"], l["rate_type"], l["comm"]) / flight_days
        fee = round(daily * (l["notice_days"] - l["given"]), 2)
        cands.append({"lm": lm, "gap": fee})
    chosen = _select(cands, weights["L10"] * budget_total, rng)
    chosen_ids = {id(c) for c in chosen}
    for c in cands:
        if id(c) in chosen_ids:
            l = c["lm"]["line"]
            record("L10", c["lm"], c["gap"], f"Cancelled {l['given']} days before stop; {l['notice_days']}-day "
                   "notice required; cancellation fee not billed")
        else:
            c["lm"]["fee"] = c["gap"]

    # L11: wrong rate or commission on the invoice (underbilled)
    cands = []
    for lm in plain_all:
        l = lm["line"]
        if rng.random() < 0.5:
            r = round(l["gross_rate"] * (1 - float(rng.uniform(0.05, 0.15))), 6)
            new = _net(lm["billed_units"], r, l["rate_type"], lm["comm_used"])
            cands.append({"lm": lm, "gap": round(lm["billed_amount"] - new, 2), "rate": r, "comm": None})
        else:
            cu = (l["comm"] or 0.0) + 5.0
            new = _net(lm["billed_units"], l["gross_rate"], l["rate_type"], cu)
            cands.append({"lm": lm, "gap": round(lm["billed_amount"] - new, 2), "rate": None, "comm": cu})
    for c in _select(cands, weights["L11"] * budget_total, rng):
        lm = c["lm"]
        if c["rate"] is not None:
            lm["rate_used"] = c["rate"]
            what = f"rate {c['rate']} instead of {lm['line']['gross_rate']}"
        else:
            lm["comm_used"] = c["comm"]
            what = f"commission {c['comm']}% instead of {lm['line']['comm'] or 0}%"
        _reprice(lm)
        lm["billable_amount"] = lm["billed_amount"] + c["gap"]
        record("L11", lm, c["gap"], f"Invoice applied {what} in {_fmt(lm['ms'])}")

    # L12: invoice line with missing or wrong order reference
    cands = [{"lm": lm, "gap": lm["billed_amount"]} for lm in plain_all]
    for c in _select(cands, weights["L12"] * budget_total, rng):
        lm = c["lm"]
        blank = rng.random() < 0.5
        lm["ref"] = None if blank else f"{lm['line']['order_id']}-99"
        record("L12", lm, c["gap"], ("Order reference missing" if blank else f"Order reference wrong "
               f"({lm['ref']})") + f" on invoice line for {_fmt(lm['ms'])}")
