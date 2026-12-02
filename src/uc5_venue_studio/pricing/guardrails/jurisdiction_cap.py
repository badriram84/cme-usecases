"""Jurisdiction cap: the highest price allowed is the deal sheet maximum and the jurisdiction markup cap over today's price."""
import pandas as pd

NAME = "jurisdiction_cap"


def max_price(current: float, deal_max: float | None, markup_cap_pct: float | None) -> tuple[float | None, str | None]:
    """Highest price allowed: the deal sheet maximum and the jurisdiction's markup cap over today's price (blank cap = none).
    Returns (limit, code) where code says which one binds."""
    limits = []
    if deal_max is not None and not pd.isna(deal_max):
        limits.append((float(deal_max), "DEAL_CEILING"))
    if markup_cap_pct is not None and not pd.isna(markup_cap_pct):
        limits.append((current * (1 + float(markup_cap_pct) / 100.0), "JURISDICTION_CAP"))
    if not limits:
        return None, None
    return min(limits)



def apply_markup_cap(change_pct, cap_pct):
    """A section increase may not exceed the jurisdiction's markup cap. Returns (change, hit) elementwise (blank cap = none)."""
    import numpy as np
    change, cap = np.asarray(change_pct, float), np.asarray(cap_pct, float)
    hit = (change > 0) & ~np.isnan(cap) & (change > cap + 1e-9)
    return np.where(hit, cap, change), hit


def integrity(sig, rec, step_pct: float) -> dict:
    """No recommended level price is above the highest allowed price (max_price: deal ceiling or jurisdiction cap)."""
    lim = rec[rec["max_price"].notna()]
    return {"n": len(lim), "ok": int((lim["recommended_face"] <= lim["max_price"] + 0.011).sum()),
            "what": "level prices with a limit that stayed at or under it"}
