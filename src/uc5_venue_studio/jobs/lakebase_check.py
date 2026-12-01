"""uc5_lakebase_check: get an OAuth token, connect to Lakebase, apply the UC5 migrations, print tables and row counts.

Inside a job the Databricks SDK signs in as the job's own identity, so the token is issued for that user (the Postgres
role in config/dev.yaml). No password is stored anywhere.
"""
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))

from uc5_venue_studio.db.migrate import run_lakebase  # noqa: E402


def main() -> None:
    res = run_lakebase(profile=None)
    print(f"applied now: {res['applied'] or 'nothing (up to date)'}")
    print(f"Tables ({len(res['tables'])}):")
    for t, n in res["tables"]:
        print(f"  - {t}: {n} rows")


if __name__ == "__main__":
    main()
