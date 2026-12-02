"""Step cap: a price never moves by more than max_step_pct in one recommendation (and never down when decreases are not allowed)."""

NAME = "step_cap"


def clamp_step(current: float, target: float, max_step_pct: float, allow_decrease: bool = True) -> tuple[float, list[str]]:
    """Move from `current` to `target` by at most max_step_pct, and never down when decreases are not allowed."""
    lo, hi = current * (1 - max_step_pct / 100.0), current * (1 + max_step_pct / 100.0)
    codes = []
    if not allow_decrease and target < current:
        return current, ["DECREASE_BLOCKED"]
    if target > hi + 1e-9:
        return hi, ["GUARDRAIL_CAPPED"]
    if target < lo - 1e-9:
        return lo, ["GUARDRAIL_CAPPED"]
    return target, codes



def integrity(sig, rec, step_pct: float) -> dict:
    """Every section signal whose raw change is beyond +/- step_pct must end within the step and carry GUARDRAIL_CAPPED."""
    big = sig[sig["raw_change_pct"].abs() > step_pct + 1e-6]
    has = big["reason_codes"].fillna("").str.split(",").map(lambda c: "GUARDRAIL_CAPPED" in c)
    return {"n": len(big), "ok": int((has & (big["change_pct"].abs() <= step_pct + 1e-6)).sum()),
            "what": f"raw recommendations beyond +/-{step_pct:g}% clipped to the step with GUARDRAIL_CAPPED"}
