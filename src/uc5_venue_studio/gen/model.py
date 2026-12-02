"""UC5 dataset: the season's events, and per event the deal sheet, kill sheet, holds, ticketer export and resale snapshots,
plus the planted truth (pricing and manifest errors).

Every event has its own random stream (seed, event index), so one event does not change when the event count does. The
ticketer export is large (about 18,000 rows per event); pass `ticketer_sink` to stream each event's frame out instead of
keeping it (`keep_ticketer=True` keeps them, for tests).
"""
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from uc5_venue_studio.gen.venue import build_seat_maps

CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "uc5" / "gen.yaml"
TABLES = ["events", "seats", "deal_sheet", "kill_sheet", "holds", "resale_snapshots", "ticketer_export"]
CATEGORIES = ["basketball", "hockey", "concert", "family"]
TICKETER_COLS = ["event_id", "seat_id", "status", "price_level", "face_price", "sold_price", "sold_at", "channel",
                 "is_accessible", "is_companion"]
ERROR_COLS = ["event_id", "check_code", "section", "row", "seat", "description"]
PRICING_COLS = ["event_id", "section", "planted", "magnitude_pct"]


def load_gen_config(path=None, small: bool = False) -> dict:
    cfg = yaml.safe_load(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))
    scale = cfg["small_scale"] if small else 1.0
    cfg["targets"] = {k: max(1, int(v * scale + 0.5)) for k, v in cfg["full_events"].items()}
    cfg["scale"], cfg["small"] = scale, small
    return cfg


class SeatCtx:
    """One configuration's seat map as numpy arrays, with row groups (a row of one section) for range work."""

    def __init__(self, df: pd.DataFrame):
        self.df = df
        self.n = len(df)
        self.seat_id = df["seat_id"].to_numpy(object)
        self.section = df["section"].to_numpy(object)
        self.row = df["row"].to_numpy(object)
        self.seatno = df["seat_number"].to_numpy(np.int64)
        self.acc = df["is_accessible"].to_numpy(bool)
        self.comp = df["is_companion"].to_numpy(bool)
        self.protected = self.acc | self.comp
        self.view = df["view_score"].to_numpy(float)
        self.dist = df["distance_score"].to_numpy(float)
        self.blocked = df["blocked"].to_numpy(bool)
        value = 0.6 * self.view + 0.4 * self.dist
        self.rank = (np.argsort(np.argsort(value, kind="stable"), kind="stable") + 0.5) / self.n  # 1 = best
        key = df["section"] + "|" + df["row"]
        self.rg, uniq = pd.factorize(key)
        self.n_rg = len(uniq)
        self.rg_len = np.bincount(self.rg, minlength=self.n_rg)
        self.rg_start = np.r_[0, np.cumsum(self.rg_len)[:-1]]     # rows are contiguous and seats run 1..n
        self.rg_index = {k: i for i, k in enumerate(uniq)}
        self.sections = list(dict.fromkeys(self.section))
        self.sec_code = pd.Categorical(self.section, categories=self.sections).codes.astype(np.int64)

    def runs(self, mask: np.ndarray) -> list[tuple[int, int]]:
        """Contiguous seats (same row) where mask is true, as (first_index, last_index)."""
        idx = np.flatnonzero(mask)
        if not len(idx):
            return []
        brk = np.flatnonzero((np.diff(idx) != 1) | (self.rg[idx[1:]] != self.rg[idx[:-1]]))
        return list(zip(idx[np.r_[0, brk + 1]].tolist(), idx[np.r_[brk, len(idx) - 1]].tolist()))

    def idx(self, section: str, row: str, seat_number: int) -> int:
        return int(self.rg_start[self.rg_index[f"{section}|{row}"]] + seat_number - 1)

    def rng_dict(self, i0: int, i1: int) -> dict:
        return {"section": self.section[i0], "row": self.row[i0], "seat_from": int(self.seatno[i0]),
                "seat_to": int(self.seatno[i1])}

    def place(self, rng, occ, length: int, allowed: np.ndarray):
        """A random free range of up to `length` seats inside `allowed`; returns (i0, i1) or None."""
        free = np.flatnonzero((occ == 0) & allowed)
        if not len(free):
            return None
        i0 = int(free[rng.integers(len(free))])
        i1 = i0
        while i1 - i0 + 1 < length and i1 + 1 < self.n and self.rg[i1 + 1] == self.rg[i0] \
                and occ[i1 + 1] == 0 and allowed[i1 + 1]:
            i1 += 1
        return i0, i1


@dataclass
class EventData:
    ev: dict
    ctx: SeatCtx
    rng: np.random.Generator
    levels: int = 0
    level_price: dict = field(default_factory=dict)
    level: np.ndarray = None
    occ: np.ndarray = None          # 0 free, 1 confirmed kill, 2 pending kill, 3 hold
    kills: list = field(default_factory=list)
    holds: list = field(default_factory=list)
    ticketer: pd.DataFrame = None
    resale: pd.DataFrame = None
    deal: dict = field(default_factory=dict)
    sold: np.ndarray = None
    face: np.ndarray = None
    clean_sellable: int = 0


@dataclass
class Dataset:
    tables: dict
    pricing_truth: pd.DataFrame
    manifest_errors: pd.DataFrame
    seat_maps: dict
    cfg: dict
    ticketer: dict = field(default_factory=dict)
    stats: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- schedule
def schedule_events(cfg: dict) -> list[dict]:
    rng = np.random.default_rng([cfg["seed"], 1])
    t = cfg["targets"]
    cats = [c for c in CATEGORIES for _ in range(t[c])]
    days = pd.date_range(cfg["season"]["start"], cfg["season"]["end"]).date
    pick = sorted(rng.choice(len(days), size=len(cats), replace=False).tolist())
    cats = [cats[i] for i in rng.permutation(len(cats))]
    venue = cfg["venue"]
    out = []
    for i, (d, cat) in enumerate(zip(pick, cats)):
        w = cfg["category_configs"][cat]
        cid = list(w)[int(rng.choice(len(w), p=np.array(list(w.values())) / sum(w.values())))]
        lo, hi = cfg["on_sale_lead_days"][cat]
        out.append({"event_id": f"EVT-{2001 + i}", "venue_id": venue["venue_id"], "configuration_id": cid,
                    "category": cat, "event_date": days[d],
                    "on_sale_date": days[d] - timedelta(days=int(rng.integers(lo, hi + 1))), "state": venue["state"]})
    return out


def _weighted(rng, weights: dict) -> str:
    k = list(weights)
    return k[int(rng.choice(len(k), p=np.array(list(weights.values())) / sum(weights.values())))]


# --------------------------------------------------------------------------- per event
def _price_levels(ed: EventData, cfg: dict) -> None:
    rng, ctx, cat = ed.rng, ed.ctx, ed.ev["category"]
    p = cfg["price"]
    L = int(rng.integers(p["levels"][0], p["levels"][1] + 1))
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


def _sales(ed: EventData, cfg: dict, shock: np.ndarray, kind_sec: np.ndarray) -> pd.DataFrame:
    """Ticketer frame: statuses from the kill and hold maps, sales by seat value against price, sales curve over time."""
    rng, ctx, ev = ed.rng, ed.ctx, ed.ev
    cat = ev["category"]
    n = ctx.n
    face = np.array([ed.level_price[k] for k in range(1, ed.levels + 1)])[ed.level - 1]
    price_pos = 1 - (ed.level - 1) / (ed.levels - 1)
    surplus = ctx.rank - price_pos
    demand = rng.normal(cfg["demand"]["mean"][cat], cfg["demand"]["sd"])
    logit = demand + 2.0 * (ctx.rank - 0.5) + 4.0 * surplus + shock[ctx.sec_code] - np.where(ctx.protected, 1.0, 0.0)
    sold = (ed.occ == 0) & (rng.random(n) < 1 / (1 + np.exp(-logit)))
    status = np.where(ed.occ == 1, "killed", np.where(ed.occ == 0, np.where(sold, "sold", "available"), "held")).astype(object)
    # sales curve: front-loaded rush plus a later body; under-priced sections sell out early, over-priced late
    m = int(sold.sum())
    u = rng.random(m)
    frac = np.where(u < 0.3, rng.beta(1, 10, m), rng.beta(2.2, 1.3, m))
    k = kind_sec[ctx.sec_code][sold]
    frac = np.where(k == 1, rng.beta(0.8, 9, m), np.where(k == -1, rng.beta(3, 1.1, m), frac))
    start = np.datetime64(ev["on_sale_date"]) + np.timedelta64(10, "h")
    window = (ev["event_date"] - ev["on_sale_date"]).days * 86400 - 12 * 3600
    sold_ts = start + (frac * window).astype("timedelta64[s]")
    mix = cfg["channel_mix"][cat]
    chan = rng.choice(list(mix), p=np.array(list(mix.values())) / sum(mix.values()), size=m)
    disc = np.array([cfg["channel_discount"][c] for c in chan])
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


def _resale(ed: EventData, cfg: dict, kind_sec: np.ndarray, mag_sec: np.ndarray) -> pd.DataFrame:
    rng, ctx, ev = ed.rng, ed.ctx, ed.ev
    rs = cfg["resale"]
    n_sold = pd.Series(ed.sold).groupby(ctx.sec_code).sum().to_numpy()
    n_free = pd.Series(ed.occ == 0).groupby(ctx.sec_code).sum().to_numpy()
    face_mean = pd.Series(ed.face).groupby(ctx.sec_code).mean().to_numpy()
    rows = []
    for c, sec in enumerate(ctx.sections):
        if n_sold[c] < rs["min_sold"]:
            continue
        st = n_sold[c] / max(n_free[c], 1)
        k, mag = kind_sec[c], mag_sec[c] / 100.0
        base = float(np.clip(0.30 * (st - 0.6) + rng.normal(0, 0.03), -0.10, 0.15))
        if k == 0:
            prem = base                                              # fair: near face
        elif k == -1:
            prem = -mag * rng.uniform(0.8, 1.2)                      # over-priced: resale below face
        else:
            prem = 0.10 + 1.5 * mag * rng.uniform(0.8, 1.2)          # under-priced: resale well above face
        sold_rows = ctx.row[(ctx.sec_code == c) & ed.sold]
        for d in range(rs["days"], 0, -1):
            ramp = 0.8 + 0.4 * (rs["days"] - d) / max(rs["days"] - 1, 1)
            price = face_mean[c] * (1 + prem * ramp + rng.normal(0, 0.02))
            ts = pd.Timestamp(ev["event_date"]) - pd.Timedelta(days=d) + pd.Timedelta(hours=8)
            rows.append((ev["event_id"], ts, sec, sold_rows[int(rng.integers(len(sold_rows)))],
                         round(max(price, 1.0), 2), int(rng.integers(1, 7))))
    return pd.DataFrame(rows, columns=["event_id", "snapshot_at", "section", "row", "price", "quantity"])


def clean_sellable(ed: EventData) -> int:
    """Seats left for sale: not confirmed-killed, not accessible/companion, not pending-killed, not held."""
    o, p = ed.occ, ed.ctx.protected
    return int(ed.ctx.n - (o == 1).sum() - p.sum() - (o == 2).sum() - ((o == 3) & ~p).sum())


def gen_event(i: int, ev: dict, ctx: SeatCtx, cfg: dict, codes: set, pricing_rows: list) -> EventData:
    rng = np.random.default_rng([cfg["seed"], 1000 + i])
    ed = EventData(ev=ev, ctx=ctx, rng=rng)
    ed.occ = np.zeros(ctx.n, np.int8)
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
    shock = np.where(kind_sec == 1, 1.5 + 0.08 * mag_sec, np.where(kind_sec == -1, -(1.0 + 0.06 * mag_sec), 0.0))
    _price_levels(ed, cfg)
    _kills(ed, cfg, force_pending="M6" in codes)
    _holds(ed, cfg, force_ada_hold="M9" in codes)
    ed.ticketer = _sales(ed, cfg, shock, kind_sec)
    ed.resale = _resale(ed, cfg, kind_sec, mag_sec)
    sellable = clean_sellable(ed)
    noise = cfg["deal_noise_pct"] / 100.0
    lp = ed.level_price
    ed.deal = {"event_id": ev["event_id"], "deal_capacity": int(round(sellable * (1 + rng.uniform(-noise, noise)))),
               "scale_levels": ed.levels, "min_price": min(lp.values()), "max_price": max(lp.values())}
    ed.clean_sellable = sellable
    return ed


def assign_codes(cfg: dict, n_events: int) -> dict[int, set]:
    """Which events get which manifest error codes: each code lands on max(per_code_min, pct of events) distinct events."""
    pm = cfg["planted_manifest"]
    rng = np.random.default_rng([cfg["seed"], 5])
    k = min(n_events, max(pm["per_code_min"], int(round(n_events * pm["per_code_pct"] / 100))))
    out: dict[int, set] = {}
    for code in [f"M{j}" for j in range(1, 11)]:
        for i in rng.choice(n_events, size=k, replace=False).tolist():
            out.setdefault(int(i), set()).add(code)
    return out


def build_dataset(cfg: dict, ticketer_sink=None, keep_ticketer: bool = False, limit_events: int | None = None) -> Dataset:
    """Generate everything. `ticketer_sink(event_id, frame)` is called for every event's ticketer export."""
    from uc5_venue_studio.gen.plant import plant_errors
    maps = build_seat_maps(cfg)
    ctxs = {cid: SeatCtx(df) for cid, df in maps.items()}
    events = schedule_events(cfg)
    if limit_events:
        events = events[:limit_events]
    codes = assign_codes(cfg, len(events))
    pricing_rows, err_rows = [], []
    kills, holds, deals, resales = [], [], [], []
    kept, tick_rows = {}, 0
    for i, ev in enumerate(events):
        ed = gen_event(i, ev, ctxs[ev["configuration_id"]], cfg, codes.get(i, set()), pricing_rows)
        err_rows += plant_errors(ed, cfg, sorted(codes.get(i, set()), key=lambda c: int(c[1:])), i)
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
    pricing = pd.DataFrame(pricing_rows, columns=PRICING_COLS)
    stats = {"rows": {**{k: len(v) for k, v in tables.items()}, "ticketer_export": tick_rows},
             "events_by_category": tables["events"]["category"].value_counts().to_dict(),
             "manifest_errors_by_code": errors["check_code"].value_counts().to_dict(),
             "pricing_pairs": len(pricing)}
    return Dataset(tables, pricing, errors, maps, cfg, kept, stats)
