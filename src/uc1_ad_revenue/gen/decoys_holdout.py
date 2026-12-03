"""Held-out decoys: legitimate look-alikes whose evidence lives only in source rows (never in the returned list).

Each kind is one small function (rng, cfg, lms, tables, taken, n) -> [(lm, why_legit)], registered in KINDS as
(name, looks_like_code, function). Money maths is plain Python; the tables are edited in place.
"""
from __future__ import annotations

from uc1_ad_revenue.gen.reservations import claim, free  # noqa: F401

from datetime import timedelta

import pandas as pd

from core import gen as coregen
from uc1_ad_revenue.gen.common import DAYPARTS, VENDOR, _dim, _month_end, _net

STREAM_OFFSET = 9001


# --------------------------------------------------------------------------- helpers
def _candidates(rng, lms, taken, pred):
    """Free line-months passing pred, in a seeded random order."""
    ok = [lm for lm in lms if lm["line"]["special"] is None
          and (lm["line"]["order_line_id"], lm["ms"].isoformat()) not in taken and pred(lm)]
    ok.sort(key=lambda lm: (lm["line"]["order_line_id"], lm["ms"]))
    return [ok[int(i)] for i in rng.permutation(len(ok))]


def _digital(lm, bases=("1p", "3p", "currency")):
    l = lm["line"]
    return l["channel"] != "linear" and l["billing_basis"] in bases and lm["d1"] is not None and lm["act"] == _dim(lm["ms"])


def _inv_mask(t, lm):
    inv = t["invoices"]
    m = (inv["order_line_id"] == lm["line"]["order_line_id"]) & (inv["period_start"] == lm["ms"])
    return m if int(m.sum()) == 1 and not bool(inv.loc[m, "credit_memo_flag"].iloc[0]) else None


def _pays(t, inv_id):
    return t["payments"][t["payments"]["remittance_invoice_id"] == inv_id]


def _shift_payment(t, inv_id, delta):
    """Move the last payment of an invoice by delta so the invoice stays paid exactly as before."""
    p = _pays(t, inv_id)
    if p.empty:
        return False
    i = pd.to_datetime(p["payment_date"]).idxmax()
    t["payments"].loc[i, "amount"] = round(float(t["payments"].loc[i, "amount"]) + delta, 2)
    return True


def _rebill(t, lm, units, basis=None, comm=None):
    """Re-price the line-month's single invoice line and carry the difference into the payment."""
    l, inv = lm["line"], t["invoices"]
    m = _inv_mask(t, lm)
    comm = lm["comm_used"] if comm is None else comm
    new = _net(units, lm["rate_used"], l["rate_type"], comm)
    old = float(inv.loc[m, "billed_amount"].iloc[0])
    inv_id = inv.loc[m, "invoice_id"].iloc[0]
    inv.loc[m, ["billed_units", "billed_amount", "commission_pct_used"]] = [float(units), new, comm]
    if basis:
        inv.loc[m, "billing_basis_used"] = basis
    _shift_payment(t, inv_id, round(new - old, 2))


def _month_sel(df, asid, lm):
    return (df["ad_server_line_id"] == asid) & (df["date"] >= lm["ms"]) & (df["date"] <= _month_end(lm["ms"]))


def _scale(df, mask, cols, f):
    for c in cols:
        df.loc[mask, c] = (df.loc[mask, c].astype(float) * f).round().astype("Int64")


D1C, D3C = ["impressions", "clicks"], ["measured_impressions", "ivt_impressions", "viewable_impressions"]


# --------------------------------------------------------------------------- kinds
def _later_months(lm, lms, taken):
    """The same line's later line-months, or None when any of them cannot be billed consistently with an amendment (not free, special, no single invoice)."""
    oid = lm["line"]["order_line_id"]
    later = sorted((x for x in lms if x["line"]["order_line_id"] == oid and x["ms"] > lm["ms"]), key=lambda x: x["ms"])
    return later if all(x["line"]["special"] is None and (oid, x["ms"].isoformat()) not in taken and x["comm_used"] == lm["comm_used"]
                        and x["billed_units"] > 0 for x in later) else None


def k_comm_amend(rng, cfg, lms, t, taken, n):
    """Agency commission raised by a signed amendment effective on the first day of the decoy month. The amendment reaches every later month of the
    line, so the decoy month and each later month are billed at the new commission (no month is left on the old one). Earlier months are untouched."""
    out = []
    for lm in _candidates(rng, lms, taken, lambda x: x["line"]["comm"] is not None and x["billed_units"] > 0):
        if len(out) >= n or _inv_mask(t, lm) is None:
            continue
        later = _later_months(lm, lms, taken)
        if later is None or any(_inv_mask(t, x) is None for x in later):
            continue
        new = lm["comm_used"] + float(rng.choice([3, 5]))
        for x in [lm] + later:
            _rebill(t, x, x["billed_units"], comm=new)
        for x in later:
            claim(x, "holdout")
        row = {"order_line_id": lm["line"]["order_line_id"], "effective_date": lm["ms"], "field": "commission",
               "old_value": f"{lm['comm_used']:g}", "new_value": f"{new:g}"}
        t["io_amendment"] = pd.concat([t["io_amendment"], pd.DataFrame([row])], ignore_index=True)
        out.append((lm, "A signed io_amendment raised the agency commission from the first day of this month; this and every later month on the line are billed at the new commission."))
    return out


def k_credit_netted(rng, cfg, lms, t, taken, n):
    """Payer short-pays by exactly a credit memo the seller issued for that line-month (no deduction fields used)."""
    out = []
    for lm in _candidates(rng, lms, taken, lambda x: x["billed_amount"] >= 300):
        m = _inv_mask(t, lm)
        if len(out) >= n or m is None:
            continue
        inv_id = t["invoices"].loc[m, "invoice_id"].iloc[0]
        p = _pays(t, inv_id)
        short = round(lm["billed_amount"] * float(rng.uniform(0.03, 0.06)), 2)
        if p.empty or float(p["amount"].max()) <= short:
            continue
        _shift_payment(t, inv_id, -short)
        cid = f"CMH-{len(t['credit_memo']) + 1:04d}"
        row = {"credit_memo_id": cid, "order_line_id": lm["line"]["order_line_id"], "invoice_period": lm["ms"],
               "credit_date": _month_end(lm["ms"]) + timedelta(days=int(rng.integers(3, 15))), "amount": short,
               "reverses_credit_memo_id": None}
        t["credit_memo"] = pd.concat([t["credit_memo"], pd.DataFrame([row])], ignore_index=True)
        out.append((lm, "The seller issued a credit memo for exactly the short-paid amount, so cash plus the memo equals the invoice."))
    return out


def k_label_mismatch(rng, cfg, lms, t, taken, n):
    """As-run rows labelled with another daypart although the air time sits inside the booked daypart."""
    out, ar = [], t["as_run"]
    for lm in _candidates(rng, lms, taken, lambda x: x["line"]["channel"] == "linear" and not x["k_off"] and x["billed_units"] >= 6):
        if len(out) >= n:
            break
        l = lm["line"]
        lo, hi = DAYPARTS[l["daypart"]]
        in_m = (ar["order_line_id"] == l["order_line_id"]) & (ar["air_datetime"] >= pd.Timestamp(lm["ms"])) & \
               (ar["air_datetime"] < pd.Timestamp(_month_end(lm["ms"]) + timedelta(days=1)))
        ok = ar[in_m & (ar["status"] == "aired") & (ar["daypart_aired"] == l["daypart"])]
        ok = ok[ok["air_datetime"].dt.hour.between(lo, hi - 1)]
        if len(ok) < 3:
            continue
        pick = ok.index[[int(i) for i in rng.permutation(len(ok))[:3]]]
        other = sorted(d for d in DAYPARTS if d != l["daypart"])[int(rng.integers(len(DAYPARTS) - 1))]
        ar.loc[pick, "daypart_aired"] = other
        out.append((lm, "The station's grid label differs, but the air times of those spots fall inside the booked daypart hours."))
    return out


def k_flat_fee(rng, cfg, lms, t, taken, n):
    """Flat-fee (currency) line delivers well past booked units; the fee is fixed by contract so nothing more is billable."""
    out = []
    for lm in _candidates(rng, lms, taken, lambda x: _digital(x, ("currency",))):
        if len(out) >= n:
            break
        asid, f = lm["line"]["ad_server_line_id"], float(rng.uniform(1.12, 1.20))
        _scale(t["delivery_1p"], _month_sel(t["delivery_1p"], asid, lm), D1C, f)
        _scale(t["verification_3p"], _month_sel(t["verification_3p"], asid, lm), D3C, f)
        lm["d1"], lm["d3"] = int(round(lm["d1"] * f)), int(round(lm["d3"] * f))
        out.append((lm, "The order bills a fixed currency amount (billing_basis currency), so impressions above booked are not billable."))
    return out


def k_flight_trim(rng, cfg, lms, t, taken, n):
    """Guaranteed line delivers about 75% of the month's booked units because an end_date amendment cut the flight short (the order keeps its booked end date)."""
    out = []
    for lm in _candidates(rng, lms, taken, lambda x: _digital(x, ("1p", "3p")) and x["line"]["guarantee_type"] == "guaranteed"
                          and x["m"] == x["line"]["mi"][-1]):
        if len(out) >= n or _inv_mask(t, lm) is None:
            continue
        l, ms = lm["line"], lm["ms"]
        cut = int(round(lm["act"] * float(rng.uniform(0.70, 0.80))))
        last = ms + timedelta(days=cut - 1)
        for key, cols in (("delivery_1p", D1C), ("verification_3p", D3C)):
            df = t[key]
            drop = _month_sel(df, l["ad_server_line_id"], lm) & (df["date"] > last)
            t[key] = df[~drop].reset_index(drop=True)
        key, col = ("delivery_1p", "impressions") if l["billing_basis"] == "1p" else ("verification_3p", "measured_impressions")
        units = int(t[key].loc[_month_sel(t[key], l["ad_server_line_id"], lm), col].astype(float).sum())
        old_end = t["orders"].loc[t["orders"]["order_line_id"] == l["order_line_id"], "end_date"].iloc[0]
        row = {"order_line_id": l["order_line_id"], "effective_date": ms, "field": "end_date",     # explicit evidence: an end_date amendment
               "old_value": pd.Timestamp(old_end).date().isoformat(), "new_value": last.isoformat()}
        t["io_amendment"] = pd.concat([t["io_amendment"], pd.DataFrame([row])], ignore_index=True)
        _rebill(t, lm, units)
        out.append((lm, "An end_date amendment shortened the flight, so the line ran fewer days and the booked units were pro-rated to that flight."))
    return out


def k_direct_payer(rng, cfg, lms, t, taken, n):
    """Advertiser pays an agency-billed invoice directly; the remittance names the invoice and covers it in full."""
    out = []
    for lm in _candidates(rng, lms, taken, lambda x: x["line"]["agency_id"] is not None):
        m = _inv_mask(t, lm)
        if len(out) >= n or m is None:
            continue
        p = _pays(t, t["invoices"].loc[m, "invoice_id"].iloc[0])
        if p.empty:
            continue
        t["payments"].loc[p.index, "payer_id"] = lm["line"]["advertiser_id"]
        out.append((lm, "The remittance names this invoice and its amounts add up in full; the advertiser paid on the agency's behalf."))
    return out


def k_outage_fallback(rng, cfg, lms, t, taken, n):
    """3P-basis line billed on 1P for a month because the verification vendor was down the whole month."""
    out = []
    for lm in _candidates(rng, lms, taken, lambda x: _digital(x, ("3p",))):
        if len(out) >= n or _inv_mask(t, lm) is None:
            continue
        asid, d3 = lm["line"]["ad_server_line_id"], t["verification_3p"]
        mask = _month_sel(d3, asid, lm)
        if not mask.any():
            continue
        # An outage row clears every line of its vendor, so the decoy line gets a vendor of its own for that month: the outage cannot
        # reach (and mask) any other line's truth.
        vendor = f"Fieldmark Verification {len(t['vendor_outage']) + 1}"
        if "vendor" in d3.columns:
            d3.loc[mask, "vendor"] = vendor
        for c in D3C:
            d3.loc[mask, c] = pd.array([0] * int(mask.sum()), dtype="Int64")
        units = int(t["delivery_1p"].loc[_month_sel(t["delivery_1p"], asid, lm), "impressions"].astype(float).sum())
        _rebill(t, lm, units, basis="1p")
        row = {"vendor": vendor, "start_date": lm["ms"], "end_date": _month_end(lm["ms"])}
        t["vendor_outage"] = pd.concat([t["vendor_outage"], pd.DataFrame([row])], ignore_index=True)
        out.append((lm, "A vendor_outage row covers the whole month and the vendor reported nothing, so billing fell back to the 1P count."))
    return out


KINDS = [("L11_comm_amend", "L11", k_comm_amend), ("PAY_credit_netted", "underpaid", k_credit_netted),
         ("L6_label_mismatch", "L6", k_label_mismatch), ("L2_flat_fee", "L2", k_flat_fee),
         ("L1_flight_trim", "L1", k_flight_trim), ("PAY_direct_payer", "underpaid", k_direct_payer),
         ("L4_outage_fallback", "L4", k_outage_fallback)]


def plant_holdout(cfg: dict, lms: list, tables: dict, taken) -> list[dict]:
    rng = coregen.make_rng(int(cfg["seed"]) + STREAM_OFFSET)
    n = max(1, int(round(8 * cfg["scale"])))
    rows = []
    for name, code, fn in KINDS:
        for i, (lm, why) in enumerate(fn(rng, cfg, lms, tables, taken, n), start=1):
            claim(lm, "holdout")
            rows.append({"decoy_id": f"H_{name}-{i:03d}", "order_line_id": lm["line"]["order_line_id"],
                         "invoice_period": lm["ms"].isoformat(), "looks_like_code": code, "why_legit": why})
    return rows
