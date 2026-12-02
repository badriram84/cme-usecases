"""Apply the numbered Postgres migrations in db/migrations/ to Lakebase, in order and idempotently.

Login uses a short-lived OAuth token (Databricks Postgres API `generate_database_credential`, the same thing as
`databricks postgres generate-database-credential`) as the Postgres password. No password is ever stored; host, database,
user and schema come from config/dev.yaml (`lakebase:`).

Applied versions are recorded in schema_migrations (with a checksum, so an edited migration is caught). Each migration
runs in one transaction; an advisory lock stops two runs from applying at once.

    python -m uc5_venue_studio.db.migrate                  # Lakebase, profile from config/dev.yaml (cme-free)
    python -m uc5_venue_studio.db.migrate --list           # show files only, no connection
    python -m uc5_venue_studio.db.migrate --env            # plain Postgres from PG* env vars instead (no token)
"""
import argparse
import os
import hashlib
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

MIGRATIONS_DIR = HERE / "migrations"
_NAME = re.compile(r"^(\d{3})_([a-z0-9_]+)\.sql$")
_IDENT = re.compile(r"[a-z_][a-z0-9_]*")
TRACKING_TABLE = "schema_migrations"
LOCK_KEY = 5_720_001  # arbitrary, only needs to be the same for every run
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


# --------------------------------------------------------------------------- connecting
def lakebase_config(cfg: dict | None = None) -> dict:
    """The `lakebase:` block of config/dev.yaml."""
    if cfg is None:
        from core.config import load_config
        cfg = load_config()
    return cfg["lakebase"]


def _client(profile: str | None = None):
    from databricks.sdk import WorkspaceClient
    return WorkspaceClient(profile=profile) if profile else WorkspaceClient()


def resolve_user(lb: dict | None = None, user: str | None = None, profile: str | None = None,
                 workspace_client=None) -> str:
    """Postgres role to log in as. Order: explicit `user`, env CME_LAKEBASE_USER, `lakebase.user` in the config (if
    someone set one), else the current Databricks user (the person running it, or the job's run-as identity)."""
    user = user or os.environ.get("CME_LAKEBASE_USER") or (lb or {}).get("user")
    if user:
        return user
    w = workspace_client or _client(profile)
    return w.current_user.me().user_name


def get_token(lb: dict | None = None, profile: str | None = None, workspace_client=None) -> str:
    """Short-lived OAuth token for the Lakebase endpoint, issued for whoever the Databricks client is signed in as.
    `profile` is a ~/.databrickscfg profile (None inside a Databricks job: it uses the job's own identity)."""
    lb = lb or lakebase_config()
    workspace_client = workspace_client or _client(profile)
    cred = workspace_client.postgres.generate_database_credential(endpoint=lb["endpoint_path"])
    if not cred.token:
        raise RuntimeError("no token returned for " + lb["endpoint_path"])
    return cred.token


def connection_params(lb: dict, token: str) -> dict:
    return {"host": lb["host"], "port": int(lb.get("port", 5432)), "dbname": lb["database"], "user": lb["user"],
            "password": token, "sslmode": lb.get("sslmode", "require"), "connect_timeout": 30}


def connect(**params):
    """Open a connection with psycopg (v3) or psycopg2; imported only here."""
    try:
        import psycopg
        return psycopg.connect(**params)
    except ImportError:
        pass
    try:
        import psycopg2
        return psycopg2.connect(**params)
    except ImportError as e:
        raise RuntimeError("install psycopg (pip install 'psycopg[binary]') to connect") from e


def connect_lakebase(lb: dict | None = None, profile: str | None = None, token: str | None = None,
                     tries: int = 5, wait: float = 6.0, log=print, user: str | None = None):
    """Connect to Lakebase with an OAuth token. Retries a few times: a compute that scaled to zero needs a moment."""
    lb = lb or lakebase_config()
    w = None
    if not token or not (user or os.environ.get("CME_LAKEBASE_USER") or lb.get("user")):
        w = _client(profile)
    token = token or get_token(lb, profile, workspace_client=w)
    lb = {**lb, "user": resolve_user(lb, user, profile, workspace_client=w)}
    params = connection_params(lb, token)
    last = None
    for i in range(1, tries + 1):
        try:
            return connect(**params)
        except RuntimeError:
            raise
        except Exception as e:  # noqa: BLE001 - driver-specific operational errors
            last = e
            log(f"connect attempt {i}/{tries} failed: {type(e).__name__}: {str(e).strip()[:200]}")
            if i < tries:
                time.sleep(wait)
    raise last


def connect_env():
    """Plain Postgres from the standard PG* env vars (PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD, ...)."""
    return connect()


# --------------------------------------------------------------------------- applying
def _check_schema(schema: str) -> str:
    if not _IDENT.fullmatch(schema):
        raise ValueError(f"bad schema name: {schema}")
    return schema


def apply_migrations(conn, migrations=None, schema: str | None = None, log=print) -> list[int]:
    """Apply pending migrations in order. Returns the versions applied now (empty = up to date).
    `schema` is created if missing and put first on the search_path (tables and schema_migrations live there)."""
    migrations = list_migrations() if migrations is None else migrations
    cur = conn.cursor()
    cur.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
    try:
        if schema:
            _check_schema(schema)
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
    finally:
        try:
            cur.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
            conn.commit()
        except Exception:  # noqa: BLE001 - connection may already be broken; the lock dies with the session
            pass


def table_report(conn, schema: str) -> list[tuple[str, int]]:
    """[(table, row_count)] for the base tables in `schema`, sorted by name."""
    _check_schema(schema)
    cur = conn.cursor()
    cur.execute("SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = %s AND table_type = 'BASE TABLE' ORDER BY table_name", (schema,))
    names = [r[0] for r in cur.fetchall()]
    out = []
    for n in names:
        if not _IDENT.fullmatch(n):
            continue
        cur.execute(f"SELECT count(*) FROM {schema}.{n}")
        out.append((n, int(cur.fetchone()[0])))
    conn.commit()
    return out


def run_lakebase(profile: str | None = None, cfg: dict | None = None, log=print, user: str | None = None) -> dict:
    """Token -> connect -> migrate -> report. Returns {applied, tables, server, user}."""
    lb = lakebase_config(cfg)
    log(f"Lakebase {lb['host']} db={lb['database']} schema={lb['schema']} (OAuth token login)")
    conn = connect_lakebase(lb, profile=profile, log=log, user=user)
    try:
        cur = conn.cursor()
        cur.execute("SELECT version(), current_user")
        server, user = cur.fetchone()
        conn.commit()
        log(f"connected as {user}: {server.split(',')[0]}")
        applied = apply_migrations(conn, schema=lb["schema"], log=log)
        tables = table_report(conn, lb["schema"])
    finally:
        conn.close()
    return {"applied": applied, "tables": tables, "server": server, "user": user}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--list", action="store_true", help="list migrations and exit (no connection)")
    p.add_argument("--env", action="store_true", help="use PG* env vars (no token) instead of Lakebase")
    p.add_argument("--schema", default=None, help="schema to use (default: lakebase.schema in config/dev.yaml)")
    p.add_argument("--user", default=None, help="Postgres role (default: env CME_LAKEBASE_USER, else the current Databricks user)")
    p.add_argument("--profile", default=None, help="Databricks CLI profile (default: workspace.profile in config/dev.yaml)")
    a = p.parse_args(argv)
    migs = list_migrations()
    if a.list:
        for m in migs:
            print(f"{m.version:03d}  {m.name}  ({len(m.statements)} statements)")
        return 0
    from core.config import load_config
    cfg = load_config()
    if a.schema:
        cfg = {**cfg, "lakebase": {**cfg["lakebase"], "schema": a.schema}}
    if a.env:
        conn = connect_env()
        try:
            done = apply_migrations(conn, migs, schema=cfg["lakebase"]["schema"])
        finally:
            conn.close()
        print(f"{len(done)} migration(s) applied" if done else "up to date")
        return 0
    res = run_lakebase(profile=a.profile or cfg.get("workspace", {}).get("profile"), cfg=cfg, user=a.user)
    print(f"{len(res['applied'])} migration(s) applied" if res["applied"] else "up to date")
    for t, n in res["tables"]:
        print(f"  {t}: {n} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
