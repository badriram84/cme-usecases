"""uc1_setup: run sql/uc1/ddl/*.sql (in name order) to create the UC1 Delta tables."""
import argparse
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core.ddl import run_ddl  # noqa: E402

DDL_DIR = SRC.parent / "sql" / "uc1" / "ddl"


def run(spark, catalog: str, schema: str, ddl_dir: Path = DDL_DIR) -> list[str]:
    return run_ddl(spark, catalog, schema, ddl_dir)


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
    props = spark.sql(f"SHOW TBLPROPERTIES {a.catalog}.{a.schema}.gold_gap_findings").collect()
    for r in props:
        if r["key"].startswith("delta.constraints."):
            print("constraint", r["key"], "=", r["value"])


if __name__ == "__main__":
    main()
