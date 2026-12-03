"""Manifest engine core: seat map, per-version seat state, build(event) and the waterfall. Plain Python, no LLM.

build() order (each seat gets exactly one status, first rule wins):
  configuration seats -> confirmed kills -> accessible and operational seats -> pending kills -> holds -> sellable.
Pending kills are tracked on their own (status 'kill', kill_status 'pending') and are never sellable.
"""
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

PARTIES = ("artist", "promoter", "sponsor", "team", "venue")
MAX_RANGE = 10_000   # a range wider than this is treated as bad input, not expanded


class SeatMap:
    """One configuration's seats. `index` maps (section, row, seat_number) and seat_id to a position."""

    def __init__(self, configuration_id: str, df: pd.DataFrame):
        cols = ["seat_id", "section", "row", "seat_number", "is_accessible", "is_companion"]
        self.configuration_id = configuration_id
        self.df = df[cols].reset_index(drop=True)
        # seat_id -> seat_id it is paired with across an aisle (the configuration marks an accessible seat and its companion)
        self.pair_of = ({a: b for a, b in zip(df["seat_id"], df["aisle_pair_seat_id"]) if isinstance(b, str) and b}
                        if "aisle_pair_seat_id" in df.columns else {})
        self.n = len(self.df)
        self.seat_id = self.df["seat_id"].to_numpy(object)
        self.section = self.df["section"].to_numpy(object)
        self.row = self.df["row"].to_numpy(object)
        self.seatno = self.df["seat_number"].to_numpy(np.int64)
        self.acc = self.df["is_accessible"].to_numpy(bool)
        self.comp = self.df["is_companion"].to_numpy(bool)
        self.protected = self.acc | self.comp
        self.by_seat = {(s, r, int(n)): i for i, (s, r, n) in enumerate(zip(self.section, self.row, self.seatno))}
        self.by_id = {sid: i for i, sid in enumerate(self.seat_id)}
        self.sections = set(self.section)

    def expand(self, section: str, row: str, seat_from: int, seat_to: int) -> tuple[list[int], list[int]]:
        """(positions of the seats that exist, seat numbers that do not exist) for a range."""
        lo, hi = int(seat_from), int(seat_to)
        if hi < lo or hi - lo > MAX_RANGE:
            return [], [lo]
        found, missing = [], []
        for n in range(lo, hi + 1):
            i = self.by_seat.get((str(section), str(row), n))
            (found if i is not None else missing).append(i if i is not None else n)
        return found, missing


@dataclass
class EventInputs:
    event_id: str
    event_date: date
    seatmap: SeatMap
    kills: pd.DataFrame        # section, row, seat_from, seat_to, reason, status
    holds: pd.DataFrame        # party, section, row, seat_from, seat_to, release_date, accessible_flag
    ticketer: pd.DataFrame | None   # seat_id, status, price_level, face_price, is_accessible, is_companion
    deal: dict                 # deal_capacity, scale_levels, min_price, max_price
    ops_seats: frozenset = frozenset()   # seat_ids reserved for operations (status 'ops')


@dataclass
class ManifestState:
    """What one manifest version says about every seat (arrays are in seat map order)."""
    event_id: str
    event_date: date
    seatmap: SeatMap
    status: np.ndarray
    hold_party: np.ndarray
    kill_reason: np.ndarray
    kill_status: np.ndarray
    hold_release: np.ndarray
    price_level: np.ndarray              # float, nan = no price level
    level_prices: dict = field(default_factory=dict)   # level_no -> face price
    scale_levels: int = 0
    deal_capacity: int | None = None
    max_price: float | None = None

    def copy(self) -> "ManifestState":
        return ManifestState(self.event_id, self.event_date, self.seatmap, self.status.copy(), self.hold_party.copy(),
                             self.kill_reason.copy(), self.kill_status.copy(), self.hold_release.copy(),
                             self.price_level.copy(), dict(self.level_prices), self.scale_levels, self.deal_capacity,
                             self.max_price)

    def to_frame(self) -> pd.DataFrame:
        m = self.seatmap
        return pd.DataFrame({"seat_id": m.seat_id, "status": self.status, "hold_party": self.hold_party,
                             "kill_reason": self.kill_reason, "kill_status": self.kill_status,
                             "hold_release_date": self.hold_release,
                             "price_level": pd.array(np.where(np.isnan(self.price_level), pd.NA, self.price_level), dtype="Int64")})

    def face(self) -> np.ndarray:
        """Face price per seat (nan where the seat has no price level)."""
        out = np.full(len(self.price_level), np.nan)
        ok = ~np.isnan(self.price_level)
        out[ok] = [self.level_prices.get(int(k), np.nan) for k in self.price_level[ok]]
        return out


def _date(v):
    return pd.Timestamp(v).date() if v is not None and not (isinstance(v, float) and np.isnan(v)) and not pd.isna(v) else None


def build(inp: EventInputs) -> ManifestState:
    m = inp.seatmap
    n = m.n
    st = ManifestState(inp.event_id, inp.event_date, m, np.full(n, "sellable", object), np.full(n, None, object),
                       np.full(n, None, object), np.full(n, None, object), np.full(n, None, object),
                       np.full(n, np.nan), {}, int(inp.deal.get("scale_levels") or 0),
                       None if inp.deal.get("deal_capacity") is None else int(inp.deal["deal_capacity"]),
                       None if inp.deal.get("max_price") is None else float(inp.deal["max_price"]))
    t = inp.ticketer
    if t is not None and len(t):
        pos = t["seat_id"].map(m.by_id)
        ok = pos.notna()
        lv = pd.to_numeric(t["price_level"], errors="coerce")
        st.price_level[pos[ok].astype(int).to_numpy()] = lv[ok].to_numpy(float, na_value=np.nan)   # nullable ints from the reader
        fp = pd.to_numeric(t["face_price"], errors="coerce")
        pairs = pd.DataFrame({"l": lv, "p": fp}).dropna()
        st.level_prices = {int(k): float(v) for k, v in pairs.groupby("l")["p"].first().items()}

    def ranges(df, status_filter=None):
        if df is None or not len(df):
            return
        for r in df.itertuples(index=False):
            if status_filter is not None and r.status != status_filter:
                continue
            yield r, m.expand(r.section, r.row, r.seat_from, r.seat_to)[0]

    for r, idxs in ranges(inp.kills, "confirmed"):
        for i in idxs:
            if st.status[i] == "sellable":
                st.status[i], st.kill_reason[i], st.kill_status[i] = "kill", r.reason, "confirmed"
    ada = m.protected & (st.status == "sellable")
    st.status[ada] = "ada"
    for sid in inp.ops_seats:
        i = m.by_id.get(sid)
        if i is not None and st.status[i] == "sellable":
            st.status[i] = "ops"
    for r, idxs in ranges(inp.kills, "pending"):
        for i in idxs:
            if st.status[i] == "sellable":
                st.status[i], st.kill_reason[i], st.kill_status[i] = "kill", r.reason, "pending"
    if inp.holds is not None and len(inp.holds):
        for r in inp.holds.itertuples(index=False):
            for i in m.expand(r.section, r.row, r.seat_from, r.seat_to)[0]:
                if st.status[i] == "sellable":
                    st.status[i], st.hold_party[i], st.hold_release[i] = "hold", r.party, _date(r.release_date)
    return st


def waterfall(st: ManifestState, version_no: int = 1) -> dict:
    """Seat counts by bucket. Reconciles when capacity - kills_confirmed - kills_pending - accessible_ops - holds = sellable."""
    s, m = st.status, st.seatmap
    kc = int(((s == "kill") & (st.kill_status == "confirmed")).sum())
    kp = int(((s == "kill") & (st.kill_status == "pending")).sum())
    ops = int(((s == "ada") | (s == "ops")).sum())
    by_party = {p: int(((s == "hold") & (st.hold_party == p)).sum()) for p in PARTIES}
    holds = int((s == "hold").sum())
    sellable = int((s == "sellable").sum())
    dc = st.deal_capacity
    return {"event_id": st.event_id, "version_no": version_no, "capacity": m.n, "kills_confirmed": kc,
            "kills_pending": kp, "accessible_ops": ops, **{f"holds_{p}": v for p, v in by_party.items()},
            "holds_total": holds, "sellable": sellable, "deal_capacity": dc,
            "variance": None if dc is None else sellable - dc,
            "variance_pct": None if not dc else round((sellable - dc) * 100.0 / dc, 4),
            "reconciles": m.n - kc - kp - ops - holds == sellable and holds == sum(by_party.values())}


def diff_states(a: ManifestState, b: ManifestState) -> list[dict]:
    """Seats whose status, hold, kill or price level differ: seat_id, old_status, new_status (+ price levels)."""
    if a.seatmap.n != b.seatmap.n or (a.seatmap.seat_id != b.seatmap.seat_id).any():
        raise ValueError("versions are for different seat maps")
    same = ((a.status == b.status) & (a.hold_party == b.hold_party) & (a.kill_reason == b.kill_reason)
            & (a.kill_status == b.kill_status) & (a.hold_release == b.hold_release)
            & ((a.price_level == b.price_level) | (np.isnan(a.price_level) & np.isnan(b.price_level))))
    out = []
    for i in np.flatnonzero(~same):
        out.append({"seat_id": a.seatmap.seat_id[i], "old_status": a.status[i], "new_status": b.status[i],
                    "old_price_level": None if np.isnan(a.price_level[i]) else int(a.price_level[i]),
                    "new_price_level": None if np.isnan(b.price_level[i]) else int(b.price_level[i])})
    return out
