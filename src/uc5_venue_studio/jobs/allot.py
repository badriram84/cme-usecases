"""uc5_allot: the allotment board. For every event x section, using forecast p50 and p80 against the seats still unsold, one of
hold | rescale | release_holds | allot_partner. Reads gold_sellthrough_forecast and gold_price_section_signal (run uc5_forecast
and uc5_price first). Writes gold_allotment_recommendation. Proposals only. Plain SQL and Python; no LLM.
"""
import argparse
import sys
import time
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core import reader  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402
from uc5_venue_studio.allotment import engine  # noqa: E402
from uc5_venue_studio.forecast import comparables as cmp_mod  # noqa: E402
from uc5_venue_studio.jobs.price import read_inputs  # noqa: E402
from uc5_venue_studio.pricing.engine import load_pricing_config  # noqa: E402

ROOT = SRC.parent
WRITE_SQL = ROOT / "sql" / "uc5" / "pricing" / "30_write_allotment.sql"
BOARD_DDL = ("event_id STRING, section STRING, action STRING, qty BIGINT, floor_price DOUBLE, by_date DATE, "
             "expected_unsold_p50 BIGINT, expected_unsold_p80 BIGINT, rationale STRING, reason_codes STRING, max_price DOUBLE, "
             "seats_left BIGINT, days_out BIGINT")


def run(spark, catalog: str, schema: str) -> dict:
    t0 = time.time()
    fcfg, acfg = cmp_mod.load_forecast_config(), engine.load_allotment_config()
    d = fcfg["decision_days_out"]
    sec = read_inputs(spark, catalog, schema, d, load_pricing_config())
    sec = sec[sec["forecast_p50"].notna()]
    sig = spark.sql(f"SELECT event_id, section, direction FROM {catalog}.{schema}.gold_price_section_signal").toPandas()
    sec = sec.merge(sig, on=["event_id", "section"], how="left")
    board = engine.board(sec, acfg, d)
    print(board["action"].value_counts().to_string())
    spark_df = board.copy()
    spark_df["by_date"] = spark_df["by_date"].map(lambda x: None if x is None or x != x else x)
    reader.to_spark_df(spark, spark_df, BOARD_DDL).createOrReplaceTempView("stg_allotment")
    for stmt in load_statements(WRITE_SQL, {"catalog": catalog, "schema": schema}):
        spark.sql(stmt)
    print(f"gold_allotment_recommendation: {len(board)} rows ({len(sec)} sections, sold-out sections skipped); "
          f"done in {time.time() - t0:.0f}s")
    return {"rows": len(board)}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    a = p.parse_args()
    from pyspark.sql import SparkSession
    run(SparkSession.builder.getOrCreate(), a.catalog, a.schema)


if __name__ == "__main__":
    main()
