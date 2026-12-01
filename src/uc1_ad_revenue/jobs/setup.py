"""uc1_setup: run sql/uc1/ddl/*.sql (in name order) to create the UC1 Delta tables."""
import argparse
import re
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core.sqlrun import load_statements  # noqa: E402

DDL_DIR = SRC.parent / "sql" / "uc1" / "ddl"


def _is_add_constraint(stmt: str) -> bool:
    return re.match(r"ALTER\s+TABLE\s+\S+\s+ADD\s+CONSTRAINT\b", stmt, re.I) is not None


def _already_exists(err: Exception) -> bool:
    msg = str(err).lower()
    return "already_exists" in msg or "already exists" in msg


def run(spark, catalog: str, schema: str, ddl_dir: Path = DDL_DIR) -> list[str]:
    values = {"catalog": catalog, "schema": schema}
    files = sorted(ddl_dir.glob("*.sql"))
    if not files:
        raise FileNotFoundError(f"no .sql files in {ddl_dir}")
    for f in files:
        stmts = load_statements(f, values)
        print(f"{f.name}: {len(stmts)} statements")
        for s in stmts:
            try:
                spark.sql(s)
            except Exception as e:  # constraints are re-run on every setup; skip existing ones
                if _is_add_constraint(s) and _already_exists(e):
                    continue
                raise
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
    props = spark.sql(f"SHOW TBLPROPERTIES {a.catalog}.{a.schema}.gold_gap_findings").collect()
    for r in props:
        if r["key"].startswith("delta.constraints."):
            print("constraint", r["key"], "=", r["value"])


if __name__ == "__main__":
    main()
