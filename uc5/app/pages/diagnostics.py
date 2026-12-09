import streamlit as st

import ui
from core import app_diag
from services import lakebase, probes, steps

st.title("Diagnostics")
st.write("Runs the nine smoke steps as this app's own identity (its service principal), then probes what that identity must not be able to do (each probe is safe and must come back 'blocked, as intended'). Results are written to app_diagnostics. It uses a few LLM tokens.")
if st.button("Run diagnostics", type="primary") or st.query_params.get("run") == "1" and not st.session_state.get("diag_ran"):
    st.session_state["diag_ran"] = True
    run_steps, ctx, run = steps.build("app")
    run_steps = run_steps + probes.steps()
    with st.spinner("Running the smoke steps and the cannot-do probes..."):
        res = app_diag.run_steps(run_steps, who="app", run_id=run, record=lakebase.diag_recorder(), log=lambda *_: None)
    timings = steps.page_timings(ctx) if "new" in ctx else []
    ok = sum(r["ok"] for r in res)
    (st.success if ok == len(res) else st.error)(f"{ok}/{len(res)} steps passed (run {run}, opened by {ui.who()})")
    ui.table([{"step": r["n"], "name": r["name"], "ok": r["ok"], "seconds": r["seconds"], "info": r["info"]} for r in res], hide_index=True)
    if timings:
        st.markdown("**Page timings (seconds)**")
        ui.table([{"page": n, "first load": round(a, 2), "cached": round(b, 3)} for n, a, b in timings], hide_index=True)
st.markdown("**History**")
ui.table(lakebase.diag_history(), hide_index=True)
