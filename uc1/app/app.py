"""Revenue Review (UC1): layout and navigation only. Screens are in pages/, data access in services/. Synthetic data."""
import streamlit as st

import ui

st.set_page_config(page_title="Revenue Review", layout="wide")
ui.sidebar()
nav = st.navigation([st.Page(f"pages/{f}.py", title=t, default=(f == "queue")) for f, t in
                     [("queue", "Queue"), ("case", "Case"), ("ledger", "Ledger summary"), ("usage", "Usage"), ("diagnostics", "Diagnostics")]])
nav.run()
