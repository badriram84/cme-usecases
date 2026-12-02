"""Allotment board: one action per upcoming event x section, from the forecast and the seats still unsold.

Actions: hold | rescale | release_holds (with a date) | allot_partner (qty, floor price, by date).
Rules (thresholds in config/uc5/allotment.yaml), first match wins:
  1. nothing left to sell (sold out)            -> no row: no action on a sold-out section
  2. unsold p80 == 0 (sells out even cautiously) -> hold
  3. unsold p50 >= act share of seats:  holds cover enough of it -> release_holds by decision date + notice days
                                         otherwise              -> allot_partner of the p50 unsold, at or above the floor
  4. unsold p80 >= rescale share and the price signal says decrease -> rescale
  5. otherwise hold
Accessible and companion seats are never in these counts (they are locked); every row for a section that has them says
ADA_LOCKED. The partner floor is the average face less the discount, never below the deal sheet minimum; the jurisdiction's
markup cap gives the partner's maximum price. unsold p50 = seats - forecast_p50; unsold p80 = seats - forecast_p80.
"""
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

CONFIG = Path(__file__).resolve().parents[3] / "config" / "uc5" / "allotment.yaml"
BOARD_COLS = ["event_id", "section", "action", "qty", "floor_price", "by_date", "expected_unsold_p50", "expected_unsold_p80",
              "rationale", "reason_codes", "max_price", "seats_left", "days_out"]
ACTIONS = ("hold", "rescale", "release_holds", "allot_partner")


def load_allotment_config(path=None) -> dict:
    return yaml.safe_load(Path(path or CONFIG).read_text(encoding="utf-8"))


def _nn(x):
    return x is not None and not pd.isna(x)


def decide(r: dict, cfg: dict, days_out: int) -> dict | None:
    """One row of inputs -> one action row (dict), or None for a sold-out section."""
    seats, sold = int(r["seats"]), int(r["sold"])
    left = seats - sold
    if left <= 0:
        return None
    u50 = max(seats - int(r["forecast_p50"]), 0)
    u80 = max(seats - int(r["forecast_p80"]), u50)
    held = int(r.get("held_seats") or 0)
    decision = pd.Timestamp(r["event_date"]).date() - timedelta(days=days_out)
    codes = ["ADA_LOCKED"] if int(r.get("ada_seats") or 0) > 0 else []
    action, qty, floor, by, top = "hold", 0, None, None, None
    if u80 == 0:
        codes.append("SELLS_OUT_P80")
    elif u50 >= cfg["unsold_share_act"] * seats and u50 >= cfg["min_qty"]:
        codes.append("UNSOLD_P50_HIGH")
        if held > 0 and held >= cfg["release_cover_share"] * u50:
            action, qty = "release_holds", min(held, max(u50, cfg["min_qty"]))
            by = decision + timedelta(days=cfg["release_notice_days"])
            codes.append("HOLDS_AVAILABLE")
        else:
            action, qty = "allot_partner", min(u50, left)
            by = pd.Timestamp(r["event_date"]).date() - timedelta(days=cfg["partner_lead_days"])
            face = float(r["avg_face"])
            floor = round(face * (1 - cfg["partner_discount_pct"] / 100.0) + 1e-9, 2)
            if _nn(r.get("deal_min_price")) and floor < float(r["deal_min_price"]):
                floor = round(float(r["deal_min_price"]), 2)
                codes.append("FLOOR_DEAL_MIN")
            if _nn(r.get("markup_cap_pct")):
                top = round(face * (1 + float(r["markup_cap_pct"]) / 100.0), 2)
                codes.append("JURISDICTION_CAP")
            codes.append("ALLOT_PARTNER")
    elif u80 >= cfg["unsold_share_rescale"] * seats and r.get("direction") == "decrease":
        action, qty = "rescale", u80
        codes.append("PRICE_SIGNAL_DECREASE")
    else:
        codes.append("ON_TRACK")
    why = (f"{left} seats still unsold; forecast leaves {u50} unsold (median) and {u80} (cautious). "
           f"Action {action}" + (f" of {qty} seats" if qty else "") + ".")
    return {"event_id": r["event_id"], "section": r["section"], "action": action, "qty": int(qty), "floor_price": floor,
            "by_date": by, "expected_unsold_p50": u50, "expected_unsold_p80": u80, "rationale": why,
            "reason_codes": ",".join(codes), "max_price": top, "seats_left": left, "days_out": days_out}


def board(sec: pd.DataFrame, cfg: dict, days_out: int) -> pd.DataFrame:
    """sec: one row per event x section with seats, held_seats, sold, forecast_p50, forecast_p80, avg_face, deal_min_price,
    markup_cap_pct, ada_seats, event_date, direction, first_release. Returns the board, biggest unsold p80 first."""
    out = [d for d in (decide(r, cfg, days_out) for r in sec.to_dict("records")) if d]
    df = pd.DataFrame(out, columns=BOARD_COLS)
    return df.sort_values(["expected_unsold_p80", "event_id", "section"], ascending=[False, True, True]).reset_index(drop=True)
