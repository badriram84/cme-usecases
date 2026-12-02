"""uc5_price: price bands. Seat value per section, adjusted by pace and resale-to-face, then a recommended face and all-in price
per price level inside the guardrails (config/uc5/guardrails.yaml). Writes gold_price_section_signal and
gold_price_recommendation. Proposals only: a person approves. Plain SQL and Python; no LLM.
"""
import argparse
import sys
import time
from pathlib import Path

import pandas as pd

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core import reader  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402
from uc5_venue_studio.configs import load_guardrails  # noqa: E402
from uc5_venue_studio.forecast import comparables as cmp_mod  # noqa: E402
from uc5_venue_studio.pricing import engine  # noqa: E402

ROOT = SRC.parent
INPUT_SQL = ROOT / "sql" / "uc5" / "pricing" / "10_section_inputs.sql"
WRITE_SQL = ROOT / "sql" / "uc5" / "pricing" / "20_write_price.sql"
LEVEL_DDL = ("event_id STRING, price_level BIGINT, current_face DOUBLE, recommended_face DOUBLE, change_pct DOUBLE, "
             "all_in_price DOUBLE, max_price DOUBLE, seats_at_price BIGINT, `floor` DOUBLE, `ceiling` DOUBLE, "
             "reason_codes STRING, days_out BIGINT")
SIGNAL_DDL = ("event_id STRING, section STRING, seat_value DOUBLE, pace_ratio DOUBLE, resale_ratio DOUBLE, score DOUBLE, "
              "direction STRING, change_pct DOUBLE, reason_codes STRING, raw_change_pct DOUBLE, current_face DOUBLE, recommended_face DOUBLE")


def read_inputs(spark, catalog, schema, days_out, pcfg) -> pd.DataFrame:
    w = pcfg["value_weights"]
    vals = {"catalog": catalog, "schema": schema, "days_out": days_out, "w_view": w["view"], "w_dist": w["distance"]}
    sec = spark.sql(load_statements(INPUT_SQL, vals)[0]).toPandas()
    engine.assert_no_lookahead(sec, days_out)      # nothing dated after the decision day
    return sec


def read_context(spark, catalog, schema) -> pd.DataFrame:
    """event_context (known before the event) from silver; never the truth tables."""
    return spark.sql(f"SELECT event_id, dow, CAST(month AS INT) AS month, CAST(team_form AS DOUBLE) AS team_form, competing, weather, "
                     f"artist_tier FROM {catalog}.{schema}.silver_event_context").toPandas()


def run(spark, catalog: str, schema: str, days_out: int | None = None) -> dict:
    t0 = time.time()
    fq = f"{catalog}.{schema}"
    fcfg, pcfg, guard = cmp_mod.load_forecast_config(), engine.load_pricing_config(), load_guardrails()
    d = int(days_out if days_out is not None else fcfg["decision_days_out"])
    sec = read_inputs(spark, catalog, schema, d, pcfg)
    pace = spark.sql(f"SELECT event_id, section, CAST(price_level AS INT) AS price_level, CAST(days_out AS INT) AS days_out, "
                     f"CAST(seats AS INT) AS seats, CAST(sold_to_date AS INT) AS sold_to_date, "
                     f"CAST(face_sum AS DOUBLE) AS face_sum FROM {fq}.gold_sales_pace").toPandas()
    events = spark.sql(f"SELECT event_id, category, event_date, on_sale_date FROM {fq}.silver_events").toPandas()
    comp = cmp_mod.Comparables(pace, events, fcfg)
    at_d = pace[pace["days_out"] == d]
    pace_lv = cmp_mod.pace_table(at_d, comp, d)
    sig = engine.section_signals(sec, pcfg, guard, fcfg["comparables"]["weekday_max"], days_out=d,
                                 context=read_context(spark, catalog, schema))
    levels = engine.level_recommendations(at_d, sig, pace_lv, pcfg, guard, fcfg["comparables"]["weekday_max"])
    levels["days_out"] = d
    print(f"signals {len(sig)} rows, levels {len(levels)} rows; "
          f"{(sig['direction'] == 'decrease').sum()} decreases, {(sig['direction'] == 'increase').sum()} increases "
          f"({time.time() - t0:.0f}s)")
    reader.to_spark_df(spark, levels, LEVEL_DDL).createOrReplaceTempView("stg_price_levels")
    reader.to_spark_df(spark, sig[["event_id", "section", "seat_value", "pace_ratio", "resale_ratio", "score", "direction",
                                   "change_pct", "reason_codes", "raw_change_pct", "current_face", "recommended_face"]], SIGNAL_DDL).createOrReplaceTempView("stg_price_signals")
    for stmt in load_statements(WRITE_SQL, {"catalog": catalog, "schema": schema, "days_out": d}):
        spark.sql(stmt)
    print(f"gold_price_recommendation: {len(levels)} rows; gold_price_section_signal: {len(sig)} rows; done in {time.time() - t0:.0f}s")
    return {"levels": len(levels), "signals": len(sig)}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--days-out", type=int, default=None, help="decision day, days before each event (default: forecast.yaml decision_days_out)")
    a = p.parse_args()
    from pyspark.sql import SparkSession
    run(SparkSession.builder.getOrCreate(), a.catalog, a.schema, a.days_out)


if __name__ == "__main__":
    main()
