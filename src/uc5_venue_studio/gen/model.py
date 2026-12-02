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
DECOY_COLS = ["event_id", "decoy_type", "check_code", "section", "row", "seat", "description"]
DECOY_TYPES = ["aisle_pair", "release_on_event_day", "unkill", "within_tolerance", "same_seat_number"]
GUARDRAIL_COLS = ["event_id", "guardrail", "section", "price_level", "description"]
GUARDRAIL_TYPES = ["step_cap", "jurisdiction_cap", "deal_floor", "ada_parity"]
CONTEXT_COLS = ["event_id", "dow", "month", "team_form", "competing", "weather", "artist_tier"]
CODES = [f"M{j}" for j in range(1, 12)]
PRICING_COLS = ["event_id", "section", "planted", "magnitude_pct"]
ORACLE_COLS = ["event_id", "section_id", "face_price", "true_value_price", "gap_pct", "gap_source"]


def load_gen_config(path=None, small: bool = False, hard_mode: bool | None = None) -> dict:
    """`hard_mode` overrides the flag in gen.yaml (None keeps the file's value)."""
    cfg = yaml.safe_load(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))
    if hard_mode is not None:
        cfg["hard_mode"] = bool(hard_mode)
    cfg["hard_mode"] = bool(cfg.get("hard_mode"))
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
        self.upper = np.array([str(x).startswith("2") for x in df["section"]], bool)
        self.view = df["view_score"].to_numpy(float)
        self.dist = df["distance_score"].to_numpy(float)
        self.blocked = df["blocked"].to_numpy(bool)
        self.paired = df["aisle_pair_seat_id"].notna().to_numpy(bool) if "aisle_pair_seat_id" in df.columns else np.zeros(self.n, bool)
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
    occ: np.ndarray = None          # 0 free, 1 confirmed kill, 2 pending kill, 3 hold, 4 operational (medical, security, spotter)
    kills: list = field(default_factory=list)
    holds: list = field(default_factory=list)
    ticketer: pd.DataFrame = None
    resale: pd.DataFrame = None
    deal: dict = field(default_factory=dict)
    sold: np.ndarray = None
    face: np.ndarray = None
    clean_sellable: int = 0
    adj: float = 0.0                # confounder logit adjustment (hard mode)
    hot: float = 0.0                # event demand above its category mean, incl. confounders
    p_sell: np.ndarray = None       # per-seat sell probability from the demand model
    sec_noise: np.ndarray = None
    lvl_shock: np.ndarray = None
    shock: np.ndarray = None        # planted price-vs-value gap as a logit shift per section


@dataclass
class Dataset:
    tables: dict
    pricing_truth: pd.DataFrame
    manifest_errors: pd.DataFrame
    decoys: pd.DataFrame
    guardrails: pd.DataFrame
    context: pd.DataFrame
    seat_maps: dict
    cfg: dict
    ticketer: dict = field(default_factory=dict)
    stats: dict = field(default_factory=dict)
    pricing_oracle: pd.DataFrame = None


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
    logit = (demand + ed.adj + 2.0 * (ctx.rank - 0.5) + d["elasticity"] * surplus + ed.shock[ctx.sec_code]
             + ed.sec_noise[ctx.sec_code] - np.where(ctx.protected, 1.0, 0.0) - d["upper_bowl"] * ctx.upper)
    if ed.lvl_shock is not None:
        logit = logit + ed.lvl_shock[ed.level - 1]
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


def _oracle(ed: EventData, cfg: dict, kind_sec: np.ndarray) -> list[dict]:
    """True value of every section from the demand model with the sampling noise off (no random sales draw, no resale noise).
    The lasting section terms are the planted gap (ed.shock) and the section's value noise (ed.sec_noise); both move true value
    through the elasticity. Event-wide terms (demand, day of week, form...) move every section alike and are not a section's gap.
    true_value_price = face x exp((shock + value noise) / elasticity); gap_pct = true / face - 1 in percent."""
    ctx = ed.ctx
    face = pd.Series(ed.face).groupby(ctx.sec_code).mean().to_numpy()
    lg = (ed.shock + ed.sec_noise) / cfg["demand"]["elasticity"]
    return [{"event_id": ed.ev["event_id"], "section_id": sec, "face_price": round(float(face[c]), 2),
             "true_value_price": round(float(face[c] * np.exp(lg[c])), 2), "gap_pct": round(float(np.expm1(lg[c]) * 100), 4),
             "gap_source": "planted" if kind_sec[c] != 0 else "value_drift"} for c, sec in enumerate(ctx.sections)]


def clean_sellable(ed: EventData) -> int:
    """Seats left for sale: not confirmed-killed, not accessible/companion, not pending-killed, not held, not operational."""
    o, p = ed.occ, ed.ctx.protected
    return int(ed.ctx.n - (o == 1).sum() - p.sum() - (o == 2).sum() - ((o == 3) & ~p).sum() - ((o == 4) & ~p).sum())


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
        oracle_rows += _oracle(ed, cfg, kind_sec)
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
