"""Deal floor: a level's price never goes below the deal sheet's minimum price."""
import pandas as pd

NAME = "deal_floor"


def apply_floor(price: float, floor: float, deal_min) -> tuple[float, float, bool]:
    """Raise the floor to the deal minimum and the price to the floor. Returns (price, floor, floor_bound)."""
    if deal_min is not None and not pd.isna(deal_min) and floor < deal_min:
        floor = float(deal_min)
        if price < floor:
            return floor, floor, True
    return price, floor, False


def integrity(sig, rec, step_pct: float) -> dict:
    """No recommended level price is below its floor (step floor or the deal minimum)."""
    return {"n": len(rec), "ok": int((rec["recommended_face"] >= rec["floor"] - 0.011).sum()),
            "what": "level prices at or above their floor"}
