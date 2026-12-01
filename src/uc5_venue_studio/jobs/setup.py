"""uc5_setup: run sql/uc5/ddl/*.sql (in name order) to create the UC5 Delta tables, then load jurisdictions."""
import argparse
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core.ddl import run_ddl  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402
from uc5_venue_studio.configs import JURISDICTION_KEYS, load_jurisdictions  # noqa: E402

DDL_DIR = SRC.parent / "sql" / "uc5" / "ddl"
LOAD_SQL = SRC.parent / "sql" / "uc5" / "load" / "10_load_jurisdictions.sql"
JURISDICTION_SCHEMA = ("state STRING, resale_markup_cap_pct DOUBLE, fee_cap_pct DOUBLE, "
                       "all_in_required BOOLEAN, notes STRING")


def load_jurisdiction_table(spark, catalog: str, schema: str, rows: list[dict]) -> int:
    data = [tuple(None if r[k] is None else (float(r[k]) if k.endswith("_pct") else r[k])
                  for k in JURISDICTION_KEYS) for r in rows]
    spark.createDataFrame(data, schema=JURISDICTION_SCHEMA).createOrReplaceTempView("stg_jurisdictions")
    for stmt in load_statements(LOAD_SQL, {"catalog": catalog, "schema": schema}):
        spark.sql(stmt)
    return len(rows)


def run(spark, catalog: str, schema: str, ddl_dir: Path = DDL_DIR) -> list[str]:
    tables = run_ddl(spark, catalog, schema, ddl_dir)
    n = load_jurisdiction_table(spark, catalog, schema, load_jurisdictions())
    print(f"loaded {n} rows into gold_jurisdiction_rule")
    return tables


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    a = p.parse_args()
    from pyspark.sql import SparkSession
    spark = SparkSession.builder.getOrCreate()
    tables = run(spark, a.catalog, a.schema)
    print(f"Tables in {a.catalog}.{a.schema} ({len(tables)}):")
    for t in tables:
        print("  -", t)
    n = spark.sql(f"SELECT COUNT(*) AS n FROM {a.catalog}.{a.schema}.gold_jurisdiction_rule").collect()[0]["n"]
    print(f"gold_jurisdiction_rule rows: {n}")


if __name__ == "__main__":
    main()
