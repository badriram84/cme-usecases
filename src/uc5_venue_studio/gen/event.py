"""One event: orchestrates the parts and plants."""
from dataclasses import dataclass, field  # noqa: F401
from datetime import timedelta  # noqa: F401
from pathlib import Path  # noqa: F401

import numpy as np  # noqa: F401
import pandas as pd  # noqa: F401
import yaml  # noqa: F401

from uc5_venue_studio.gen.demand import seat_logit  # noqa: F401
from uc5_venue_studio.gen.oracle import pricing_oracle  # noqa: F401
from uc5_venue_studio.gen.venue import build_seat_maps  # noqa: F401
from uc5_venue_studio.gen.common import EventData, SeatCtx  # noqa: F401
from uc5_venue_studio.gen.event_parts import _decoys, _holds, _kills, _ops_seats, _price_levels  # noqa: F401
from uc5_venue_studio.gen.sales import _resale, _sales, clean_sellable  # noqa: F401
from uc5_venue_studio.gen.guardrail_plants import _guardrails  # noqa: F401


def gen_event(i: int, ev: dict, ctx: SeatCtx, cfg: dict, codes: set, pricing_rows: list, decoy_types: set = frozenset(),
              decoy_rows: list | None = None, context: dict | None = None, gr_types: set = frozenset(),
              gr_rows: list | None = None, oracle_rows: list | None = None) -> EventData:
    rng = np.random.default_rng([cfg["seed"], 1000 + i])
    ed = EventData(ev=ev, ctx=ctx, rng=rng)
    ed.occ = np.zeros(ctx.n, np.int8)
    ed.adj = float(context["demand_adj"]) if context else 0.0
    pp = cfg["planted_pricing"]
    prng = np.random.default_rng([cfg["seed"], 3, i])
    kind_sec = np.zeros(len(ctx.sections), np.int64)    # 1 under-priced, -1 over-priced
    mag_sec = np.zeros(len(ctx.sections))
    for c, sec in enumerate(ctx.sections):
        if prng.random() < pp["pair_share"]:
            under = prng.random() < 0.5
            lo, hi = pp["under" if under else "over"]["magnitude_pct"]
            kind_sec[c], mag_sec[c] = (1 if under else -1), round(float(prng.uniform(lo, hi)), 1)
            pricing_rows.append({"event_id": ev["event_id"], "section": sec, "planted": "under" if under else "over",
                                 "magnitude_pct": mag_sec[c]})
    _price_levels(ed, cfg, levels_cap=6 if {"ada_parity", "deal_floor"} & set(gr_types) else None)
    if gr_types:
        _guardrails(ed, cfg, gr_types, np.random.default_rng([cfg["seed"], 31, i]), kind_sec, mag_sec, pricing_rows,
                    gr_rows if gr_rows is not None else [])
    # the planted gap is a price-vs-value gap: fair price = face * (1 + m) (under) or face / (1 + m) (over); the demand model
    # responds through the price elasticity, like it does for every seat
    ed.shock = cfg["demand"]["elasticity"] * np.log1p(mag_sec / 100.0) * kind_sec
    _kills(ed, cfg, force_pending="M6" in codes)
    _holds(ed, cfg, force_ada_hold=bool({"M9", "M11"} & codes))
    _ops_seats(ed, cfg)
    if decoy_types:
        _decoys(ed, cfg, decoy_types, decoy_rows if decoy_rows is not None else [])
    ed.sec_noise = rng.normal(0, cfg["demand"]["section_noise"], len(ctx.sections))
    ed.ticketer = _sales(ed, cfg)
    if oracle_rows is not None:
        oracle_rows += pricing_oracle(ed, cfg, kind_sec)
    ed.resale = _resale(ed, cfg)
    sellable = clean_sellable(ed)
    noise = cfg["deal_noise_pct"] / 100.0
    lp = ed.level_price
    if "within_tolerance" in decoy_types:
        lo, hi = cfg["hard"]["within_tolerance_pct"]
        pct = float(rng.uniform(lo, hi)) * (1 if rng.random() < 0.5 else -1)
        ed.deal_noise = pct / 100.0
        (decoy_rows if decoy_rows is not None else []).append({
            "event_id": ev["event_id"], "decoy_type": "within_tolerance", "check_code": "M8", "section": "", "row": "", "seat": "",
            "description": f"sellable count is {abs(pct):.1f}% off deal capacity, inside the tolerance"})
    else:
        ed.deal_noise = float(rng.uniform(-noise, noise))
    ed.deal = {"event_id": ev["event_id"], "deal_capacity": int(round(sellable * (1 + ed.deal_noise))),
               "scale_levels": ed.levels, "min_price": min(lp.values()), "max_price": max(lp.values())}
    ed.clean_sellable = sellable
    return ed

