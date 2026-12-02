"""Invoices (and the station invoice PDFs inputs)."""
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


def _invoice_frame(cfg, rng, lms):
    groups = {}
    for lm in sorted(lms, key=lambda x: (x["line"]["order_id"], x["m"], x["line"]["idx"])):
        groups.setdefault((lm["line"]["order_id"], lm["m"]), []).append(lm)
    inv_rows, inv_meta = [], []
    for (order_id, m), items in groups.items():
        inv_id = f"INV-{items[0]['ms'].strftime('%Y%m')}-{order_id[4:]}"
        seq, total, first = 0, 0.0, None
        pend = []
        for lm in items:
            l = lm["line"]
            seq += 1
            cm = lm.get("cm")
            if cm:     # original invoice line (wrong rate), the credit memo line reversing it, then the re-bill (the line below)
                for flag in (False, True):
                    inv_rows.append({
                        "invoice_id": inv_id, "invoice_line_id": f"{inv_id}-{seq:02d}", "order_line_id": lm["ref"],
                        "agency_id": l["agency_id"], "period_start": lm["ms"], "period_end": _month_end(lm["ms"]),
                        "billed_units": float(lm["billed_units"]), "billed_amount": cm["orig_amount"],
                        "billing_basis_used": lm["basis_used"], "rate_used": cm["orig_rate"],
                        "commission_pct_used": lm["comm_used"], "credit_memo_flag": flag})
                    total += -cm["orig_amount"] if flag else cm["orig_amount"]
                    seq += 1
            billed = round(lm["billed_amount"] + lm.get("round_delta", 0.0), 2) if lm.get("round_delta") else lm["billed_amount"]   # noise: rounding
            inv_rows.append({
                "invoice_id": inv_id, "invoice_line_id": f"{inv_id}-{seq:02d}", "order_line_id": lm["ref"],
                "agency_id": l["agency_id"], "period_start": lm["ms"], "period_end": _month_end(lm["ms"]),
                "billed_units": float(lm["billed_units"]), "billed_amount": billed,
                "billing_basis_used": lm["basis_used"], "rate_used": lm["rate_used"],
                "commission_pct_used": lm["comm_used"], "credit_memo_flag": False})
            total += billed
            if first is None or billed > first[1]:
                first = (l["order_line_id"], billed)
            if lm["fee"]:
                seq += 1
                inv_rows.append({
                    "invoice_id": inv_id, "invoice_line_id": f"{inv_id}-{seq:02d}",
                    "order_line_id": l["order_line_id"], "agency_id": l["agency_id"],
                    "period_start": lm["ms"], "period_end": _month_end(lm["ms"]), "billed_units": None,
                    "billed_amount": lm["fee"], "billing_basis_used": "currency", "rate_used": None,
                    "commission_pct_used": l["comm"], "credit_memo_flag": False})
                total += lm["fee"]
        inv_meta.append({"invoice_id": inv_id, "total": round(total, 2), "ms": items[0]["ms"],
                         "payer": items[0]["line"]["agency_id"] or items[0]["line"]["advertiser_id"],
                         "first_line": first[0]})
    inv = pd.DataFrame(inv_rows)
    inv["billed_units"] = inv["billed_units"].astype(float)
    return inv, inv_meta


def _station_invoices(cfg, as_run, lms, n):
    """Pick linear line-months to print as station invoices (data for the PDFs)."""
    out = []
    linear = [lm for lm in lms if lm["line"]["channel"] == "linear" and lm["billed_units"] > 0]
    step = max(1, len(linear) // max(1, n))
    for lm in linear[::step][:n]:
        l = lm["line"]
        rows = as_run[(as_run["order_line_id"] == l["order_line_id"]) &
                      (as_run["air_datetime"] >= pd.Timestamp(lm["ms"])) &
                      (as_run["air_datetime"] < pd.Timestamp(_month_end(lm["ms"]) + timedelta(days=1)))]
        out.append({"invoice_no": f"STN-{len(out) + 1:04d}", "station": l["station"],
                    "advertiser": l["advertiser_name"], "order_line_id": l["order_line_id"],
                    "period_start": lm["ms"], "period_end": _month_end(lm["ms"]),
                    "rate": l["gross_rate"], "commission": l["comm"] or 0.0,
                    "spots": rows.reset_index(drop=True), "billed_units": lm["billed_units"],
                    "net_amount": lm["billed_amount"]})
    return out
