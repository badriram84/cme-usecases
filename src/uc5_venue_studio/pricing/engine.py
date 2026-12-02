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
def _robust_fit(X: np.ndarray, y: np.ndarray, keep_limit: float = 2.5) -> np.ndarray:
    """Residuals of y on the columns of X (a constant is added), fitted three times, each time without the points far from the
    previous fit (more than keep_limit robust sigmas), so the planted or accidental outliers do not pull the baseline."""
    cols = [np.ones(len(y))] + [X[:, j] for j in range(X.shape[1]) if np.ptp(X[:, j]) > 1e-9]
    A = np.column_stack(cols)
    keep = np.ones(len(y), bool)
    resid = y - np.mean(y)
    for _ in range(3):
        if keep.sum() < A.shape[1] + 2:
            break
        coef = np.linalg.lstsq(A[keep], y[keep], rcond=None)[0]
        resid = y - A @ coef
        sd = 1.4826 * np.median(np.abs(resid[keep] - np.median(resid[keep]))) or 1e-6
        keep = np.abs(resid) <= keep_limit * sd
    return resid


def _robust_sigma(r: np.ndarray, floor: float) -> float:
    r = r[np.isfinite(r)]
    return max(1.4826 * float(np.median(np.abs(r - np.median(r)))) if len(r) else 0.0, floor)


# --------------------------------------------------------------------------- sold-share model: shared slopes, context prior
DOWS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
CATEGORIES = ["basketball", "hockey", "concert", "family"]


def context_features(ctx: pd.DataFrame, category: pd.Series) -> pd.DataFrame:
    """Event-level covariates from event_context (what is known before the event): category, day of week, month (annual cycle),
    team form (win rate; 0.5 where there is no team), competing event, weather forecast flag, artist tier.
    `category` is indexed by event_id."""
    c = ctx.drop_duplicates("event_id").set_index("event_id")
    cat = category.reindex(c.index).to_numpy()
    out = pd.DataFrame(index=c.index)
    for k in CATEGORIES[1:]:
        out[f"cat_{k}"] = (cat == k).astype(float)
    for d in DOWS[1:]:
        out[f"dow_{d}"] = (c["dow"].to_numpy() == d).astype(float)
    ang = 2 * np.pi * c["month"].astype(float).to_numpy() / 12.0
    out["month_cos"], out["month_sin"] = np.cos(ang), np.sin(ang)
    out["team_form"] = pd.to_numeric(c["team_form"], errors="coerce").fillna(0.5).to_numpy() - 0.5
    out["competing"] = c["competing"].astype(float).to_numpy()
    out["weather"] = c["weather"].astype(float).to_numpy()
    tier = c["artist_tier"].fillna("").astype(str).to_numpy()
    out["tier_A"], out["tier_C"] = (tier == "A").astype(float), (tier == "C").astype(float)
    return out


def _ridge(F: np.ndarray, y: np.ndarray, lam: float) -> np.ndarray:
    A = np.column_stack([np.ones(len(y)), F])
    pen = lam * np.eye(A.shape[1])
    pen[0, 0] = 0.0
    return np.linalg.solve(A.T @ A + pen, A.T @ y)


def pooled_slopes(X: np.ndarray, y: np.ndarray, ev: np.ndarray, keep_limit: float = 2.5) -> np.ndarray:
    """Slopes of y on the columns of X within events (every event's own mean removed), fitted three times, each time without the
    rows far from the previous fit, so planted or accidental outliers do not pull the shared slopes."""
    codes = pd.factorize(ev)[0]
    cnt = np.bincount(codes).astype(float)
    dm = lambda v: v - (np.bincount(codes, weights=v) / cnt)[codes]  # noqa: E731
    Xd = np.column_stack([dm(X[:, j]) for j in range(X.shape[1])])
    yd = dm(y)
    keep = np.ones(len(y), bool)
    beta = np.zeros(X.shape[1])
    for _ in range(3):
        beta = np.linalg.lstsq(Xd[keep], yd[keep], rcond=None)[0]
        resid = yd - Xd @ beta
        sd = 1.4826 * np.median(np.abs(resid[keep] - np.median(resid[keep]))) or 1e-6
        keep = np.abs(resid) <= keep_limit * sd
    return beta


def _design(g: pd.DataFrame) -> np.ndarray:
    bowl = g["section"].astype(str).str[0]
    face = np.log(np.maximum(g["avg_face"].to_numpy(float), 1e-6)) if "avg_face" in g.columns else np.zeros(len(g))
    return np.column_stack([g["seat_value"].to_numpy(float), (bowl == "2").to_numpy(float), (bowl == "F").to_numpy(float), face])


def _logit_share(sold: np.ndarray, seats: np.ndarray) -> np.ndarray:
    p = np.clip((sold + 0.5) / (seats + 1.0), 0.01, 0.995)
    return np.log(p) - np.log(1 - p)


def pace_residuals(sec: pd.DataFrame, cfg: dict, days_out: int | None = None,
                   context: pd.DataFrame | None = None) -> tuple[pd.Series, pd.DataFrame]:
    """Residual of the logit sold share per event x section (aligned to sec.index) and a per-event table (own level, context
    prior, weight of the own level). Every event is fitted with the events decided on or before it (decision day = event date
    minus days_out; without days_out each event is fitted on its own sections only), so no later row is ever used."""
    m = cfg.get("model", {})
    min_pool = int(m.get("min_pool_events", 10))
    lam = float(m.get("context_ridge", 3.0))
    y = _logit_share(sec["sold"].to_numpy(float), sec["seats"].to_numpy(float))
    X = _design(sec)
    usable = np.isfinite(y) & np.isfinite(X).all(axis=1)          # a section with no face price or seats (no seats to sell) takes no part in the fit
    ev = sec["event_id"].to_numpy()
    cat = sec["category"].astype(str).to_numpy() if "category" in sec.columns else np.full(len(sec), "")
    by_cat = bool(m.get("slopes_by_category", True))
    when = pd.to_datetime(sec["event_date"]) - pd.Timedelta(days=int(days_out or 0))
    ev_when = pd.Series(when.to_numpy(), index=ev).groupby(level=0).first()
    feats = None
    if context is not None:
        feats = context_features(context, sec.drop_duplicates("event_id").set_index("event_id")["category"])
    resid = np.zeros(len(sec))
    rows = []
    cache: dict = {}
    for eid in pd.unique(ev):
        mine = ev == eid
        if days_out is not None:
            train = usable & np.isin(ev, ev_when.index[ev_when <= ev_when[eid]].to_numpy())
            key = ev_when[eid]
        else:
            train, key = mine & usable, eid
        if by_cat and days_out is not None:                 # slopes per event type: price ranges and demand differ by type
            train = train & (cat == cat[mine][0])
            key = (key, cat[mine][0])
        n_train = len(pd.unique(ev[train]))
        if key not in cache:
            if n_train >= min_pool:
                beta = pooled_slopes(X[train], y[train], ev[train])
                lv = pd.Series(y[train] - X[train] @ beta).groupby(ev[train]).median()
                prior_fit = None
                if feats is not None:
                    f_tr = feats.reindex(lv.index)
                    mu, sdv = f_tr.mean().to_numpy(), f_tr.std().replace(0, 1).fillna(1).to_numpy()
                    z = (f_tr.to_numpy() - mu) / sdv
                    coef = _ridge(z, lv.to_numpy(), lam)
                    sse = float(np.sum((lv.to_numpy() - np.column_stack([np.ones(len(lv)), z]) @ coef) ** 2))
                    tau2 = sse / max(len(lv) - 1 - z.shape[1], 1)          # unexplained spread of event levels, degrees of freedom allowed for
                    prior_fit = (mu, sdv, coef, max(tau2, 1e-4))
                cache[key] = (beta, prior_fit)
            else:
                cache[key] = (None, None)
        beta, prior_fit = cache[key]
        ok = usable[mine]
        Xe, ye = X[mine][ok], y[mine][ok]
        if len(ye) == 0:
            resid[mine] = 0.0
            rows.append((eid, np.nan, np.nan, 1.0))
            continue
        if beta is None:                                     # too few earlier events: this event's own fit
            r = _robust_fit(Xe, ye)
            rows.append((eid, np.nan, np.nan, 1.0))
        else:
            r0 = ye - Xe @ beta
            own = float(np.median(r0))
            prior, w = np.nan, 1.0
            if prior_fit is not None:
                mu, sdv, coef, tau2 = prior_fit
                prior = float(coef[0] + ((feats.loc[eid].to_numpy() - mu) / sdv) @ coef[1:])
                var_own = 1.57 * float(max(np.var(r0), 1e-4)) / max(len(r0), 1)      # variance of the median of this many sections
                w = tau2 / (tau2 + var_own)
            level = w * own + (1 - w) * prior if not np.isnan(prior) else own
            r = r0 - level
            rows.append((eid, own, prior, w))
        full = np.zeros(int(mine.sum()))
        full[ok] = r
        resid[mine] = full
    return pd.Series(resid, index=sec.index), pd.DataFrame(rows, columns=["event_id", "own_level", "context_prior", "own_weight"])


def section_signals(sec: pd.DataFrame, cfg: dict, guard: dict, weekday_max: int = 3, days_out: int | None = None,
                    context: pd.DataFrame | None = None) -> pd.DataFrame:
    """sec: event_id, section, event_date, seats, sold, seat_value, resale_ratio. Adds pace_ratio, score, direction,
    change_pct, reason_codes. Maths, per event (all inputs are in the data; nothing here knows the planted truth):
      pace      logit of the sold share, against seat value, the bowl (the section's first character: lower / upper / floor)
                and today's average face price, robust fit; the residual in units of the event's own robust spread = pace z
      resale    ln(resale ratio / the event's median section), in units of the event's own robust spread = resale z
      score     weighted sum of the two z values divided by its own spread (so it is in robust sigmas); |score| >= threshold
                acts (negative = priced too high)."""
    s = cfg["signal"]
    parts = []
    sec = sec.reset_index(drop=True)
    resid_all = pace_residuals(sec, cfg, days_out, context)[0] if cfg.get("model", {}).get("pooled", True) else None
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
        score = np.where(sold >= s["min_seats_sold"], score, 0.0)
        g["score"] = score
        g["direction"] = np.where(score <= -s["threshold"], "decrease", np.where(score >= s["threshold"], "increase", "none"))
        step = guard["max_step_pct"]
        raw = np.where(g["direction"] != "none", s["step_per_point_pct"] * score, 0.0)
        g["raw_change_pct"] = raw
        change = np.clip(raw, -step, step)
        cap = g["markup_cap_pct"].to_numpy(float) if "markup_cap_pct" in g.columns else np.full(len(g), np.nan)
        cap_hit = (change > 0) & ~np.isnan(cap) & (change > cap + 1e-9)       # jurisdiction markup cap on an increase
        g["change_pct"] = np.where(cap_hit, cap, change)
        if "avg_face" in g.columns:
            g["current_face"] = g["avg_face"]
            g["recommended_face"] = g["avg_face"] * (1 + g["change_pct"] / 100.0)
        weekday = pd.Timestamp(g["event_date"].iloc[0]).weekday() <= weekday_max
        codes = []
        for i in range(len(g)):
            c = []
            if sold[i] >= s["min_seats_sold"]:
                if z_pace[i] <= -s["reason_z"]:
                    c.append("PACE_BEHIND")
                elif z_pace[i] >= s["reason_z"]:
                    c.append("PACE_AHEAD")
                if has_r[i] and z_res[i] <= -s["reason_z"]:
                    c.append("RESALE_BELOW_PEERS")
                elif has_r[i] and z_res[i] >= s["reason_z"]:
                    c.append("RESALE_ABOVE_PEERS")
            if weekday:
                c.append("WEEKDAY")
            if g["direction"].iloc[i] != "none" and abs(raw[i]) > step:
                c.append("GUARDRAIL_CAPPED")
            if cap_hit[i]:
                c.append("JURISDICTION_CAP")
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
