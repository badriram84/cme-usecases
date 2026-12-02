"""Price bands: a seat value per section, adjusted by pace and resale-to-face, then a recommended price per level inside the
guardrails. Plain Python, no LLM; every row carries reason codes so the explainer only has to put them into words.

Section signal (one per event x section, as of N days before the event):
  seat value    weighted mean of the seats' view and distance scores (0..1)
  pace ratio    sold fraction so far / what sections of similar value are selling (robust line through the event's sections)
  resale ratio  average resale ask / average face price
  score         pace_weight*ln(pace)/pace_scale + resale_weight*ln(resale)/resale_scale
                negative = priced too high (decrease), positive = priced too low (increase), |score| >= threshold to act
Level recommendation (one per event x price level, up to max_levels):
  target = seats-weighted section changes + pace against similar events + weekday adjustment, then the guardrails:
  max step per change, decreases allowed, jurisdiction cap and deal sheet limits, prices never rise with the level number
  (so accessible seats, which sit on the cheapest level of their section, are never priced above it).
"""
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

CONFIG = Path(__file__).resolve().parents[3] / "config" / "uc5" / "pricing.yaml"


def load_pricing_config(path=None) -> dict:
    return yaml.safe_load(Path(path or CONFIG).read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- guardrails (each one is a small, tested function)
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


def all_in(face: float, fee_pct: float, fee_cap_pct: float | None) -> float:
    """Price the fan sees: face plus the fee, the fee never above the jurisdiction's fee cap."""
    fee = fee_pct if fee_cap_pct is None or pd.isna(fee_cap_pct) else min(fee_pct, float(fee_cap_pct))
    return round(face * (1 + fee / 100.0) + 1e-9, 2)


def enforce_parity(prices: dict[int, float]) -> tuple[dict[int, float], set[int]]:
    """Prices may not rise with the level number (level 1 is the dearest), so the cheapest level of a section, where its
    accessible seats sit, is never dearer than another level of that section. Returns (prices, levels that were lowered)."""
    out, lowered = dict(prices), set()
    prev = None
    for lvl in sorted(out):
        if prev is not None and out[lvl] > out[prev] + 1e-9:
            out[lvl], _ = out[prev], lowered.add(lvl)
        prev = lvl
    return out, lowered


def parity_violations(level_price: dict[int, float], section_levels: dict[str, set[int]],
                      accessible_level: dict[str, int]) -> list[str]:
    """Sections whose accessible seats are priced above the cheapest level present in the section."""
    bad = []
    for sec, lvl in accessible_level.items():
        cheapest = min(level_price[k] for k in section_levels[sec])
        if level_price[lvl] > cheapest + 1e-9:
            bad.append(sec)
    return bad


def merge_levels(faces: dict[int, float], seats: dict[int, int], max_levels: int) -> dict[int, int]:
    """Map old level -> new level so there are at most max_levels: the two neighbouring levels with the closest prices merge."""
    groups = [[k] for k in sorted(faces)]
    while len(groups) > max_levels:
        avg = [sum(faces[k] * seats[k] for k in g) / max(sum(seats[k] for k in g), 1) for g in groups]
        i = int(np.argmin([abs(avg[j] - avg[j + 1]) for j in range(len(groups) - 1)]))
        groups[i:i + 2] = [groups[i] + groups[i + 1]]
    return {k: n + 1 for n, g in enumerate(groups) for k in g}


# --------------------------------------------------------------------------- section signals
def _robust_line(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Expected y for each x from a line fitted twice, the second time without the points far from the first fit."""
    keep = np.ones(len(x), bool)
    coef = np.polyfit(x, y, 1) if len(x) >= 3 else np.array([0.0, float(np.mean(y)) if len(y) else 0.0])
    for _ in range(2):
        if keep.sum() < 3:
            break
        coef = np.polyfit(x[keep], y[keep], 1)
        r = y - np.polyval(coef, x)
        mad = np.median(np.abs(r[keep] - np.median(r[keep]))) or 1e-6
        keep = np.abs(r) <= 2.5 * 1.4826 * mad
    return np.polyval(coef, x)


def section_signals(sec: pd.DataFrame, cfg: dict, guard: dict, weekday_max: int = 3) -> pd.DataFrame:
    """sec: event_id, section, event_date, seats, sold, seat_value, resale_ratio. Adds pace_ratio, score, direction,
    change_pct, reason_codes."""
    s = cfg["signal"]
    parts = []
    for eid, g in sec.groupby("event_id", sort=False):
        g = g.copy()
        seats = g["seats"].to_numpy(float)
        frac = np.where(seats > 0, g["sold"].to_numpy(float) / np.maximum(seats, 1), 0.0)
        exp = np.clip(_robust_line(g["seat_value"].to_numpy(float), frac), 0.02, None)
        g["pace_ratio"] = (frac + 0.02) / (exp + 0.02)
        lp = np.log(g["pace_ratio"].to_numpy(float))
        rr = g["resale_ratio"].to_numpy(float)
        lr = np.log(np.where(rr > 0, rr, np.nan))
        pw, rw = s["pace_weight"], s["resale_weight"]
        has_r = ~np.isnan(lr)
        score = np.where(has_r, (pw * lp / s["pace_scale"] + rw * np.nan_to_num(lr) / s["resale_scale"]) / (pw + rw),
                         lp / s["pace_scale"])
        score = np.where(g["sold"].to_numpy() >= s["min_seats_sold"], score, 0.0)
        g["score"] = score
        g["direction"] = np.where(score <= -s["threshold"], "decrease", np.where(score >= s["threshold"], "increase", "none"))
        step = guard["max_step_pct"]
        raw = np.where(g["direction"] != "none", s["step_per_point_pct"] * score, 0.0)
        g["change_pct"] = np.clip(raw, -step, step)
        weekday = pd.Timestamp(g["event_date"].iloc[0]).weekday() <= weekday_max
        codes = []
        for i in range(len(g)):
            c = []
            if g["sold"].iloc[i] >= s["min_seats_sold"]:
                if g["pace_ratio"].iloc[i] < 1 - s["pace_tol"]:
                    c.append("PACE_BEHIND")
                elif g["pace_ratio"].iloc[i] > 1 + s["pace_tol"]:
                    c.append("PACE_AHEAD")
                if has_r[i] and rr[i] < 1 - s["resale_tol"]:
                    c.append("RESALE_BELOW_FACE")
                elif has_r[i] and rr[i] > 1 + s["resale_tol"]:
                    c.append("RESALE_ABOVE_FACE")
            if weekday:
                c.append("WEEKDAY")
            if g["direction"].iloc[i] != "none" and abs(raw[i]) > step:
                c.append("GUARDRAIL_CAPPED")
            codes.append(",".join(c) if c else "NO_SIGNAL")
        g["reason_codes"] = codes
        parts.append(g)
    return pd.concat(parts, ignore_index=True)


# --------------------------------------------------------------------------- level recommendations
LEVEL_COLS = ["event_id", "price_level", "current_face", "recommended_face", "change_pct", "all_in_price", "max_price",
              "seats_at_price", "floor", "ceiling", "reason_codes"]


def level_recommendations(cells: pd.DataFrame, sec: pd.DataFrame, pace: pd.DataFrame, cfg: dict, guard: dict,
                          weekday_max: int = 3) -> pd.DataFrame:
    """cells: event_id, section, price_level, seats, face_sum (as of the decision day).
    sec: section_signals output plus deal_min_price, deal_max_price, markup_cap_pct, fee_cap_pct (one row per event x section).
    pace: pace_table output (event_id, price_level, pace_ratio). Returns one row per event x (merged) price level."""
    lc = cfg["level"]
    sig = sec.set_index(["event_id", "section"])
    pace_ln = {(r.event_id, int(r.price_level)): (np.log(r.pace_ratio) if r.pace_ratio and r.pace_ratio > 0 else 0.0)
               for r in pace.itertuples(index=False)}
    rows = []
    for eid, g in cells.groupby("event_id", sort=False):
        e = sec[sec["event_id"] == eid].iloc[0]
        lv = g.groupby("price_level").agg(seats=("seats", "sum"), face_sum=("face_sum", "sum"))
        faces = (lv["face_sum"] / lv["seats"].clip(lower=1)).to_dict()
        seats = lv["seats"].astype(int).to_dict()
        mapping = merge_levels({int(k): float(v) for k, v in faces.items()}, {int(k): v for k, v in seats.items()},
                               int(guard.get("max_levels", 6)))
        weekday = pd.Timestamp(e["event_date"]).weekday() <= weekday_max
        recs = {}
        for new in sorted(set(mapping.values())):
            olds = [k for k, v in mapping.items() if v == new]
            sub = g[g["price_level"].isin(olds)]
            n = float(sub["seats"].sum())
            current = float(sub["face_sum"].sum() / max(n, 1))
            keys = list(zip(sub["event_id"], sub["section"]))
            ch = np.array([sig.loc[k, "change_pct"] for k in keys])
            rr = np.array([sig.loc[k, "resale_ratio"] for k in keys], float)
            w = sub["seats"].to_numpy(float)
            section_part = float((ch * w).sum() / max(w.sum(), 1))
            lp = float(sum(pace_ln.get((eid, k), 0.0) * seats[k] for k in olds) / max(sum(seats[k] for k in olds), 1))
            pace_adj = float(np.clip(lc["pace_k_pct"] * lp, -lc["pace_cap_pct"], lc["pace_cap_pct"]))
            wk = lc["weekday_adj_pct"] if weekday else 0.0
            target = current * (1 + (section_part + pace_adj + wk) / 100.0)
            top, top_code = max_price(current, e["deal_max_price"], e["markup_cap_pct"])
            price, codes = clamp_step(current, target, guard["max_step_pct"], guard["allow_decrease"])
            reasons = []
            if lp > np.log(1 + cfg["signal"]["pace_tol"]):
                reasons.append("PACE_AHEAD")
            elif lp < np.log(1 - cfg["signal"]["pace_tol"]):
                reasons.append("PACE_BEHIND")
            ok = ~np.isnan(rr)
            wr = float((rr[ok] * w[ok]).sum() / max(w[ok].sum(), 1)) if ok.any() else np.nan
            if not np.isnan(wr) and wr > 1 + cfg["signal"]["resale_tol"]:
                reasons.append("RESALE_ABOVE_FACE")
            elif not np.isnan(wr) and wr < 1 - cfg["signal"]["resale_tol"]:
                reasons.append("RESALE_BELOW_FACE")
            if weekday:
                reasons.append("WEEKDAY")
            reasons += codes
            ceiling = current * (1 + guard["max_step_pct"] / 100.0)
            if top is not None:
                ceiling = min(ceiling, top)
                if price > top + 1e-9:
                    price, _ = top, reasons.append(top_code if top_code == "JURISDICTION_CAP" else "DEAL_CEILING")
            floor = current * (1 - guard["max_step_pct"] / 100.0)
            dmin = e["deal_min_price"]
            if dmin is not None and not pd.isna(dmin) and floor < dmin:
                floor = float(dmin)
                if price < floor:
                    price = floor
                    reasons.append("DEAL_FLOOR")
            if not guard["allow_decrease"]:
                floor = max(floor, current)
            if len(olds) > 1:
                reasons.append("LEVELS_MERGED")
            recs[new] = dict(price=price, reasons=reasons, current=current, floor=floor, ceiling=ceiling,
                             top=top, seats=int(n))
        if guard.get("accessible_parity", True):
            fixed, lowered = enforce_parity({k: v["price"] for k, v in recs.items()})
            for k in lowered:
                recs[k]["price"] = fixed[k]
                recs[k]["reasons"] += ["GUARDRAIL_CAPPED", "ADA_PARITY"]
        for k, v in sorted(recs.items()):
            face = round(v["price"] + 1e-9, 2)
            reasons = list(dict.fromkeys(v["reasons"]))
            if not reasons:
                reasons.append("NO_SIGNAL")
            if abs(face - round(v["current"], 2)) < 0.005 and not any(c in reasons for c in ("DECREASE_BLOCKED",)):
                reasons.append("NO_CHANGE")
            rows.append((eid, k, round(v["current"], 2), face, round((face / v["current"] - 1) * 100, 4) if v["current"] else 0.0,
                         all_in(face, guard.get("fee_pct", 0.0), e["fee_cap_pct"]),
                         None if v["top"] is None else round(v["top"], 2), v["seats"], round(v["floor"], 2),
                         round(v["ceiling"], 2), ",".join(reasons)))
    return pd.DataFrame(rows, columns=LEVEL_COLS)
