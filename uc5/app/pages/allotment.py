import pandas as pd
import streamlit as st

import ui
from services import warehouse

st.header("Allotment")
ev = ui.pick_event()
d = st.radio("Days out", (30, 14, 7), index=1, horizontal=True)
if ev:
    df = warehouse.allotment(d)
    df = df[df.event_id == ev["event_id"]]
    dec, rel = df[df.action != "release_holds"], df[df.action == "release_holds"]
    st.subheader("Decisions")
    for a in ["rescale", "allot_partner", "hold"]:
        part = dec[dec.action == a]
        st.markdown(f"**{a.replace('_', ' ')}** ({len(part)} sections)")
        if len(part):
            st.dataframe(part.drop(columns=["event_id", "action"]), hide_index=True, use_container_width=True)
    st.subheader("Scheduled releases (the holder's own dates, not decisions)")
    st.dataframe(rel.drop(columns=["event_id", "action"]), hide_index=True, use_container_width=True)
