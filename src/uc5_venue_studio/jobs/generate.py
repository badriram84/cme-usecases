"""uc5_generate: write synthetic UC5 files to the Volume, ingest the standard set into silver, load the truth tables.

Layout under --out (a Volume folder such as /Volumes/<catalog>/<schema>/raw/standard/): the standard files, and beside it
client_x/ (messy copy) and truth/. The small tables go through core.reader (so rejects are visible); the two big ones
(ticketer_export: one file per event, resale_snapshots) are loaded by Spark SQL straight from the files. Row counts in
silver must equal what was written. Run uc5_setup first (tables must exist, including sql/uc5/ddl/40_silver_flags.sql).
"""
import argparse
import sys
import time
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core import reader, templates  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402
from uc5_venue_studio.gen.model import load_gen_config  # noqa: E402
from uc5_venue_studio.gen.writer import SMALL_TABLES, STANDARD_ONLY, TEMPLATES, generate, ingest_table  # noqa: E402

SQL_DIR = SRC.parent / "sql" / "uc5" / "load"
TRUTH_ERR_DDL = "event_id STRING, check_code STRING, section STRING, `row` STRING, seat STRING, description STRING"
TRUTH_DECOY_DDL = "event_id STRING, decoy_type STRING, check_code STRING, section STRING, `row` STRING, seat STRING, description STRING"
TRUTH_GUARD_DDL = "event_id STRING, guardrail STRING, section STRING, price_level DOUBLE, description STRING"
TRUTH_PRICE_DDL = "event_id STRING, section STRING, planted STRING, magnitude_pct DOUBLE"
TRUTH_ORACLE_DDL = ("event_id STRING, section_id STRING, face_price DOUBLE, true_value_price DOUBLE, gap_pct DOUBLE, "
                    "gap_source STRING")
SILVER = {"events": "silver_events", "seats": "silver_seats", "deal_sheet": "silver_deal_sheet",
          "kill_sheet": "silver_kill_sheet", "holds": "silver_holds", "resale_snapshots": "silver_resale_snapshots",
          "ticketer_export": "silver_ticketer_export", "event_context": "silver_event_context"}


def run(spark, catalog: str, schema: str, out: str, scale: str, config=None, hard_mode: bool | None = None) -> dict:
    t0 = time.time()
    ds = generate(load_gen_config(config, small=scale == "small", hard_mode=hard_mode), out)
    print("generated:", ds.stats, f"in {time.time() - t0:.0f}s")
    for name in SMALL_TABLES + STANDARD_ONLY:
        clean, rejects = ingest_table(out, "standard", name)
        if len(rejects):
            print(rejects["reject_reason"].head(3).tolist())
            raise SystemExit(f"{name}: {len(rejects)} rejected rows")
        ddl = templates.spark_ddl(templates.load_template(TEMPLATES / f"{name}.yaml"))
        reader.to_spark_df(spark, clean, ddl).createOrReplaceTempView(f"stg_{name}")
    reader.to_spark_df(spark, ds.manifest_errors.astype(str).replace({"nan": None}), TRUTH_ERR_DDL) \
        .createOrReplaceTempView("stg_truth_manifest_errors")
    reader.to_spark_df(spark, ds.decoys.astype(str).replace({"nan": None}), TRUTH_DECOY_DDL) \
        .createOrReplaceTempView("stg_truth_decoys")
    reader.to_spark_df(spark, ds.guardrails.assign(section=ds.guardrails["section"].fillna("")), TRUTH_GUARD_DDL) \
        .createOrReplaceTempView("stg_truth_guardrail")
    reader.to_spark_df(spark, ds.pricing_truth, TRUTH_PRICE_DDL).createOrReplaceTempView("stg_truth_pricing")
    reader.to_spark_df(spark, ds.pricing_oracle, TRUTH_ORACLE_DDL).createOrReplaceTempView("stg_truth_oracle")
    values = {"catalog": catalog, "schema": schema, "source_dir": out.rstrip("/")}
    for f in ("20_load_silver.sql", "30_load_big.sql"):
        for stmt in load_statements(SQL_DIR / f, values):
            spark.sql(stmt)
    counts, bad = {}, []
    for table, silver in SILVER.items():
        counts[silver] = spark.sql(f"SELECT COUNT(*) AS n FROM {catalog}.{schema}.{silver}").collect()[0]["n"]
        print(f"{catalog}.{schema}.{silver}: {counts[silver]} rows (written {ds.stats['rows'][table]})")
        if counts[silver] != ds.stats["rows"][table]:
            bad.append(silver)
    for t in ("truth_manifest_errors", "truth_decoys", "truth_pricing_planted", "truth_pricing_oracle", "truth_guardrail_planted"):
        counts[t] = spark.sql(f"SELECT COUNT(*) AS n FROM {catalog}.{schema}.{t}").collect()[0]["n"]
        print(f"{catalog}.{schema}.{t}: {counts[t]} rows")
    if bad:
        raise SystemExit("silver row counts differ from the files written: " + ", ".join(bad))
    rep = spark.sql(load_statements(SQL_DIR / "40_sellthrough_report.sql", values)[0]).toPandas()
    print("sell-through of sellable seats at the event (sold / sold + unsold), by event type and by bowl:")
    print(rep.to_string(index=False))
    print(f"total {time.time() - t0:.0f}s; ticketer files {ds.stats['ticketer_bytes'] / 1e6:.0f} MB")
    return counts


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--volume", required=True)
    p.add_argument("--scale", choices=["full", "small"], default="full", help="data size (small = 10%% of the events)")
    p.add_argument("--hard-mode", choices=["true", "false", "config"], default="config",
                   help="decoys and messiness (config = the hard_mode flag in config/uc5/gen.yaml)")
    p.add_argument("--out", default=None, help="standard output folder (default: the Volume's standard/ folder)")
    a = p.parse_args()
    from pyspark.sql import SparkSession
    spark = SparkSession.builder.getOrCreate()
    out = a.out or f"/Volumes/{a.catalog}/{a.schema}/{a.volume}/standard/"
    run(spark, a.catalog, a.schema, out, a.scale, hard_mode=None if a.hard_mode == "config" else a.hard_mode == "true")


if __name__ == "__main__":
    main()
