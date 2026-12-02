"""Local stand-ins for the Spark SQL steps, so the forecast, pricing and allotment engines can be tested on a small generated season.
`pace_from_dataset` does what sql/uc5/forecast/10_sales_pace.sql does; `section_inputs` what sql/uc5/pricing/10_section_inputs.sql does."""
import numpy as np
import pandas as pd

from uc5_venue_studio.forecast.comparables import load_forecast_config


def pace_from_dataset(ds, grid=None) -> pd.DataFrame:
    grid = grid or load_forecast_config()["grid"]
    seats = ds.tables["seats"][["seat_id", "configuration_id", "section", "is_accessible", "is_companion"]]
    events = ds.tables["events"].set_index("event_id")
    out = []
    for eid, t in ds.ticketer.items():
        ev = events.loc[eid]
        m = t.merge(seats[seats["configuration_id"] == ev["configuration_id"]], on="seat_id", suffixes=("", "_seat"))
        m = m[m["price_level"].notna()]
        prot = m["is_accessible_seat"].fillna(False).astype(bool) | m["is_companion_seat"].fillna(False).astype(bool)
        m = m.assign(protected=prot)
        sellable = m[m["status"].isin(["available", "sold"]) & ~m["protected"]]
        cells = sellable.groupby(["section", "price_level"]).agg(seats=("seat_id", "size"), face_sum=("face_price", "sum"))
        held = m[(m["status"] == "held") & ~m["protected"]].groupby(["section", "price_level"]).size().rename("held_seats")
        cells = cells.join(held).fillna({"held_seats": 0}).reset_index()
        sold = m[(m["status"] == "sold") & ~m["protected"]].copy()
        sold["d"] = (pd.Timestamp(ev["event_date"]) - pd.to_datetime(sold["sold_at"]).dt.normalize()).dt.days
        for g in grid:
            s = sold[sold["d"] >= g].groupby(["section", "price_level"]).size().rename("sold_to_date")
            c = cells.merge(s, on=["section", "price_level"], how="left").fillna({"sold_to_date": 0})
            c["event_id"], c["days_out"] = eid, g
            out.append(c)
    p = pd.concat(out, ignore_index=True)
    for c in ("price_level", "seats", "held_seats", "sold_to_date", "days_out"):
        p[c] = p[c].astype(int)
    return p


def section_inputs(ds, pace: pd.DataFrame, days_out: int, w=(0.6, 0.4)) -> pd.DataFrame:
    """One row per event x section as the pricing SQL returns it (resale averaged over the 7 days up to the cut-off)."""
    ev = ds.tables["events"].set_index("event_id")
    seats = ds.tables["seats"]
    seats = seats.assign(prot=seats["is_accessible"] | seats["is_companion"],
                         value=w[0] * seats["view_score"] + w[1] * seats["distance_score"])
    val = seats.groupby(["configuration_id", "section"]).agg(seat_value=("value", "mean"), ada_seats=("prot", "sum")).reset_index()
    p = pace[pace["days_out"] == days_out].groupby(["event_id", "section"], as_index=False).agg(
        seats=("seats", "sum"), held_seats=("held_seats", "sum"), sold=("sold_to_date", "sum"), face_sum=("face_sum", "sum"))
    p["avg_face"] = p["face_sum"] / p["seats"].clip(lower=1)
    p["configuration_id"] = p["event_id"].map(ev["configuration_id"])
    p = p.merge(val, on=["configuration_id", "section"])
    rs = ds.tables["resale_snapshots"].assign(day=lambda d: pd.to_datetime(d["snapshot_at"]).dt.normalize())
    rs["event_date"] = pd.to_datetime(rs["event_id"].map(ev["event_date"]))
    rs = rs[(rs["day"] >= rs["event_date"] - pd.Timedelta(days=days_out + 6)) & (rs["day"] <= rs["event_date"] - pd.Timedelta(days=days_out))]
    avg = rs.groupby(["event_id", "section"], as_index=False)["price"].mean().rename(columns={"price": "avg_resale"})
    p = p.merge(avg, on=["event_id", "section"], how="left")
    p["resale_ratio"] = p["avg_resale"] / p["avg_face"]
    deals = ds.tables["deal_sheet"].set_index("event_id")
    p["event_date"] = p["event_id"].map(ev["event_date"])
    p["category"] = p["event_id"].map(ev["category"])
    p["state"] = p["event_id"].map(ev["state"])
    p["deal_min_price"] = p["event_id"].map(deals["min_price"]).astype(float)
    p["deal_max_price"] = p["event_id"].map(deals["max_price"]).astype(float)
    p["markup_cap_pct"], p["fee_cap_pct"] = 20.0, 10.0          # JUR-B example rows (config/uc5/jurisdictions.yaml)
    h = ds.tables["holds"].groupby(["event_id", "section"], as_index=False)["release_date"].min().rename(columns={"release_date": "first_release"})
    return p.merge(h, on=["event_id", "section"], how="left").drop(columns=["configuration_id"])
