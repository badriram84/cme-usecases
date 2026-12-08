import html

import streamlit as st

import ui
from services import cases, lakebase, llm

st.title("Case")
q = cases.queue()
ids = list(q["case_id"][:300])
cur = st.session_state.get("case_id", ids[0])
if cur not in ids:
    ids.insert(0, cur)
cid = st.selectbox("Case", ids, index=ids.index(cur), key="case_pick")
st.session_state["case_id"] = cid
c = cases.card(cid)
v = c["values"]
st.subheader(f"{c['rule_code']}: {c['rule_label']}")
m = st.columns(5)
m[0].metric("Advertiser", c["advertiser"] or "(none)")
m[1].metric("Line", c["order_line_id"] or "no order line")
m[2].metric("Band", c["band"])
m[3].metric("Gap $", v["gap_amount"])
m[4].metric("Recoverable", "yes" if c["recoverable"] else "no (overpaid)")
st.caption(f"Invoice month(s): {v.get('months') or v['invoice_period']}  |  age {c['age_days']} days  |  status: {lakebase.states().get(cid, ('open',))[0]}")

if c["month_table"]:
    st.markdown("**Per-month facts**")
    st.dataframe(c["month_table"], hide_index=True, use_container_width=True)

st.markdown("**Explanation**")
tpl = cases.template(c)
shown_key = f"reph:{cid}:{ui.tier()}"
if st.button("Rephrase", help="Optional. Asks the LLM to reword the explanation; every number is checked. Costs a few tokens."):
    with st.spinner("Asking the model (timeout 25 s, one retry)..."):
        r = llm.rephrase(c, ui.tier(), f"app:{cid}:rephrase")
    ui.session_rows().extend(r["rows"])
    st.session_state[shown_key] = r
r = st.session_state.get(shown_key)
if r and r["source"] == "llm":
    st.info(cases.split_next_step(r["text"], c))
    st.caption(f"Reworded by the {ui.tier()} tier in {r['seconds']} s; checks passed.")
else:
    st.info(tpl["text"])
    if r and r["timed_out"]:
        st.warning(f"The model did not answer in time ({r['tries']} tries, {r['seconds']} s). Showing the template explanation.")
    elif r:
        st.warning(f"The reworded text failed a check, so the template is shown. ({(r['reason'] or '')[:160]})")
    else:
        st.caption("Template explanation (no LLM, no tokens).")
st.success(tpl["next_step"])

if c["rule_code"] == "L13":
    st.markdown("**Invoice PDF against the billing system and the as-run log**")
    side = cases.l13_side_by_side(c)
    if side.empty:
        st.warning("No trusted PDF lines found for this case.")
    else:
        left, right = st.columns(2)
        left.markdown(f"**On the PDF** ({side['doc_file'].iloc[0]})")
        left.dataframe(side[["line_no", "source_text", "pdf_rate"]], hide_index=True)
        right.markdown("**In our records**")
        right.dataframe(side[["invoice_line_id", "billing_rate", "billing_units", "as_run_rows", "differs"]], hide_index=True)

cl = c["clause"]
st.markdown(f"**Clause {cl['clause_id']}, {cl['section_ref']}: {cl['title']}**")
st.write(cl["summary"])
if c["evidence"]:
    st.markdown("**Evidence rows**")
    st.dataframe([{"row": e["id"], "amount": f"${e['amount']:,.2f}"} for e in c["evidence"]], hide_index=True)

st.divider()
st.markdown("**Draft note** (nothing is sent from this app)")
vers = lakebase.drafts(cid)
if st.button("Generate draft note (mid tier)"):
    with st.spinner("Drafting (mid tier, timeout 25 s, one retry)..."):
        d = llm.draft(c, f"app:{cid}:draft")
    ui.session_rows().extend(d["rows"])
    if d["status"] == "draft":
        lakebase.add_draft_version(cid, d["text"], "model", ui.user())
        st.rerun()
    st.warning("The draft was timed out." if d["timed_out"] else f"Draft withheld by the checks: {(d['reason'] or '')[:200]}")
if vers:
    last = vers[-1]
    st.markdown(f"<div style='position:relative;border:2px dashed #b00;padding:1rem;background:rgba(200,0,0,.04)'>"
                f"<div style='position:absolute;top:35%;left:30%;font-size:4rem;color:rgba(200,0,0,.12);transform:rotate(-15deg);pointer-events:none'>DRAFT</div>"
                f"<pre style='white-space:pre-wrap;margin:0'>{html.escape(last['text'])}</pre></div>", unsafe_allow_html=True)
    st.caption(f"Version {last['version']} ({last['source']}) by {last['user']} at {last['ts']}; {len(vers)} version(s) kept.")
    edited = st.text_area("Edit", value=last["text"], height=180, key=f"edit:{cid}:{last['version']}")
    if st.button("Save as new version") and edited.strip() and edited != last["text"]:
        lakebase.add_draft_version(cid, edited, "edited", ui.user())
        st.rerun()
    with st.expander("All versions"):
        st.dataframe(vers, hide_index=True)

st.divider()
st.markdown("**Decision**")
note = st.text_input("Note (kept with the decision)", key=f"note:{cid}")
b = st.columns(3)
for col, (label, dec) in zip(b, [("Approve", "approve"), ("Reject", "reject"), ("Needs info", "needs_info")]):
    if col.button(label, key=f"dec:{dec}"):
        lakebase.record_decision(cid, dec, note, ui.user())
        st.rerun()
hist = lakebase.decisions(cid)
if hist:
    st.dataframe(hist, hide_index=True)
