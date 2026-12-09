import uuid

import pandas as pd
import streamlit as st

import ui
from services import lakebase, llm as llm_service

EXAMPLES = ["Kill section 101 row C seats 5 to 8, the camera goes there.",
            "Hold section 101 row D seats 5-8 for the sponsor until 2026-12-20.",
            "Hold section 101 row C seats 1-4 for the sponsor.",
            "Move section 101 row E seats 5-8 to price level 3.",
            "Kill section 999 row A seats 1 to 4, stage.",
            "Release all sponsor holds and move section 103 row B seats 5-8 to price level 2."]      # on EVT-2002: blocked by the deal capacity check (M8)

st.header("Edit the manifest in plain English")
ev = ui.pick_event()
if ev:
    base = lakebase.latest_version(ev["event_id"])
    st.caption(f"Edits start from the latest version, v{base['version_no']}. Section and row names must exist in this event's configuration; "
               f"the examples are written for event EVT-2001 (section 101; example 6 is written for EVT-2002 and is blocked by the deal capacity check); other layouts have other section names.")
    cols = st.columns(len(EXAMPLES))
    for i, (c, e) in enumerate(zip(cols, EXAMPLES)):
        if c.button(f"Example {i + 1}", help=e, key=f"ex{i}"):
            st.session_state["edit_text"] = e
    text = st.text_area("What should change?", key="edit_text", height=80)
    if st.button("Preview", type="primary") and text.strip():
        with st.spinner("Reading your request..."):
            p, rows = llm_service.preview_edit_timed(lakebase.store(), base["version_id"], text, ui.tier(), ui.user(), f"app:{uuid.uuid4().hex[:8]}")
        ui.session_rows().extend(rows)
        st.session_state["proposal"] = (p, base["version_id"])
    got = st.session_state.get("proposal")
    if got:
        p, vid = got
        if p.status == "clarify":
            st.info(f"Question: {p.question}")
        elif p.status == "rephrase":
            (st.error if p.block == "timeout" else st.warning)(p.reason)
        elif p.status == "blocked":
            st.error("Blocked by the manifest checks:")
            for w in llm_service.block_words(p.codes):
                st.write("- " + w)
            st.caption(p.reason)
        elif p.status == "preview":
            st.subheader("What I understood")
            for d in llm_service.describe_edits(p.sourced):
                st.markdown(f"**{d['title']}**")
                ui.table(pd.DataFrame(d["fields"]), hide_index=True, use_container_width=True)
            st.subheader("Preview")
            st.write(f"{p.diff_summary['seats_changed']} seats change: " + ", ".join(f"{k}: {v}" for k, v in p.diff_summary["transitions"].items()))
            ui.table(pd.DataFrame(p.diff[:200]), hide_index=True, use_container_width=True)
            if p.warnings:
                st.warning("Existing problems the edit touches: " + "; ".join(llm_service.block_words(sorted({c for w in p.warnings for c in w['codes']}))))
            else:
                st.success("Manifest checks M1-M11: no new problems.")
            if st.button("Apply (creates a new version)"):
                try:
                    new = llm_service.apply_edit(lakebase.store(), vid, p, ui.user())
                except ValueError as e:
                    st.error(str(e))
                else:
                    st.session_state.pop("proposal")
                    st.success(f"Saved as v{new['version_no']} (draft).")
