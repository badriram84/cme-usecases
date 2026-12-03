"""Hard-mode plants just past a band edge: L1 and L11 gaps a little over the line the rules treat as green. Bands come from config
(hard.edge: shortfall percent for L1, rate cut percent for L11), set before any run. Truth uses the same gap definitions as planted.py."""
from __future__ import annotations

from uc1_ad_revenue.gen.reservations import claim, free  # noqa: F401

from uc1_ad_revenue.gen.common import _fmt, _net, _plain, _reprice
from uc1_ad_revenue.gen.planted_hard import hard_plant


def _pool(lms, rng, guaranteed=False):
    pool = [lm for lm in lms if _plain(lm) and lm["line"]["channel"] != "linear"
            and lm["line"]["billing_basis"] != "currency" and lm["d3"] and lm["d1"]
            and (not guaranteed or lm["line"]["guarantee_type"] == "guaranteed")]
    return [pool[int(i)] for i in rng.permutation(len(pool))]


@hard_plant
def edge_l1(cfg, rng, lms, truth, n):
    """Guaranteed digital line short of booked by a few percent: just past the amber edge and the one-day boundary guard."""
    done = 0
    for lm in _pool(lms, rng, guaranteed=True):
        if done >= n:
            break
        l = lm["line"]
        f = float(rng.uniform(*cfg["hard"]["edge"]["l1_shortfall_pct"])) / 100
        d3 = int(round(lm["booked"] * (1 - f)))
        d1 = int(round(d3 / (1 - lm["u"])))
        bu = d1 if l["billing_basis"] == "1p" else d3
        day = l["booked_units"] / ((l["end_date"] - l["start_date"]).days + 1)
        if lm["booked"] - bu < 1.25 * day:        # past the rules' one-day-of-delivery guard too, or the plant would sit inside the tolerance
            continue
        lm.update(d3=d3, d1=d1, billed_units=bu)
        _reprice(lm)
        truth.add("L1", {"order_line_id": l["order_line_id"], "invoice_period": lm["ms"].isoformat()},
                  round(_net(lm["booked"] - bu, l["gross_rate"], l["rate_type"], l["comm"]), 2),
                  f"Edge: guaranteed line {100 * f:.1f}% short of booked in {_fmt(lm['ms'])}; no makegood")
        claim(lm, "planted_edge")
        done += 1
    return {"edge_l1": done}


@hard_plant
def edge_l11(cfg, rng, lms, truth, n):
    """Invoice rate a fraction of a percent under contract: just past the 0.5% / $1 green edge."""
    done = 0
    for lm in _pool(lms, rng):
        if done >= n:
            break
        l = lm["line"]
        c = float(rng.uniform(*cfg["hard"]["edge"]["l11_rate_cut_pct"])) / 100
        if lm["billed_amount"] * c < cfg["hard"]["edge"]["l11_min_gap_usd"]:
            continue
        rate = round(l["gross_rate"] * (1 - c), 6)
        lm["rate_used"] = rate
        _reprice(lm)
        gap = round(lm["billable_amount"] - lm["billed_amount"], 2)
        truth.add("L11", {"order_line_id": l["order_line_id"], "invoice_period": lm["ms"].isoformat()}, gap,
                  f"Edge: invoice rate {rate} is {100 * c:.2f}% under contract in {_fmt(lm['ms'])}")
        claim(lm, "planted_edge")
        done += 1
    return {"edge_l11": done}
