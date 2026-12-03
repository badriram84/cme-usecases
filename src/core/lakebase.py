"""Lakebase (Postgres) access shared by the use cases: OAuth-token login (nothing secret is stored), numbered migrations with checksums, table report.
Login uses a short-lived token from the Databricks Postgres API as the password. Host, database and endpoint come from config/dev.yaml (`lakebase:`)."""
import hashlib
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

_NAME = re.compile(r"^(\d{3})_([a-z0-9_]+)\.sql$")
_IDENT = re.compile(r"[a-z_][a-z0-9_]*")
TRACKING_TABLE = "schema_migrations"
LOCK_KEY = 5_720_001
TRACKING_DDL = (f"CREATE TABLE IF NOT EXISTS {TRACKING_TABLE} (version integer PRIMARY KEY, name text NOT NULL, checksum text NOT NULL, "
                "applied_at timestamptz NOT NULL DEFAULT now())")


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()

    @property
    def statements(self) -> list[str]:
        from core.sqlrun import split_statements
        return split_statements(self.sql)


def list_migrations(folder) -> list[Migration]:
    """Numbered NNN_name.sql files, 1..N without gaps."""
    found = []
    for p in sorted(Path(folder).glob("*.sql")):
        m = _NAME.match(p.name)
        if not m:
            raise ValueError(f"bad migration file name: {p.name}")
        found.append(Migration(int(m.group(1)), m.group(2), p.read_text(encoding="utf-8")))
    if [m.version for m in found] != list(range(1, len(found) + 1)):
        raise ValueError(f"migrations must be numbered 1..N without gaps: {[m.version for m in found]}")
    return found


def lakebase_config(cfg: dict | None = None, schema_key: str | None = None) -> dict:
    """The `lakebase:` block; `schema_key` ('uc1') picks that use case's Postgres schema from `<uc>.lakebase_schema`."""
    if cfg is None:
        from core.config import load_config
        cfg = load_config()
    lb = dict(cfg["lakebase"])
    if schema_key:
        lb["schema"] = cfg[schema_key]["lakebase_schema"]
    return lb


def client(profile: str | None = None):
    from databricks.sdk import WorkspaceClient
    return WorkspaceClient(profile=profile) if profile else WorkspaceClient()


def get_token(lb: dict, workspace_client=None) -> str:
    cred = (workspace_client or client()).postgres.generate_database_credential(endpoint=lb["endpoint_path"])
    if not cred.token:
        raise RuntimeError("no token returned for " + lb["endpoint_path"])
    return cred.token


def connect(**params):
    import psycopg
    return psycopg.connect(**params)


def role_name(lb: dict, user: str | None = None, w=None) -> str:
    """Postgres role: explicit user, env PGUSER (set by an app's database resource), env CME_LAKEBASE_USER, else the signed-in identity."""
    u = user or os.environ.get("PGUSER") or os.environ.get("CME_LAKEBASE_USER") or lb.get("user")
    if u:
        return u
    w = w or client()
    return w.config.client_id or w.current_user.me().user_name


def connect_lakebase(lb: dict, user: str | None = None, profile: str | None = None, tries: int = 5, wait: float = 6.0, log=print):
    """A connection with an OAuth token as password. Retries: a compute that scaled to zero needs a moment."""
    w = client(profile)
    token = get_token(lb, w)
    params = {"host": os.environ.get("PGHOST") or lb["host"], "port": int(lb.get("port", 5432)), "dbname": lb["database"],
              "user": role_name(lb, user, w), "password": token, "sslmode": lb.get("sslmode", "require"), "connect_timeout": 30}
    last = None
    for i in range(1, tries + 1):
        try:
            c = connect(**params)
            c.cursor().execute(f"SET search_path TO {check_schema(lb['schema'])}")
            c.commit()
            return c
        except Exception as e:  # noqa: BLE001
            last = e
            log(f"connect attempt {i}/{tries} failed: {type(e).__name__}: {str(e).strip()[:160]}")
            if i < tries:
                time.sleep(wait)
    raise last


def check_schema(schema: str) -> str:
    if not _IDENT.fullmatch(schema):
        raise ValueError(f"bad schema name: {schema}")
    return schema


def apply_migrations(conn, migrations: list[Migration], schema: str, log=print) -> list[int]:
    """Apply pending migrations in order (one transaction each, advisory lock). An edited applied migration fails."""
    cur = conn.cursor()
    cur.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
    try:
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {check_schema(schema)}")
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
                cur.execute(f"INSERT INTO {TRACKING_TABLE} (version, name, checksum) VALUES (%s, %s, %s)", (m.version, m.name, m.checksum))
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
        except Exception:  # noqa: BLE001
            pass
