"""uc5_app_smoke: runs the service functions the app's pages call, end to end on Lakebase, as the user running the job. The nine steps are the same
ones the app's Diagnostics page runs as its own identity (uc5/app/services/steps.py, core/app_diag.py); results go to app_diagnostics too.
Then each page's service calls again (cached) for the timing table."""
import argparse
import os
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(SRC.parent / "uc5" / "app"))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--user", default="")
    a = p.parse_args()
    if a.user:
        os.environ["CME_LAKEBASE_USER"] = a.user
    from core import app_diag
    from services import lakebase, steps
    run_steps, ctx, run = steps.build("smoke")
    try:
        rec = lakebase.diag_recorder()
    except Exception as e:  # noqa: BLE001 - the table may not exist before uc5_setup / migrations ran
        print(f"results not recorded: {type(e).__name__}: {str(e)[:120]}")
        rec = None
    res = app_diag.run_steps(run_steps, who="smoke", run_id=run, record=rec)
    if "new" in ctx:
        print("PAGE TIMINGS (s): page | first load | cached")
        for name, first, again in steps.page_timings(ctx):
            print(f"  {name:10s} {first:6.2f} {again:8.4f}")
    rows = ctx["rows"]
    print(f"LLM USAGE this run: calls {len(rows)}, tokens_in {sum(r['tokens_in'] for r in rows)}, tokens_out {sum(r['tokens_out'] for r in rows)}, "
          f"est_dbu {sum(r['est_dbu'] or 0 for r in rows):.6f}, est_cost_usd {sum(r['est_cost'] or 0 for r in rows):.6f}")
    ok = sum(r["ok"] for r in res)
    print(f"SMOKE {ok}/{len(res)} steps passed")
    if ok != len(res):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
