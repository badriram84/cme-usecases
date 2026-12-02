"""Run a folder of Databricks SQL DDL files (in name order) for one use case."""
import hashlib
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


LEDGER = "_ddl_applied"


def file_checksum(path) -> str:
    """sha256 of the file text with line endings normalised (so Windows and Linux copies agree)."""
    text = Path(path).read_bytes().replace(chr(13).encode() + chr(10).encode(), chr(10).encode())
    return hashlib.sha256(text).hexdigest()


def _full(catalog, schema, name):
    return f"{catalog}.{schema}.{name}"


def _tables(spark, catalog, schema) -> set[str]:
    return {r["tableName"].lower() for r in spark.sql(f"SHOW TABLES IN {catalog}.{schema}").collect()}


def _columns(spark, table) -> set[str]:
    return {r["col_name"].lower() for r in spark.sql(f"DESCRIBE TABLE {table}").collect()}


def _constraints(spark, table) -> set[str]:
    return {r["key"][len("delta.constraints."):].lower() for r in spark.sql(f"SHOW TBLPROPERTIES {table}").collect()
            if str(r["key"]).startswith("delta.constraints.")}


def effect_present(spark, stmt: str, catalog: str, schema: str, tables: set[str], later: frozenset = frozenset()):
    """Is the effect of one DDL statement already in the schema? True / False, or None when it cannot be checked
    (drops-if-exists, TBLPROPERTIES and ALTER COLUMN have nothing to check; other statements are unknown)."""
    if re.match(r"ALTER\s+TABLE\s+\S+\s+(DROP\s+CONSTRAINT\s+IF\s+EXISTS|SET\s+TBLPROPERTIES|ALTER\s+COLUMN)", stmt, re.I):
        return None  # nothing to check: drops-if-exists, properties, comments and defaults are safe to repeat
    m = re.match(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:\S+\.)?(\w+)\s*\(", stmt, re.I)
    if m:
        return m.group(1).lower() in tables
    m = re.match(r"ALTER\s+TABLE\s+(\S+)\s+ADD\s+CONSTRAINT\s+`?(\w+)`?", stmt, re.I)
    if m:
        key = (m.group(1).split(".")[-1].lower(), m.group(2).lower())
        if key in later:
            return key[0] in tables  # a later file replaces this constraint: only the table has to exist
        return key[0] in tables and key[1] in _constraints(spark, m.group(1))
    m = re.match(r"ALTER\s+TABLE\s+(\S+)\s+ADD\s+COLUMNS?\s*\(?\s*`?(\w+)`?", stmt, re.I)
    if m:
        return m.group(1).split(".")[-1].lower() in tables and m.group(2).lower() in _columns(spark, m.group(1))
    m = re.match(r"ALTER\s+TABLE\s+(\S+)\s+RENAME\s+COLUMN\s+`?\w+`?\s+TO\s+`?(\w+)`?", stmt, re.I)
    if m:
        return m.group(1).split(".")[-1].lower() in tables and m.group(2).lower() in _columns(spark, m.group(1))
    return False  # unknown kind of statement: run the file (it must be safe to re-run)


_ADD_CK = re.compile(r"ALTER\s+TABLE\s+(\S+)\s+ADD\s+CONSTRAINT\s+`?(\w+)`?", re.I)


def _constraint_keys(stmts) -> set:
    return {(m.group(1).split(".")[-1].lower(), m.group(2).lower()) for m in map(_ADD_CK.match, stmts) if m}


def _file_already_in_effect(spark, stmts, catalog, schema, later=frozenset()) -> bool:
    tables = _tables(spark, catalog, schema)
    checks = [effect_present(spark, s, catalog, schema, tables, later) for s in stmts]
    return all(c is not False for c in checks) and any(c is True for c in checks)


def _read_ledger(spark, catalog, schema) -> dict[str, str]:
    rows = spark.sql(f"SELECT file_name, checksum FROM {_full(catalog, schema, LEDGER)}").collect()
    return {r["file_name"]: r["checksum"] for r in rows}


def _record(spark, catalog, schema, name, checksum):
    spark.sql(f"INSERT INTO {_full(catalog, schema, LEDGER)} VALUES ('{name}', '{checksum}', current_timestamp())")


def run_ddl(spark, catalog: str, schema: str, ddl_dir) -> list[str]:
    """Run each .sql file in ddl_dir once, in name order, with ${catalog}/${schema} filled in.
    Applied files are recorded in <schema>._ddl_applied (file_name, checksum, applied_at) and skipped next time.
    A changed checksum on an applied file fails loudly. First run with the ledger: a file whose effect is already
    in the schema (tables, constraints, columns) is recorded as applied without being run.
    Returns the sorted table names in the schema (the ledger table included)."""
    values = {"catalog": catalog, "schema": schema}
    ddl_dir = Path(ddl_dir)
    files = sorted(ddl_dir.glob("*.sql"))
    if not files:
        raise FileNotFoundError(f"no .sql files in {ddl_dir}")
    spark.sql(f"CREATE TABLE IF NOT EXISTS {_full(catalog, schema, LEDGER)} "
              "(file_name STRING, checksum STRING, applied_at TIMESTAMP) "
              "COMMENT 'DDL files already applied by the setup job; one row per file.'")
    ledger = _read_ledger(spark, catalog, schema)
    parsed = {f.name: load_statements(f, values) for f in files}
    if not ledger:  # first run with the ledger: record the files whose effect is already in the schema
        for i, f in enumerate(files):
            later = frozenset().union(*[_constraint_keys(parsed[g.name]) for g in files[i + 1:]])
            if _file_already_in_effect(spark, parsed[f.name], catalog, schema, later):
                print(f"{f.name}: effect already present, recorded as applied (backfill)")
                digest = file_checksum(f)
                _record(spark, catalog, schema, f.name, digest)
                ledger[f.name] = digest
    for f in files:
        digest = file_checksum(f)
        if f.name in ledger:
            if ledger[f.name] != digest:
                raise RuntimeError(f"DDL file {f.name} changed after it was applied (ledger {ledger[f.name][:12]}, "
                                   f"file {digest[:12]}). Do not edit applied files: add a new numbered file.")
            print(f"{f.name}: already applied, skipped")
            continue
        stmts = parsed[f.name]
        print(f"{f.name}: {len(stmts)} statements")
        for s in stmts:
            try:
                spark.sql(s)
            except Exception as e:  # an older half-applied state: skip what already exists
                if _is_add_column(s) and _already_exists(e):
                    print("  skipped (column exists):", s.splitlines()[0][:100])
                    continue
                if _is_add_constraint(s) and _already_exists(e):
                    continue
                if _is_rename_column(s) and _rename_already_done(s, e):
                    print("  skipped (already renamed):", s.splitlines()[0][:100])
                    continue
                raise
        _record(spark, catalog, schema, f.name, digest)
    rows = spark.sql(f"SHOW TABLES IN {catalog}.{schema}").collect()
    return sorted(r["tableName"] for r in rows)
