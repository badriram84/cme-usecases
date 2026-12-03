"""Constants, gen config, seat context, per-event and dataset containers, the event schedule."""
from dataclasses import dataclass, field  # noqa: F401
from datetime import timedelta  # noqa: F401
from pathlib import Path  # noqa: F401

import numpy as np  # noqa: F401
import pandas as pd  # noqa: F401
import yaml  # noqa: F401

from uc5_venue_studio.gen.demand import seat_logit  # noqa: F401
from uc5_venue_studio.gen.oracle import pricing_oracle  # noqa: F401
from uc5_venue_studio.gen.venue import build_seat_maps  # noqa: F401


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

