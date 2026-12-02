"""Pace and sell-through forecast from similar past events (plain Python, no LLM).

Pace: tickets sold by days-before-event for one event and price level, compared with the median curve of similar
events that had finished by then (same category, same day-of-week group, similar on-sale length).

Forecast of final tickets sold for one cell (event x section x price level) `d` days before the event:
  s      share of the final tickets that similar events had already sold by `d` days out (median s50, 80th percentile s80)
  F0     prior total for the cell = its seats x the median final sell-through of similar events at that price level
  F(s)   (sold + w F0) / (s + w)            total sales rate estimate, w = prior_weight
  final  sold + (1 - s) F(s)                tickets sold so far plus what is still to come
p50 uses s50. The cautious case ("p80": reached or beaten in 80 percent of outcomes) uses s80, which gives fewer sales to come.
Every number is worked out from the pace table (sql/uc5/forecast/10_sales_pace.sql); nothing here asks a model.
"""
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

CONFIG = Path(__file__).resolve().parents[3] / "config" / "uc5" / "forecast.yaml"
METHOD = "comparables_pace_curve"


def load_forecast_config(path=None) -> dict:
    return yaml.safe_load(Path(path or CONFIG).read_text(encoding="utf-8"))


def prep_events(events: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Adds event_dt, dow_group (weekday / weekend) and onsale_bucket."""
    c = cfg["comparables"]
    e = events.copy()
    e["event_dt"] = pd.to_datetime(e["event_date"])
    e["dow_group"] = np.where(e["event_dt"].dt.weekday <= c["weekday_max"], "weekday", "weekend")
    length = (e["event_dt"] - pd.to_datetime(e["on_sale_date"])).dt.days
    e["onsale_bucket"] = np.searchsorted(c["onsale_bucket_days"], length, side="right")
    return e.reset_index(drop=True)


class Comparables:
    """Share curves and final sell-through of every event and price level, with similar-event lookups."""

    def __init__(self, pace: pd.DataFrame, events: pd.DataFrame, cfg: dict):
        self.cfg = cfg
        self.grid = list(cfg["grid"])
        self.events = prep_events(events, cfg)
        self.eidx = {e: i for i, e in enumerate(self.events["event_id"])}
        lv = pace.groupby(["event_id", "price_level", "days_out"], as_index=False)[["sold_to_date", "seats"]].sum()
        self.levels = sorted(int(x) for x in lv["price_level"].unique())
        n, d = len(self.events), len(self.grid)
        col = {g: k for k, g in enumerate(self.grid)}
        self.sold = {L: np.full((n, d), np.nan) for L in self.levels}     # sold by days-out, per event and level
        self.seats = {L: np.full(n, np.nan) for L in self.levels}
        lv = lv[lv["event_id"].isin(self.eidx) & lv["days_out"].isin(col)].reset_index(drop=True)
        ei = lv["event_id"].map(self.eidx).to_numpy()
        di = lv["days_out"].map(col).to_numpy()
        lvl = lv["price_level"].to_numpy()
        for L in self.levels:
            m = lvl == L
            self.sold[L][ei[m], di[m]] = lv["sold_to_date"].to_numpy()[m]
            self.seats[L][ei[m]] = lv["seats"].to_numpy()[m]
        self._cache = {}

    def _col(self, d: int) -> int:
        return self.grid.index(d)

    def comps(self, event_id: str, d: int) -> tuple[np.ndarray, str]:
        """Indices of similar events that had finished `d` days before this event, and which group was used."""
        key = (event_id, d)
        if key in self._cache:
            return self._cache[key]
        e = self.events
        me = e.iloc[self.eidx[event_id]]
        done = (e["event_dt"] <= me["event_dt"] - pd.Timedelta(days=d)) & (e["event_id"] != event_id)
        tiers = [("category+dow+onsale", done & (e["category"] == me["category"]) & (e["dow_group"] == me["dow_group"])
                  & (e["onsale_bucket"] == me["onsale_bucket"])),
                 ("category+dow", done & (e["category"] == me["category"]) & (e["dow_group"] == me["dow_group"])),
                 ("category", done & (e["category"] == me["category"])),
                 ("all finished", done),
                 ("all other events", e["event_id"] != event_id)]      # cold start: the season's first events
        need = self.cfg["comparables"]["min_comps"]
        for name, m in tiers:
            if int(m.sum()) >= need or name == "all other events":
                self._cache[key] = (np.flatnonzero(m.to_numpy()), name)
                return self._cache[key]

    def stats(self, event_id: str, level: int, d: int) -> dict:
        """s50, s80 (share sold by d days out), final fraction (median), expected fraction by d, comps used."""
        idx, group = self.comps(event_id, d)
        c = self._col(d)
        sold, seats = self.sold[level][idx], self.seats[level][idx]
        final = sold[:, self._col(0)]
        ok = (final > 0) & ~np.isnan(sold[:, c]) & (seats > 0)
        if ok.sum() == 0:
            return {"s50": 0.5, "s80": 0.6, "frac": 0.5, "expected": 0.2, "n": 0, "group": group}
        share = sold[ok, c] / final[ok]
        return {"s50": float(np.median(share)), "s80": float(np.quantile(share, self.cfg["comparables"]["p80_share_quantile"])),
                "frac": float(np.median(final[ok] / seats[ok])), "expected": float(np.median(sold[ok, c] / seats[ok])),
                "n": int(ok.sum()), "group": group}


def pace_table(pace_d: pd.DataFrame, comp: Comparables, d: int) -> pd.DataFrame:
    """Pace per event x price level at `d` days out: sold so far against the median curve of similar events.
    Columns: event_id, price_level, seats, sold_to_date, sold_frac, expected_frac, pace_ratio, comps, comp_group."""
    g = pace_d.groupby(["event_id", "price_level"], as_index=False)[["sold_to_date", "seats"]].sum()
    rows = []
    for r in g.itertuples(index=False):
        st = comp.stats(r.event_id, int(r.price_level), d)
        frac = r.sold_to_date / r.seats if r.seats else 0.0
        exp = st["expected"]
        rows.append((r.event_id, int(r.price_level), int(r.seats), int(r.sold_to_date), frac, exp,
                     frac / exp if exp > 0 else np.nan, st["n"], st["group"]))
    return pd.DataFrame(rows, columns=["event_id", "price_level", "seats", "sold_to_date", "sold_frac", "expected_frac",
                                       "pace_ratio", "comps", "comp_group"])


def _final(sold: np.ndarray, f0: np.ndarray, s: float, w: float, seats: np.ndarray) -> np.ndarray:
    rate_total = (sold + w * f0) / (s + w)
    return np.clip(sold + (1.0 - s) * rate_total, sold, seats)


def forecast_cells(pace_d: pd.DataFrame, comp: Comparables, d: int) -> pd.DataFrame:
    """Forecast of final tickets sold per event x section x price level at `d` days out.
    Columns: event_id, section, price_level, days_out, seats, sold_to_date, forecast_p50, forecast_p80, method."""
    w = comp.cfg["comparables"]["prior_weight"]
    parts = []
    for (eid, L), g in pace_d.groupby(["event_id", "price_level"]):
        st = comp.stats(eid, int(L), d)
        sold = g["sold_to_date"].to_numpy(float)
        seats = g["seats"].to_numpy(float)
        f0 = seats * st["frac"]
        out = g[["event_id", "section", "price_level"]].copy()
        out["days_out"] = d
        out["seats"] = g["seats"].to_numpy()
        out["sold_to_date"] = g["sold_to_date"].to_numpy()
        out["forecast_p50"] = np.rint(_final(sold, f0, st["s50"], w, seats)).astype("int64")
        out["forecast_p80"] = np.minimum(np.rint(_final(sold, f0, st["s80"], w, seats)).astype("int64"), out["forecast_p50"])
        parts.append(out)
    res = pd.concat(parts, ignore_index=True)
    res["method"] = METHOD
    return res


def event_totals(cells: pd.DataFrame) -> pd.DataFrame:
    return cells.groupby("event_id", as_index=False)[["seats", "sold_to_date", "forecast_p50", "forecast_p80"]].sum()


def mape(forecast_totals: pd.DataFrame, actual: pd.DataFrame) -> dict:
    """Event-level MAPE of final tickets sold (same as MAPE of final sell-through: the seats are fixed), the share of
    events whose actual sales reached the cautious (p80) forecast, and the number of events scored."""
    m = forecast_totals.merge(actual[["event_id", "final_sold"]], on="event_id")
    m = m[m["final_sold"] > 0]
    ape = (m["forecast_p50"] - m["final_sold"]).abs() / m["final_sold"]
    return {"n": int(len(m)), "mape": float(ape.mean()) if len(m) else float("nan"),
            "coverage_p80": float((m["final_sold"] >= m["forecast_p80"]).mean()) if len(m) else float("nan")}
