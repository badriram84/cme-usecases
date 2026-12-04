"""uc1_lakebase_setup: connect to Lakebase with an OAuth token (the job's identity), apply the UC1 migrations (schema uc1), print tables and row counts."""
import argparse
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core import lakebase  # noqa: E402

MIGRATIONS = SRC / "uc1_ad_revenue" / "db" / "migrations"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--user", default=None, help="Postgres role (default: the job's run-as user)")
    a = p.parse_args()
    lb = lakebase.lakebase_config(schema_key="uc1")
    conn = lakebase.connect_lakebase(lb, user=a.user or None)
    try:
        print("applied now:", lakebase.apply_migrations(conn, lakebase.list_migrations(MIGRATIONS), lb["schema"]) or "nothing (up to date)")
        cur = conn.cursor()
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s AND table_type = 'BASE TABLE' ORDER BY 1", (lb["schema"],))
        for (t,) in cur.fetchall():
            cur.execute(f"SELECT count(*) FROM {lb['schema']}.{t}")
            print(f"  {t}: {cur.fetchone()[0]} rows")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
