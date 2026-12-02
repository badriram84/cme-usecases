"""Contract source tables (amendments, waivers, credit memos, outages): columns and frame helpers."""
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



AMEND_COLS = ["order_line_id", "effective_date", "field", "old_value", "new_value"]
WAIVER_COLS = ["order_line_id", "waiver_type", "signed_date"]
CREDIT_COLS = ["credit_memo_id", "order_line_id", "invoice_period", "credit_date", "amount", "reverses_credit_memo_id"]
OUTAGE_COLS = ["vendor", "start_date", "end_date"]


def _frame(rows, cols):
    df = pd.DataFrame(rows, columns=cols)
    if "amount" in cols:
        df["amount"] = df["amount"].astype(float)
    return df


def _no_decoys():
    return {k: [] for k in ("decoys", "amend", "waiver", "credit", "outage", "mg")}
