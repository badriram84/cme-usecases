"""Explanation cards: one small JSON per section recommendation, built in plain Python from the pricing output (no LLM)."""
import math

import pandas as pd

FLAG_COLS = ("dow", "month", "team_form", "competing", "weather", "artist_tier")


def _clean(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if hasattr(v, "item"):
        v = v.item()
    return round(v, 2) if isinstance(v, float) else v


def _label(pct: float, pos: str, neg: str) -> str:
    return pos if pct > 0 else neg if pct < 0 else "in line"


def build_card_ex(sig: dict, ctx: dict | None, days_out: int, max_step_pct: float) -> tuple[dict, list[str]]:
    """sig: a gold_price_section_signal row (section, direction, raw_change_pct, change_pct, reason_codes, pace_ratio, resale_ratio or resale_vs_event_median,
    current_face, recommended_face); ctx: the event's context row. Percent differences are against comparables / peers."""
    codes = [c for c in str(sig["reason_codes"]).split(",") if c and c != "NO_SIGNAL"]
    pace = round((float(sig["pace_ratio"]) - 1) * 100, 1) if _clean(sig.get("pace_ratio")) is not None else None
    rr = sig.get("resale_vs_event_median", sig.get("resale_ratio"))      # peers = the event's median section (the engine's own comparison)
    res = round((float(rr) - 1) * 100, 1) if _clean(rr) is not None else None
    capped = abs(round(float(sig["change_pct"]), 1)) < abs(round(float(sig["raw_change_pct"]), 1))
    codes, dropped = reconcile_codes(codes, pace, res, capped)
    card = {
        "section": str(sig["section"]), "days_out": int(days_out), "direction": sig["direction"],
        "current_price": round(float(sig["current_face"]), 2), "recommended_price": round(float(sig["recommended_face"]), 2),
        "change_pct": round(float(sig["change_pct"]), 1), "reason_codes": codes,
        "pace_vs_comparables": None if pace is None else {"difference_pct": pace, "meaning": _label(pace, "selling faster than comparable sections", "selling slower than comparable sections")},
        "resale_vs_peers": None if res is None else {"difference_pct": res, "meaning": _label(res, "resale asks above peer sections", "resale asks below peer sections")},
        "event_context": {k: _clean((ctx or {}).get(k)) for k in FLAG_COLS if (ctx or {}).get(k) is not None},
        "guardrails": {"max_step_pct": max_step_pct, "fired": [c for c in codes if c in ("GUARDRAIL_CAPPED", "JURISDICTION_CAP")],
                       "capped": capped, "uncapped_change_pct": round(float(sig["raw_change_pct"]), 1)},
    }
    card.update(derived_fields(card))
    return card, dropped


def derived_fields(card: dict) -> dict:
    """Numbers the explainer may name, computed here so the model never does the arithmetic."""
    g, p, r = card["guardrails"], card.get("pace_vs_comparables"), card.get("resale_vs_peers")
    return {"change_amount": round(card["recommended_price"] - card["current_price"], 2), "uncapped_change_pct": g["uncapped_change_pct"],
            "cap_limit_pct": g["max_step_pct"], "capped": g["capped"],
            "resale_vs_peers_pct": None if r is None else r["difference_pct"], "pace_vs_comps_pct": None if p is None else p["difference_pct"]}


def build_card(sig: dict, ctx: dict | None, days_out: int, max_step_pct: float) -> dict:
    return build_card_ex(sig, ctx, days_out, max_step_pct)[0]


# reason code -> the condition on the card's own numbers that must hold (pace/res = difference_pct or None; capped = change smaller than uncapped)
_CONDITIONS = {"PACE_BEHIND": lambda pace, res, capped: pace is not None and pace < 0, "PACE_AHEAD": lambda pace, res, capped: pace is not None and pace > 0,
               "RESALE_BELOW_PEERS": lambda pace, res, capped: res is not None and res < 0, "RESALE_ABOVE_PEERS": lambda pace, res, capped: res is not None and res > 0,
               "GUARDRAIL_CAPPED": lambda pace, res, capped: capped}


def reconcile_codes(codes: list, pace, res, capped: bool) -> tuple[list, list]:
    """Keep a reason code only when its condition holds on the card's own numbers. The engine decides its pace code from a residual against a
    fitted line, the card shows the raw pace ratio, and the two can disagree in sign (and a floor section may have no ratio at all).
    The card never tells the explainer something its own numbers contradict; dropped codes are returned for reporting."""
    keep = [c for c in codes if c not in _CONDITIONS or _CONDITIONS[c](pace, res, capped)]
    return keep, [c for c in codes if c not in keep]


def card_consistency(card: dict) -> list[str]:
    """Violations of the reason-code conditions on one card's own numbers (empty = consistent). Also direction against the sign of the change."""
    p, r = card.get("pace_vs_comparables"), card.get("resale_vs_peers")
    g = card["guardrails"]
    pace, res = (p or {}).get("difference_pct"), (r or {}).get("difference_pct")
    capped = g["capped"]
    bad = [f"{c} but {k}" for c, k in [(c, "condition fails on the card") for c in card["reason_codes"] if c in _CONDITIONS and not _CONDITIONS[c](pace, res, capped)]]
    if capped and abs(card["change_pct"]) >= abs(g["uncapped_change_pct"]):
        bad.append("capped but the change is not smaller than the uncapped change")
    if card["direction"] == "increase" and card["change_pct"] < 0 or card["direction"] == "decrease" and card["change_pct"] > 0:
        bad.append("direction against the sign of the change")
    return bad


def rank_top(signals: pd.DataFrame, stakes: pd.DataFrame, n: int) -> pd.DataFrame:
    """The n sections with the most money at stake among those with a recommendation: |uncapped change %| x average face x unsold seats."""
    s = signals[signals["direction"].isin(["increase", "decrease"])].merge(stakes[["event_id", "section", "avg_face", "unsold"]], on=["event_id", "section"], how="left")
    s["at_stake"] = s["raw_change_pct"].abs() / 100.0 * s["avg_face"].fillna(0) * s["unsold"].fillna(0).clip(lower=0)
    return s.sort_values(["at_stake", "event_id", "section"], ascending=[False, True, True], kind="stable").head(n).reset_index(drop=True)
