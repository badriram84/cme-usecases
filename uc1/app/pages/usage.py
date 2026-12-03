import pandas as pd
import streamlit as st

import ui
from services import warehouse

st.title("LLM usage")
st.markdown("**This session**")
rows = ui.session_rows()
if rows:
    df = pd.DataFrame(rows)[["feature", "tier", "tokens_in", "tokens_out", "latency_ms", "est_dbu", "est_cost", "outcome"]]
    st.dataframe(df, hide_index=True)
    st.caption(f"{len(df)} calls, {int(df.tokens_in.sum() + df.tokens_out.sum())} tokens, est_dbu {df.est_dbu.fillna(0).sum():.6f}, est_cost ${df.est_cost.fillna(0).sum():.6f}")
else:
    st.caption("No LLM calls yet in this session. The template explanation costs nothing; Rephrase and Draft do.")
st.markdown("**All calls (llm_calls)**")
st.dataframe(warehouse.usage_totals(), hide_index=True)
