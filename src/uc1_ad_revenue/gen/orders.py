"""Order lines, flight months and the orders table."""
from __future__ import annotations

from uc1_ad_revenue.gen.reservations import attach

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


def _build_lines(cfg, rng):
    t = cfg["targets"]
    months = _month_starts(cfg["period"]["start"], cfg["period"]["end"])
    agencies = [{"id": f"AGY-{i + 1:02d}", "name": AGENCY_NAMES[i % len(AGENCY_NAMES)]}
                for i in range(t["agencies"])]
    bases = list(coregen.COMPANIES)
    advertisers = []
    for i in range(t["advertisers"]):
        name = f"{bases[i % len(bases)]} {ADVERTISER_SUFFIX[(i // len(bases)) % len(ADVERTISER_SUFFIX)]}"
        ag = agencies[int(rng.integers(len(agencies)))] if rng.random() < 0.7 else None
        advertisers.append({"id": f"ADV-{i + 1:03d}", "name": name, "agency": ag})

    n_orders, n_lines = t["orders"], t["order_lines"]
    n_months = _largest_remainder({int(k): v for k, v in cfg["months_mix"].items()}, n_orders)
    rng.shuffle(n_months)
    lines_per = np.full(n_orders, n_lines // n_orders)
    lines_per[rng.permutation(n_orders)[: n_lines % n_orders]] += 1

    mix = cfg["channel_mix"]
    n_lin = int(round(mix["linear"] * n_lines))
    n_ctv = int(round(mix["ctv"] * n_lines))
    channels = ["linear"] * n_lin + ["ctv"] * n_ctv + ["digital_video"] * (n_lines - n_lin - n_ctv)
    rng.shuffle(channels)

    lines, k, as_seq = [], 0, 0
    for oi in range(n_orders):
        adv = advertisers[int(rng.integers(len(advertisers)))]
        ag = adv["agency"]
        nm = int(n_months[oi])
        s_idx = 0 if nm == 3 else int(rng.integers(0, 3 - nm + 1))
        mi = list(range(s_idx, s_idx + nm))
        start, end = months[mi[0]], _month_end(months[mi[-1]])
        order_id = f"ORD-{1001 + oi}"
        comm = float(rng.choice([15, 15, 15, 12, 10])) if ag else None
        for li in range(int(lines_per[oi])):
            ch = channels[k]
            k += 1
            linear = ch == "linear"
            dp = coregen.pick(rng, list(DAYPARTS)) if linear else None
            if linear:
                rate, basis, unit_type, rate_type = (
                    round(DAYPART_RATE[dp] * float(rng.uniform(0.7, 1.3)), 2), "1p", "spots", "unit")
                units_m = None
            else:
                lo, hi = (400_000, 2_000_000) if ch == "ctv" else (300_000, 1_500_000)
                rate = round(float(rng.uniform(18, 42) if ch == "ctv" else rng.uniform(6, 18)), 2)
                basis = str(rng.choice(["1p", "3p", "currency"], p=[0.40, 0.54, 0.06]))
                unit_type, rate_type = "impressions", "cpm"
                units_m = int(round(float(rng.uniform(lo, hi)) / 1000) * 1000)
                as_seq += 1
            notice = None if rng.random() < 0.1 else int(rng.choice([14, 30], p=[0.6, 0.4]))
            lines.append({
                "order_id": order_id, "order_line_id": f"{order_id}-{li + 1:02d}",
                "advertiser_id": adv["id"], "advertiser_name": adv["name"],
                "agency_id": ag["id"] if ag else None, "agency_name": ag["name"] if ag else None,
                "channel": ch, "product": coregen.pick(rng, PRODUCTS[ch]),
                "guarantee_type": "guaranteed" if rng.random() < (0.7 if linear else 0.65) else "non_guaranteed",
                "billing_basis": basis, "unit_type": unit_type, "gross_rate": rate, "rate_type": rate_type,
                "start_date": start, "end_date": end, "comm": comm,
                "notice_days": notice, "cancelled_date": None,
                "ad_server_line_id": None if linear else f"AS-{50000 + as_seq}",
                "mi": mi, "units_m": units_m, "daypart": dp,
                "station": coregen.pick(rng, STATIONS) if linear else None,
                "noise": float(rng.uniform(cfg["noise_pct"]["min"], cfg["noise_pct"]["max"])) / 100,
                "w": float(rng.uniform(0.6, 1.4)), "special": None, "stop": None, "given": None,
                "idx": len(lines)})
    return months, agencies, advertisers, lines


def _assign_special(cfg, rng, lines):
    """Cancelled lines (inside notice = candidates for L10; clean = proper notice) and makegood lines."""
    n_lines = len(lines)
    elig = [l for l in lines if len(l["mi"]) >= 2]
    n_cancel = min(len(elig), max(3, int(round(0.06 * n_lines))))
    pick = [elig[int(i)] for i in rng.permutation(len(elig))[:n_cancel]]
    n_inside = max(2, int(round(0.6 * n_cancel)))
    for j, l in enumerate(pick):
        inside = j < n_inside
        n = l["notice_days"] or int(rng.choice([14, 30]))
        l["notice_days"] = n
        given = int(rng.integers(2, n - 3)) if inside else n + int(rng.integers(0, 11))
        lo = l["start_date"] + timedelta(days=max(25, given + 1))
        hi = l["end_date"] - timedelta(days=1)
        lo = min(lo, hi)
        stop = lo + timedelta(days=int(rng.integers(0, (hi - lo).days + 1)))
        l.update(special="cancel_inside" if inside else "cancel_clean", stop=stop, given=given,
                 cancelled_date=stop - timedelta(days=given))
    mg = [l for l in lines if l["special"] is None and l["channel"] != "linear"
          and l["guarantee_type"] == "guaranteed" and l["billing_basis"] != "currency"
          and len(l["mi"]) >= 2]
    n_mg = min(len(mg), max(2, int(round(0.035 * n_lines))))
    for i in rng.permutation(len(mg))[:n_mg]:
        mg[int(i)]["special"] = "makegood"


def _build_line_months(cfg, rng, months, lines):
    """One record per (line, month) with contract-correct delivery and billing."""
    t = cfg["targets"]
    # active days per month (a cancelled line stops delivering on its stop date)
    for l in lines:
        l["act"] = []
        for m in l["mi"]:
            ms = months[m]
            if l["stop"] and l["stop"] < ms:
                continue
            l["act"].append((m, l["stop"].day if l["stop"] and l["stop"] <= _month_end(ms) else _dim(ms)))
    # linear spots per day, scaled so booked spots total the target
    lin = [l for l in lines if l["channel"] == "linear"]
    pre_share = 0.0075
    target_booked = t["spots"] / (1 + pre_share)
    denom = sum(l["w"] * sum(a for _, a in l["act"]) for l in lin) or 1.0
    for l in lin:
        flight_days = (l["end_date"] - l["start_date"]).days + 1
        l["booked_units"] = int(round(target_booked * l["w"] / denom * flight_days))
    for l in lines:
        if l["channel"] != "linear":
            l["booked_units"] = l["units_m"] * len(l["mi"])

    lms = []
    for l in lines:
        full = (split_int(l["booked_units"], [_dim(months[m]) for m in l["mi"]])
                if l["channel"] == "linear" else [l["units_m"]] * len(l["mi"]))
        full = dict(zip(l["mi"], full))
        mg_short = 0
        for pos, (m, act) in enumerate(l["act"]):
            ms = months[m]
            booked = int(round(full[m] * act / _dim(ms)))
            lm = {"line": l, "m": m, "ms": ms, "act": act, "booked": booked,
                  "n_pre": 0, "k_off": 0, "fee": None, "ref": l["order_line_id"],
                  "rate_used": l["gross_rate"], "comm_used": l["comm"], "basis_used": l["billing_basis"],
                  "d1": None, "d3": None, "mg_units": 0}
            if l["channel"] == "linear":
                lm["billed_units"] = booked
                if rng.random() < 0.30:
                    lm["n_pre"] = max(1, int(round(booked * float(rng.uniform(0.015, 0.04)))))
            else:
                if l["special"] == "makegood" and pos < len(l["act"]) - 1 and pos == 0:
                    p = float(rng.uniform(0.85, 0.92))
                    mg_short = int(round(booked * (1 - p)))
                    lm["mg_units"], lm["mg_pending"] = 0, True
                elif l["guarantee_type"] == "guaranteed":
                    p = float(rng.uniform(1.00, 1.03))
                else:
                    p = float(rng.uniform(0.80, 1.05))
                d3 = int(round(booked * p))
                if l["special"] == "makegood" and pos == 1 and mg_short:
                    d3 += mg_short           # makegood delivery in the following month
                    lm["mg_units"] = mg_short
                lm["u"] = min(0.04, max(0.01, l["noise"] + float(rng.uniform(-0.0025, 0.0025))))
                lm["d3"] = d3
                lm["d1"] = int(round(d3 / (1 - lm["u"])))
                lm["billed_units"] = (lm["d1"] if l["billing_basis"] == "1p" else
                                      lm["d3"] if l["billing_basis"] == "3p" else booked)
            lms.append(lm)
    for lm in lms:
        _reprice(lm)
    attach(lms)                 # one reservation registry for every plant module
    return lms


# --------------------------------------------------------------------------- tables
def _orders_frame(lines):
    cols = ["order_id", "order_line_id", "advertiser_id", "advertiser_name", "agency_id", "agency_name",
            "channel", "product", "guarantee_type", "billing_basis", "booked_units", "unit_type",
            "gross_rate", "rate_type", "start_date", "end_date", "agency_commission_pct",
            "cancellation_notice_days", "cancelled_date", "ad_server_line_id"]
    rows = [[l["order_id"], l["order_line_id"], l["advertiser_id"], l["advertiser_name"], l["agency_id"],
             l["agency_name"], l["channel"], l["product"], l["guarantee_type"], l["billing_basis"],
             float(l["booked_units"]), l["unit_type"], l["gross_rate"], l["rate_type"], l["start_date"],
             l["end_date"], l["comm"], l["notice_days"], l["cancelled_date"], l["ad_server_line_id"]]
            for l in lines]
    df = pd.DataFrame(rows, columns=cols)
    df["cancellation_notice_days"] = pd.array(df["cancellation_notice_days"], dtype="Int64")
    df["agency_commission_pct"] = df["agency_commission_pct"].astype(float)
    return df
