import uuid

import pandas as pd
import streamlit as st

import ui
from services import lakebase, llm as llm_service, pricing, settings

st.header("Price recommendations")
ev = ui.pick_event()
d = st.radio("Days out", pricing.DAYS_OUT, index=1, horizontal=True)
if ev:
    items = pricing.ranked(d, ev["event_id"])
    st.caption("Ranked by dollars at stake (most first). Proposals only: this app never changes a price.")
    lv = pricing.levels(d, ev["event_id"])
    if lv:
        st.subheader("Per price level")
        ui.table(pd.DataFrame(lv), hide_index=True, use_container_width=True)
    st.subheader("Sections")
    if not items:
        st.info("No section recommendations for this event and day.")
    ui.table(pd.DataFrame([{"#": r["rank"], "section": r["section"], "$ at stake": round(float(r["at_stake"]), 2), "move": r["card"]["direction"], "now": r["card"]["current_price"],
                                "recommended": r["card"]["recommended_price"], "change %": r["card"]["change_pct"],
                                "guardrails": ", ".join(pricing.badges(r["card"]))} for r in items]), hide_index=True, use_container_width=True)
    if items:
        sec = st.selectbox("Why this price?", [r["section"] for r in items])
        r = next(x for x in items if x["section"] == sec)
        if st.button("Explain"):
            out, rows, cached = llm_service.why_this_price_timed(r["card"], ui.tier(), f"app:{uuid.uuid4().hex[:8]}")
            ui.session_rows().extend(rows)
            st.session_state["why"] = (r["hash"], out, cached)
        why = st.session_state.get("why")
        if why and why[0] == r["hash"]:
            st.write(ui.dollars(why[1]["text"]))
            if why[1]["source"] == "llm":
                st.caption("Written by the model and render-checked.")
            elif why[1].get("kind") == "timeout":
                st.warning(settings.app_cfg()["timeout_texts"]["explain"].format(seconds=int(llm_service.wait_s())))
            else:
                st.caption(f"Fallback template used ({why[1]['reason']}).")
        st.subheader("Your decision")
        note = st.text_input("Note")
        c = st.columns(3)
        for col, dec in zip(c, ["approve", "reject", "note"]):
            if col.button(dec.capitalize()):
                lakebase.record_decision(ev["event_id"], sec, d, dec, ui.user(), note or None, r["card"]["recommended_price"], r["hash"])
                st.success(f"Saved: {dec} for section {sec}. No price was changed.")
        ui.table(pd.DataFrame(lakebase.decisions(ev["event_id"], d)), hide_index=True, use_container_width=True)
