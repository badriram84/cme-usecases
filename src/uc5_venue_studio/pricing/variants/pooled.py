"""Variant B: slopes shared by the events decided on or before each event (expanding window), event level blended with the
event context prior. Residuals of the logit sold share; the flag rule is the sigma threshold."""
import numpy as np
import pandas as pd

from uc5_venue_studio.pricing.fit import _design, _logit_share, _robust_fit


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


NAME = "pooled"


def residuals(sec, cfg, days_out=None, context=None):
    return pace_residuals(sec, cfg, days_out, context)[0]


def decide(sig, cfg):
    from uc5_venue_studio.pricing.variants import sigma_direction
    return sig.assign(direction=sigma_direction(sig["score"], cfg["signal"]["threshold"]))
