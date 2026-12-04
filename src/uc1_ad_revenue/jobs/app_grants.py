"""uc1_app_grants: give the Revenue Review app's service principal exactly the access it needs, and print every statement.
Unity Catalog grants (sql/uc1/app/10_uc_grants.sql) run on serverless; Lakebase grants (20_lakebase_grants.sql) run as the job's own Postgres login.
Endpoint CAN_QUERY and warehouse CAN_USE come from the app's bound resources (uc1/resources/uc1_app.yml)."""
import argparse
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from core import lakebase  # noqa: E402
from core.sqlrun import load_statements  # noqa: E402

SQL = SRC.parent / "sql" / "uc1" / "app"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--app-name", required=True)
    p.add_argument("--user", default="")
    a = p.parse_args()
    from databricks.sdk import WorkspaceClient
    sp = WorkspaceClient().apps.get(a.app_name).service_principal_client_id
    if not sp:
        raise RuntimeError(f"app {a.app_name} has no service principal yet (deploy it first)")
    print(f"app {a.app_name}: service principal application id {sp}")
    from pyspark.sql import SparkSession
    spark = SparkSession.builder.getOrCreate()
    for s in load_statements(SQL / "10_uc_grants.sql", {"catalog": a.catalog, "schema": a.schema, "principal": f"`{sp}`"}):
        spark.sql(s)
        print("UC   ", s)
    lb = lakebase.lakebase_config(schema_key="uc1")
    conn = lakebase.connect_lakebase(lb, user=a.user or None)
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
