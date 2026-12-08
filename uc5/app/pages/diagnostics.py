import streamlit as st

import ui
from core import app_diag
from services import lakebase, steps

st.title("Diagnostics")
st.write("Runs the nine smoke steps as this app's own identity (its service principal) and writes each result to app_diagnostics. It uses a few LLM tokens.")
if st.button("Run diagnostics", type="primary") or st.query_params.get("run") == "1" and not st.session_state.get("diag_ran"):
    st.session_state["diag_ran"] = True
    run_steps, ctx, run = steps.build("app")
    with st.spinner("Running 9 steps..."):
        res = app_diag.run_steps(run_steps, who="app", run_id=run, record=lakebase.diag_recorder(), log=lambda *_: None)
    timings = steps.page_timings(ctx) if "new" in ctx else []
    ok = sum(r["ok"] for r in res)
    (st.success if ok == len(res) else st.error)(f"{ok}/{len(res)} steps passed (run {run}, opened by {ui.user()})")
    st.dataframe([{"step": r["n"], "name": r["name"], "ok": r["ok"], "seconds": r["seconds"], "info": r["info"]} for r in res], hide_index=True)
    if timings:
        st.markdown("**Page timings (seconds)**")
        st.dataframe([{"page": n, "first load": round(a, 2), "cached": round(b, 3)} for n, a, b in timings], hide_index=True)
st.markdown("**History**")
st.dataframe(lakebase.diag_history(), hide_index=True)
