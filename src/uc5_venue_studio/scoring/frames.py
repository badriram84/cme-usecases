"""Spark readers for the simulator's inputs (scorer side)."""
from pathlib import Path

import pandas as pd
import yaml

from core.sqlrun import load_statements

ROOT = Path(__file__).resolve().parents[3]
INPUT_SQL = ROOT / "sql" / "uc5" / "pricing" / "10_section_inputs.sql"
GEN = ROOT / "config" / "uc5" / "gen.yaml"


def elasticity() -> float:
    return float(yaml.safe_load(GEN.read_text(encoding="utf-8"))["demand"]["elasticity"])


def section_inputs(spark, catalog: str, schema: str, d: int) -> pd.DataFrame:
    from uc5_venue_studio.pricing import engine
    w = engine.load_pricing_config()["value_weights"]
    vals = {"catalog": catalog, "schema": schema, "days_out": d, "w_view": w["view"], "w_dist": w["distance"]}
    return spark.sql(load_statements(INPUT_SQL, vals)[0]).toPandas()


def simulator_frame(spark, catalog: str, schema: str, d: int, sec: pd.DataFrame, engine_price: pd.DataFrame,
                    oracle: pd.DataFrame) -> pd.DataFrame:
    """sec: section inputs at day d. engine_price: event_id, section, engine_price. oracle: event_id, section_id, true_value_price."""
    final = spark.sql(f"SELECT event_id, section, CAST(SUM(sold_to_date) AS INT) AS final_sold FROM {catalog}.{schema}.gold_sales_pace "
                      f"WHERE days_out = 0 GROUP BY event_id, section").toPandas()
    f = (sec[["event_id", "section", "seats", "sold", "avg_face", "markup_cap_pct", "deal_min_price", "deal_max_price"]]
         .merge(final, on=["event_id", "section"], how="left").merge(engine_price, on=["event_id", "section"], how="left")
         .merge(oracle.rename(columns={"section_id": "section"})[["event_id", "section", "true_value_price"]], on=["event_id", "section"], how="left"))
    f["final_sold"] = f["final_sold"].fillna(f["sold"])
    f["engine_price"] = f["engine_price"].fillna(f["avg_face"])
    f["true_value_price"] = f["true_value_price"].fillna(f["avg_face"])
    return f[f["avg_face"].notna() & (f["seats"] > 0)].reset_index(drop=True)


def stakes(spark, fq: str, d: int) -> pd.DataFrame:
    """Per event x section at day d: average face and unsold seats (for $ at stake)."""
    c = spark.sql(f"SELECT event_id, section, CAST(seats AS INT) AS seats, CAST(sold_to_date AS INT) AS sold, CAST(face_sum AS DOUBLE) AS face_sum "
                  f"FROM {fq}.gold_sales_pace WHERE days_out = {d}").toPandas()
    g = c.groupby(["event_id", "section"], as_index=False).agg(seats=("seats", "sum"), sold=("sold", "sum"), face=("face_sum", "sum"))
    return g.assign(avg_face=g["face"] / g["seats"].clip(lower=1), unsold=g["seats"] - g["sold"])
