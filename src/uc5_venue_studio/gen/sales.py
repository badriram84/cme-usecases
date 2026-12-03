"""Per-event sales and resale snapshots from the demand model."""
from dataclasses import dataclass, field  # noqa: F401
from datetime import timedelta  # noqa: F401
from pathlib import Path  # noqa: F401

import numpy as np  # noqa: F401
import pandas as pd  # noqa: F401
import yaml  # noqa: F401

from uc5_venue_studio.gen.demand import seat_logit  # noqa: F401
from uc5_venue_studio.gen.oracle import pricing_oracle  # noqa: F401
from uc5_venue_studio.gen.venue import build_seat_maps  # noqa: F401
from uc5_venue_studio.gen.common import EventData  # noqa: F401


def _sales(ed: EventData, cfg: dict) -> pd.DataFrame:
    """Ticketer frame: statuses from the kill and hold maps; each seat sells with a probability from one demand model
    (event demand + confounders + seat value against price + planted price-vs-value gap + noise); sales curve over time."""
    rng, ctx, ev = ed.rng, ed.ctx, ed.ev
    cat = ev["category"]
    n = ctx.n
    d, c = cfg["demand"], cfg["curve"]
    face = np.array([ed.level_price[k] for k in range(1, ed.levels + 1)])[ed.level - 1]
    price_pos = 1 - (ed.level - 1) / (ed.levels - 1)
    surplus = ctx.rank - price_pos
    demand = float(rng.normal(d["mean"][cat], d["sd"]))
    ed.hot = demand - d["mean"][cat] + ed.adj
    logit = seat_logit(ed, d, demand, surplus)
    ed.p_sell = 1 / (1 + np.exp(-logit))
    sold = (ed.occ == 0) & (rng.random(n) < ed.p_sell)
    status = np.where(ed.occ == 1, "killed", np.where(ed.occ == 0, np.where(sold, "sold", "available"),
                                                       np.where(ed.occ == 4, "ops", "held"))).astype(object)
    # sales curve: a rush plus a later body; hotter seats sell earlier; upper-bowl seats later; noise on the whole curve
    m = int(sold.sum())
    rush = float(np.clip(rng.normal(c["rush_share"], c["rush_sd"]), 0.05, 0.6))
    frac = np.where(rng.random(m) < rush, rng.beta(1, 10, m), rng.beta(2.2, 1.3, m))
    late = ctx.upper[sold] & (rng.random(m) < c["upper_late_share"])
    frac = np.where(late, rng.beta(3, 1.1, m), frac)
    warp = np.exp(np.clip(c["warp_adj"] * (logit[sold] - d["mean"][cat]) + rng.normal(0, c["warp_sd"]), -1.0, 1.0))
    frac = np.clip(frac ** warp, 0.0, 0.9999)
    start = np.datetime64(ev["on_sale_date"]) + np.timedelta64(10, "h")
    window = (ev["event_date"] - ev["on_sale_date"]).days * 86400 - 12 * 3600
    sold_ts = start + (frac * window).astype("timedelta64[s]")
    mix = cfg["channel_mix"][cat]
    chan = rng.choice(list(mix), p=np.array(list(mix.values())) / sum(mix.values()), size=m)
    disc = np.array([cfg["channel_discount"][x] for x in chan])
    sold_price = np.full(n, np.nan)
    sold_price[sold] = np.round(face[sold] * (1 - disc), 2)
    sold_at = np.full(n, None, dtype=object)
    sold_at[sold] = sold_ts.astype("datetime64[s]").astype(str)
    channel = np.full(n, None, dtype=object)
    channel[sold] = chan
    ed.sold = sold
    ed.face = face
    return pd.DataFrame({"event_id": ev["event_id"], "seat_id": ctx.seat_id, "status": status,
                         "price_level": pd.array(ed.level, dtype="Int64"), "face_price": face,
                         "sold_price": sold_price, "sold_at": sold_at, "channel": channel,
                         "is_accessible": ctx.acc, "is_companion": ctx.comp})


def _resale(ed: EventData, cfg: dict) -> pd.DataFrame:
    """Resale asking prices from the same demand model as primary sales: a premium that grows with the section's expected
    sell-through, the event's demand and noise. The planted over/under is not used here."""
    rng, ctx, ev = ed.rng, ed.ctx, ed.ev
    rs = cfg["resale"]
    n_sold = pd.Series(ed.sold).groupby(ctx.sec_code).sum().to_numpy()
    # resale is quoted against the face price of the seats that can be bought (not killed, held, operational or accessible)
    buyable = (ed.occ == 0) & ~ctx.protected
    face_mean = pd.Series(np.where(buyable, ed.face, np.nan)).groupby(ctx.sec_code).mean()         .fillna(pd.Series(ed.face).groupby(ctx.sec_code).mean()).to_numpy()
    st = pd.Series(np.where(buyable, ed.p_sell, np.nan)).groupby(ctx.sec_code).mean().fillna(0.0).to_numpy()
    ev_noise = float(rng.normal(0, rs["event_noise"]))
    rows = []
    for c, sec in enumerate(ctx.sections):
        if n_sold[c] < rs["min_sold"]:
            continue
        prem = (rs["slope"] * (st[c] - rs["pivot"]) + rs["scarcity"] * max(0.0, st[c] - rs["scarcity_from"])
                + rs["adj_k"] * ed.hot + ev_noise + rng.normal(0, rs["section_noise"]))
        prem = float(np.clip(prem, *rs["clip"]))
        sold_rows = ctx.row[(ctx.sec_code == c) & ed.sold]
        for dd in range(rs["days"], 0, -1):
            ramp = 0.8 + 0.4 * (rs["days"] - dd) / max(rs["days"] - 1, 1)
            price = face_mean[c] * (1 + prem * ramp + rng.normal(0, rs["daily_noise"]))
            ts = pd.Timestamp(ev["event_date"]) - pd.Timedelta(days=dd) + pd.Timedelta(hours=8)
            rows.append((ev["event_id"], ts, sec, sold_rows[int(rng.integers(len(sold_rows)))],
                         round(max(price, 1.0), 2), int(rng.integers(1, 7))))
    return pd.DataFrame(rows, columns=["event_id", "snapshot_at", "section", "row", "price", "quantity"])


def clean_sellable(ed: EventData) -> int:
    """Seats left for sale: not confirmed-killed, not accessible/companion, not pending-killed, not held, not operational."""
    o, p = ed.occ, ed.ctx.protected
    return int(ed.ctx.n - (o == 1).sum() - p.sum() - (o == 2).sum() - ((o == 3) & ~p).sum() - ((o == 4) & ~p).sum())

