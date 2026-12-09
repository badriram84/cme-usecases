"""Build the synthetic UC1 dataset (one quarter) in memory, with planted revenue gaps.

Money maths is plain Python. Contract terms: a line is billed on its basis count
(1p = ad server / as-run count, 3p = verification count, currency = booked amount) at
gross_rate, less agency commission: billed = units * gross_rate * (1 - commission/100); cpm rates
are per thousand impressions. Normal data bills exactly that.

Planted gaps (codes in config/uc1/gen.yaml) are chosen against a dollar budget so they
total about `planted.target_pct` of billings. expected_gap_amt is the money at stake
(always positive): shortfall value (L1), unbilled over-delivery (L2), 1P-vs-3P difference
(L3, L4), non-compliant spots (L6), unbilled cancellation fee (L10), underbilled amount
(L11), amount on an unmatched invoice line (L12), excess payment (overpaid), short payment (underpaid).
"""
from __future__ import annotations

from uc1_ad_revenue.gen.reservations import claim, free  # noqa: F401

import calendar
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from core import gen as coregen
from core.gen import TruthWriter

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_PATH = REPO_ROOT / "config" / "uc1" / "gen.yaml"

AGENCY_NAMES = ["Plumfield Media Buying", "Quibble Quarry Planning", "Wobblecorp Agency Partners"]
ADVERTISER_SUFFIX = ["North", "South", "East", "West", "Central", "Metro", "Pacific", "Summit"]
STATIONS = ["KFAKE", "WNOPE", "KXYZZ", "WMOCK", "KPLUM", "WBLAX"]
DAYPARTS = {"early_morning": (6, 9), "daytime": (9, 16), "early_fringe": (16, 20),
            "prime": (20, 23), "late_fringe": (23, 24)}
DAYPART_RATE = {"early_morning": 150, "daytime": 220, "early_fringe": 380, "prime": 900,
                "late_fringe": 300}
PRODUCTS = {"linear": ["Prime 30s", "Daytime 15s", "Fringe 30s", "Morning Show 30s"],
            "ctv": ["Prime Pod 30s", "Sports Pod 15s", "Premiere Takeover", "Streaming Mid-roll"],
            "digital_video": ["Pre-roll 15s", "Outstream", "Mid-roll 30s", "Homepage Video"]}
TABLES = ["orders", "delivery_1p", "verification_3p", "as_run", "invoices", "payments", "makegoods",
          "io_amendment", "fee_waiver", "credit_memo", "vendor_outage"]
VENDOR = "Probelab Verification"
VENDOR_B = "Quillmark Measurement"      # second verification vendor on some lines (hard mode)


def vendor_of(cfg, asid) -> str | None:
    """Verification vendor of an ad server line: None in clean mode (no vendor column); in hard mode a fixed share of lines is
    measured by the second vendor (decided by the line id, so no random draw)."""
    if not cfg.get("hard_mode"):
        return None
    return VENDOR_B if int(str(asid)[3:]) % 100 < float(cfg["hard"]["second_vendor_pct"]) else VENDOR
TRUTH_COLUMNS = ["order_line_id", "invoice_period", "gap_code", "expected_gap_amt", "description", "source", "invoice_id"]   # invoice_id: payment codes only
DECOY_COLUMNS = ["decoy_id", "order_line_id", "invoice_period", "looks_like_code", "why_legit"]


class PlantedGaps(TruthWriter):
    """core.gen.TruthWriter with the planted_gaps.csv column names. source is 'planted' (the generator put the gap there)
    or 'noise' (normal noise alone crosses a contract threshold; reported, never counted as a planted gap)."""

    def add_noise(self, issue_type: str, keys: dict, expected_amount: float, description: str = ""):
        self.add(issue_type, keys, expected_amount, description)
        self.rows[-1]["source"] = "noise"

    def to_frame(self) -> pd.DataFrame:
        df = super().to_frame()
        if df.empty:
            return pd.DataFrame(columns=TRUTH_COLUMNS)
        df = df.rename(columns={"issue_type": "gap_code", "expected_amount": "expected_gap_amt"})
        df["source"] = df["source"].fillna("planted") if "source" in df.columns else "planted"
        return df.reindex(columns=TRUTH_COLUMNS)


@dataclass
class Dataset:
    tables: dict
    truth: PlantedGaps
    decoys: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=DECOY_COLUMNS))
    station_invoices: list = field(default_factory=list)
    cfg: dict = field(default_factory=dict)
    stats: dict = field(default_factory=dict)


def load_gen_config(path=None, small: bool = False, hard_mode=None, holdout=None, seed=None) -> dict:
    cfg = yaml.safe_load(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))
    if seed is not None:
        cfg["seed"] = int(seed)
    cfg["hard_mode"] = bool(cfg.get("hard_mode", False) if hard_mode is None else hard_mode)
    if holdout is not None:
        h = cfg.setdefault("hard", {}).setdefault("holdout", {})
        h["enabled"] = bool(holdout)
        if isinstance(holdout, str) and holdout in ("v1", "v2"):      # the holdout set to plant: v1 (U1-4a.1) or v2 (U1-5)
            h["enabled"], h["set"] = True, holdout
    scale = cfg["small_scale"] if small else 1.0
    fixed = set(cfg.get("fixed", []))
    cfg["targets"] = {k: (v if k in fixed else max(1, int(round(v * scale))))
                      for k, v in cfg["full"].items()}
    cfg["scale"], cfg["small"] = scale, small
    return cfg


def split_int(total: int, weights) -> np.ndarray:
    """Split an integer into integer parts proportional to weights (parts sum to total)."""
    w = np.asarray(weights, dtype=float)
    raw = total * w / w.sum()
    base = np.floor(raw).astype(np.int64)
    rem = int(total - base.sum())
    if rem > 0:
        base[np.argsort(-(raw - base))[:rem]] += 1
    return base


def _amount(units, rate, rate_type) -> float:
    return units / 1000.0 * rate if rate_type == "cpm" else units * rate


def _net(units, rate, rate_type, comm) -> float:
    return round(_amount(units, rate, rate_type) * (1 - (comm or 0.0) / 100.0), 2)


def _month_starts(start, end) -> list[date]:
    s, e = pd.Timestamp(start).date(), pd.Timestamp(end).date()
    out, d = [], date(s.year, s.month, 1)
    while d <= e:
        out.append(d)
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return out


def _dim(d: date) -> int:
    return calendar.monthrange(d.year, d.month)[1]


def _month_end(d: date) -> date:
    return date(d.year, d.month, _dim(d))


def _largest_remainder(probs: dict, n: int) -> list:
    keys = list(probs)
    cnt = split_int(n, [probs[k] for k in keys])
    return [k for k, c in zip(keys, cnt) for _ in range(int(c))]


# --------------------------------------------------------------------------- entities and lines


def _reprice(lm):
    l = lm["line"]
    lm["billed_amount"] = _net(lm["billed_units"], lm["rate_used"], l["rate_type"], lm["comm_used"])
    lm["billable_amount"] = _net(lm["billed_units"], l["gross_rate"], l["rate_type"], l["comm"])


# --------------------------------------------------------------------------- planted gaps
def _select(cands, budget, rng, lo=0.95, hi=1.15):
    chosen, cum = [], 0.0
    for i in rng.permutation(len(cands)):
        c = cands[int(i)]
        if cum >= lo * budget:
            break
        if c["gap"] > 0 and free(c["lm"]) and cum + c["gap"] <= hi * budget:
            chosen.append(c)
            claim(c["lm"], "planted")
            cum += c["gap"]
    if not chosen:
        open_ = [c for c in cands if c["gap"] > 0 and free(c["lm"])]
        if open_:
            c = min(open_, key=lambda c: c["gap"])
            claim(c["lm"], "planted")
            chosen.append(c)
    return chosen


def _plain(lm):
    return free(lm) and lm["line"]["special"] is None


def _fmt(d):
    return d.strftime("%Y-%m")
