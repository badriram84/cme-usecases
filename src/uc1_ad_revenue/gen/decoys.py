"""Hard-mode decoys: legitimate look-alikes, each with evidence in the source tables."""
from __future__ import annotations

from uc1_ad_revenue.gen.reservations import claim, free  # noqa: F401

import calendar
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from core import gen as coregen
from uc1_ad_revenue.gen.common import (  # noqa: F401
    VENDOR_B,
    vendor_of,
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
from uc1_ad_revenue.gen.contract_sources import _frame, _no_decoys  # noqa: F401


def _plant_decoys(cfg, lms) -> dict:
    """Hard mode only, own rng (seed + 202). Legitimate look-alikes: each looks like a gap on the face of the invoice/delivery
    numbers, and the source tables (makegood, credit memo, amendment, fee waiver, vendor outage) show it is fine. Decoys are
    written to the decoy truth only; the rules never read it. Every decoy line-month is marked used so no gap or noise lands on it."""
    n = max(1, int(round(cfg["hard"]["decoys_per_item"] * cfg["scale"])))
    rng = coregen.make_rng(int(cfg["seed"]) + 202)
    out = _no_decoys()
    counts = {}

    def add(kind, code, lm, why):
        counts[kind] = counts.get(kind, 0) + 1
        out["decoys"].append({"decoy_id": f"{kind}-{counts[kind]:03d}", "order_line_id": lm["line"]["order_line_id"],
                              "invoice_period": lm["ms"].isoformat(), "looks_like_code": code, "why_legit": why})
        claim(lm, "decoy", invoice=True)

    def price(lm, units):
        l = lm["line"]
        return _net(units, l["gross_rate"], l["rate_type"], l["comm"])

    def shuffled(pool):
        return [pool[int(i)] for i in rng.permutation(len(pool))]

    def ok_dig(lm):
        return (_plain(lm) and lm["line"]["channel"] != "linear" and lm["line"]["billing_basis"] != "currency"
                and lm["d3"] and lm["d1"])

    by_line = {}
    for lm in sorted(lms, key=lambda x: x["m"]):
        by_line.setdefault(lm["line"]["idx"], []).append(lm)
    next_cm = [701]

    def cm_id():
        next_cm[0] += 1
        return f"CM-{next_cm[0] - 1}"

    def amended_lines(kind, code, line_ok, tail_ok, apply, why):
        """Amendment decoys: effective on the first day of the month, from the second flight month on; every later month of the line
        is billed on the amended term, so each is a decoy line-month."""
        done = 0
        for _, group in shuffled(list(by_line.items())):
            if done >= n:
                break
            if not line_ok(group[0]["line"]):
                continue
            for pos in range(1, len(group)):
                tail = group[pos:]
                if all(tail_ok(x) for x in tail):
                    apply(tail, tail[0]["ms"])   # effective on the first day of the tail: day-level terms would otherwise reach into the month before
                    for x in tail:
                        add(kind, code, x, why)
                    done += len(tail)
                    break

    def amend_basis(tail, eff):
        out["amend"].append((tail[0]["line"]["order_line_id"], eff, "billing_basis", "3p", "1p"))
        for x in tail:
            x.update(basis_used="1p", billed_units=x["d1"])
            _reprice(x)

    def amend_rate_or_comm(tail, eff):
        l = tail[0]["line"]
        if l["comm"] is not None and rng.random() < 0.5:
            new = l["comm"] + 5.0
            out["amend"].append((l["order_line_id"], eff, "commission", f"{l['comm']:g}", f"{new:g}"))
            for x in tail:
                x["comm_used"] = new
                _reprice(x)
        else:
            new = round(l["gross_rate"] * (1 - float(rng.uniform(0.05, 0.15))), 6)
            out["amend"].append((l["order_line_id"], eff, "rate", f"{l['gross_rate']:g}", f"{new:g}"))
            for x in tail:
                x["rate_used"] = new
                _reprice(x)

    amended_lines("L4_amend", "L4", lambda l: l["billing_basis"] == "3p" and l["channel"] != "linear", ok_dig, amend_basis,
                  "Amendment switched the billing basis to 1P before this month; the invoice follows the amendment")
    amended_lines("L11_amend", "L11", lambda l: l["billing_basis"] != "currency",
                  lambda x: _plain(x) and (x["line"]["channel"] == "linear" or ok_dig(x)), amend_rate_or_comm,
                  "Invoice rate/commission differs from the rate card but matches an amendment effective before this month")

    # L1: under-delivered guaranteed line, covered by a makegood inside its window, or already credited by a credit memo
    for kind, credited in (("L1_makegood", False), ("L1_credit", True)):
        done = 0
        for lm in shuffled([x for x in lms if ok_dig(x) and x["line"]["guarantee_type"] == "guaranteed"]):
            if done >= n:
                break
            l = lm["line"]
            d3 = int(round(lm["booked"] * (1 - float(rng.uniform(0.30, 0.55)))))
            d1 = int(round(d3 / (1 - lm["u"])))
            bu = d1 if l["billing_basis"] == "1p" else d3
            lm.update(d3=d3, d1=d1, billed_units=bu)
            _reprice(lm)
            short = lm["booked"] - bu
            me = _month_end(lm["ms"])
            if credited:
                cid = cm_id()
                out["credit"].append((cid, l["order_line_id"], lm["ms"], me + timedelta(days=10), price(lm, short), None))
                out["mg"].append((l["order_line_id"], float(short), None, None, cid, lm["ms"]))
                add(kind, "L1", lm, "Shortfall settled by a credit memo for the full shortfall value")
            else:
                run = me + timedelta(days=int(rng.integers(5, 26)))
                out["mg"].append((l["order_line_id"], float(short), run, me + timedelta(days=45), None, lm["ms"]))
                add(kind, "L1", lm, "Makegood scheduled inside the allowed window covers the shortfall")
            done += 1

    # L3: gap over 10% where the controlling (billed) 3P count is the higher one
    for lm in shuffled([x for x in lms if ok_dig(x) and x["line"]["billing_basis"] == "3p"])[:n]:
        lm["d1"] = int(round(lm["d3"] * (1 - float(rng.uniform(0.12, 0.25)))))
        add("L3_higher", "L3", lm, "1P/3P gap over 10% but the billed 3P count is the higher one (no revenue at risk)")

    # L3: gap over 10% from days inside a vendor outage (3P kept 10-30% of those days)
    months = sorted({x["ms"] for x in lms})
    per_month = {ms: shuffled([x for x in lms if x["ms"] == ms and ok_dig(x) and x["line"]["billing_basis"] == "3p"
                               and x["act"] >= 28 and vendor_of(cfg, x["line"]["ad_server_line_id"]) == VENDOR]) for ms in months}
    used_windows = set()
    for lm in [x for ms in months for x in per_month[ms][: -(-n // len(months))]][:n]:
        lm["outage"] = (9, 7, float(rng.uniform(0.10, 0.30)))
        used_windows.add(lm["ms"] + timedelta(days=9))
        add("L3_outage", "L3", lm, "1P/3P gap over 10% falls inside a vendor outage window (source data problem, not a leak)")
    out["outage"] = [(VENDOR, s, s + timedelta(days=6)) for s in sorted(used_windows)]
    # the second vendor is down late in every month: it must not clear the first vendor's lines that run on those days
    out["outage"] += [(VENDOR_B, ms + timedelta(days=19), ms + timedelta(days=25)) for ms in months]

    # L10: cancelled inside the notice period, no fee billed, fee waiver signed
    for lm in shuffled([x for x in lms if x["fee"] and x["line"]["special"] == "cancel_inside"])[:n]:
        l = lm["line"]
        lm["fee"] = None
        out["waiver"].append((l["order_line_id"], "cancellation", l["cancelled_date"] + timedelta(days=3)))
        add("L10_waiver", "L10", lm, "Cancelled inside the notice period but a signed fee waiver covers the cancellation fee")

    # credit memo later reversed by a re-bill: the original (wrong-rate) line is credited, then re-billed correctly
    for lm in shuffled([x for x in lms if ok_dig(x)])[:n]:
        l = lm["line"]
        orig_rate = round(l["gross_rate"] * (1 - float(rng.uniform(0.05, 0.15))), 6)
        orig = _net(lm["billed_units"], orig_rate, l["rate_type"], lm["comm_used"])
        a, b = cm_id(), cm_id()
        me = _month_end(lm["ms"])
        out["credit"] += [(a, l["order_line_id"], lm["ms"], me + timedelta(days=3), orig, None),
                          (b, l["order_line_id"], lm["ms"], me + timedelta(days=6), lm["billed_amount"], a)]
        lm["cm"] = {"orig_rate": orig_rate, "orig_amount": orig}
        add("CM_rebill", "L11", lm, "Wrong-rate invoice credited by a credit memo, then re-billed correctly; net billed equals contract")
    return out
