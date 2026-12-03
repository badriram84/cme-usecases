"""uc5_build_manifest: build the manifest of every event (plain Python), write the waterfall and the check issues to Delta,
and put the next few upcoming events into Lakebase as draft versions.

Reads the silver tables made by uc5_generate. The engine is src/uc5_venue_studio/manifest (no LLM). All events go to
gold_manifest_waterfall / gold_manifest_issues (version 1 = built from the source sheets). Only the next N upcoming events
(config/uc5/manifest_checks.yaml: lakebase_events) are copied to Lakebase, one draft version each, to keep Lakebase small.
"""
import argparse
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd
import yaml

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core import reader  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402
from uc5_venue_studio.manifest.checks import check_event, load_check_config  # noqa: E402
from uc5_venue_studio.manifest.inputs import TICKET_COLS, event_inputs, seat_maps  # noqa: E402
from uc5_venue_studio.manifest.integrity import seat_reference_violations  # noqa: E402
from uc5_venue_studio.manifest.stale import rebuild_if_stale  # noqa: E402

ROOT = SRC.parent
WRITE_SQL = ROOT / "sql" / "uc5" / "gold" / "10_write_manifest_gold.sql"
GEN_CONFIG = ROOT / "config" / "uc5" / "gen.yaml"
CHUNK = 25
CREATED_BY = "uc5_build_manifest"
WATERFALL_DDL = ("event_id STRING, version_no BIGINT, capacity BIGINT, kills_confirmed BIGINT, kills_pending BIGINT, "
                 "accessible_ops BIGINT, holds_artist BIGINT, holds_promoter BIGINT, holds_sponsor BIGINT, holds_team BIGINT, "
                 "holds_venue BIGINT, holds_total BIGINT, sellable BIGINT, deal_capacity BIGINT, variance BIGINT, "
                 "variance_pct DOUBLE, reconciles BOOLEAN")
ISSUES_DDL = ("event_id STRING, version_no BIGINT, check_code STRING, severity STRING, section STRING, `row` STRING, "
              "seat BIGINT, detail STRING")
WATERFALL_COLS = [c.split()[0] for c in WATERFALL_DDL.split(", ")]
ISSUES_COLS = [c.split()[0].strip("`") for c in ISSUES_DDL.split(", ")]


def upcoming(events: pd.DataFrame, as_of: date, n: int) -> list[str]:
    """Event ids of the next n events on or after as_of (by date, then id)."""
    e = events.assign(_d=pd.to_datetime(events["event_date"]))
    e = e[e["_d"].dt.date >= as_of]
    return e.sort_values(["_d", "event_id"])["event_id"].head(n).tolist()


def run(spark, catalog: str, schema: str, as_of: date, user: str | None = None, lakebase: bool = True) -> dict:
    t0 = time.time()
    fq = f"{catalog}.{schema}"
    cfg = load_check_config()
    q = lambda sql: spark.sql(sql).toPandas()  # noqa: E731
    events = q(f"SELECT event_id, venue_id, configuration_id, category, event_date, on_sale_date, state FROM {fq}.silver_events")
    seats = q(f"SELECT venue_id, configuration_id, section, `row`, seat_number, seat_id, CAST(x AS DOUBLE) AS x, "
              f"CAST(y AS DOUBLE) AS y, is_accessible, is_companion, CAST(view_score AS DOUBLE) AS view_score, "
              f"CAST(distance_score AS DOUBLE) AS distance_score, aisle_pair_seat_id FROM {fq}.silver_seats")
    kills = q(f"SELECT event_id, section, `row`, seat_from, seat_to, reason, status FROM {fq}.silver_kill_sheet")
    holds = q(f"SELECT event_id, party, section, `row`, seat_from, seat_to, release_date, accessible_flag FROM {fq}.silver_holds")
    deals = {r["event_id"]: r for r in q(f"SELECT event_id, deal_capacity, scale_levels, CAST(min_price AS DOUBLE) AS min_price, "
                                         f"CAST(max_price AS DOUBLE) AS max_price FROM {fq}.silver_deal_sheet").to_dict("records")}
    maps = seat_maps(seats)
    kills_by, holds_by = dict(list(kills.groupby("event_id"))), dict(list(holds.groupby("event_id")))
    events = events.sort_values("event_id").reset_index(drop=True)
    lb_ids = set(upcoming(events, as_of, int(cfg["lakebase_events"])))
    print(f"{len(events)} events; as of {as_of}; Lakebase drafts for {sorted(lb_ids)}")

    wf, issues, keep = [], [], {}
    ids = events["event_id"].tolist()
    for i in range(0, len(ids), CHUNK):
        chunk = ids[i:i + CHUNK]
        lst = ", ".join(f"'{e}'" for e in chunk)
        tk = q(f"SELECT event_id, seat_id, status, price_level, CAST(face_price AS DOUBLE) AS face_price, is_accessible, "
               f"is_companion FROM {fq}.silver_ticketer_export WHERE event_id IN ({lst})")
        tk_by = dict(list(tk.groupby("event_id")))
        for ev in events[events["event_id"].isin(chunk)].to_dict("records"):
            eid = ev["event_id"]
            inp = event_inputs(ev, maps, kills_by.get(eid, kills.iloc[0:0]), holds_by.get(eid, holds.iloc[0:0]), deals[eid],
                               tk_by[eid][TICKET_COLS] if eid in tk_by else None)
            st, w, iss = check_event(inp, cfg)
            wf.append(w)
            iss.insert(0, "event_id", eid)
            iss.insert(1, "version_no", 1)
            issues.append(iss)
            if eid in lb_ids:
                keep[eid] = st
        print(f"  built {min(i + CHUNK, len(ids))}/{len(ids)} events ({time.time() - t0:.0f}s)")
    wdf = pd.DataFrame(wf)[WATERFALL_COLS]
    idf = pd.concat(issues, ignore_index=True)[ISSUES_COLS]
    reader.to_spark_df(spark, wdf, WATERFALL_DDL).createOrReplaceTempView("stg_waterfall")
    reader.to_spark_df(spark, idf, ISSUES_DDL).createOrReplaceTempView("stg_issues")
    for stmt in load_statements(WRITE_SQL, {"catalog": catalog, "schema": schema}):
        spark.sql(stmt)
    print(f"gold_manifest_waterfall: {len(wdf)} rows ({int(wdf['reconciles'].sum())} reconcile); "
          f"gold_manifest_issues: {len(idf)} rows")
    print(idf.groupby("check_code").size().to_string())
    result = {"events": len(wdf), "issues": len(idf), "versions": []}
    if lakebase and keep:
        result["versions"] = to_lakebase(keep, events, seats, deals, user)
    print(f"done in {time.time() - t0:.0f}s")
    return result


def to_lakebase(states: dict, events: pd.DataFrame, seats: pd.DataFrame, deals: dict, user: str | None) -> list[dict]:
    """One draft version per event in Lakebase (re-runs replace the drafts this job made earlier and nobody built on)."""
    from uc5_venue_studio.db import migrate
    from uc5_venue_studio.manifest.store import PgStore
    gen = yaml.safe_load(GEN_CONFIG.read_text(encoding="utf-8"))
    lb = migrate.lakebase_config()
    conn = migrate.connect_lakebase(lb, profile=None, user=user)
    try:
        migrate.apply_migrations(conn, schema=lb["schema"])
        store = PgStore(conn, lb["schema"], deal_capacity={e: int(d["deal_capacity"]) for e, d in deals.items()})
        ev_rows = [r for r in events.to_dict("records") if r["event_id"] in states]
        cids = sorted({r["configuration_id"] for r in ev_rows})
        moved = store.ensure_reference(gen["venue"], {c: gen["configurations"][c]["name"] for c in cids},
                               {c: seats[seats["configuration_id"] == c] for c in cids}, ev_rows)
        rebuilt = []
        for eid in sorted(states):
            if eid in moved:      # the event's stored configuration/date was stale and is now corrected: a new baseline, nothing deleted
                v = store.add_version(eid, states[eid], created_by=CREATED_BY, note="baseline rebuilt: event reference (configuration/date) corrected")
                rebuilt.append(eid)
                print(f"  {eid}: event reference corrected; new baseline version {v.version_no} (id {v.version_id})")
                continue
            rv = rebuild_if_stale(store, eid, states[eid], CREATED_BY)      # a changed seat map: new baseline, nothing deleted
            if rv:
                rebuilt.append(eid)
                print(f"  {eid}: seat map changed since the latest version; new baseline version {rv.version_no} (id {rv.version_id})")
                continue
            gone = store.delete_unchanged_drafts(eid, CREATED_BY)
            v = store.add_version(eid, states[eid], created_by=CREATED_BY, note="built from the source sheets")
            print(f"  {eid}: draft version {v.version_no} (id {v.version_id}); replaced {gone} earlier draft(s)")
        gaps = seat_reference_violations(store, sorted(states))
        print(f"seat references: {'every seat id of every version is in the map' if not gaps else gaps}")
        if gaps:
            raise SystemExit(f"seat id mismatch between Lakebase versions and the loaded seat map: {gaps}")
        print(f"stale versions rebuilt: {len(rebuilt)} of {len(states)} events {rebuilt}")
        listing = []
        for eid in sorted(states):
            listing += store.versions(eid)
        print("Lakebase manifest versions:")
        print(pd.DataFrame(listing).to_string(index=False))
        return listing
    finally:
        conn.close()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--user", default=None, help="Postgres role for Lakebase (default: the job's run-as user)")
    p.add_argument("--as-of-date", default="today", help="'today' or YYYY-MM-DD: events on or after this date are upcoming")
    p.add_argument("--no-lakebase", action="store_true")
    a = p.parse_args()
    as_of = date.today() if a.as_of_date in ("", "today") else date.fromisoformat(a.as_of_date)
    from pyspark.sql import SparkSession
    run(SparkSession.builder.getOrCreate(), a.catalog, a.schema, as_of, user=a.user or None, lakebase=not a.no_lakebase)


if __name__ == "__main__":
    main()
