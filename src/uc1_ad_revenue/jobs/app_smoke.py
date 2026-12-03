"""uc1_app_smoke: runs the same steps as the app's Diagnostics page (uc1/app/services/steps.py) as the signed-in user, end to end on Lakebase and
the warehouse, then times each page's service calls (first load, cached). Results go to app_diagnostics too."""
import argparse
import os
import sys
from pathlib import Path

_here = Path(globals().get("__file__", sys.argv[0])).resolve()
SRC = _here.parents[2]
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(SRC.parent / "uc1" / "app"))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--user", default="")
    a = p.parse_args()
    if a.user:
        os.environ["CME_LAKEBASE_USER"] = a.user
    from core import app_diag
    from services import lakebase, steps
    print("COLD START (s): " + ", ".join(f"{n} {t:.2f}" for n, t in steps.cold_start()))
    run_steps, ctx, run = steps.build(a.user or "job-user")
    res = app_diag.run_steps(run_steps, who="smoke-user", run_id=run, record=lakebase.diag_recorder())
    if "top" in ctx:
        print("PAGE TIMINGS (s): page | first load | cached")
        for name, first, again in steps.page_timings(ctx):
            print(f"  {name:15s} {first:6.2f} {again:8.4f}")
    u = ctx.get("usage") or {}
    print(f"LLM USAGE this run: calls {u.get('n', 0)}, tokens_in {u.get('tokens_in', 0)}, tokens_out {u.get('tokens_out', 0)}, est_dbu {u.get('est_dbu', 0):.6f}, est_cost_usd {u.get('est_cost', 0):.6f}")
    bad = [r for r in res if not r["ok"]]
    print(f"SMOKE {len(res) - len(bad)}/{len(res)} steps passed")
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
