"""Manifest Studio (UC5): layout and navigation only. Screens are in pages/, data access in services/."""
import streamlit as st

import ui

st.set_page_config(page_title="Manifest Studio", layout="wide")
ui.sidebar()
nav = st.navigation([st.Page(f"pages/{f}.py", title=t, default=(f == "events")) for f, t in
                     [("events", "Events"), ("manifest", "Manifest"), ("edit", "Edit"), ("pricing", "Pricing"), ("allotment", "Allotment"), ("usage", "Usage"), ("diagnostics", "Diagnostics")]])
nav.run()
