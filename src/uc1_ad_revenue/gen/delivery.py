"""Delivery files: 1P ad server, 3P verification, as-run, makegoods."""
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


def _delivery_frames(cfg, rng, lms):
    splits = int(cfg["delivery_splits"])
    d1_parts, d3_parts = [], []
    for lm in lms:
        if lm["d1"] is None:
            continue
        asid = lm["line"]["ad_server_line_id"]
        days = [lm["ms"] + timedelta(days=i) for i in range(lm["act"])]
        n = len(days) * splits
        a1 = split_int(lm["d1"], rng.gamma(6.0, size=n)).reshape(len(days), splits)
        day1 = a1.sum(axis=1)
        clicks = (a1.reshape(-1) * rng.uniform(0.001, 0.006, size=n)).astype(np.int64)
        d1_parts.append(pd.DataFrame({"date": np.repeat(np.array(days, dtype=object), splits),
                                      "ad_server_line_id": asid,
                                      "placement_id": np.tile([f"{asid}-P{k + 1}" for k in range(splits)], len(days)),
                                      "impressions": a1.reshape(-1),
                                      "clicks": clicks}))
        meas = split_int(lm["d3"], day1 * rng.uniform(0.99, 1.01, size=len(days)) + 1e-9)
        if lm.get("outage"):                      # hard-mode decoy: the vendor was down, 3P kept only a share of those days
            o0, on, keep = lm["outage"]
            meas[o0:o0 + on] = (meas[o0:o0 + on] * keep).astype(np.int64)
        d3_parts.append(pd.DataFrame({
            "date": np.array(days, dtype=object), "ad_server_line_id": asid, "measured_impressions": meas,
            "ivt_impressions": (meas * rng.uniform(0.004, 0.02, size=len(days))).astype(np.int64),
            "viewable_impressions": (meas * rng.uniform(0.55, 0.80, size=len(days))).astype(np.int64)}))
    d1 = pd.concat(d1_parts, ignore_index=True)
    d3 = pd.concat(d3_parts, ignore_index=True)
    for df, cols in ((d1, ["impressions", "clicks"]),
                     (d3, ["measured_impressions", "ivt_impressions", "viewable_impressions"])):
        for c in cols:
            df[c] = pd.array(df[c], dtype="Int64")
    return d1, d3


def _as_run_frame(rng, lms):
    parts, mg_rows = [], []
    seq_ad = 0
    for lm in lms:
        l = lm["line"]
        if l["channel"] != "linear" or lm["billed_units"] <= 0:
            continue
        n_book, n_pre = lm["billed_units"], lm["n_pre"]
        n = n_book + n_pre
        status = np.array(["aired"] * (n_book - n_pre) + ["makegood"] * n_pre + ["preempted"] * n_pre)
        day = rng.integers(0, lm["act"], size=n)
        aired = np.array([l["daypart"]] * n, dtype=object)
        if lm["k_off"]:
            ok = np.where(status == "aired")[0]
            off = rng.permutation(ok)[: lm["k_off"]]
            others = [d for d in DAYPARTS if d != l["daypart"]]
            aired[off] = [others[int(i)] for i in rng.integers(len(others), size=len(off))]
        hours = np.array([int(rng.integers(*DAYPARTS[d])) for d in aired])
        secs = (day * 86400 + hours * 3600 + rng.integers(0, 60, size=n) * 60 + rng.integers(0, 60, size=n))
        ts = pd.Timestamp(lm["ms"]) + pd.to_timedelta(secs, unit="s")
        creatives = [f"AD-{100 + (l['idx'] * 3 + j) % 900}" for j in range(3)]
        parts.append(pd.DataFrame({
            "air_datetime": ts, "station": l["station"], "order_line_id": l["order_line_id"],
            "ad_id": [creatives[int(i)] for i in rng.integers(3, size=n)],
            "daypart_booked": l["daypart"], "daypart_aired": aired, "status": status,
            "spot_rate": float(l["gross_rate"])}))
        if n_pre:
            mg_rows.append((l["order_line_id"], n_pre,
                            (lm["ms"] + timedelta(days=int(day.max()))).isoformat()))
    df = pd.concat(parts, ignore_index=True).sort_values(["station", "air_datetime"], kind="stable")
    return df.reset_index(drop=True), mg_rows


def _makegoods_frame(lms, linear_mg, extra_mg=()):
    rows = []
    for lm in lms:
        if lm["mg_units"]:       # delivered in the month after the shortfall
            rows.append((lm["line"]["order_line_id"], float(lm["mg_units"]), lm["ms"] + timedelta(days=10),
                         (lm["ms"] - timedelta(days=1)).replace(day=1)))
    for line_id, n, d in linear_mg:
        rows.append((line_id, float(n), pd.Timestamp(d).date(), pd.Timestamp(d).date().replace(day=1)))
    rows = [(r[0], r[1], r[2], r[2] + timedelta(days=20), None, r[3]) for r in rows]   # window end: 20 days after the run date
    rows += list(extra_mg)             # decoy makegoods: (line, units, scheduled | None, window_end | None, credit_memo_id | None, shortfall_period)
    rows.sort(key=lambda r: (r[0], r[2] or date.max))
    return pd.DataFrame([(f"MG-{501 + i}",) + r for i, r in enumerate(rows)],
                        columns=["makegood_id", "order_line_id", "units", "scheduled_date", "window_end_date", "credit_memo_id",
                                 "shortfall_period"])[
        ["makegood_id", "order_line_id", "units", "scheduled_date", "window_end_date", "shortfall_period", "credit_memo_id"]]
