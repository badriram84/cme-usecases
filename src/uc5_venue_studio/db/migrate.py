"""Apply the numbered Postgres migrations in db/migrations/ in order.

Connection settings come from the standard PG* environment variables (PGHOST, PGPORT, PGDATABASE,
PGUSER, PGPASSWORD, PGSSLMODE, ...), which libpq / psycopg read themselves. Applied versions are recorded in
schema_migrations (with a checksum, so an edited migration is caught). Each migration runs in one transaction.

    python -m uc5_venue_studio.db.migrate            # apply pending migrations
    python -m uc5_venue_studio.db.migrate --list     # show files only, no connection
"""
import argparse
import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
MIGRATIONS_DIR = HERE / "migrations"
_NAME = re.compile(r"^(\d{3})_([a-z0-9_]+)\.sql$")
TRACKING_TABLE = "schema_migrations"
TRACKING_DDL = (f"CREATE TABLE IF NOT EXISTS {TRACKING_TABLE} ("
                "version integer PRIMARY KEY, name text NOT NULL, checksum text NOT NULL, "
                "applied_at timestamptz NOT NULL DEFAULT now())")


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()

    @property
    def statements(self) -> list[str]:
        from core.sqlrun import split_statements
        return split_statements(self.sql)


def list_migrations(folder=MIGRATIONS_DIR) -> list[Migration]:
    """Migrations sorted by number. Names must be NNN_name.sql, numbered 1..N with no gaps or repeats."""
    found = []
    for p in sorted(Path(folder).glob("*.sql")):
        m = _NAME.match(p.name)
        if not m:
            raise ValueError(f"bad migration file name: {p.name} (expected NNN_name.sql)")
        found.append(Migration(int(m.group(1)), m.group(2), p, p.read_text(encoding="utf-8")))
    found.sort(key=lambda x: x.version)
    if [m.version for m in found] != list(range(1, len(found) + 1)):
        raise ValueError(f"migrations must be numbered 1..N without gaps: {[m.version for m in found]}")
    return found


def connect(**overrides):
    """Open a connection using PG* env vars (needs psycopg or psycopg2; imported only here)."""
    try:
        import psycopg
        return psycopg.connect(**overrides)
    except ImportError:
        pass
    try:
        import psycopg2
        return psycopg2.connect(**overrides)
    except ImportError as e:
        raise RuntimeError("install psycopg (pip install 'psycopg[binary]') to apply migrations") from e


def apply_migrations(conn, migrations=None, schema: str | None = None, log=print) -> list[int]:
    """Apply pending migrations in order. Returns the versions applied now.
    `schema` (optional) is created if missing and put first on the search_path."""
    migrations = list_migrations() if migrations is None else migrations
    cur = conn.cursor()
    if schema:
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
            raise ValueError(f"bad schema name: {schema}")
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        cur.execute(f"SET search_path TO {schema}")
    cur.execute(TRACKING_DDL)
    conn.commit()
    cur.execute(f"SELECT version, checksum FROM {TRACKING_TABLE}")
    done = {int(v): c for v, c in cur.fetchall()}
    applied = []
    for m in migrations:
        if m.version in done:
            if done[m.version] != m.checksum:
                raise RuntimeError(f"migration {m.version} ({m.name}) was changed after it was applied")
            continue
        try:
            for stmt in m.statements:
                cur.execute(stmt)
            cur.execute(f"INSERT INTO {TRACKING_TABLE} (version, name, checksum) VALUES (%s, %s, %s)",
                        (m.version, m.name, m.checksum))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        log(f"applied {m.version:03d}_{m.name}")
        applied.append(m.version)
    return applied


def main(argv=None) -> int:
    here_src = HERE.parents[1]
    if str(here_src) not in sys.path:
        sys.path.insert(0, str(here_src))
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--list", action="store_true", help="list migrations and exit (no connection)")
    p.add_argument("--schema", default=None, help="optional schema to create and use")
    a = p.parse_args(argv)
    migs = list_migrations()
    if a.list:
        for m in migs:
            print(f"{m.version:03d}  {m.name}  ({len(m.statements)} statements)")
        return 0
    conn = connect()
    try:
        done = apply_migrations(conn, migs, schema=a.schema)
    finally:
        conn.close()
    print(f"{len(done)} migration(s) applied" if done else "up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
