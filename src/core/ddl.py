"""Run a folder of Databricks SQL DDL files (in name order) for one use case."""
import re
from pathlib import Path

from core.sqlrun import load_statements


def _is_add_constraint(stmt: str) -> bool:
    return re.match(r"ALTER\s+TABLE\s+\S+\s+ADD\s+CONSTRAINT\b", stmt, re.I) is not None


def _already_exists(err: Exception) -> bool:
    msg = str(err).lower()
    return "already_exists" in msg or "already exists" in msg


def run_ddl(spark, catalog: str, schema: str, ddl_dir) -> list[str]:
    """Run every .sql file in ddl_dir with ${catalog}/${schema} filled in; skip constraints that already
    exist. Returns the sorted table names in the schema."""
    values = {"catalog": catalog, "schema": schema}
    ddl_dir = Path(ddl_dir)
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
