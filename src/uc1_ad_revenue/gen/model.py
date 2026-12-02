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
TRUTH_COLUMNS = ["order_line_id", "invoice_period", "gap_code", "expected_gap_amt", "description", "source"]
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
        return df[TRUTH_COLUMNS]


@dataclass
class Dataset:
    tables: dict
    truth: PlantedGaps
    decoys: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=DECOY_COLUMNS))
    station_invoices: list = field(default_factory=list)
    cfg: dict = field(default_factory=dict)
    stats: dict = field(default_factory=dict)


def load_gen_config(path=None, small: bool = False, hard_mode=None) -> dict:
    cfg = yaml.safe_load(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))
    cfg["hard_mode"] = bool(cfg.get("hard_mode", False) if hard_mode is None else hard_mode)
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
            lm = {"line": l, "m": m, "ms": ms, "act": act, "booked": booked, "used": False,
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
    return lms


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
        if c["gap"] > 0 and not c["lm"]["used"] and cum + c["gap"] <= hi * budget:
            chosen.append(c)
            c["lm"]["used"] = True
            cum += c["gap"]
    if not chosen:
        free = [c for c in cands if c["gap"] > 0 and not c["lm"]["used"]]
        if free:
            c = min(free, key=lambda c: c["gap"])
            c["lm"]["used"] = True
            chosen.append(c)
    return chosen


def _plain(lm):
    return not lm["used"] and lm["line"]["special"] is None


def _fmt(d):
    return d.strftime("%Y-%m")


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
            and lm["line"]["billing_basis"] != "currency" and lm["d3"]]
    order = [int(i) for i in rng.permutation(len(pool))]
    n_noise = int(round(h["edge_noise_share"] * len(pool)))
    n_l3 = int(round(h["edge_l3_share"] * len(pool)))
    for i in order[:n_noise]:
        lm = pool[i]
        lm["used"] = True
        _set_p1_gap(lm, float(rng.uniform(*h["edge_noise_band"])) / 100)
    for i in order[n_noise:n_noise + n_l3]:
        lm = pool[i]
        g = float(rng.uniform(*h["edge_l3_band"])) / 100
        lm["used"] = True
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
        if lm["used"] or l["special"] is not None or lm["d1"] is None or l["channel"] == "linear":
            continue
        key = {"order_line_id": l["order_line_id"], "invoice_period": lm["ms"].isoformat()}
        net = lambda u: round(_net(u, l["gross_rate"], l["rate_type"], l["comm"]), 2)
        if lm["d1"] and (lm["d1"] - lm["d3"]) / lm["d1"] > 0.10:
            truth.add_noise("L3", key, net(lm["d1"] - lm["d3"]), "Normal noise alone gives a 1P/3P gap over 10%")
            n += 1
        delivered = lm["d1"] if l["billing_basis"] == "1p" else lm["d3"]
        if l["guarantee_type"] == "guaranteed" and l["cancelled_date"] is None and lm["booked"] - delivered > 1                 and delivered < lm["booked"]:
            truth.add_noise("L1", key, net(lm["booked"] - delivered), "Normal noise alone leaves a guaranteed line short")
            n += 1
    return n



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
        lm["used"] = True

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
        """Amendment decoys: effective 5 days before the month, from the second flight month on; every later month of the line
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
                    apply(tail, tail[0]["ms"] - timedelta(days=5))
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
    per_month = {ms: shuffled([x for x in lms if x["ms"] == ms and ok_dig(x) and x["line"]["billing_basis"] == "1p"
                               and x["act"] >= 28]) for ms in months}
    used_windows = set()
    for lm in [x for ms in months for x in per_month[ms][: -(-n // len(months))]][:n]:
        lm["outage"] = (9, 7, float(rng.uniform(0.10, 0.30)))
        used_windows.add(lm["ms"] + timedelta(days=9))
        add("L3_outage", "L3", lm, "1P/3P gap over 10% falls inside a vendor outage window (source data problem, not a leak)")
    out["outage"] = [(VENDOR, s, s + timedelta(days=6)) for s in sorted(used_windows)]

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


def _invoice_and_payment_frames(cfg, rng, lms, truth):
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
            inv_rows.append({
                "invoice_id": inv_id, "invoice_line_id": f"{inv_id}-{seq:02d}", "order_line_id": lm["ref"],
                "agency_id": l["agency_id"], "period_start": lm["ms"], "period_end": _month_end(lm["ms"]),
                "billed_units": float(lm["billed_units"]), "billed_amount": lm["billed_amount"],
                "billing_basis_used": lm["basis_used"], "rate_used": lm["rate_used"],
                "commission_pct_used": lm["comm_used"], "credit_memo_flag": False})
            total += lm["billed_amount"]
            if first is None or lm["billed_amount"] > first[1]:
                first = (l["order_line_id"], lm["billed_amount"])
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

    # payments: every invoice paid in full, some in two installments; a few overpaid
    t = cfg["targets"]
    n_inv = len(inv_meta)
    n_split = int(min(n_inv, max(0, t["payments"] - n_inv)))
    split = set(int(i) for i in rng.permutation(n_inv)[:n_split])
    over_cfg = cfg["planted"]["overpaid"]
    n_over = max(1, int(round(over_cfg["count"] * cfg["scale"])))
    big = [i for i in range(n_inv) if inv_meta[i]["total"] > 0]
    over = set(int(i) for i in rng.permutation(big)[:n_over])
    pays = []
    for i, meta in enumerate(inv_meta):
        pay_end = _month_end(meta["ms"]) + timedelta(days=int(rng.integers(20, 51)))
        total = meta["total"]
        extra = 0.0
        if i in over:
            extra = round(total * float(rng.uniform(over_cfg["pct_min"], over_cfg["pct_max"])) / 100, 2)
            truth.add("overpaid", {"order_line_id": meta["first_line"],
                                   "invoice_period": meta["ms"].isoformat()}, extra,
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
        for i in (int(x) for x in rng.permutation(pool)[:n_under]):
            meta = inv_meta[i]
            short = round(meta["total"] * float(rng.uniform(under_cfg["pct_min"], under_cfg["pct_max"])) / 100, 2)
            last = max((p for p in pays if p["remittance_invoice_id"] == meta["invoice_id"]),
                       key=lambda p: p["payment_date"])
            last["amount"] = round(last["amount"] - short, 2)
            truth.add("underpaid", {"order_line_id": meta["first_line"],
                                    "invoice_period": meta["ms"].isoformat()}, short,
                      f"Paid {short:.2f} less than billed on {meta['invoice_id']}")
    pays.sort(key=lambda r: (r["payment_date"], r["remittance_invoice_id"]))
    for j, p in enumerate(pays):
        p["payment_id"] = f"PAY-{30001 + j}"
    pay = pd.DataFrame(pays)[["payment_id", "payment_date", "payer_id", "amount", "remittance_invoice_id"]]
    return inv, pay, inv_meta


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


def build_dataset(cfg: dict) -> Dataset:
    rng = coregen.make_rng(int(cfg["seed"]))
    months, agencies, advertisers, lines = _build_lines(cfg, rng)
    _assign_special(cfg, rng, lines)
    lms = _build_line_months(cfg, rng, months, lines)
    truth = PlantedGaps()
    _plant_all(cfg, rng, lms, truth)
    hard_stats = _apply_hard(cfg, lms, truth) if cfg["hard_mode"] else {}
    dec = _plant_decoys(cfg, lms) if cfg["hard_mode"] else _no_decoys()
    n_noise_truth = _noise_self_check(lms, truth)

    orders = _orders_frame(lines)
    d1, d3 = _delivery_frames(cfg, rng, lms)
    as_run, linear_mg = _as_run_frame(rng, lms)
    inv, pay, _ = _invoice_and_payment_frames(cfg, rng, lms, truth)
    mgs = _makegoods_frame(lms, linear_mg, dec["mg"])
    tables = {"orders": orders, "delivery_1p": d1, "verification_3p": d3, "as_run": as_run,
              "invoices": inv, "payments": pay, "makegoods": mgs,
              "io_amendment": _frame(dec["amend"], AMEND_COLS), "fee_waiver": _frame(dec["waiver"], WAIVER_COLS),
              "credit_memo": _frame(dec["credit"], CREDIT_COLS), "vendor_outage": _frame(dec["outage"], OUTAGE_COLS)}

    tf = truth.to_frame()
    tf_noise = tf[tf["source"] == "noise"]
    tf = tf[tf["source"] == "planted"]
    gaps = tf[~tf["gap_code"].isin(["overpaid", "underpaid"])]
    billed = float(inv["billed_amount"].sum())
    stats = {"rows": {k: len(v) for k, v in tables.items()}, "billed_total": round(billed, 2),
             "planted_total": round(float(gaps["expected_gap_amt"].sum()), 2),
             "planted_pct": round(100 * float(gaps["expected_gap_amt"].sum()) / billed, 3),
             "overpaid_total": round(float(tf.loc[tf["gap_code"] == "overpaid", "expected_gap_amt"].sum()), 2),
             "underpaid_total": round(float(tf.loc[tf["gap_code"] == "underpaid", "expected_gap_amt"].sum()), 2),
             "hard_mode": cfg["hard_mode"], **hard_stats, "noise_truth_rows": n_noise_truth,
             "truth_rows": len(tf), "truth_codes": sorted(tf["gap_code"].unique())}
    decoys = pd.DataFrame(dec["decoys"], columns=DECOY_COLUMNS)
    stats["decoys"] = decoys["decoy_id"].str.rsplit("-", n=1).str[0].value_counts().sort_index().to_dict()
    ds = Dataset(tables=tables, truth=truth, decoys=decoys, cfg=cfg, stats=stats)
    ds.station_invoices = _station_invoices(cfg, as_run, lms, cfg["targets"]["station_pdfs"])
    return ds
