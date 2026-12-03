"""uc5_llm_demo: one live end-to-end run on every Lakebase event: 3 plain-English edits -> preview diffs -> apply -> new manifest versions
(each edit builds on the version the last one saved), then "why this price" for 3 sections. Real endpoints, real Lakebase."""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core import llm  # noqa: E402
from uc5_venue_studio.db import migrate  # noqa: E402
from uc5_venue_studio.llm.card_inputs import explain_inputs  # noqa: E402
from uc5_venue_studio.llm.edits import propose_edits, summarize_diff  # noqa: E402
from uc5_venue_studio.manifest.integrity import seat_reference_violations  # noqa: E402
from uc5_venue_studio.llm.explain import explain  # noqa: E402
from uc5_venue_studio.manifest.store import PgStore  # noqa: E402

ROOT = SRC.parent


def free_rows(st, n: int, a: int = 5, b: int = 8):
    m, out = st.seatmap, []
    for sec in sorted(m.sections):
        if len(out) == n:
            break
        for row in "BCDGHKMNOP":
            if (sec, row, b) in m.by_seat and all(st.status[m.by_seat[(sec, row, k)]] == "sellable" for k in range(a, b + 1)):
                out.append((sec, row))
                break
    return out


def demo_event(store, eid, base, today, cfg, log, cards, days_out):
    """One event: 3 plain-English edits (each builds on the version the last one saved), G40, then "why this price" for up to 3 sections."""
    st = store.get(base["version_id"]).state
    print(f"\n===== {eid} on {st.event_date}; starting from version {base['version_no']} (id {base['version_id']}); today {today}")
    (s1, r1), (s2, r2), (s3, r3) = free_rows(st, 3)
    reqs = [f"Kill section {s1} row {r1} seats 5 to 8, the camera goes there.",
            f"Hold section {s2} row {r2} seats 5-8 for the sponsor until Friday.",
            f"Release all sponsor holds and move section {s3} row {r3} seats 5-8 to price level 2.",
            "Hold section 105 row C seats 1-4 for the sponsor."]      # G40: no release date, so it must ask for one
    if eid == "EVT-2002":      # blocked-edit example (also in the app): it must hit the deal capacity check M8
        reqs.append("Release all sponsor holds and move section 103 row B seats 5-8 to price level 2.")
    cur = base["version_id"]
    for k, text in enumerate(reqs, 1):
        p = propose_edits(store, cur, text, today=today, llm_cfg=cfg, log=log, request_id=f"{eid}:demo{k}")
        print(f"\nREQUEST {k}: {text}\n  status={p.status} attempts={p.attempts} tiers={p.tiers} prompt~{p.tokens_in_prompt} tokens")
        print("  EDITS", json.dumps(p.edits))
        print("  PREVIEW", json.dumps(p.diff_summary), "| warnings", len(p.warnings), "|", p.question or p.reason or "")
        if p.status != "preview":
            continue
        done = propose_edits(store, cur, text, today=today, llm_cfg=cfg, log=log, confirm=True, created_by="llm_demo", request_id=f"{eid}:demo{k}c")
        if done.status == "applied":
            print(f"  APPLIED -> version id {done.version.version_id} (no {done.version.version_no}), parent {done.version.parent_version_id}, status {done.version.status}")
            cur = done.version.version_id
    print("Versions in Lakebase for", eid, [(v["version_no"], v["status"], v["created_by"]) for v in store.versions(eid)])
    if cur != base["version_id"]:
        print("DIFF first -> last:", json.dumps(summarize_diff(store.diff(base["version_id"], cur))))
    for e2, sec, card in [c for c in cards if c[0] == eid][:3]:
        out = explain(card, cfg, log, request_id=f"{eid}:{sec}")
        print(f"\nWHY {eid} {sec} [{out['source']}{'' if not out['reason'] else ': ' + out['reason']}] days_out {days_out}\nMODEL {out.get('template')}\nSHOWN {out['text']}")


def run(spark, catalog, schema, user, days_out, endpoints, today: date):
    fq = f"{catalog}.{schema}"
    cfg = llm.load_llm_config(endpoints=endpoints)
    log = llm.CallLog(cfg)
    lb = migrate.lakebase_config()
    deals = {r["event_id"]: int(r["deal_capacity"]) for r in spark.sql(f"SELECT event_id, deal_capacity FROM {fq}.silver_deal_sheet").collect()}
    cards = explain_inputs(spark, fq, days_out, 100000)      # every section with a recommendation, most money at stake first
    conn = migrate.connect_lakebase(lb, profile=None, user=user or None)
    done = []
    try:
        store = PgStore(conn, lb["schema"], deal_capacity=deals)
        events = [e for e in spark.sql(f"SELECT event_id FROM {fq}.silver_events ORDER BY event_date, event_id").toPandas()["event_id"].tolist() if store.versions(e)]
        gaps = seat_reference_violations(store, events)
        print(f"events with Lakebase versions: {events}; seat reference violations: {gaps}")
        for eid in events:
            try:
                demo_event(store, eid, store.versions(eid)[-1], today, cfg, log, cards, days_out)
                done.append(eid)
            except Exception as ex:      # one event's problem must not hide the others
                conn.rollback()
                print(f"EVENT {eid} FAILED: {type(ex).__name__}: {ex}")
    finally:
        conn.close()
    print(f"\nDEMO events completed: {done} of {events}")
    log.flush(spark, ROOT / "sql" / "uc5" / "llm" / "10_write_llm_calls.sql", {"catalog": catalog, "schema": schema})


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--user", default="")
    p.add_argument("--days-out", type=int, default=14)
    p.add_argument("--today", default="2026-12-03")
    p.add_argument("--llm-small", default=None)
    p.add_argument("--llm-mid", default=None)
    a = p.parse_args()
    from pyspark.sql import SparkSession
    run(SparkSession.builder.getOrCreate(), a.catalog, a.schema, a.user, a.days_out, {"small": a.llm_small, "mid": a.llm_mid}, date.fromisoformat(a.today))


if __name__ == "__main__":
    main()
