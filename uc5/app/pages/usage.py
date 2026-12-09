import pandas as pd
import streamlit as st

import ui
from services import session, warehouse

st.header("LLM usage")
rows = ui.session_rows()
s = session.summarize(rows)
st.subheader("This session")
c = st.columns(5)
c[0].metric("calls", s["calls"]); c[1].metric("tokens in", s["tokens_in"]); c[2].metric("tokens out", s["tokens_out"])
c[3].metric("est DBU", f"{s['est_dbu']:.5f}"); c[4].metric("est cost $", f"{s['est_cost']:.5f}")
if rows:
    ui.table(pd.DataFrame(rows)[["ts", "feature", "tier", "tokens_in", "tokens_out", "max_out", "latency_ms", "est_dbu", "est_cost", "outcome"]], hide_index=True, use_container_width=True)
st.subheader("All time (llm_calls)")
ui.table(warehouse.usage_totals(), hide_index=True, use_container_width=True)
