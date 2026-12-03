"""Hard-mode planted gaps beyond the one-gap-per-line-month ones. Each kind is a function registered in HARD_PLANTS (config
hard.planted_kinds switches them on). Truth comes from the generator parameters, with the same gap definitions as planted.py."""
from __future__ import annotations

from uc1_ad_revenue.gen.reservations import claim, free  # noqa: F401

from core import gen as coregen
from uc1_ad_revenue.gen.common import _fmt, _net, _plain, _reprice  # noqa: F401

HARD_PLANTS: dict = {}


def hard_plant(f):
    HARD_PLANTS[f.__name__] = f
    return f


@hard_plant
def double_gap_l1_l11(cfg, rng, lms, truth, n):
    """Two gaps on one line-month: a guaranteed digital line under-delivered (L1, no makegood) and invoiced at a wrong rate (L11).
    L1 = shortfall at the contract rate; L11 = contract amount of the billed units minus the amount billed."""
    pool = [lm for lm in lms if _plain(lm) and lm["line"]["channel"] != "linear"
            and lm["line"]["billing_basis"] != "currency" and lm["line"]["guarantee_type"] == "guaranteed" and lm["d3"] and lm["d1"]]
    done = 0
    for i in rng.permutation(len(pool)):
        if done >= n:
            break
        lm, l = pool[int(i)], pool[int(i)]["line"]
        f = float(rng.uniform(0.30, 0.55))
        d3 = int(round(lm["booked"] * (1 - f)))
        d1 = int(round(d3 / (1 - lm["u"])))
        bu = d1 if l["billing_basis"] == "1p" else d3
        rate = round(l["gross_rate"] * (1 - float(rng.uniform(0.05, 0.15))), 6)
        lm.update(d3=d3, d1=d1, billed_units=bu, rate_used=rate)
        _reprice(lm)
        key = {"order_line_id": l["order_line_id"], "invoice_period": lm["ms"].isoformat()}
        truth.add("L1", key, round(_net(lm["booked"] - bu, l["gross_rate"], l["rate_type"], l["comm"]), 2),
                  f"Guaranteed line delivered {100 * (1 - f):.0f}% of booked in {_fmt(lm['ms'])}; no makegood (also wrong rate)")
        truth.add("L11", key, round(lm["billable_amount"] - lm["billed_amount"], 2),
                  f"Invoice applied rate {rate} instead of {l['gross_rate']} in {_fmt(lm['ms'])} (also under-delivered)")
        claim(lm, "planted_hard")
        done += 1
    return {"double_gap_l1_l11": done}


# One random stream per kind (seed + offset), so adding a kind never shifts another kind's draws.
KIND_OFFSET = {"double_gap_l1_l11": 505, "mid_month_rate_l11": 506, "mid_month_basis_l4": 507, "edge_l1": 508, "edge_l11": 509}


def finish_deferred(lms, truth) -> None:
    """Truth that needs the written per-day delivery (day-level gaps): each plant leaves lm["finish"] callables, run after delivery."""
    for lm in lms:
        for fn in lm.get("finish", ()):
            fn(truth)


def plant_hard_gaps(cfg, lms, truth) -> dict:
    h = cfg["hard"]
    stats = {}
    for name in h["planted_kinds"]:
        n = max(1, int(round(h["planted_kind_count"] * cfg["scale"])))
        stats.update(HARD_PLANTS[name](cfg, coregen.make_rng(int(cfg["seed"]) + KIND_OFFSET[name]), lms, truth, n))
    return stats


from uc1_ad_revenue.gen import planted_day, planted_edge  # noqa: E402,F401  (register the kinds)
