"""Payments table with planted overpaid / underpaid truth."""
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


def _payment_frame(cfg, rng, inv, inv_meta, truth, reg):
    """Payments: every invoice paid in full, some in two installments; a few overpaid or underpaid. Payment truth is keyed on an
    invoice's first line, so invoices the registry holds (they carry a decoy line-month) never get a payment plant."""
    # payments: every invoice paid in full, some in two installments; a few overpaid
    t = cfg["targets"]
    n_inv = len(inv_meta)
    n_split = int(min(n_inv, max(0, t["payments"] - n_inv)))
    split = set(int(i) for i in rng.permutation(n_inv)[:n_split])
    over_cfg = cfg["planted"]["overpaid"]
    n_over = max(1, int(round(over_cfg["count"] * cfg["scale"])))
    big = [i for i in range(n_inv) if inv_meta[i]["total"] > 0]
    over = set([int(i) for i in rng.permutation(big) if not reg.invoice_taken(inv_meta[int(i)]["invoice_id"])][:n_over])   # a conflict takes the next one in the same draw
    pays = []
    for i, meta in enumerate(inv_meta):
        pay_end = _month_end(meta["ms"]) + timedelta(days=int(rng.integers(20, 51)))
        total = meta["total"]
        extra = 0.0
        if i in over:
            extra = round(total * float(rng.uniform(over_cfg["pct_min"], over_cfg["pct_max"])) / 100, 2)
            truth.add("overpaid", {"order_line_id": meta["first_line"],
                                   "invoice_period": meta["ms"].isoformat(), "invoice_id": meta["invoice_id"]}, extra,
                      f"Paid {extra:.2f} more than billed on {meta['invoice_id']}")
        amounts = [total]
        dates = [pay_end]
        if i in split:
            a1 = round(total * float(rng.uniform(0.3, 0.7)), 2)
            amounts, dates = [a1, round(total - a1, 2)], [pay_end, pay_end + timedelta(days=int(rng.integers(10, 26)))]
        amounts[-1] = round(amounts[-1] + extra, 2)
        for a, d in zip(amounts, dates):
            pays.append({"payment_date": d, "payer_id": meta["payer"], "amount": a,
                         "remittance_invoice_id": meta["invoice_id"]})
    # underpaid: a few invoices (not overpaid) get their last payment cut by more than tolerance. Drawn after every other
    # payment draw so the rest of the dataset is unchanged.
    under_cfg = cfg["planted"].get("underpaid")
    if under_cfg:
        n_under = int(rng.integers(under_cfg["count_min"], under_cfg["count_max"] + 1))
        pool = [i for i in range(n_inv) if i not in over and inv_meta[i]["total"] >= under_cfg.get("min_invoice_total", 200)]
        shorted = [int(x) for x in rng.permutation(pool) if not reg.invoice_taken(inv_meta[int(x)]["invoice_id"])][:n_under]
        for i in shorted:
            meta = inv_meta[i]
            short = round(meta["total"] * float(rng.uniform(under_cfg["pct_min"], under_cfg["pct_max"])) / 100, 2)
            last = max((p for p in pays if p["remittance_invoice_id"] == meta["invoice_id"]),
                       key=lambda p: p["payment_date"])
            last["amount"] = round(last["amount"] - short, 2)
            truth.add("underpaid", {"order_line_id": meta["first_line"],
                                    "invoice_period": meta["ms"].isoformat(), "invoice_id": meta["invoice_id"]}, short,
                      f"Paid {short:.2f} less than billed on {meta['invoice_id']}")
    if cfg.get("hard_mode") and cfg["hard"].get("edge"):
        from uc1_ad_revenue.gen.payments_edge import plant_edge_underpaid
        plant_edge_underpaid(cfg, pays, inv_meta, truth, over | set(shorted if under_cfg else []), reg)
    for code_row in truth.rows:                 # payment plants reserve their invoice in the one registry
        if code_row.get("invoice_id"):
            reg.reserve_invoice(code_row["invoice_id"], "payments")
    pays.sort(key=lambda r: (r["payment_date"], r["remittance_invoice_id"]))
    for j, p in enumerate(pays):
        p["payment_id"] = f"PAY-{30001 + j}"
    pay = pd.DataFrame(pays)[["payment_id", "payment_date", "payer_id", "amount", "remittance_invoice_id"]]
    return pay
