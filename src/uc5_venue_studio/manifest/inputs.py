"""Turn table frames (from silver, or from the generator) into EventInputs, and score issues against the planted truth."""
import pandas as pd

from core.eval import score
from uc5_venue_studio.manifest.model import EventInputs, SeatMap

KEYS = ["event_id", "section", "row"]
TICKET_COLS = ["seat_id", "status", "price_level", "face_price", "is_accessible", "is_companion"]


def seat_maps(seats: pd.DataFrame) -> dict[str, SeatMap]:
    """{configuration_id: SeatMap} from a seats frame (silver_seats or the generator's seats table)."""
    s = seats.copy()
    for c in ("is_accessible", "is_companion"):
        s[c] = s[c].fillna(False).astype(bool)
    if "aisle_pair_seat_id" not in s.columns:
        s["aisle_pair_seat_id"] = None
    s["seat_number"] = s["seat_number"].astype("int64")
    return {cid: SeatMap(cid, g) for cid, g in s.groupby("configuration_id", sort=False)}


def _date(v):
    return None if v is None or pd.isna(v) else pd.Timestamp(v).date()


def live_kills(kills: pd.DataFrame) -> pd.DataFrame:
    """Kill rows still in force. A 'released' row (a newer kill sheet reversing a kill) removes every confirmed or pending row
    that overlaps it on the same section and row, and is dropped itself."""
    if kills is None or not len(kills) or "released" not in set(kills["status"]):
        return kills
    rel = kills[kills["status"] == "released"]
    keep = []
    for r in kills.itertuples(index=False):
        if r.status == "released":
            keep.append(False)
            continue
        hit = rel[(rel["section"].astype(str) == str(r.section)) & (rel["row"].astype(str) == str(r.row))
                  & (rel["seat_from"] <= r.seat_to) & (rel["seat_to"] >= r.seat_from)]
        keep.append(not len(hit))
    return kills[keep]


def event_inputs(event: dict, maps: dict[str, SeatMap], kills: pd.DataFrame, holds: pd.DataFrame, deal: dict,
                 ticketer: pd.DataFrame | None) -> EventInputs:
    """`kills`, `holds` and `ticketer` are already filtered to this event."""
    h = holds.copy()
    if len(h):
        h["release_date"] = [_date(v) for v in h["release_date"]]
    if "accessible_flag" not in h.columns:
        h["accessible_flag"] = None
    ops = frozenset() if ticketer is None or not len(ticketer) else frozenset(ticketer.loc[ticketer["status"] == "ops", "seat_id"])
    return EventInputs(event["event_id"], _date(event["event_date"]), maps[event["configuration_id"]], live_kills(kills), h, ticketer,
                       {k: (None if pd.isna(v) else v) for k, v in deal.items()}, ops)


def inputs_from_dataset(ds, event_ids=None):
    """Yield EventInputs for the events of a generator Dataset (needs keep_ticketer=True)."""
    t = ds.tables
    maps = seat_maps(t["seats"])
    kills = {k: g for k, g in t["kill_sheet"].groupby("event_id")}
    holds = {k: g for k, g in t["holds"].groupby("event_id")}
    deals = {r["event_id"]: r for r in t["deal_sheet"].to_dict("records")}
    empty_k, empty_h = t["kill_sheet"].iloc[0:0], t["holds"].iloc[0:0]
    for ev in t["events"].to_dict("records"):
        if event_ids and ev["event_id"] not in event_ids:
            continue
        yield event_inputs(ev, maps, kills.get(ev["event_id"], empty_k), holds.get(ev["event_id"], empty_h),
                           deals[ev["event_id"]], ds.ticketer.get(ev["event_id"]))


def _norm(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for c in ("section", "row"):
        out[c] = out[c].where(out[c].notna(), "").astype(str)
    return out


def score_issues(found: pd.DataFrame, truth: pd.DataFrame):
    """(per_code, overall) matching on event_id + section + row + check code. Seat is kept in the data but not matched on:
    the checks report ranges and rows."""
    t = _norm(truth[KEYS + ["check_code"]]).assign(expected_amount=0.0)
    return score(_norm(found[KEYS + ["check_code"]]), t, keys=KEYS, code_col="check_code", truth_code_col="check_code")
