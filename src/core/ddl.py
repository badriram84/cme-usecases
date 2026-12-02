"""Run a folder of Databricks SQL DDL files (in name order) for one use case."""
import re
from pathlib import Path

from core.sqlrun import load_statements


def _is_add_constraint(stmt: str) -> bool:
    return re.match(r"ALTER\s+TABLE\s+\S+\s+ADD\s+CONSTRAINT\b", stmt, re.I) is not None


def _is_add_column(stmt: str) -> bool:
    return re.match(r"ALTER\s+TABLE\s+\S+\s+ADD\s+COLUMNS?\b", stmt, re.I) is not None


def _already_exists(err: Exception) -> bool:
    msg = str(err).lower()
    return "already_exists" in msg or "already exists" in msg


def _is_rename_column(stmt: str) -> bool:
    return re.match(r"ALTER\s+TABLE\s+\S+\s+RENAME\s+COLUMN\b", stmt, re.I) is not None


def _rename_already_done(stmt: str, err: Exception) -> bool:
    """A re-run of RENAME COLUMN old TO new fails because `old` is gone: that means it was done."""
    old = re.search(r"RENAME\s+COLUMN\s+`?(\w+)`?\s+TO", stmt, re.I).group(1).lower()
    msg = str(err).lower()
    gone = any(k in msg for k in ("cannot be resolved", "unresolved_column", "not found", "does not exist",
                                  "cannot find"))
    return gone and old in msg


def run_ddl(spark, catalog: str, schema: str, ddl_dir) -> list[str]:
    """Run every .sql file in ddl_dir with ${catalog}/${schema} filled in; skip constraints and columns that already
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
                if _is_add_column(s) and _already_exists(e):
                    print("  skipped (column exists):", s.splitlines()[0][:100])
                    continue
                if _is_add_constraint(s) and _already_exists(e):
                    continue
                if _is_rename_column(s) and _rename_already_done(s, e):
                    print("  skipped (already renamed):", s.splitlines()[0][:100])
                    continue
                raise
    rows = spark.sql(f"SHOW TABLES IN {catalog}.{schema}").collect()
    return sorted(r["tableName"] for r in rows)
