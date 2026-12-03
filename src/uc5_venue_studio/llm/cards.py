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


def build_card(sig: dict, ctx: dict | None, days_out: int, max_step_pct: float) -> dict:
    """sig: a gold_price_section_signal row (section, direction, raw_change_pct, change_pct, reason_codes, pace_ratio, resale_ratio or resale_vs_event_median,
    current_face, recommended_face); ctx: the event's context row. Percent differences are against comparables / peers."""
    codes = [c for c in str(sig["reason_codes"]).split(",") if c and c != "NO_SIGNAL"]
    pace = round((float(sig["pace_ratio"]) - 1) * 100, 1) if _clean(sig.get("pace_ratio")) is not None else None
    rr = sig.get("resale_vs_event_median", sig.get("resale_ratio"))      # peers = the event's median section (the engine's own comparison)
    res = round((float(rr) - 1) * 100, 1) if _clean(rr) is not None else None
    card = {
        "section": str(sig["section"]), "days_out": int(days_out), "direction": sig["direction"],
        "current_price": round(float(sig["current_face"]), 2), "recommended_price": round(float(sig["recommended_face"]), 2),
        "change_pct": round(float(sig["change_pct"]), 1), "reason_codes": codes,
        "pace_vs_comparables": None if pace is None else {"difference_pct": pace, "meaning": _label(pace, "selling faster than comparable sections", "selling slower than comparable sections")},
        "resale_vs_peers": None if res is None else {"difference_pct": res, "meaning": _label(res, "resale asks above peer sections", "resale asks below peer sections")},
        "event_context": {k: _clean((ctx or {}).get(k)) for k in FLAG_COLS if (ctx or {}).get(k) is not None},
        "guardrails": {"max_step_pct": max_step_pct, "fired": [c for c in codes if c in ("GUARDRAIL_CAPPED", "JURISDICTION_CAP")],
                       "uncapped_change_pct": round(float(sig["raw_change_pct"]), 1)},
    }
    return card


def rank_top(signals: pd.DataFrame, stakes: pd.DataFrame, n: int) -> pd.DataFrame:
    """The n sections with the most money at stake among those with a recommendation: |uncapped change %| x average face x unsold seats."""
    s = signals[signals["direction"].isin(["increase", "decrease"])].merge(stakes[["event_id", "section", "avg_face", "unsold"]], on=["event_id", "section"], how="left")
    s["at_stake"] = s["raw_change_pct"].abs() / 100.0 * s["avg_face"].fillna(0) * s["unsold"].fillna(0).clip(lower=0)
    return s.sort_values(["at_stake", "event_id", "section"], ascending=[False, True, True], kind="stable").head(n).reset_index(drop=True)
