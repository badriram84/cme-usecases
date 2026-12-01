"""uc1_setup: run sql/uc1/ddl/*.sql (in name order) to create the UC1 Delta tables."""
import argparse
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core.sqlrun import load_statements  # noqa: E402

DDL_DIR = SRC.parent / "sql" / "uc1" / "ddl"


def run(spark, catalog: str, schema: str, ddl_dir: Path = DDL_DIR) -> list[str]:
    values = {"catalog": catalog, "schema": schema}
    files = sorted(ddl_dir.glob("*.sql"))
    if not files:
        raise FileNotFoundError(f"no .sql files in {ddl_dir}")
    for f in files:
        stmts = load_statements(f, values)
        print(f"{f.name}: {len(stmts)} statements")
        for s in stmts:
            spark.sql(s)
    rows = spark.sql(f"SHOW TABLES IN {catalog}.{schema}").collect()
    return sorted(r["tableName"] for r in rows)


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


if __name__ == "__main__":
    main()
