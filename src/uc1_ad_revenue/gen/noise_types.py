"""Hard-mode business noise: normal things in a seller's data that must NOT be flagged. Each type is one small function registered in
NOISE_TYPES (config hard.noise_types switches them on); a new type is a new function plus a config entry, no central edit.

A noise function marks line-months (lm keys read by delivery.py / invoices.py) and returns decoy rows (decoy_id N_<type>-NNN) so the
scorer can report, per type, how many were wrongly flagged. Own rng (seed + 404): clean mode and other draws are untouched."""
from __future__ import annotations

from uc1_ad_revenue.gen.reservations import claim, free  # noqa: F401

from datetime import timedelta

from core import gen as coregen
from uc1_ad_revenue.gen.common import _dim, _month_end, _plain  # noqa: F401

NOISE_TYPES: dict = {}


def noise_type(f):
    NOISE_TYPES[f.__name__] = f
    return f


def _digital(lm) -> bool:
    l = lm["line"]
    return _plain(lm) and l["channel"] != "linear" and l["billing_basis"] != "currency" and bool(lm["d3"]) and bool(lm["d1"])


def _drift(ref: str, rng) -> str:
    """ORD-1001-01 written as ord-1001-01, ' ORD-1001-01', 'ORD-01001-01' or 'ORD-1001-001' (case, blanks, leading zeros)."""
    a, b, c = ref.split("-")
    return [ref.lower(), f" {ref} ", f"{a}-0{b}-{c}", f"{a}-{b}-0{c}", f"{ref} "][int(rng.integers(5))]


def _pick(pool, n, rng):
    return [pool[int(i)] for i in rng.permutation(len(pool))[:n]]


@noise_type
def rounding_difference(lm, rng):
    """Billed vs billable differ by a rounding amount: under $1 and under 0.5% of the line."""
    amt = lm["billed_amount"]
    cap = min(0.99, 0.004 * amt)
    lm["round_delta"] = round(float(rng.uniform(0.02, max(0.03, cap))) * (1 if rng.random() < 0.5 else -1), 2)
    return "L11", "Invoice differs from billable by a rounding amount under $1 / 0.5%"


@noise_type
def month_end_next_day(lm, rng):
    """The last day's delivery is recorded on the first day of the next month, so it crosses the invoice period."""
    lm["next_day_shift"] = True
    return "L1", "Month-end delivery recorded on the next day: a day of delivery sits in the following invoice period"


@noise_type
def third_party_resend_v2(lm, rng):
    """The 3P file for the month was sent twice: version 1 (preliminary, off by 5-30%) and version 2 replacing it."""
    lm["resend_v2"] = float(rng.uniform(0.70, 0.95)) if rng.random() < 0.5 else float(rng.uniform(1.05, 1.30))
    return "L3", "3P file re-sent as version 2 replacing version 1: only the latest version counts"


@noise_type
def first_party_file_twice(lm, rng):
    """The 1P delivery file was sent twice: the same rows appear again (served would double if not de-duplicated)."""
    lm["dup_file"] = True
    return "L2", "1P delivery file received twice with identical rows"


@noise_type
def order_reference_drift(lm, rng):
    """The invoice carries the order line reference with case, blank or leading-zero drift that normalization removes."""
    lm["ref"] = _drift(lm["line"]["order_line_id"], rng)
    return "L12", "Order reference differs from the order only by case, blanks or leading zeros"


def plant_noise(cfg, lms) -> dict:
    h = cfg["hard"]
    n = max(1, int(round(h["noise_per_item"] * cfg["scale"])))
    rng = coregen.make_rng(int(cfg["seed"]) + 404)
    rows = []
    for name in h["noise_types"]:
        f = NOISE_TYPES[name]
        pool = [lm for lm in lms if _digital(lm) and (name != "month_end_next_day" or (lm["act"] == _dim(lm["ms"]) and lm["m"] != max(x["m"] for x in lms)))]
        for k, lm in enumerate(_pick(pool, n, rng), 1):
            code, why = f(lm, rng)
            claim(lm, "noise_decoy", invoice=True)
            rows.append({"decoy_id": f"N_{name}-{k:03d}", "order_line_id": lm["line"]["order_line_id"],
                         "invoice_period": lm["ms"].isoformat(), "looks_like_code": code, "why_legit": why})
    return {"decoys": rows}
