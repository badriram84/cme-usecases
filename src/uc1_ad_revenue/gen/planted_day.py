"""Hard-mode plants with day-level truth: a mid-month amendment that billing ignores (the invoice keeps the old term for the whole month).
Day-level definition (same as sql/uc1/transform/15_day_terms.sql): the amended term applies from its effective day; billable = sum over
days of units_day x rate_day x (1 - commission). Truth is computed after delivery from the per-day units the generator wrote. Months after
the amendment are billed on the new term (legitimate), so the whole tail is marked used."""
from __future__ import annotations

from uc1_ad_revenue.gen.reservations import claim, free  # noqa: F401

from datetime import timedelta

from uc1_ad_revenue.gen.common import _fmt, _net, _plain, _reprice
from uc1_ad_revenue.gen.planted_hard import hard_plant


def _free(lm) -> bool:
    l = lm["line"]
    return (_plain(lm) and l["channel"] != "linear" and l["billing_basis"] != "currency" and bool(lm["d1"]) and bool(lm["d3"])
            and not lm.get("outage"))


def _candidates(lms, rng, line_ok):
    """(tail, pos-month) pairs: a digital line whose month `pos` is a full month and every month from there on is plain and unused."""
    by_line = {}
    for lm in sorted(lms, key=lambda x: x["m"]):
        by_line.setdefault(lm["line"]["idx"], []).append(lm)
    groups = list(by_line.values())
    for i in rng.permutation(len(groups)):
        g = groups[int(i)]
        if not line_ok(g[0]["line"]):
            continue
        for pos in range(len(g)):
            tail = g[pos:]
            if tail[0]["act"] >= 28 and all(_free(x) for x in tail):
                yield tail
                break


def _key(lm):
    return {"order_line_id": lm["line"]["order_line_id"], "invoice_period": lm["ms"].isoformat()}


@hard_plant
def mid_month_rate_l11(cfg, rng, lms, truth, n):
    """Rate amendment effective mid-month; the invoice for that month bills the old rate all month (L11, gap = billed - day-level billable)."""
    h = cfg["hard"]["mid_month"]
    done = 0
    for tail in _candidates(lms, rng, lambda l: True):
        if done >= n:
            break
        lm, l = tail[0], tail[0]["line"]
        k = int(rng.integers(h["day_min"], h["day_max"] + 1))
        new = round(l["gross_rate"] * (1 - float(rng.uniform(*h["rate_cut"]))), 6)
        lm.setdefault("amend_rows", []).append((l["order_line_id"], lm["ms"] + timedelta(days=k), "rate", f"{l['gross_rate']:g}", f"{new:g}"))

        def finish(truth, lm=lm, l=l, k=k, new=new):
            day = lm["day1"] if l["billing_basis"] == "1p" else lm["day3"]
            u = int(day[k:].sum())
            gap = round(_net(u, l["gross_rate"], l["rate_type"], l["comm"]) - _net(u, new, l["rate_type"], l["comm"]), 2)
            truth.add("L11", _key(lm), gap, f"Rate amended to {new} from day {k + 1} of {_fmt(lm['ms'])}; invoice kept {l['gross_rate']} all month")
        lm.setdefault("finish", []).append(finish)
        for x in tail:
            claim(x, "planted_day")
        for x in tail[1:]:
            x["rate_used"] = new
            _reprice(x)
        done += 1
    return {"mid_month_rate_l11": done}


@hard_plant
def mid_month_basis_l4(cfg, rng, lms, truth, n):
    """Billing basis amended 1P -> 3P mid-month; the invoice for that month stays on 1P (L4, gap = 1P minus 3P units from the effective day)."""
    h = cfg["hard"]["mid_month"]
    done = 0
    for tail in _candidates(lms, rng, lambda l: l["billing_basis"] == "1p"):
        if done >= n:
            break
        lm, l = tail[0], tail[0]["line"]
        k = int(rng.integers(h["basis_day_min"], h["basis_day_max"] + 1))
        g = float(rng.uniform(*h["basis_gap"]))
        lm["post_gap"] = (k, g)
        lm.setdefault("amend_rows", []).append((l["order_line_id"], lm["ms"] + timedelta(days=k), "billing_basis", "1p", "3p"))

        def finish(truth, lm=lm, l=l, k=k):
            u = abs(int(lm["day1"][k:].sum()) - int(lm["day3"][k:].sum()))
            truth.add("L4", _key(lm), round(_net(u, l["gross_rate"], l["rate_type"], l["comm"]), 2),
                      f"Basis amended to 3P from day {k + 1} of {_fmt(lm['ms'])}; invoice stayed on 1P all month")
        lm.setdefault("finish", []).append(finish)
        for x in tail:
            claim(x, "planted_day")
        for x in tail[1:]:
            x.update(basis_used="3p", billed_units=x["d3"])
            _reprice(x)
        done += 1
    return {"mid_month_basis_l4": done}


def amend_rows(lms) -> list:
    return [r for lm in lms for r in lm.get("amend_rows", ())]
