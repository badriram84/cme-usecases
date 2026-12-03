"""Hard-mode edge bands and the generator noise self-check. New noise types register in noise_types.py."""
from __future__ import annotations

from uc1_ad_revenue.gen.reservations import claim, free  # noqa: F401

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


# --------------------------------------------------------------------------- hard mode
def _set_p1_gap(lm, g):
    """Set the first-party count so (1P - 3P) / 1P = g; a 1P-basis line is billed on the new count."""
    lm["d1"] = int(round(lm["d3"] / (1 - g)))
    if lm["line"]["billing_basis"] == "1p":
        lm["billed_units"] = lm["d1"]
    _reprice(lm)


def _apply_hard(cfg, lms, truth) -> dict:
    """Hard mode only. Own rng (seed + 101), so clean mode draws are untouched. Two edge bands around the 10% 1P-vs-3P trigger:
    9.0-9.9% is normal noise (must not be flagged); 10.1-11% is a real L3 gap (planted, computed from these parameters)."""
    h = cfg["hard"]
    rng = coregen.make_rng(int(cfg["seed"]) + 101)
    pool = [lm for lm in lms if lm["line"]["channel"] != "linear" and _plain(lm)
            and lm["line"]["billing_basis"] == "3p" and lm["d3"]]
    order = [int(i) for i in rng.permutation(len(pool))]
    n_noise = int(round(h["edge_noise_share"] * len(pool)))
    n_l3 = int(round(h["edge_l3_share"] * len(pool)))
    for i in order[:n_noise]:
        lm = pool[i]
        claim(lm, "noise")
        _set_p1_gap(lm, float(rng.uniform(*h["edge_noise_band"])) / 100)
    for i in order[n_noise:n_noise + n_l3]:
        lm = pool[i]
        g = float(rng.uniform(*h["edge_l3_band"])) / 100
        claim(lm, "noise")
        _set_p1_gap(lm, g)
        l = lm["line"]
        truth.add("L3", {"order_line_id": l["order_line_id"], "invoice_period": lm["ms"].isoformat()},
                  round(_net(lm["d1"] - lm["d3"], l["gross_rate"], l["rate_type"], l["comm"]), 2),
                  f"First-party count {100 * g:.1f}% above third-party in {_fmt(lm['ms'])} (edge band)")
    return {"edge_noise_lines": n_noise, "edge_l3_planted": n_l3}


def _noise_self_check(lms, truth) -> int:
    """Generator checks its own output: a line nothing was planted on whose normal noise alone crosses a contract threshold
    (L3: 1P/3P gap over 10%; L1: guaranteed shortfall beyond rounding) is written to truth with source = noise."""
    n = 0
    for lm in lms:
        l = lm["line"]
        if not free(lm) or l["special"] is not None or lm["d1"] is None or l["channel"] == "linear":
            continue
        key = {"order_line_id": l["order_line_id"], "invoice_period": lm["ms"].isoformat()}
        net = lambda u: round(_net(u, l["gross_rate"], l["rate_type"], l["comm"]), 2)
        ctrl, other = (lm["d3"], lm["d1"]) if l["billing_basis"] == "3p" else (lm["d1"], lm["d3"])   # controlling count is lower than the other
        if l["billing_basis"] in ("1p", "3p") and other and (other - ctrl) / other > 0.10:
            truth.add_noise("L3", key, net(other - ctrl), "Normal noise alone gives a controlling-vs-other count gap over 10%")
            n += 1
        delivered = lm["d1"] if l["billing_basis"] == "1p" else lm["d3"]
        if l["guarantee_type"] == "guaranteed" and l["cancelled_date"] is None and lm["booked"] - delivered > 1                 and delivered < lm["booked"]:
            truth.add_noise("L1", key, net(lm["booked"] - delivered), "Normal noise alone leaves a guaranteed line short")
            n += 1
    return n
