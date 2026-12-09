"""Holdout v2 decoys (U1-5): legitimate look-alikes of billing gaps. Each kind edits source rows so a naive check would flag the
line-month, while the evidence that it is legitimate sits in another ordinary source row (an amendment, a credit memo, a makegood,
a credit/re-bill pair, two invoice lines that add up). No generator-only flag. Invoice, payment and delivery rows stay consistent:
an edited invoice amount moves the invoice's last payment by the same cents, so the invoice is still paid as billed.

Kinds (looks_like_code): agency_rate_cut (L11), added_value_schedule (L2), commission_uplift (L11), split_invoice_lines (L2),
open_makegood (L1), currency_switch (L4), credit_memo_short_pay (underpaid), reference_corrected_rebill (L12)."""
from __future__ import annotations

import re
import warnings
from datetime import timedelta

import pandas as pd

from core import gen as coregen
from uc1_ad_revenue.gen.common import _month_end, _net
from uc1_ad_revenue.gen.reservations import claim, free

STREAM_OFFSET = 9501
OWNER = "holdout_v2"
NOISE_FLAGS = ("next_day_shift", "dup_file", "resend_v2", "post_gap", "outage", "round_delta", "cm", "fee")


class _Ctx:
    def __init__(self, cfg, tables, taken):
        self.t, self.taken = tables, taken
        self.rng = coregen.make_rng(int(cfg["seed"]) + STREAM_OFFSET)
        self.busy = {str(x) for x in tables["io_amendment"]["order_line_id"]}           # lines whose terms already moved

    def next_id(self, table, col, prefix, start):
        nums = [int(m.group(1)) for v in self.t[table][col].dropna() if (m := re.fullmatch(prefix + r"(\d+)", str(v)))]
        return f"{prefix}{max(nums + [start - 1]) + 1}"

    def add(self, table, row):
        df = self.t[table]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.t[table] = pd.concat([df, pd.DataFrame([row], columns=df.columns)], ignore_index=True)

    def amend(self, lm, field, old, new):
        self.busy.add(lm["line"]["order_line_id"])
        self.add("io_amendment", {"order_line_id": lm["line"]["order_line_id"], "effective_date": lm["ms"], "field": field,
                                  "old_value": str(old), "new_value": str(new)})


def _num(x):
    return None if pd.isna(x) else float(x)


def _row(c, lm):
    """Index of the one plain invoice line of this line-month (None if it has fee, credit or split lines)."""
    inv = c.t["invoices"]
    same = ((inv["order_line_id"] == lm["line"]["order_line_id"]) & (inv["period_start"] == lm["ms"])).fillna(False).astype(bool)
    idx = inv.index[same]
    if len(idx) != 1:
        return None
    r = inv.loc[idx[0]]
    if bool(r["credit_memo_flag"]) or pd.isna(r["billed_units"]) or float(r["billed_units"]) <= 0 or float(r["billed_amount"]) <= 0:
        return None
    return idx[0]


def _last_pay(c, inv_id):
    pay = c.t["payments"]
    sub = pay.index[(pay["remittance_invoice_id"] == inv_id).fillna(False).astype(bool)]
    return max(sub, key=lambda i: (pay.at[i, "payment_date"], i)) if len(sub) else None


def _restate(c, lm, i, **new):
    """Rewrite invoice line i with new fields (billed_units, rate_used, commission_pct_used, ...), recompute its amount and carry the
    difference into the invoice's last payment. None (nothing written) if the invoice has no payment to carry it."""
    inv, pay = c.t["invoices"], c.t["payments"]
    r = inv.loc[i]
    get = lambda k: new[k] if k in new else _num(r[k])
    amt = _net(float(get("billed_units")), float(get("rate_used")), lm["line"]["rate_type"], get("commission_pct_used"))
    pi = _last_pay(c, r["invoice_id"])
    if pi is None or amt <= 0:
        return None
    fixed = round(float(pay.at[pi, "amount"]) + amt - float(r["billed_amount"]), 2)
    if fixed <= 0:
        return None
    pay.at[pi, "amount"] = fixed
    for k, v in new.items():
        inv.at[i, k] = v
    inv.at[i, "billed_amount"] = amt
    return amt


def _amend_ok(c, lm):
    """A term amendment covers every later month, so only the last billed month of a line with no other amendment is used."""
    return lm["line"]["order_line_id"] not in c.busy and lm["m"] == lm["line"]["act"][-1][0]


def _plain_digital(lm, bases=("1p", "3p")):
    l = lm["line"]
    return l["channel"] != "linear" and l["billing_basis"] in bases and not any(lm.get(k) for k in NOISE_FLAGS)


def _basis_row(c, lm):
    i = _row(c, lm)
    return i if i is not None and c.t["invoices"].at[i, "billing_basis_used"] == lm["line"]["billing_basis"] else None


# --------------------------------------------------------------------------- kinds: each returns why_legit or None (nothing edited)
def agency_rate_cut(c, lm):
    l = lm["line"]
    i = _basis_row(c, lm)
    if i is None or not _amend_ok(c, lm) or abs(float(c.t["invoices"].at[i, "rate_used"]) - l["gross_rate"]) > 1e-9:
        return None
    new = round(l["gross_rate"] * (1 - float(c.rng.uniform(0.05, 0.15))), 2)
    if new <= 0 or new == l["gross_rate"] or _restate(c, lm, i, rate_used=new) is None:
        return None
    c.amend(lm, "rate", f"{l['gross_rate']:.2f}", f"{new:.2f}")
    return f"Rate cut to {new:.2f} agreed in an io_amendment effective {lm['ms']}; billed and paid at the amended rate"


def added_value_schedule(c, lm):
    if not _plain_digital(lm) or not _amend_ok(c, lm):
        return None
    i = _basis_row(c, lm)
    if i is None:
        return None
    over = int(round(float(c.t["invoices"].at[i, "billed_units"]) - lm["booked"]))
    if over < max(1000, 0.005 * lm["booked"]) or _restate(c, lm, i, billed_units=float(lm["booked"])) is None:
        return None
    c.amend(lm, "bonus_units", 0, over)
    return f"Delivery above booked is an agreed added-value schedule of {over} free units (io_amendment); billed at booked units"


def commission_uplift(c, lm):
    comm = lm["line"]["comm"]
    i = _basis_row(c, lm)
    if comm is None or i is None or not _amend_ok(c, lm) or _num(c.t["invoices"].at[i, "commission_pct_used"]) != float(comm):
        return None
    new = float(comm) + float(c.rng.choice([2, 3, 5]))
    if _restate(c, lm, i, commission_pct_used=new) is None:
        return None
    c.amend(lm, "commission", f"{comm:g}", f"{new:g}")
    return f"Agency commission raised from {comm:g}% to {new:g}% by io_amendment effective {lm['ms']}; invoice uses the new percent"


def split_invoice_lines(c, lm):
    i = _row(c, lm)
    if i is None:
        return None
    inv = c.t["invoices"]
    units, amt = float(inv.at[i, "billed_units"]), float(inv.at[i, "billed_amount"])
    u1 = float(round(units * float(c.rng.uniform(0.4, 0.6))))
    a1 = round(amt * u1 / units, 2)
    a2 = round(amt - a1, 2)
    if min(u1, units - u1, a1, a2) <= 0:
        return None
    second = inv.loc[[i]].copy()
    second.index = [int(inv.index.max()) + 1]
    for k, v in (("invoice_line_id", f"{inv.at[i, 'invoice_line_id']}-S2"), ("billed_units", units - u1), ("billed_amount", a2)):
        second.iat[0, second.columns.get_loc(k)] = v
    inv.at[i, "billed_units"], inv.at[i, "billed_amount"] = u1, a1
    c.t["invoices"] = pd.concat([inv, second])
    return f"One charge split over two invoice lines (units {u1:.0f} + {units - u1:.0f}); together they equal the delivered total"


def open_makegood(c, lm):
    l = lm["line"]
    if not _plain_digital(lm) or l["guarantee_type"] != "guaranteed":
        return None
    i = _basis_row(c, lm)
    if i is None:
        return None
    asid, end, f = l["ad_server_line_id"], _month_end(lm["ms"]), float(c.rng.uniform(0.88, 0.94))
    cols = {"delivery_1p": ["impressions", "clicks"],
            "verification_3p": ["measured_impressions", "ivt_impressions", "viewable_impressions"]}
    masks = {n: ((c.t[n]["ad_server_line_id"] == asid) & (c.t[n]["date"] >= lm["ms"]) & (c.t[n]["date"] <= end)).fillna(False).astype(bool)
             for n in cols}
    scaled = {n: {k: (c.t[n].loc[masks[n], k].astype("float64") * f).round() for k in cols[n]} for n in cols}
    key = ("delivery_1p", "impressions") if l["billing_basis"] == "1p" else ("verification_3p", "measured_impressions")
    units = float(scaled[key[0]][key[1]].sum())
    short = lm["booked"] - units
    if short < 0.04 * lm["booked"] or _restate(c, lm, i, billed_units=units) is None:
        return None
    for n in cols:
        for k in cols[n]:
            c.t[n].loc[masks[n], k] = scaled[n][k].astype("Int64")
    nxt = (end + timedelta(days=1))
    run = nxt + timedelta(days=9)
    c.add("makegoods", {"makegood_id": c.next_id("makegoods", "makegood_id", "MG-", 501), "order_line_id": l["order_line_id"],
                        "units": float(round(short)), "scheduled_date": run, "window_end_date": run + timedelta(days=20),
                        "shortfall_period": lm["ms"], "credit_memo_id": None, "approved_daypart": None,
                        "approval_type": None, "approved_date": None})
    return f"Shortfall of {short:.0f} units is owed as a makegood scheduled {run} inside its window; only delivered units are billed"


def currency_switch(c, lm):
    if not _plain_digital(lm) or not _amend_ok(c, lm):
        return None
    i = _basis_row(c, lm)
    if i is None or abs(float(c.t["invoices"].at[i, "billed_units"]) - lm["booked"]) <= 0.005 * lm["booked"]:
        return None
    if _restate(c, lm, i, billed_units=float(lm["booked"]), billing_basis_used="currency") is None:
        return None
    c.amend(lm, "billing_basis", lm["line"]["billing_basis"], "currency")
    return f"Billing moved from {lm['line']['billing_basis']} counts to a fixed currency amount by io_amendment effective {lm['ms']}"


def credit_memo_short_pay(c, lm):
    i = _row(c, lm)
    if i is None or float(c.t["invoices"].at[i, "billed_amount"]) < 200:
        return None
    inv, pay = c.t["invoices"], c.t["payments"]
    pi = _last_pay(c, inv.at[i, "invoice_id"])
    x = round(float(inv.at[i, "billed_amount"]) * float(c.rng.uniform(0.03, 0.08)), 2)
    if pi is None or x <= 0 or float(pay.at[pi, "amount"]) - x <= 0:
        return None
    cid = c.next_id("credit_memo", "credit_memo_id", "CM-", 701)
    pay.at[pi, "amount"] = round(float(pay.at[pi, "amount"]) - x, 2)
    c.add("credit_memo", {"credit_memo_id": cid, "order_line_id": lm["line"]["order_line_id"], "invoice_period": lm["ms"],
                          "credit_date": max(lm["ms"], pay.at[pi, "payment_date"] - timedelta(days=7)), "amount": x,
                          "reverses_credit_memo_id": None})
    return f"Payment is short by {x:.2f}, exactly the credit memo {cid} issued on this invoice period before the remittance"


def reference_corrected_rebill(c, lm):
    i = _row(c, lm)
    if i is None:
        return None
    inv, lid = c.t["invoices"], lm["line"]["order_line_id"]
    amt, line_id = float(inv.at[i, "billed_amount"]), inv.at[i, "invoice_line_id"]
    when = inv.at[i, "invoice_date"]
    when = _month_end(lm["ms"]) + timedelta(days=1) if pd.isna(when) else when
    reversal, rebill = inv.loc[[i]].copy(), inv.loc[[i]].copy()
    top = int(inv.index.max())
    for j, (df, suffix, flag, ref) in enumerate(((reversal, "R1", True, None), (rebill, "R2", False, lid))):
        df.index = [top + 1 + j]
        for k, v in (("invoice_line_id", f"{line_id}-{suffix}"), ("credit_memo_flag", flag), ("order_line_id", ref)):
            df.iat[0, df.columns.get_loc(k)] = v
    inv.at[i, "order_line_id"] = None
    c.t["invoices"] = pd.concat([inv, reversal, rebill])
    cid = c.next_id("credit_memo", "credit_memo_id", "CM-", 701)
    c.add("credit_memo", {"credit_memo_id": cid, "order_line_id": lid, "invoice_period": lm["ms"],
                          "credit_date": when + timedelta(days=5), "amount": amt, "reverses_credit_memo_id": None})
    return f"Invoice line posted without an order reference was reversed by credit memo {cid} and re-billed with the right reference"


# scarce kinds first: the free line-months left after truth and earlier decoys are few, so the most constrained kinds draw first
KINDS = [("commission_uplift", "L11", commission_uplift),
         ("added_value_schedule", "L2", added_value_schedule),
         ("currency_switch", "L4", currency_switch),
         ("agency_rate_cut", "L11", agency_rate_cut),
         ("open_makegood", "L1", open_makegood),
         ("reference_corrected_rebill", "L12", reference_corrected_rebill),
         ("credit_memo_short_pay", "underpaid", credit_memo_short_pay),
         ("split_invoice_lines", "L2", split_invoice_lines)]


def plant_holdout_v2(cfg: dict, lms: list, tables: dict, taken) -> list[dict]:
    c = _Ctx(cfg, tables, taken)
    n = max(1, round(8 * cfg["scale"]))
    cands = sorted((lm for lm in lms if lm["line"]["special"] is None),
                   key=lambda lm: (lm["line"]["order_line_id"], lm["ms"]))
    out, got = [], {name: 0 for name, _, _ in KINDS}
    for _ in range(n):                      # one plant per kind per round: the free line-months are few, so no kind starves another
        for name, code, fn in KINDS:
            for j in c.rng.permutation(len(cands)):
                lm = cands[int(j)]
                lid = lm["line"]["order_line_id"]
                if not free(lm) or (lid, lm["ms"]) in taken:
                    continue
                why = fn(c, lm)
                if why is None:
                    continue
                claim(lm, OWNER, invoice=True)
                got[name] += 1
                out.append({"decoy_id": f"H2_{name}-{got[name]:03d}", "order_line_id": lid,
                            "invoice_period": lm["ms"].isoformat(), "looks_like_code": code, "why_legit": why})
                break
    return out
