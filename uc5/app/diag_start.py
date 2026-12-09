"""Startup hook: when CME_DIAG_ON_START=1 (app.yaml), run the Diagnostics steps once in the background as the app's own identity and write them to
app_diagnostics, so the app's identity can be checked after a deploy without opening a browser. Skipped when a run by this app (probes included) is under 6 hours old.
Started by the app command before streamlit; a failure here is printed and never stops the app."""
import os
import sys

from services import paths  # noqa: F401  (puts src/ and the app folder on sys.path)

HOURS = 6


def main() -> None:
    if os.environ.get("CME_DIAG_ON_START") != "1":
        return
    from core import app_diag
    from services import lakebase, probes, steps
    recent = lakebase._rows("SELECT count(*) FROM app_diagnostics WHERE who = 'app (startup)' AND step LIKE 'cannot:%%' AND ts > now() - make_interval(hours => %s)", (HOURS,))[0][0]
    if recent:
        print("diag_start: a startup run with the cannot-do probes is under 6 hours old; skipped", flush=True)
        return
    run_steps, ctx, run = steps.build("app (startup)")
    run_steps = run_steps + probes.steps()
    res = app_diag.run_steps(run_steps, who="app (startup)", run_id=run, record=lakebase.diag_recorder())
    print(f"diag_start: {sum(r['ok'] for r in res)}/{len(res)} steps passed (run {run})", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print(f"diag_start failed: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
