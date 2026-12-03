"""Event context and the assignment of codes, decoys and guardrails to events."""
from dataclasses import dataclass, field  # noqa: F401
from datetime import timedelta  # noqa: F401
from pathlib import Path  # noqa: F401

import numpy as np  # noqa: F401
import pandas as pd  # noqa: F401
import yaml  # noqa: F401

from uc5_venue_studio.gen.demand import seat_logit  # noqa: F401
from uc5_venue_studio.gen.oracle import pricing_oracle  # noqa: F401
from uc5_venue_studio.gen.venue import build_seat_maps  # noqa: F401
from uc5_venue_studio.gen.common import CODES, EventData, GUARDRAIL_TYPES, SeatCtx, _weighted  # noqa: F401


def event_context(cfg: dict, events: list[dict]) -> dict[str, dict]:
    """Hard-mode confounders per event: day of week, month, team form (win-rate series, sports), competing events in the city,
    weather flags, artist tier (concerts). `demand_adj` is their sum as a logit shift; it is 0 when hard mode is off."""
    cc = cfg["confounders"]
    hard = bool(cfg.get("hard_mode"))
    rng = np.random.default_rng([cfg["seed"], 21])
    days = list(pd.date_range(cfg["season"]["start"], cfg["season"]["end"]).date)
    comp = {days[int(i)] for i in rng.choice(len(days), size=cc["competing_events"]["dates"], replace=False)}
    tf = cc["team_form"]
    form: dict[int, float] = {}
    for cat in ("basketball", "hockey"):
        p, results = tf["mean_p"], []
        for i in [k for k, e in enumerate(events) if e["category"] == cat]:
            p = float(np.clip(p + 0.15 * (tf["mean_p"] - p) + rng.normal(0, tf["sd_p"] * 0.5), 0.25, 0.8))
            hist = results[-tf["window"]:]
            form[i] = float(np.mean(hist)) if len(hist) >= 3 else 0.5
            results.append(bool(rng.random() < p))
    tiers = cc["artist_tier"]["share"]
    out = {}
    for i, e in enumerate(events):
        d, cat = e["event_date"], e["category"]
        dow = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][d.weekday()]
        month = np.cos(2 * np.pi * (d.month - cc["month_peak"][cat]) / 12) * cc["month_amp"][cat]
        near = any(abs((d - c).days) <= 1 for c in comp)
        weather = bool(rng.random() < cc["weather"]["share"])
        tier = _weighted(rng, tiers) if cat == "concert" else ""
        parts = {"dow": cc["dow"][dow], "month": float(month), "form": tf["k"] * (form[i] - 0.5) if i in form else 0.0,
                 "competing": cc["competing_events"]["effect"] if near else 0.0,
                 "weather": cc["weather"]["effect"] if weather else 0.0, "tier": cc["artist_tier"]["effect"][tier] if tier else 0.0}
        out[e["event_id"]] = {"event_id": e["event_id"], "dow": dow, "month": d.month, "team_form": form.get(i),
                              "competing": near, "weather": weather, "artist_tier": tier,
                              "demand_adj": float(sum(parts.values())) if hard else 0.0}
    return out


def scenario_count(cfg: dict, n_events: int) -> int:
    g = cfg["guardrail_scenarios"]
    return min(n_events, max(g["min"], int(round(n_events * g["per_type_pct"] / 100))))


def assign_guardrails(cfg: dict, n_events: int) -> dict[int, set]:
    """Which events get which guardrail scenario (hard mode): per_type_pct of events each (at least `min`)."""
    if not cfg.get("hard_mode"):
        return {}
    g = cfg["guardrail_scenarios"]
    rng = np.random.default_rng([cfg["seed"], 32])
    k = scenario_count(cfg, n_events)
    out: dict[int, set] = {}
    free = list(range(n_events))
    for t in GUARDRAIL_TYPES:                      # one scenario per event, so a scenario never hides another
        # step_cap needs a section with seats left unsold (see eligibility): more candidate events than scenarios, the first k
        # events (in date order) that have an eligible section get one
        n_pick = k
        if t == "step_cap":                          # leave k events for each of the other types
            n_pick = max(k, min(k * int(g["step_cap"].get("candidate_factor", 1)), len(free) - k * (len(GUARDRAIL_TYPES) - 1)))
        pick = [int(x) for x in rng.choice(free, size=min(n_pick, len(free)), replace=False)]
        for i in pick:
            out[i] = {t}
        free = [i for i in free if i not in pick]
    return out


def assign_codes(cfg: dict, n_events: int) -> dict[int, set]:
    """Which events get which manifest error codes: each code lands on max(per_code_min, pct of events) distinct events.
    Hard mode also puts every code on at least one of the first `messy_ticketer_events` events (they have a messy client
    copy), and gives a few events two errors on the same seat (M3 and M9)."""
    pm = cfg["planted_manifest"]
    rng = np.random.default_rng([cfg["seed"], 5])
    k = min(n_events, max(pm["per_code_min"], int(round(n_events * pm["per_code_pct"] / 100))))
    out: dict[int, set] = {}
    messy_n = min(n_events, int(cfg.get("messy_ticketer_events", 0)))
    for code in CODES:
        pick = [int(x) for x in rng.choice(n_events, size=k, replace=False)]
        if cfg.get("hard_mode") and messy_n and not any(x < messy_n for x in pick):
            alt = int(rng.integers(messy_n))
            pick[0] = alt if alt not in pick else pick[0]
        for i in pick:
            out.setdefault(i, set()).add(code)
    for i in coupled_events(cfg, n_events):
        out.setdefault(i, set()).update({"M3", "M9"})
    return out


def coupled_events(cfg: dict, n_events: int) -> set[int]:
    """Hard mode: events with two errors (M3 and M9) on the same accessible seat."""
    if not cfg.get("hard_mode"):
        return set()
    h = cfg["hard"]
    rng = np.random.default_rng([cfg["seed"], 11])
    k = min(n_events, max(h["decoy_min"], int(round(n_events * h["coupled_pct"] / 100))))
    messy_n = min(n_events, int(cfg.get("messy_ticketer_events", 0)))
    picks = {int(x) for x in rng.choice(n_events, size=k, replace=False)}
    if messy_n and not any(x < messy_n for x in picks):
        picks.add(int(rng.integers(messy_n)))
    return picks


def assign_decoys(cfg: dict, n_events: int, codes: dict) -> dict[int, set]:
    """Which events get which decoy type (hard mode). A decoy avoids events that plant the code it could be mistaken for."""
    if not cfg.get("hard_mode"):
        return {}
    h = cfg["hard"]
    rng = np.random.default_rng([cfg["seed"], 6])
    k = min(n_events, max(h["decoy_min"], int(round(n_events * h["decoy_pct"] / 100))))
    clash = {"release_on_event_day": "M7", "within_tolerance": "M8", "unkill": "M1"}
    out: dict[int, set] = {}
    for t in ("release_on_event_day", "unkill", "within_tolerance", "same_seat_number"):
        ok = [i for i in range(n_events) if clash.get(t) not in codes.get(i, set())]
        for i in rng.choice(ok, size=min(k, len(ok)), replace=False).tolist():
            out.setdefault(int(i), set()).add(t)
    return out


def aisle_decoys(ed: EventData, ctx: SeatCtx) -> list[dict]:
    """A companion seat across an aisle from its accessible seat is valid when the configuration pairs the two."""
    out = []
    for j in np.flatnonzero(ctx.comp & ctx.paired):
        out.append({"event_id": ed.ev["event_id"], "decoy_type": "aisle_pair", "check_code": "M4", "section": ctx.section[j],
                    "row": ctx.row[j], "seat": int(ctx.seatno[j]),
                    "description": "companion seat across an aisle from its accessible seat; the configuration marks them as a pair"})
    return out

