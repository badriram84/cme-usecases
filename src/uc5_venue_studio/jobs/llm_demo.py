"""uc5_llm_demo: one live end-to-end run on one Lakebase event: 3 plain-English edits -> preview diffs -> apply -> new manifest versions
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
from uc5_venue_studio.jobs.llm_eval import explain_inputs  # noqa: E402
from uc5_venue_studio.llm.edits import propose_edits  # noqa: E402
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


def run(spark, catalog, schema, user, days_out, endpoints, today: date):
    fq = f"{catalog}.{schema}"
    cfg = llm.load_llm_config(endpoints=endpoints)
    log = llm.CallLog(cfg)
    lb = migrate.lakebase_config()
    deals = {r["event_id"]: int(r["deal_capacity"]) for r in spark.sql(f"SELECT event_id, deal_capacity FROM {fq}.silver_deal_sheet").collect()}
    conn = migrate.connect_lakebase(lb, profile=None, user=user or None)
    try:
        store = PgStore(conn, lb["schema"], deal_capacity=deals)
        ev = spark.sql(f"SELECT event_id FROM {fq}.silver_events ORDER BY event_date, event_id").toPandas()["event_id"].tolist()
        vs = [(e, store.versions(e)) for e in ev]
        for eid, vers in [(e, v) for e, v in vs if v]:
            base = vers[-1]
            try:
                st = store.get(base["version_id"]).state
                break
            except KeyError as ex:      # a version built from an older seat map: skip it, say so
                conn.rollback()
                print(f"skipping {eid}: version {base['version_id']} does not match the seat map ({ex})")
        else:
            raise SystemExit("no usable manifest version in Lakebase; run uc5_build_manifest first")
        print(f"event {eid} on {st.event_date}; starting from version {base['version_no']} (id {base['version_id']}); today {today}")
        (s1, r1), (s2, r2), (s3, r3) = free_rows(st, 3)
        friday = "Friday"
        reqs = [f"Kill section {s1} row {r1} seats 5 to 8, the camera goes there.",
                f"Hold section {s2} row {r2} seats 5-8 for the sponsor until {friday}.",
                f"Release all sponsor holds and move section {s3} row {r3} seats 5-8 to price level 2."]
        reqs.append("Hold section 105 row C seats 1-4 for the sponsor.")      # G40: no release date, so it must ask for one
        cur = base["version_id"]
        for k, text in enumerate(reqs, 1):
            p = propose_edits(store, cur, text, today=today, llm_cfg=cfg, log=log, request_id=f"demo{k}")
            print(f"\nREQUEST {k}: {text}\n  status={p.status} attempts={p.attempts} tiers={p.tiers} prompt~{p.tokens_in_prompt} tokens")
            print("  EDITS", json.dumps(p.edits))
            print("  PREVIEW", json.dumps(p.diff_summary), "| warnings", len(p.warnings), "|", p.question or p.reason or "")
            if p.status != "preview":
                continue
            done = propose_edits(store, cur, text, today=today, llm_cfg=cfg, log=log, confirm=True, created_by="llm_demo", request_id=f"demo{k}c")
            if done.status == "applied":
                print(f"  APPLIED -> version id {done.version.version_id} (no {done.version.version_no}), parent {done.version.parent_version_id}, status {done.version.status}")
                cur = done.version.version_id
        print("\nVersions in Lakebase for", eid)
        for v in store.versions(eid):
            print("  ", v)
        if cur != base["version_id"]:
            print("DIFF first -> last:", json.dumps(__import__("uc5_venue_studio.llm.edits", fromlist=["x"]).summarize_diff(store.diff(base["version_id"], cur))))
    finally:
        conn.close()
    for eid2, sec, card in explain_inputs(spark, fq, days_out, 50)[:3]:
        out = explain(card, cfg, log, request_id=f"{eid2}:{sec}")
        print(f"\nWHY {eid2} {sec} [{out['source']}]\nCARD {json.dumps(card)}\nTEXT {out['text']}")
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
