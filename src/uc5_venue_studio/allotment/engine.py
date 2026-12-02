"""Allotment board: one action per upcoming event x section, from the forecast and the seats still unsold.

Actions: hold | rescale | release_holds (with a date) | allot_partner (qty, floor price, by date).
Order per section (thresholds in config/uc5/allotment.yaml), first match wins:
  0. nothing left to sell (sold out)              -> no row: no action on a sold-out section
  1. unsold p80 == 0 (sells out even cautiously)  -> hold
  2. rescale: the price signal says decrease (after the guardrails, a real cut is left) and unsold p80 is at least the
     rescale share of the seats -> cut the price first
  3. release_holds: holds exist and unsold p50 is at least the release share -> release the holds on their own release date
     (never before the decision day)
  4. allot_partner: unsold p80 is at least the partner share -> allot what p80 unsold leaves, at most partner_cap_share of the
     section's seats, never earlier than partner_max_days_before days before the event, at or above the floor price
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
    event_day = pd.Timestamp(r["event_date"]).date()
    chg = float(r["change_pct"]) if _nn(r.get("change_pct")) else 0.0
    if u80 == 0:
        codes.append("SELLS_OUT_P80")
    elif r.get("direction") == "decrease" and chg < -0.005 and u80 >= cfg["unsold_share_rescale"] * seats and u80 >= cfg["min_qty"]:
        action, qty = "rescale", u80
        codes += ["UNSOLD_P80_HIGH", "PRICE_SIGNAL_DECREASE", "WITHIN_GUARDRAILS"]
    elif held >= cfg["min_qty"] and u50 >= cfg["unsold_share_release"] * seats and u50 >= cfg["min_qty"]:
        action, qty = "release_holds", min(held, max(u50, cfg["min_qty"]))
        first = _nn(r.get("first_release")) and pd.Timestamp(r["first_release"]).date()
        by = max(first, decision) if first else decision + timedelta(days=cfg["release_notice_days"])
        codes += ["UNSOLD_P50_HIGH", "HOLDS_AVAILABLE"]
    elif u80 >= cfg["unsold_share_partner"] * seats and u80 >= cfg["min_qty"]:
        cap = int(cfg["partner_cap_share"] * seats)
        qty = min(u80, cap, left)
        if qty < cfg["min_qty"]:
            qty = 0
            codes.append("ON_TRACK")
        else:
            action = "allot_partner"
            codes += ["UNSOLD_P80_HIGH"] + (["PARTNER_CAPPED"] if qty < min(u80, left) else [])
            by = max(decision, event_day - timedelta(days=cfg["partner_max_days_before"]))
            if by > decision:
                codes.append("PARTNER_WINDOW")
            face = float(r["avg_face"])
            floor = round(face * (1 - cfg["partner_discount_pct"] / 100.0) + 1e-9, 2)
            if _nn(r.get("deal_min_price")) and floor < float(r["deal_min_price"]):
                floor = round(float(r["deal_min_price"]), 2)
                codes.append("FLOOR_DEAL_MIN")
            if _nn(r.get("markup_cap_pct")):
                top = round(face * (1 + float(r["markup_cap_pct"]) / 100.0), 2)
                codes.append("JURISDICTION_CAP")
            codes.append("ALLOT_PARTNER")
    else:
        codes.append("ON_TRACK")
    why = (f"{left} seats still unsold; forecast leaves {u50} unsold (median) and {u80} (cautious). "
           f"Action {action}" + (f" of {qty} seats" if qty else "") + ".")
    return {"event_id": r["event_id"], "section": r["section"], "action": action, "qty": int(qty), "floor_price": floor,
            "by_date": by, "expected_unsold_p50": u50, "expected_unsold_p80": u80, "rationale": why,
            "reason_codes": ",".join(codes), "max_price": top, "seats_left": left, "days_out": days_out}


DECISIONS = ("rescale", "allot_partner", "hold")


def mix(board: pd.DataFrame) -> dict:
    """Board summary with the scheduled hold releases kept apart from the decisions: a release is the holder's own date coming up,
    the decisions (rescale, allot_partner, hold) are what the venue has to choose."""
    n = board["action"].value_counts()
    rel = board[board["action"] == "release_holds"]
    return {"decisions": {a: int(n.get(a, 0)) for a in DECISIONS},
            "scheduled_releases": {"sections": int(len(rel)), "seats": int(rel["qty"].sum()),
                                   "first": rel["by_date"].min() if len(rel) else None, "last": rel["by_date"].max() if len(rel) else None}}


def board(sec: pd.DataFrame, cfg: dict, days_out: int) -> pd.DataFrame:
    """sec: one row per event x section with seats, held_seats, sold, forecast_p50, forecast_p80, avg_face, deal_min_price,
    markup_cap_pct, ada_seats, event_date, direction, first_release. Returns the board, biggest unsold p80 first."""
    out = [d for d in (decide(r, cfg, days_out) for r in sec.to_dict("records")) if d]
    df = pd.DataFrame(out, columns=BOARD_COLS)
    return df.sort_values(["expected_unsold_p80", "event_id", "section"], ascending=[False, True, True]).reset_index(drop=True)
