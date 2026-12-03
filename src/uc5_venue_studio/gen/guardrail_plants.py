"""Planted guardrail scenarios (generator side)."""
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


def _guardrails(ed: EventData, cfg: dict, types: set, grng, kind, mag, pricing_rows: list, rows: list) -> None:
    """Hard mode: plant guardrail scenarios (truth/guardrail_planted.csv). Section scenarios are also pricing gaps in the truth."""
    g = cfg["guardrail_scenarios"]
    ctx, ev = ed.ctx, ed.ev
    eid = ev["event_id"]
    free = [c for c in range(len(ctx.sections)) if kind[c] == 0]

    def plant(c: int, under: bool, m: float, code: str, desc: str) -> None:
        kind[c], mag[c] = (1 if under else -1), m
        pricing_rows.append({"event_id": eid, "section": ctx.sections[c], "planted": "under" if under else "over", "magnitude_pct": m})
        rows.append({"event_id": eid, "guardrail": code, "section": ctx.sections[c], "price_level": None, "description": desc})
        free.remove(c)

    def pick(k: int, cand: list) -> list:
        return [int(x) for x in grng.choice(cand, size=min(k, len(cand)), replace=False)] if cand else []

    done = len({r["event_id"] for r in rows if r["guardrail"] == "step_cap"})
    if "step_cap" in types and done < cfg.get("_scenarios", 10 ** 9):
        # only sections with enough seats left unsold, at the expected demand and with the planted gap, for a price move to apply
        lo, hi = g["step_cap"]["magnitude_pct"]
        need = g["step_cap"]["eligibility"]["min_unsold_seats"]
        d, cat = cfg["demand"], ev["category"]
        base = d["mean"][cat] + ed.adj + 2.0 * (ctx.rank - 0.5) + d["elasticity"] * (ctx.rank - (1 - (ed.level - 1) / (ed.levels - 1)))             - np.where(ctx.protected, 1.0, 0.0) - d["upper_bowl"] * ctx.upper
        sellable = ~ctx.protected
        chosen = 0
        for c in pick(len(free), free):
            if chosen >= g["step_cap"]["sections"]:
                break
            m = round(float(grng.uniform(lo, hi)), 1)
            in_c = (ctx.sec_code == c) & sellable
            p_bar = float((1 / (1 + np.exp(-(base[in_c] + d["elasticity"] * np.log1p(m / 100.0))))).mean()) if in_c.any() else 1.0
            if in_c.sum() * (1 - p_bar) >= need:
                plant(c, True, m, "step_cap", f"section so under-priced the wanted rise is above the step cap; about {in_c.sum() * (1 - p_bar):.0f} seats left unsold")
                chosen += 1
    if "jurisdiction_cap" in types:
        ev["state"] = g["jurisdiction_cap"]["state"]
        lo, hi = g["jurisdiction_cap"]["magnitude_pct"]
        for c in pick(g["jurisdiction_cap"]["sections"], free):
            plant(c, True, round(float(grng.uniform(lo, hi)), 1), "jurisdiction_cap",
                  f"under-priced section in {ev['state']}, where the markup cap is below the wanted rise")
    if "deal_floor" in types:
        # the cheapest level sits at the deal-sheet minimum price: over-price the sections that hold most of its seats, so the
        # level's recommended price would fall below the minimum unless the guardrail holds it
        lo, hi = g["deal_floor"]["magnitude_pct"]
        top = ed.levels
        cnt = pd.Series(ed.level == top).groupby(ctx.sec_code).sum().to_numpy()
        total, cum, chosen = max(int(cnt.sum()), 1), 0, []
        for c in np.argsort(-cnt, kind="stable"):
            if cnt[c] <= 0 or kind[c] != 0:
                continue
            chosen.append(int(c))
            cum += cnt[c]
            if cum >= g["deal_floor"]["level_share"] * total or len(chosen) >= g["deal_floor"]["max_sections"]:
                break
        for c in chosen:
            plant(c, False, round(float(grng.uniform(lo, hi)), 1), "deal_floor_section", "over-priced as part of the deal_floor scenario")
        for r in rows:         # the over-priced sections are part of this scenario: the score keeps them out of the pricing suite
            if r["guardrail"] == "deal_floor_section":
                r.update(guardrail="deal_floor", price_level=top)
        rows.append({"event_id": eid, "guardrail": "deal_floor", "section": "", "price_level": top,
                     "description": f"sections holding {cum / total:.0%} of the cheapest level's seats are over-priced; a cut would take level "
                                    f"{top} below the deal-sheet minimum price"})
    if "ada_parity" in types:
        L = ed.levels
        k = int(grng.integers(2, L - 1))
        gap = float(grng.uniform(*g["ada_parity"]["gap_pct"])) / 100.0
        ed.level_price[k + 1] = round(ed.level_price[k] * (1 - gap), 2)
        ed.lvl_shock = np.zeros(L)
        ed.lvl_shock[k - 1], ed.lvl_shock[k] = -g["ada_parity"]["level_shock"], g["ada_parity"]["level_shock"]
        rows.append({"event_id": eid, "guardrail": "ada_parity", "section": "", "price_level": k + 1,
                     "description": f"levels {k} and {k + 1} are priced {gap * 100:.1f}% apart; level {k} is cold and level {k + 1} hot, "
                                    f"so raising level {k + 1} and cutting level {k} would put the cheaper level above the dearer one"})

