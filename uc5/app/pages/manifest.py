import pandas as pd
import streamlit as st

import ui
from services import lakebase

st.header("Manifest")
ev = ui.pick_event()
if ev:
    vs = lakebase.versions(ev["event_id"])
    vid = st.selectbox("Version", [v["version_id"] for v in reversed(vs)], format_func=lambda i: next(
        ui.mask(f"v{v['version_no']} ({v['status']}, {v['created_by']})") for v in vs if v["version_id"] == i))
    s = lakebase.version_summary(vid)
    c = st.columns(5)
    for col, k in zip(c, ["sellable", "hold", "kill", "ada", "ops"]):
        col.metric(k, s["by_status"].get(k, 0))
    st.subheader("Sellable seats by price level")
    st.bar_chart(pd.Series({f"level {k}": v for k, v in s["by_level"].items()}))
    st.subheader("Sections")
    ui.table(pd.DataFrame(s["sections"]), hide_index=True, use_container_width=True)
    st.subheader("Version timeline")
    ui.table(pd.DataFrame([{"version": f"v{v['version_no']}", "status": v["status"], "by": v["created_by"], "copied/built from": v["parent_version_id"],
                                "note": v["note"]} for v in reversed(vs)]), hide_index=True, use_container_width=True)
    st.subheader("Rollback")
    st.caption("Creates a new version that is a copy of the chosen one. Nothing is deleted or overwritten.")
    if st.button(f"Roll back to the version selected above (new version)"):
        new = lakebase.rollback(ev["event_id"], vid, ui.user())
        st.success(f"Created v{new["version_no"]} (a normal version, not a draft) as a copy of the selected version.")
