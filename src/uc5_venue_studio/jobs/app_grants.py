"""uc5_app_grants: give the Manifest Studio app's service principal exactly the access it needs, and print every statement.
Unity Catalog grants run on the warehouse-less serverless job (SQL file sql/uc5/app/10_uc_grants.sql); Lakebase grants run as the job's own
Postgres login (sql/uc5/app/20_lakebase_grants.sql). Serving endpoints (CAN_QUERY) and the SQL warehouse (CAN_USE) are granted by the
app's bound resources in uc5/resources/uc5_app.yml, not here."""
import argparse
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core.sqlrun import load_statements  # noqa: E402
from uc5_venue_studio.db import migrate  # noqa: E402

ROOT = SRC.parent
SQL = ROOT / "sql" / "uc5" / "app"


def principal_of(app_name: str) -> str:
    from databricks.sdk import WorkspaceClient
    a = WorkspaceClient().apps.get(app_name)
    if not a.service_principal_client_id:
        raise RuntimeError(f"app {app_name} has no service principal yet (deploy it first)")
    return a.service_principal_client_id


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--app-name", required=True)
    p.add_argument("--user", default="")
    a = p.parse_args()
    sp = principal_of(a.app_name)
    print(f"app {a.app_name}: service principal application id {sp}")
    from pyspark.sql import SparkSession
    spark = SparkSession.builder.getOrCreate()
    for s in load_statements(SQL / "10_uc_grants.sql", {"catalog": a.catalog, "schema": a.schema, "principal": f"`{sp}`"}):
        spark.sql(s)
        print("UC   ", s)
    lb = migrate.lakebase_config()
    conn = migrate.connect_lakebase(lb, profile=None, user=a.user or None)
    try:
        cur = conn.cursor()
        for s in load_statements(SQL / "20_lakebase_grants.sql", {"schema": lb["schema"], "role": f'"{sp}"'}):
            cur.execute(s)
            print("PG   ", s)
        conn.commit()
    finally:
        conn.close()
    print("granted; nothing else")


if __name__ == "__main__":
    main()
