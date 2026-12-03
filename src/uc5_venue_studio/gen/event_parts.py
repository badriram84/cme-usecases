"""Per-event parts: price levels, kills, holds, operational seats, decoys."""
from dataclasses import dataclass, field  # noqa: F401
from datetime import timedelta  # noqa: F401
from pathlib import Path  # noqa: F401

import numpy as np  # noqa: F401
import pandas as pd  # noqa: F401
import yaml  # noqa: F401

from uc5_venue_studio.gen.demand import seat_logit  # noqa: F401
from uc5_venue_studio.gen.oracle import pricing_oracle  # noqa: F401
from uc5_venue_studio.gen.venue import build_seat_maps  # noqa: F401
from uc5_venue_studio.gen.common import EventData, _weighted  # noqa: F401


def _price_levels(ed: EventData, cfg: dict, levels_cap: int | None = None) -> None:
    rng, ctx, cat = ed.rng, ed.ctx, ed.ev["category"]
    p = cfg["price"]
    L = int(rng.integers(p["levels"][0], p["levels"][1] + 1))
    if levels_cap:
        L = min(L, levels_cap)
    hi = float(rng.uniform(*p["max_price"][cat]))
    lo = float(rng.uniform(*p["min_price"][cat]))
    ed.levels = L
    ed.level_price = {k: float(round(hi * (lo / hi) ** ((k - 1) / (L - 1)))) for k in range(1, L + 1)}
    q = 1 - ctx.rank
    edges = (np.arange(1, L) / L) ** p["level_edge_power"]
    level = 1 + (q[:, None] >= edges[None, :]).sum(1)
    # accessible and companion seats are priced at the cheapest level present in their section
    secmax = pd.Series(np.where(ctx.protected, 0, level)).groupby(ctx.sec_code).transform("max").to_numpy()
    ed.level = np.where(ctx.protected, secmax, level).astype(np.int64)


def _kills(ed: EventData, cfg: dict, force_pending: bool) -> None:
    rng, ctx, cat = ed.rng, ed.ctx, ed.ev["category"]
    kc = cfg["kills"]
    occ = ed.occ
    ranges = []   # (i0, i1, reason)
    kind = cfg["configurations"][ed.ev["configuration_id"]]["kind"]
    if cat == "concert" and kind == "end":
        x = kc["concert_end_extra"]
        drop = rng.random(ctx.n_rg) < x["behind_row_drop"]
        m = ctx.blocked & ~ctx.protected & ~drop[ctx.rg]
        ranges += [(a, b, "stage") for a, b in ctx.runs(m)]
        side = rng.random(ctx.n_rg) < x["sightline_row_share"]
        m2 = (ctx.view < x["sightline_view_below"]) & ~ctx.blocked & ~ctx.protected & side[ctx.rg]
        ranges += [(a, b, "sightline") for a, b in ctx.runs(m2)]
    for i0, i1, _ in ranges:
        occ[i0:i1 + 1] = 1
    for reason in ("camera", "sound", "other"):
        lo, hi = kc["random_ranges"][reason]
        if reason == "sound" and cat not in ("concert", "family"):
            continue
        for _ in range(int(rng.integers(lo, hi + 1))):
            allowed = ~ctx.protected & (ctx.view > 0.2)
            r = ctx.place(rng, occ, int(rng.integers(kc["range_len"][0], kc["range_len"][1] + 1)), allowed)
            if r:
                occ[r[0]:r[1] + 1] = 1
                ranges.append((r[0], r[1], reason))
    pend = rng.random(len(ranges)) < kc["pending_share"]
    if force_pending and not pend.any() and ranges:
        pend[int(rng.integers(len(ranges)))] = True
    for (i0, i1, reason), pe in zip(ranges, pend):
        occ[i0:i1 + 1] = 2 if pe else 1
        ed.kills.append({"event_id": ed.ev["event_id"], **ctx.rng_dict(i0, i1), "reason": reason,
                         "status": "pending" if pe else "confirmed"})


def _holds(ed: EventData, cfg: dict, force_ada_hold: bool) -> None:
    rng, ctx, ev = ed.rng, ed.ctx, ed.ev
    h = cfg["holds"]
    parties = h["parties"][ev["category"]]
    target = int(round(rng.uniform(*h["share"]) * ctx.n))
    occ = ed.occ
    held = 0
    event_date, on_sale = ev["event_date"], ev["on_sale_date"]

    def release():
        lo, hi = h["release_days_before_event"]
        return max(event_date - timedelta(days=int(rng.integers(lo, hi + 1))), on_sale)

    def add(i0, i1, party, flag):
        occ[i0:i1 + 1] = 3
        ed.holds.append({"event_id": ev["event_id"], "party": party, **ctx.rng_dict(i0, i1),
                         "release_date": release(), "accessible_flag": flag})

    if force_ada_hold or rng.random() < h["accessible_hold_share"]:
        accs = np.flatnonzero(ctx.acc)
        for i in rng.permutation(accs)[: int(rng.integers(1, 4))]:
            i = int(i)
            step = 1 if ctx.seatno[i] == 1 else -1
            j = i
            while 0 <= j + step < ctx.n and ctx.rg[j + step] == ctx.rg[i] and ctx.comp[j + step]:
                j += step
            i0, i1 = sorted((i, j))
            if (occ[i0:i1 + 1] == 0).all():
                add(i0, i1, _weighted(rng, parties), True)
                held += i1 - i0 + 1
    remaining = {p: w / sum(parties.values()) * target for p, w in parties.items()}
    allowed = ~ctx.protected
    while held < target:
        left = {p: max(v, 0.0) for p, v in remaining.items()}
        party = _weighted(rng, left if sum(left.values()) > 0 else parties)
        r = ctx.place(rng, occ, int(rng.integers(h["range_len"][0], h["range_len"][1] + 1)), allowed)
        if r is None:
            break
        add(r[0], r[1], party, False)
        n = r[1] - r[0] + 1
        held += n
        remaining[party] -= n


def _ops_seats(ed: EventData, cfg: dict) -> None:
    """Reserve 10-30 operational seats (medical, security, spotters) in a few blocks of free, non-accessible seats."""
    rng, ctx = ed.rng, ed.ctx
    lo, hi = cfg["ops"]["seats"]
    total = int(rng.integers(lo, hi + 1))
    blocks = int(cfg["ops"]["blocks"])
    sizes = [total // blocks + (1 if k < total % blocks else 0) for k in range(blocks)]
    for size in sizes:
        left = size
        for _ in range(20):
            if left <= 0:
                break
            r = ctx.place(rng, ed.occ, left, ~ctx.protected)
            if r is None:
                break
            ed.occ[r[0]:r[1] + 1] = 4
            left -= r[1] - r[0] + 1


def _same_number_ranges(ed: EventData, length: int, n: int = 3):
    """n free ranges with the same row label and seat numbers in n different sections (None if none found)."""
    rng, ctx = ed.rng, ed.ctx
    for _ in range(200):
        r = ctx.place(rng, ed.occ, length, ~ctx.protected)
        if r is None:
            return None
        row, a, b = ctx.row[r[0]], int(ctx.seatno[r[0]]), int(ctx.seatno[r[1]])
        found = [(r[0], r[1])]
        for sec in rng.permutation(ctx.sections):
            g = ctx.rg_index.get(f"{sec}|{row}")
            if g is None or sec == ctx.section[r[0]] or b > ctx.rg_len[g]:
                continue
            i0 = int(ctx.rg_start[g] + a - 1)
            i1 = int(ctx.rg_start[g] + b - 1)
            if (ed.occ[i0:i1 + 1] == 0).all() and not ctx.protected[i0:i1 + 1].any():
                found.append((i0, i1))
            if len(found) == n:
                return found
    return None


def _decoys(ed: EventData, cfg: dict, types: set, rows: list) -> None:
    """Valid data that looks like an error (hard mode). Each decoy is recorded in `rows` (truth/decoys.csv)."""
    rng, ctx, ev = ed.rng, ed.ctx, ed.ev
    eid = ev["event_id"]
    parties = list(cfg["holds"]["parties"][ev["category"]])

    def row(dtype, code, i, desc, seat=""):
        rows.append({"event_id": eid, "decoy_type": dtype, "check_code": code, "section": ctx.section[i], "row": ctx.row[i],
                     "seat": seat, "description": desc})

    if "release_on_event_day" in types:
        plain = [x for x in ed.holds if not x["accessible_flag"]]
        if plain:
            x = plain[int(rng.integers(len(plain)))]
            x["release_date"], x["_decoy"] = ev["event_date"], True
            rows.append({"event_id": eid, "decoy_type": "release_on_event_day", "check_code": "M7", "section": x["section"],
                         "row": x["row"], "seat": x["seat_from"], "description": "hold releases on the event day itself (valid)"})
    if "unkill" in types:
        conf = [k for k in ed.kills if k["status"] == "confirmed" and not k.get("_decoy")]
        if conf:
            k = conf[int(rng.integers(len(conf)))]
            i0, i1 = ctx.idx(k["section"], k["row"], k["seat_from"]), ctx.idx(k["section"], k["row"], k["seat_to"])
            ed.occ[i0:i1 + 1] = 3
            k["_decoy"] = True
            ed.kills.append({**k, "status": "released", "_decoy": True})        # the newer kill sheet reverses the kill
            rel = max(ev["event_date"] - timedelta(days=30), ev["on_sale_date"])
            ed.holds.append({"event_id": eid, "party": parties[0], **ctx.rng_dict(i0, i1), "release_date": rel,
                             "accessible_flag": False, "_decoy": True})
            rows.append({"event_id": eid, "decoy_type": "unkill", "check_code": "M1", "section": k["section"], "row": k["row"],
                         "seat": k["seat_from"], "description": "kill confirmed, then reversed by a newer kill sheet; the hold on the same seats is valid"})
    if "same_seat_number" in types:
        found = _same_number_ranges(ed, int(rng.integers(3, 7)))
        if found and len(found) == 3:
            (a0, a1), (b0, b1), (c0, c1) = found
            ed.occ[a0:a1 + 1] = 3
            ed.occ[c0:c1 + 1] = 3
            ed.occ[b0:b1 + 1] = 1
            rel = max(ev["event_date"] - timedelta(days=30), ev["on_sale_date"])
            ed.holds.append({"event_id": eid, "party": parties[0], **ctx.rng_dict(a0, a1), "release_date": rel,
                             "accessible_flag": False, "_decoy": True})
            ed.holds.append({"event_id": eid, "party": parties[1], **ctx.rng_dict(c0, c1), "release_date": rel,
                             "accessible_flag": False, "_decoy": True})
            ed.kills.append({"event_id": eid, **ctx.rng_dict(b0, b1), "reason": "other", "status": "confirmed", "_decoy": True})
            d = "same row and seat numbers as a hold in another section (different seats)"
            for code, i in (("M1", a0), ("M1", b0), ("M2", a0), ("M2", c0)):
                row("same_seat_number", code, i, d, seat=int(ctx.seatno[i]))

