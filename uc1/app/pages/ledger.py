import streamlit as st

import ui
from services import cases

st.title("Ledger summary")
st.markdown("**Booked → served → verified → billable → billed → paid**")
st.dataframe([{"stage": k, "amount": ui.money(v)} for k, v in cases.stages()], hide_index=True)
q = cases.queue()
a, b = st.columns(2)
for col, key, title in ((a, "rule_code", "Recoverable $ by rule code"), (b, "advertiser", "Recoverable $ by advertiser")):
    col.markdown(f"**{title}**")
    d = cases.recoverable_by(q, key)
    col.dataframe(d, hide_index=True, column_config={"recoverable": st.column_config.NumberColumn(format="$%.2f"), "gap": st.column_config.NumberColumn(format="$%.2f")})
