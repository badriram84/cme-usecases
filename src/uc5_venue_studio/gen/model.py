"""UC5 dataset orchestrator: build_dataset. The parts live in single-purpose modules (common, event_parts, sales, guardrail_plants,
event, assign); names are re-exported here for the jobs and tests."""
from dataclasses import dataclass, field  # noqa: F401
from datetime import timedelta  # noqa: F401
from pathlib import Path  # noqa: F401

import numpy as np  # noqa: F401
import pandas as pd  # noqa: F401
import yaml  # noqa: F401

from uc5_venue_studio.gen.demand import seat_logit  # noqa: F401
from uc5_venue_studio.gen.oracle import pricing_oracle  # noqa: F401
from uc5_venue_studio.gen.venue import build_seat_maps  # noqa: F401
from uc5_venue_studio.gen.common import (  # noqa: F401
    CATEGORIES,
    CODES,
    CONFIG_PATH,
    CONTEXT_COLS,
    DECOY_COLS,
    DECOY_TYPES,
    Dataset,
    ERROR_COLS,
    EventData,
    GUARDRAIL_COLS,
    GUARDRAIL_TYPES,
    ORACLE_COLS,
    PRICING_COLS,
    SeatCtx,
    TABLES,
    TICKETER_COLS,
    _weighted,
    load_gen_config,
    schedule_events,
)
from uc5_venue_studio.gen.event_parts import (  # noqa: F401
    _decoys,
    _holds,
    _kills,
    _ops_seats,
    _price_levels,
    _same_number_ranges,
)
from uc5_venue_studio.gen.sales import (  # noqa: F401
    _resale,
    _sales,
    clean_sellable,
)
from uc5_venue_studio.gen.guardrail_plants import (  # noqa: F401
    _guardrails,
)
from uc5_venue_studio.gen.event import (  # noqa: F401
    gen_event,
)
from uc5_venue_studio.gen.assign import (  # noqa: F401
    aisle_decoys,
    assign_codes,
    assign_decoys,
    assign_guardrails,
    coupled_events,
    event_context,
    scenario_count,
)


def build_dataset(cfg: dict, ticketer_sink=None, keep_ticketer: bool = False, limit_events: int | None = None) -> Dataset:
    """Generate everything. `ticketer_sink(event_id, frame)` is called for every event's ticketer export."""
    from uc5_venue_studio.gen.plant import plant_errors
    maps = build_seat_maps(cfg)
    ctxs = {cid: SeatCtx(df) for cid, df in maps.items()}
    events = schedule_events(cfg)
    if limit_events:
        events = events[:limit_events]
    codes = assign_codes(cfg, len(events))
    coupled = coupled_events(cfg, len(events))
    decoy_types = assign_decoys(cfg, len(events), codes)
    context = event_context(cfg, events)
    gr_types = assign_guardrails(cfg, len(events))
    cfg = {**cfg, "_scenarios": scenario_count(cfg, len(events))}       # step_cap stops at this many events
    pricing_rows, err_rows, decoy_rows, gr_rows, oracle_rows = [], [], [], [], []
    kills, holds, deals, resales = [], [], [], []
    kept, tick_rows = {}, 0
    for i, ev in enumerate(events):
        ed = gen_event(i, ev, ctxs[ev["configuration_id"]], cfg, codes.get(i, set()), pricing_rows,
                       decoy_types.get(i, set()), decoy_rows, context[ev["event_id"]], gr_types.get(i, set()), gr_rows, oracle_rows)
        ed.coupled = i in coupled
        err_rows += plant_errors(ed, cfg, sorted(codes.get(i, set()), key=lambda c: int(c[1:])), i)
        decoy_rows += aisle_decoys(ed, ctxs[ev["configuration_id"]]) if cfg.get("hard_mode") else []
        kills += ed.kills
        holds += ed.holds
        deals.append(ed.deal)
        resales.append(ed.resale)
        tick_rows += len(ed.ticketer)
        if ticketer_sink:
            ticketer_sink(ev["event_id"], ed.ticketer)
        if keep_ticketer:
            kept[ev["event_id"]] = ed.ticketer
    tables = {
        "events": pd.DataFrame(events),
        "seats": pd.concat([m.drop(columns="blocked") for m in maps.values()], ignore_index=True),
        "deal_sheet": pd.DataFrame(deals),
        "kill_sheet": pd.DataFrame(kills, columns=["event_id", "section", "row", "seat_from", "seat_to", "reason", "status"]),
        "holds": pd.DataFrame(holds, columns=["event_id", "party", "section", "row", "seat_from", "seat_to",
                                              "release_date", "accessible_flag"]),
        "resale_snapshots": pd.concat(resales, ignore_index=True),
    }
    errors = pd.DataFrame(err_rows, columns=ERROR_COLS)
    decoys = pd.DataFrame(decoy_rows, columns=DECOY_COLS)
    pricing = pd.DataFrame(pricing_rows, columns=PRICING_COLS)
    guardrails = pd.DataFrame(gr_rows, columns=GUARDRAIL_COLS)
    ctx_df = pd.DataFrame(list(context.values()), columns=CONTEXT_COLS)   # demand_adj stays inside the generator
    stats = {"rows": {**{k: len(v) for k, v in tables.items()}, "ticketer_export": tick_rows, "event_context": len(ctx_df)},
             "events_by_category": tables["events"]["category"].value_counts().to_dict(),
             "manifest_errors_by_code": errors["check_code"].value_counts().to_dict(),
             "decoys_by_type": decoys["decoy_type"].value_counts().to_dict(),
             "pricing_pairs": len(pricing), "guardrails_by_type": guardrails["guardrail"].value_counts().to_dict()}
    return Dataset(tables, pricing, errors, decoys, guardrails, ctx_df, maps, cfg, kept, stats,
                   pd.DataFrame(oracle_rows, columns=ORACLE_COLS))
