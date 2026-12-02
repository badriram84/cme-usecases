"""Price bands: a seat value per section, adjusted by pace and resale-to-face, then a recommended price per level inside the
guardrails. Plain Python, no LLM; every row carries reason codes so the explainer only has to put them into words.

Section signal (one per event x section, as of N days before the event):
  seat value    weighted mean of the seats' view and distance scores (0..1)
  pace ratio    sold fraction so far / what sections of similar value and bowl are selling (robust line through the event's sections)
  resale ratio  average resale ask / average face price, taken against the event's median section (a hot or cold event moves
                every section; only a section that stands out from its peers says its own price is off)
  score         weighted sum of the pace z and the resale z over its own spread (in robust sigmas of the event's sections)
                negative = priced too high (decrease), positive = priced too low (increase), |score| >= threshold to act
Sold-share model (logit of the share sold at the decision day): the slopes for seat value, bowl and face price are shared by every
event decided on or before this one (an expanding window, so no later row is ever used). The event's own level is its robust
centre, blended with what the event context predicts (day of week, month, team form, competing event, weather forecast, artist
tier: a ridge regression of the earlier events' levels on those columns). The blend weight is the usual precision weight, so a
level that dozens of sections pin down is left alone and the context only decides when an event has few sections.
Level recommendation (one per event x price level, up to max_levels):
  target = seats-weighted section changes + pace against similar events + weekday adjustment, then the guardrails:
  max step per change, decreases allowed, jurisdiction cap and deal sheet limits, prices never rise with the level number
  (so accessible seats, which sit on the cheapest level of their section, are never priced above it).
"""
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from uc5_venue_studio.pricing.fit import _design, _logit_share, _robust_fit, _robust_sigma  # noqa: F401
from uc5_venue_studio.pricing.guardrails.ada_parity import enforce_parity, parity_violations  # noqa: F401
from uc5_venue_studio.pricing.guardrails.deal_floor import apply_floor
from uc5_venue_studio.pricing.guardrails.jurisdiction_cap import apply_markup_cap, max_price  # noqa: F401
from uc5_venue_studio.pricing.guardrails.step_cap import clamp_step
from uc5_venue_studio.pricing.variants.pooled import context_features, pace_residuals, pooled_slopes  # noqa: F401

CONFIG = Path(__file__).resolve().parents[3] / "config" / "uc5" / "pricing.yaml"


def load_pricing_config(path=None) -> dict:
    return yaml.safe_load(Path(path or CONFIG).read_text(encoding="utf-8"))


def all_in(face: float, fee_pct: float, fee_cap_pct: float | None) -> float:
    """Price the fan sees: face plus the fee, the fee never above the jurisdiction's fee cap."""
    fee = fee_pct if fee_cap_pct is None or pd.isna(fee_cap_pct) else min(fee_pct, float(fee_cap_pct))
    return round(face * (1 + fee / 100.0) + 1e-9, 2)



def merge_levels(faces: dict[int, float], seats: dict[int, int], max_levels: int) -> dict[int, int]:
    """Map old level -> new level so there are at most max_levels: the two neighbouring levels with the closest prices merge."""
    groups = [[k] for k in sorted(faces)]
    while len(groups) > max_levels:
        avg = [sum(faces[k] * seats[k] for k in g) / max(sum(seats[k] for k in g), 1) for g in groups]
        i = int(np.argmin([abs(avg[j] - avg[j + 1]) for j in range(len(groups) - 1)]))
        groups[i:i + 2] = [groups[i] + groups[i + 1]]
    return {k: n + 1 for n, g in enumerate(groups) for k in g}



def section_signals(sec: pd.DataFrame, cfg: dict, guard: dict, weekday_max: int = 3, days_out: int | None = None,
                    context: pd.DataFrame | None = None, variant: str | None = None) -> pd.DataFrame:
    """sec: event_id, section, event_date, seats, sold, seat_value, resale_ratio. Adds pace_ratio, score, direction,
    change_pct, reason_codes. Maths, per event (all inputs are in the data; nothing here knows the planted truth):
      pace      logit of the sold share, against seat value, the bowl (the section's first character: lower / upper / floor)
                and today's average face price, robust fit; the residual in units of the event's own robust spread = pace z
      resale    ln(resale ratio / the event's median section), in units of the event's own robust spread = resale z
      score     weighted sum of the two z values divided by its own spread (so it is in robust sigmas)
    The variant (config `variant`, registry in pricing/variants) supplies the residuals and decides which scores act."""
    from uc5_venue_studio.pricing import variants
    v = variants.get(variant or cfg.get("variant", "per_event"))
    s = cfg["signal"]
    parts = []
    sec = sec.reset_index(drop=True)
    resid_all = v.residuals(sec, cfg, days_out, context)
    for eid, g in sec.groupby("event_id", sort=False):
        seats = g["seats"].to_numpy(float)
        sold = g["sold"].to_numpy(float)
        frac = np.where(seats > 0, sold / np.maximum(seats, 1), 0.0)
        y = _logit_share(sold, seats)
        resid = resid_all.loc[g.index].to_numpy() if resid_all is not None else _robust_fit(_design(g), y)
        g = g.copy()
        z_pace = resid / _robust_sigma(resid, s["sigma_floor_pace"])
        expect = 1 / (1 + np.exp(-(y - resid)))
        g["pace_ratio"] = (frac + 0.02) / (expect + 0.02)
        rr = g["resale_ratio"].to_numpy(float)
        med = np.nanmedian(rr) if np.isfinite(rr).any() else np.nan
        rel = rr / med if med and med > 0 else rr
        lr = np.log(np.where(rel > 0, rel, np.nan))
        z_res = (lr - np.nanmedian(lr)) / _robust_sigma(lr, s["sigma_floor_resale"]) if np.isfinite(lr).any() else lr
        pw, rw = s["pace_weight"], s["resale_weight"]
        has_r = ~np.isnan(lr)
        rho = 0.0
        if has_r.sum() >= 8:      # the two z values move together a little (both follow sell-through); scale the sum by its own spread
            rho = float(np.clip(np.nan_to_num(pd.Series(z_pace[has_r]).rank().corr(pd.Series(z_res[has_r]).rank())), 0.0, 0.9))
        score = np.where(has_r, (pw * z_pace + rw * np.nan_to_num(z_res)) / np.sqrt(pw ** 2 + rw ** 2 + 2 * pw * rw * rho), z_pace)
        g["score"] = np.where(sold >= s["min_seats_sold"], score, 0.0)
        g["z_pace"], g["z_res"], g["has_r"] = z_pace, z_res, has_r
        parts.append(g)
    out = v.decide(pd.concat(parts, ignore_index=True), cfg)
    return _finish_signals(out, cfg, guard, weekday_max)


def _finish_signals(out: pd.DataFrame, cfg: dict, guard: dict, weekday_max: int) -> pd.DataFrame:
    """Raw and guardrailed change per section (step cap, jurisdiction markup cap) and the reason codes."""
    s, step = cfg["signal"], guard["max_step_pct"]
    sold = out["sold"].to_numpy(float)
    raw = np.where(out["direction"] != "none", s["step_per_point_pct"] * out["score"].to_numpy(), 0.0)
    out["raw_change_pct"] = raw
    change = np.clip(raw, -step, step)
    cap = out["markup_cap_pct"].to_numpy(float) if "markup_cap_pct" in out.columns else np.full(len(out), np.nan)
    out["change_pct"], cap_hit = apply_markup_cap(change, cap)
    if "avg_face" in out.columns:
        out["current_face"] = out["avg_face"]
        out["recommended_face"] = out["avg_face"] * (1 + out["change_pct"] / 100.0)
    weekday = (pd.to_datetime(out["event_date"]).dt.weekday <= weekday_max).to_numpy()
    z_pace, z_res, has_r, direction = (out[c].to_numpy() for c in ("z_pace", "z_res", "has_r", "direction"))
    codes = []
    for i in range(len(out)):
        c = []
        if sold[i] >= s["min_seats_sold"]:
            c.append("PACE_BEHIND" if z_pace[i] <= -s["reason_z"] else "PACE_AHEAD" if z_pace[i] >= s["reason_z"] else None)
            c.append("RESALE_BELOW_PEERS" if has_r[i] and z_res[i] <= -s["reason_z"]
                     else "RESALE_ABOVE_PEERS" if has_r[i] and z_res[i] >= s["reason_z"] else None)
        c = [x for x in c if x]
        if weekday[i]:
            c.append("WEEKDAY")
        if direction[i] != "none" and abs(raw[i]) > step:
            c.append("GUARDRAIL_CAPPED")
        if cap_hit[i]:
            c.append("JURISDICTION_CAP")
        codes.append(",".join(c) if c else "NO_SIGNAL")
    out["reason_codes"] = codes
    return out.drop(columns=["z_pace", "z_res", "has_r"])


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
            price, floor, floor_bound = apply_floor(price, floor, e["deal_min_price"])
            if floor_bound:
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
                recs[k]["reasons"] += ["ADA_PARITY"]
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


# --------------------------------------------------------------------------- no look-ahead
def lookahead_violations(sec: pd.DataFrame, days_out: int, date_cols=("last_resale_date",)) -> pd.DataFrame:
    """Rows of the section inputs that carry a date after the decision day (event date minus days_out). Must be empty."""
    decision = pd.to_datetime(sec["event_date"]) - pd.Timedelta(days=int(days_out))
    bad = pd.Series(False, index=sec.index)
    for c in date_cols:
        if c in sec.columns:
            bad |= pd.to_datetime(sec[c]) > decision
    return sec[bad]


def assert_no_lookahead(sec: pd.DataFrame, days_out: int) -> None:
    v = lookahead_violations(sec, days_out)
    if len(v):
        raise ValueError(f"{len(v)} input rows are dated after the decision day (e.g. {v.iloc[0]['event_id']} {v.iloc[0]['section']})")
