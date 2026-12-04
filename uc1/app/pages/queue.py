import streamlit as st

import ui
from services import cases, lakebase

st.title("Review queue")
q, state = cases.queue(), lakebase.states()
c1, c2, c3 = st.columns(3)
with st.sidebar:
    st.subheader("Filters")
    f = dict(codes=st.multiselect("Rule code", sorted(q["rule_code"].unique())), advertisers=st.multiselect("Advertiser", sorted(q["advertiser"].unique())),
             periods=st.multiselect("Invoice period", sorted(q["invoice_period"].unique())), ages=st.multiselect("Age", list(cases.age_buckets())),
             bands=st.multiselect("Band", [b for b in cases.BANDS if b in set(q["band"])]),
             statuses=st.multiselect("Status", ["open", "in_review", "approved", "rejected", "needs_info"]))
shown = cases.filtered(q, status=state, **f)
t, ta = cases.totals(shown), cases.totals(q)
c1.metric("Cases shown", f"{t['cases']:,}", f"of {ta['cases']:,}", delta_color="off")
c2.metric("Recoverable $ (shown)", ui.money(t["recoverable"]), f"all {ui.money(ta['recoverable'])}", delta_color="off")
c3.metric("Gap $ (shown)", ui.money(t["gap"]), f"all {ui.money(ta['gap'])}", delta_color="off")
cols = ["case_id", "rule_code", "advertiser", "invoice_period", "months", "age_days", "band", "status", "recoverable", "gap", "priority"]
sel = st.dataframe(shown[cols], hide_index=True, on_select="rerun", selection_mode="single-row", use_container_width=True, height=480,
                   column_config={"recoverable": st.column_config.NumberColumn(format="$%.2f"), "gap": st.column_config.NumberColumn(format="$%.2f"),
                                  "priority": st.column_config.NumberColumn(format="%.0f")})
rows = sel.selection.rows
if rows and st.button("Open selected case", type="primary"):
    st.session_state["case_id"] = shown.iloc[rows[0]]["case_id"]
    st.switch_page("pages/case.py")
st.caption("Cases are read from Delta; only status, decisions and draft versions are stored in Lakebase. Select a row, then open it.")
