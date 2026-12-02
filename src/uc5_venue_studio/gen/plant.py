"""Plant manifest errors M1..M10 into one event's clean data and return the truth rows.

Each plant is built so it changes only what its code looks at: the sellable count stays the same except for M8, and no
plant creates an issue of another code. The checks (manifest/checks.py) are fixed against this truth, never the other way.
"""
from datetime import timedelta

import numpy as np

from uc5_venue_studio.gen.model import _weighted


def _t(ed, code, section="", row="", seat="", desc=""):
    return {"event_id": ed.ev["event_id"], "check_code": code, "section": section, "row": row, "seat": seat,
            "description": desc}


def _plain_holds(ed):
    return [h for h in ed.holds if not h["accessible_flag"] and not h.get("_decoy")]


def m1(ed, rng):
    h = _plain_holds(ed)[int(rng.integers(len(_plain_holds(ed))))]
    k = {"event_id": h["event_id"], "section": h["section"], "row": h["row"], "seat_from": max(h["seat_from"], h["seat_to"] - 1),
         "seat_to": h["seat_to"], "reason": "other", "status": "confirmed"}
    ed.kills.append(k)
    return [_t(ed, "M1", k["section"], k["row"], k["seat_from"], f"kill of seats {k['seat_from']}-{k['seat_to']} overlaps a {h['party']} hold")]


def m2(ed, rng):
    h = _plain_holds(ed)[int(rng.integers(len(_plain_holds(ed))))]
    others = [p for p in ed.cfg_parties if p != h["party"]]
    h2 = {**h, "party": others[int(rng.integers(len(others)))], "seat_to": min(h["seat_to"], h["seat_from"] + 2),
          "accessible_flag": False}
    ed.holds.append(h2)
    return [_t(ed, "M2", h["section"], h["row"], h["seat_from"], f"seats {h['seat_from']}-{h2['seat_to']} are in a {h['party']} hold and a {h2['party']} hold")]


def m3(ed, rng):
    ctx, lp = ed.ctx, ed.level_price
    cand = [i for i in np.flatnonzero(ctx.acc) if lp[int(ed.level[i])] < lp[1]]
    if getattr(ed, "coupled", False):     # hard mode: M3 and M9 on the same seat (an accessible seat inside an accessible hold)
        flagged = [h for h in ed.holds if h["accessible_flag"]]
        inside = [(i, h) for h in flagged for i in cand
                  if ctx.section[i] == h["section"] and ctx.row[i] == h["row"] and h["seat_from"] <= ctx.seatno[i] <= h["seat_to"]]
        if inside:
            i, ed.coupled_hold = inside[int(rng.integers(len(inside)))]
            ed.coupled_seat = int(i)
            cand = [i]
    i = int(cand[int(rng.integers(len(cand)))])
    ed.ticketer.loc[i, ["price_level", "face_price"]] = [1, lp[1]]
    return [_t(ed, "M3", ctx.section[i], ctx.row[i], int(ctx.seatno[i]), f"accessible seat priced at level 1 (${lp[1]:.0f}), above the cheapest level in its section")]


def m4(ed, rng):
    ctx = ed.ctx
    comps = np.flatnonzero(ctx.comp & ~ctx.paired)
    c = int(comps[int(rng.integers(len(comps)))])
    g = ctx.rg[c]
    accs = ctx.seatno[(ctx.rg == g) & ctx.acc]
    in_row = np.flatnonzero((ctx.rg == g) & ~ctx.protected)
    far = [j for j in in_row if np.abs(ctx.seatno[j] - accs).min() >= 5]
    j = int(far[int(rng.integers(len(far)))])
    ed.ticketer.loc[c, "is_companion"] = False
    ed.ticketer.loc[j, "is_companion"] = True
    return [_t(ed, "M4", ctx.section[j], ctx.row[j], int(ctx.seatno[j]), "companion seat is not next to an accessible seat")]


def m5(ed, rng):
    ctx = ed.ctx
    if not ctx.sections[-1].startswith("F") and not any(s.startswith("F") for s in ctx.sections) and rng.random() < 0.5:
        k = {"event_id": ed.ev["event_id"], "section": "F2", "row": "A", "seat_from": 1, "seat_to": 6,
             "reason": "other", "status": "confirmed"}
        desc = "kill range is in a floor section this configuration does not have"
    else:
        g = int(rng.integers(ctx.n_rg))
        s0 = int(ctx.rg_start[g])
        n = int(ctx.rg_len[g])
        k = {"event_id": ed.ev["event_id"], "section": ctx.section[s0], "row": ctx.row[s0], "seat_from": n + 1,
             "seat_to": n + 3, "reason": "other", "status": "confirmed"}
        desc = f"kill range {n + 1}-{n + 3} is past the end of a row of {n} seats"
    ed.kills.append(k)
    return [_t(ed, "M5", k["section"], k["row"], k["seat_from"], desc)]


def m6(ed, rng):
    ctx = ed.ctx
    pend = [k for k in ed.kills if k["status"] == "pending" and not k.get("_decoy")]
    k = pend[int(rng.integers(len(pend)))]
    i0, i1 = ctx.idx(k["section"], k["row"], k["seat_from"]), ctx.idx(k["section"], k["row"], k["seat_to"])
    ed.ticketer.loc[i0:i1, "status"] = "available"
    return [_t(ed, "M6", k["section"], k["row"], k["seat_from"], "seats under a pending kill are open for sale in the ticketer")]


def m7(ed, rng):
    h = _plain_holds(ed)[int(rng.integers(len(_plain_holds(ed))))]
    h["release_date"] = ed.ev["event_date"] + timedelta(days=int(rng.integers(1, 21)))
    return [_t(ed, "M7", h["section"], h["row"], h["seat_from"], f"hold releases {h['release_date']}, after the event")]


def m8(ed, rng, cfg):
    lo, hi = cfg["planted_manifest"]["m8_deviation_pct"]
    pct = float(rng.uniform(lo, hi)) * (1 if rng.random() < 0.5 else -1)
    ed.deal["deal_capacity"] = int(round(ed.clean_sellable * (1 + pct / 100)))
    return [_t(ed, "M8", desc=f"deal capacity is {pct:+.1f}% off the sellable count")]


def m9(ed, rng):
    cand = [h for h in ed.holds if h["accessible_flag"]]
    h = getattr(ed, "coupled_hold", None) or cand[int(rng.integers(len(cand)))]
    h["accessible_flag"] = False
    seat = getattr(ed, "coupled_seat", None)
    seat = h["seat_from"] if seat is None else int(ed.ctx.seatno[seat])
    return [_t(ed, "M9", h["section"], h["row"], seat, "hold covers accessible seats but the accessible flag is off")]


def m10(ed, rng):
    ctx = ed.ctx
    if rng.random() < 0.5:
        ed.deal["scale_levels"] += 1
        return [_t(ed, "M10", desc=f"price level {ed.deal['scale_levels']} is on the deal sheet but no seat has it")]
    cand = [g for g in range(ctx.n_rg) if ctx.rg_len[g] >= 6 and not ctx.protected[ctx.rg_start[g]:ctx.rg_start[g] + ctx.rg_len[g]].any()]
    g = int(cand[int(rng.integers(len(cand)))])
    s0 = int(ctx.rg_start[g])
    ed.ticketer.loc[s0:s0 + 2, "price_level"] = np.nan
    ed.ticketer.loc[s0:s0 + 2, "face_price"] = np.nan
    return [_t(ed, "M10", ctx.section[s0], ctx.row[s0], 1, "three seats have no price level")]


def m11(ed, rng):
    """A kill on an accessible seat: inside an accessible hold (then it also overlaps the hold: M1) or on a free one."""
    ctx = ed.ctx
    inside = [h for h in ed.holds if h["accessible_flag"] and not h.get("_decoy")]
    free = [int(i) for i in np.flatnonzero(ctx.acc) if ed.occ[i] != 3]
    if inside and (not free or rng.random() < 0.5):
        h = inside[int(rng.integers(len(inside)))]
        i = next(ctx.idx(h["section"], h["row"], n) for n in range(h["seat_from"], h["seat_to"] + 1)
                 if ctx.acc[ctx.idx(h["section"], h["row"], n)])
        k = {"event_id": ed.ev["event_id"], "section": ctx.section[i], "row": ctx.row[i], "seat_from": int(ctx.seatno[i]),
             "seat_to": int(ctx.seatno[i]), "reason": "other", "status": "confirmed"}
        ed.kills.append(k)
        return [_t(ed, "M11", k["section"], k["row"], k["seat_from"], "kill on an accessible seat inside an accessible hold"),
                _t(ed, "M1", k["section"], k["row"], k["seat_from"], "that kill also overlaps the accessible hold")]
    i = free[int(rng.integers(len(free)))]
    k = {"event_id": ed.ev["event_id"], "section": ctx.section[i], "row": ctx.row[i], "seat_from": int(ctx.seatno[i]),
         "seat_to": int(ctx.seatno[i]), "reason": "other", "status": "confirmed"}
    ed.kills.append(k)
    return [_t(ed, "M11", k["section"], k["row"], k["seat_from"], "kill on an accessible seat")]


def plant_errors(ed, cfg, codes: list, i: int) -> list[dict]:
    """Plant `codes` (e.g. ['M3', 'M7']) into the event; returns truth rows."""
    rng = np.random.default_rng([cfg["seed"], 9, i])
    ed.cfg_parties = list(cfg["holds"]["parties"][ed.ev["category"]])
    out = []
    for c in codes:
        out += m8(ed, rng, cfg) if c == "M8" else globals()[c.lower()](ed, rng)
    return out
