"""Hard-mode blind decoys: legitimate look-alikes planted as an independent test of the detection rules.

Each kind is one small function registered in BLIND_KINDS. The evidence for why a case is fine lives ONLY in source rows
(order terms, amendments, approvals, remittance, credit memos); the decoy truth names the case but the rules never read it.
Two stages: "lm" kinds change line-months before the tables are built (plant_blind_decoys); "table" kinds change the built
invoices/payments (apply_blind_tables). Own rng (seed + 303), so clean mode and every other draw stay untouched."""
from __future__ import annotations

from uc1_ad_revenue.gen.reservations import claim, free  # noqa: F401

from datetime import timedelta

import numpy as np
import pandas as pd

from core import gen as coregen
from uc1_ad_revenue.gen.common import DAYPARTS, _month_end, _plain, _reprice
from uc1_ad_revenue.gen.contract_sources import _no_decoys

BLIND_KINDS = []     # registered kinds, in order; each fn has .kind, .stage ("lm" | "table") and .code (what it looks like)
ORDER_COLS = {"billing_cap_pct": "float", "bonus_units": "float", "early_pay_discount_pct": "float",
              "early_pay_days": "Int64", "payment_tolerance_pct": "float", "cancelled_by": "object"}
MAKEGOOD_COLS = ["approved_daypart", "approval_type", "approved_date"]


def register(kind, stage, code):
    def deco(fn):
        fn.kind, fn.stage, fn.code = kind, stage, code
        BLIND_KINDS.append(fn)
        return fn
    return deco


class Ctx:
    """State shared by the kinds of one run."""

    def __init__(self, cfg, lms, offset):
        self.cfg, self.lms = cfg, lms
        bc = cfg["hard"].get("blind_decoys", {})
        self.n = max(1, int(round(float(bc.get("per_kind", 10)) * cfg["scale"])))
        self.switch = bc.get("kinds", {})
        self.rng = coregen.make_rng(int(cfg["seed"]) + int(offset))
        self.out = {**_no_decoys(), "order_cols": {}, "approvals": [], "terms": {}}
        self.counts = {}
        self.by_line = {}
        for lm in sorted(lms, key=lambda x: x["m"]):
            self.by_line.setdefault(lm["line"]["idx"], []).append(lm)
        self.pool = []

    def add(self, kind, code, lm, why):
        self.counts[kind] = self.counts.get(kind, 0) + 1
        self.out["decoys"].append({"decoy_id": f"B_{kind}-{self.counts[kind]:03d}", "order_line_id": lm["line"]["order_line_id"],
                                   "invoice_period": lm["ms"].isoformat(), "looks_like_code": code, "why_legit": why})
        claim(lm, "blind_decoy", invoice=True)

    def shuffled(self, seq):
        return [seq[int(i)] for i in self.rng.permutation(len(seq))]

    def ok_dig(self, lm):
        return (_plain(lm) and lm["line"]["channel"] != "linear" and lm["line"]["billing_basis"] != "currency"
                and bool(lm["d3"]) and bool(lm["d1"]))

    def order_col(self, line_id, col, value):
        self.out["order_cols"].setdefault(line_id, {})[col] = value

    def digital_lines(self, guaranteed=None):
        """Lines of 1P/3P digital/CTV with every flight month free, shuffled."""
        for group in self.shuffled(list(self.by_line.values())):
            l = group[0]["line"]
            if l["channel"] == "linear" or l["billing_basis"] not in ("1p", "3p") or l["special"]:
                continue
            if guaranteed is not None and (l["guarantee_type"] == "guaranteed") != guaranteed:
                continue
            if all(self.ok_dig(x) for x in group):
                yield group


def _set_delivery(lm, d3, billed):
    lm.update(d3=d3, d1=int(round(d3 / (1 - lm["u"]))), billed_units=billed)
    _reprice(lm)


# --------------------------------------------------------------------------- lm-stage kinds
@register("L2_cap", "lm", "L2")
def _l2_cap(c, lms):
    """Delivery well over booked, billed units capped by a billing cap on the order line."""
    done = 0
    for group in c.digital_lines():
        if done >= c.n:
            break
        lm = group[int(c.rng.integers(len(group)))]
        cap = float(c.rng.choice([110.0, 115.0, 120.0]))
        capped = int(round(lm["booked"] * cap / 100))
        _set_delivery(lm, int(round(capped * float(c.rng.uniform(1.10, 1.25)))), capped)
        c.order_col(lm["line"]["order_line_id"], "billing_cap_pct", cap)
        for x in group:
            claim(x, "blind_decoy")
        c.add("L2_cap", "L2", lm, f"Over-delivery above the order's billing cap ({cap:g}% of booked): billed units are capped by contract")
        done += 1


@register("L2_bonus", "lm", "L2")
def _l2_bonus(c, lms):
    """Delivery above booked equals bonus units written on the order line; only booked units are billed."""
    done = 0
    for group in c.digital_lines():
        if done >= c.n:
            break
        lm = group[int(c.rng.integers(len(group)))]
        bonus = int(round(lm["booked"] * float(c.rng.uniform(0.08, 0.20))))
        # the over-delivery sits on the line's billing-basis count (bonus units are promised on that count): 1P lines get d1 = booked + bonus
        if lm["line"]["billing_basis"] == "1p":
            d1 = lm["booked"] + bonus
            lm.update(d1=d1, d3=int(round(d1 * (1 - lm["u"]))), billed_units=lm["booked"])
            _reprice(lm)
        else:
            _set_delivery(lm, lm["booked"] + bonus, lm["booked"])
        c.order_col(lm["line"]["order_line_id"], "bonus_units", float(bonus))
        for x in group:
            claim(x, "blind_decoy")
        c.add("L2_bonus", "L2", lm, "Over-delivery equals the free bonus units on the order line; booked units billed")
        done += 1


@register("L1_amend_booked", "lm", "L1")
def _l1_amend_booked(c, lms):
    """Under-delivery against the order's booked units, but an amendment cut the booking before the month."""
    done = 0
    for group in c.shuffled(list(c.by_line.values())):
        if done >= c.n:
            break
        l = group[0]["line"]
        if l["guarantee_type"] != "guaranteed" or l["channel"] == "linear" or l["billing_basis"] not in ("1p", "3p"):
            continue
        for pos in range(1, len(group)):
            tail = group[pos:]
            if not all(c.ok_dig(x) for x in tail):
                continue
            # one cut ratio for the amendment: from its effective date the booked total is ratio x the old total, so every tail month's
            # booked units are ratio x the old month booking (day-level terms, 15_day_terms.sql)
            ratio = float(c.rng.uniform(0.55, 0.75))
            for x in tail:
                new_booked = x["booked"] * ratio
                d3 = int(round(new_booked * float(c.rng.uniform(1.0, 1.03))))
                _set_delivery(x, d3, int(round(d3 / (1 - x["u"]))) if l["billing_basis"] == "1p" else d3)
            old = int(l["booked_units"])
            c.out["amend"].append((l["order_line_id"], tail[0]["ms"], "booked_units", str(old), str(int(round(old * ratio)))))
            for x in tail:
                c.add("L1_amend_booked", "L1", x, "Delivery is short of the order's booked units, but an amendment reduced the booking before this month")
            done += len(tail)
            break


@register("L6_preapproved", "lm", "L6")
def _l6_preapproved(c, lms):
    """Spots aired outside the booked daypart that the agency pre-approved as a makegood or a bonus."""
    pool = c.shuffled([x for x in lms if x["line"]["channel"] == "linear" and _plain(x) and x["billed_units"] >= 10])
    for lm in pool[: c.n]:
        l = lm["line"]
        makegood = lm["n_pre"] > 0
        k = min(lm["n_pre"], lm["billed_units"] - lm["n_pre"]) if makegood else max(1, int(round(lm["billed_units"] * float(c.rng.uniform(0.05, 0.15)))))
        dp = c.shuffled([d for d in DAYPARTS if d != l["daypart"]])[0]
        lm["k_off"], lm["off_dp"] = k, dp
        kind = "makegood" if makegood else "bonus"
        c.out["approvals"].append((l["order_line_id"], float(k), lm["ms"], _month_end(lm["ms"]), lm["ms"], None,     # shortfall_period: the approval covers its own month only
                                   dp, kind, lm["ms"] - timedelta(days=3)))
        c.add("L6_preapproved", "L6", lm, f"Spots outside the booked daypart were pre-approved by the agency as a {kind} in {dp}")


@register("L12_normalized", "lm", "L12")
def _l12_normalized(c, lms):
    """Invoice reference differs from the order reference only by case, separators or zero padding."""
    for lm in c.shuffled([x for x in lms if _plain(x)])[: c.n]:
        oid, num, seq = lm["line"]["order_line_id"].split("-")
        variants = [oid.lower() + f"-{num}-{seq}", f"{oid}_{num}_{seq}", f"{oid}-{num}-{int(seq)}", f"{oid}-{num}-0{seq}",
                    f"{oid}{num}{seq}", f"{oid} {num} {seq}"]
        lm["ref"] = variants[c.counts.get("L12_normalized", 0) % len(variants)]
        c.add("L12_normalized", "L12", lm, f"Invoice reference {lm['ref']} equals the order line {lm['line']['order_line_id']} after normalization")


@register("L10_seller_cancel", "lm", "L10")
def _l10_seller_cancel(c, lms):
    """Cancelled inside the notice period, no fee billed, but the seller cancelled (order carries cancelled_by = seller). The
    inside-notice lines that bill a fee are used up by the planted and waiver cases, so a notice-compliant cancelled line is given a
    longer notice term (a revised notice term on the order) and becomes the look-alike."""
    pool = [x for x in lms if x["line"]["special"] in ("cancel_inside", "cancel_clean") and free(x)
            and x["ms"] == x["ms"].replace(year=x["line"]["stop"].year, month=x["line"]["stop"].month, day=1)
            and (x["fee"] is None or x["fee"] and x["line"]["special"] == "cancel_inside")]
    for lm in c.shuffled(pool)[: c.n]:
        l = lm["line"]
        if l["special"] == "cancel_clean":
            l["notice_days"] = l["given"] + int(c.rng.integers(5, 16))
        lm["fee"] = None
        c.order_col(l["order_line_id"], "cancelled_by", "seller")
        c.add("L10_seller_cancel", "L10", lm, "Cancelled inside the notice period but by the seller (cancelled_by = seller): no cancellation fee is due")


# --------------------------------------------------------------------------- table-stage kinds
def _prepare_pool(c, t):
    """Invoices paid by one payment equal to their total, with a free anchor line-month for the decoy truth."""
    inv, pay = t["invoices"], t["payments"]
    sign = np.where(inv["credit_memo_flag"].astype(bool), -1.0, 1.0)
    total = (inv["billed_amount"] * sign).groupby(inv["invoice_id"]).sum().round(2)
    npay = pay.groupby("remittance_invoice_id").size()
    open_lms = {(x["line"]["order_line_id"], x["ms"]): x for x in c.lms if free(x)}
    cand = inv[(~inv["credit_memo_flag"].astype(bool)) & inv["order_line_id"].notna()].copy()
    cand["_key"] = list(zip(cand["order_line_id"], cand["period_start"]))
    # payment terms (tolerance, early-pay discount, bank-fee) are order-level: an order whose invoice carries a planted payment gap never gets one
    reg = c.lms[0]["reg"]
    paid_orders = {"ORD-" + iid.split("-")[2] for iid, own in reg.invoices.items() if own == "payments"}
    cand = cand[~cand["order_line_id"].str.rsplit("-", n=1).str[0].isin(paid_orders)]
    cand = cand[cand["_key"].isin(open_lms)].sort_values("billed_amount", ascending=False).drop_duplicates("invoice_id")
    for _, r in cand.iterrows():
        iid = r["invoice_id"]
        p = pay[pay["remittance_invoice_id"] == iid]
        if len(p) == 1 and npay[iid] == 1 and abs(float(p["amount"].iloc[0]) - float(total[iid])) < 0.005:
            c.pool.append({"inv": iid, "total": float(total[iid]), "pid": p["payment_id"].iloc[0], "payer": p["payer_id"].iloc[0],
                           "pdate": p["payment_date"].iloc[0], "line": r["order_line_id"], "ms": r["period_start"],
                           "order": r["order_line_id"].rsplit("-", 1)[0], "lm": open_lms[r["_key"]]})
    c.pool = c.shuffled(c.pool)


def _take(c, ok):
    for i, cand in enumerate(c.pool):
        if ok(cand):
            return c.pool.pop(i)
    return None


def _terms_free(c, cand, min_total):
    return cand["order"] not in c.out["terms"] and cand["total"] >= min_total


def _set_pay(t, pid, **cols):
    pay = t["payments"]
    for k, v in cols.items():
        pay.loc[pay["payment_id"] == pid, k] = v


@register("PAY_two_invoices", "table", "overpaid")
def _pay_two_invoices(c, t, lms):
    """One payment covers two invoices of the same payer: remittance lists both ids, amount equals their sum."""
    for _ in range(c.n):
        a = _take(c, lambda x: True)
        b = a and _take(c, lambda x: x["payer"] == a["payer"])
        if not b:
            if a:
                c.pool.append(a)
            break
        sep = ["; ", ", ", " / "][c.counts.get("PAY_two_invoices", 0) // 2 % 3]
        pay = t["payments"]
        _set_pay(t, a["pid"], amount=round(a["total"] + b["total"], 2), remittance_invoice_id=f"{a['inv']}{sep}{b['inv']}",
                 payment_date=max(a["pdate"], b["pdate"]))
        t["payments"] = pay[pay["payment_id"] != b["pid"]].copy()
        c.add("PAY_two_invoices", "overpaid", a["lm"], f"One payment covers {a['inv']} and {b['inv']}; the remittance lists both and the amount is their sum")
        c.add("PAY_two_invoices", "underpaid", b["lm"], f"Paid together with {a['inv']} in one remittance; {b['inv']} is not unpaid")


@register("PAY_tolerance", "table", "underpaid")
def _pay_tolerance(c, t, lms):
    """Short pay of 0.3-0.9% on an order whose terms accept short pays within payment_tolerance_pct."""
    for _ in range(c.n):
        a = _take(c, lambda x: _terms_free(c, x, 3000))
        if not a:
            break
        short = round(a["total"] * float(c.rng.uniform(0.3, 0.9)) / 100, 2)
        c.out["terms"][a["order"]] = {"payment_tolerance_pct": 1.0}
        _set_pay(t, a["pid"], amount=round(a["total"] - short, 2))
        c.add("PAY_tolerance", "underpaid", a["lm"], f"Short pay of {short:.2f} is inside the 1% payment tolerance written on the order")


@register("PAY_bank_fee", "table", "underpaid")
def _pay_bank_fee(c, t, lms):
    """Short by a wire fee the payer deducted; the remittance row carries the deduction amount and reason."""
    for _ in range(c.n):
        a = _take(c, lambda x: x["total"] >= 5000)
        if not a:
            break
        fee = float(c.rng.choice([15.0, 25.0, 35.0, 45.0]))
        _set_pay(t, a["pid"], amount=round(a["total"] - fee, 2), deduction_amount=fee, deduction_reason="bank_fee")
        c.add("PAY_bank_fee", "underpaid", a["lm"], f"Short by {fee:.2f}, a bank wire fee the payer deducted (deduction_reason on the payment)")


@register("PAY_early_discount", "table", "underpaid")
def _pay_early_discount(c, t, lms):
    """Paid inside the early-payment window less the discount % written in the order's payment terms."""
    for _ in range(c.n):
        a = _take(c, lambda x: _terms_free(c, x, 2000))
        if not a:
            break
        pct, days = float(c.rng.choice([1.0, 1.5, 2.0])), int(c.rng.choice([10, 15]))
        c.out["terms"][a["order"]] = {"early_pay_discount_pct": pct, "early_pay_days": days}
        invoice_date = _month_end(a["ms"]) + timedelta(days=1)
        _set_pay(t, a["pid"], amount=round(a["total"] * (1 - pct / 100), 2),
                 payment_date=invoice_date + timedelta(days=int(c.rng.integers(2, days + 1))))
        c.add("PAY_early_discount", "underpaid", a["lm"], f"Paid within {days} days of the invoice date less the {pct:g}% early-payment discount in the order terms")


@register("PAY_credit_deduction", "table", "underpaid")
def _pay_credit_deduction(c, t, lms):
    """Short by a credit memo already issued for that invoice month (credit_memo row dated before the payment)."""
    rows = []
    for k in range(c.n):
        a = _take(c, lambda x: x["total"] >= 2000)
        if not a:
            break
        amt = round(a["total"] * float(c.rng.uniform(0.015, 0.05)), 2)
        rows.append({"credit_memo_id": f"CM-{901 + k}", "order_line_id": a["line"], "invoice_period": a["ms"],
                     "credit_date": _month_end(a["ms"]) + timedelta(days=8), "amount": amt, "reverses_credit_memo_id": None})
        _set_pay(t, a["pid"], amount=round(a["total"] - amt, 2))
        c.add("PAY_credit_deduction", "underpaid", a["lm"], f"Short by {amt:.2f}, equal to a credit memo already issued for this invoice month")
    if rows:
        t["credit_memo"] = pd.concat([t["credit_memo"], pd.DataFrame(rows)], ignore_index=True)


# --------------------------------------------------------------------------- entry points
def _enabled(c, fn):
    return bool(c.switch.get(fn.kind, True))


def plant_blind_decoys(cfg, lms, rng_seed_offset=303) -> dict:
    """Hard mode only. Runs the "lm" kinds; returns the _plant_decoys dict shape plus order_cols, approvals, terms and the
    state ("blind_state") the table stage needs."""
    c = Ctx(cfg, lms, rng_seed_offset)
    if cfg["hard"].get("blind_decoys", {}).get("enabled", True):
        for fn in BLIND_KINDS:
            if fn.stage == "lm" and _enabled(c, fn):
                fn(c, lms)
    return {**c.out, "blind_state": c}


def merge_blind(dec, blind) -> dict:
    """Merge a plant_blind_decoys dict into the dict _plant_decoys returned (lists concatenated, dicts updated)."""
    for k, v in blind.items():
        if isinstance(v, list):
            dec[k] = list(dec.get(k, [])) + v
        elif isinstance(v, dict):
            dec.setdefault(k, {}).update(v)
        else:
            dec[k] = v
    return dec


def apply_blind_tables(cfg, tables, dec, lms) -> None:
    """Hard mode only: new optional columns on orders, invoices, payments and makegoods; the "table" kinds; decoys appended to
    dec["decoys"]. Mutates tables in place."""
    c = dec["blind_state"]
    if cfg["hard"].get("blind_decoys", {}).get("enabled", True):
        _prepare_pool(c, tables)
        for fn in BLIND_KINDS:
            if fn.stage == "table" and _enabled(c, fn):
                fn(c, tables, lms)
    seen = {d["decoy_id"] for d in dec["decoys"]}
    dec["decoys"] = list(dec["decoys"]) + [d for d in c.out["decoys"] if d["decoy_id"] not in seen]   # keep the other decoys and noise
    o = tables["orders"]
    for col, typ in ORDER_COLS.items():
        o[col] = pd.Series([None] * len(o), dtype=typ, index=o.index)
    for i, r in o.iterrows():
        for col, v in {**c.out["terms"].get(r["order_id"], {}), **c.out["order_cols"].get(r["order_line_id"], {})}.items():
            o.at[i, col] = v
    inv = tables["invoices"]
    inv["invoice_date"] = [x + timedelta(days=1) for x in inv["period_end"]]
    pay = tables["payments"]
    for col in ("deduction_amount", "deduction_reason"):
        if col not in pay.columns:
            pay[col] = None
    pay["deduction_amount"] = pay["deduction_amount"].astype(float)
    mg = tables["makegoods"]
    start = int(mg["makegood_id"].str[3:].astype(int).max()) + 1 if len(mg) else 501
    rows = [(f"MG-{start + i}",) + r[:6] + (r[6], r[7], r[8]) for i, r in enumerate(c.out["approvals"])]
    ext = pd.DataFrame(rows, columns=list(mg.columns) + MAKEGOOD_COLS) if rows else None
    for col in MAKEGOOD_COLS:
        mg[col] = None
    if ext is not None:
        tables["makegoods"] = pd.concat([mg, ext], ignore_index=True)
