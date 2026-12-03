"""Shared Streamlit bits: current user, event picker, tier selector, session usage rows. Imports services only."""
import streamlit as st

from services import events as ev_service


def user() -> str:
    h = getattr(st.context, "headers", {}) or {}
    return h.get("X-Forwarded-Email") or h.get("X-Forwarded-Preferred-Username") or "app-user"


def tier() -> str:
    return st.session_state.get("tier", "small")


def sidebar():
    st.sidebar.selectbox("LLM tier (edits and explain)", ["small", "mid"], key="tier", help="small = default; mid = larger model. Logged with every call.")
    st.sidebar.caption(f"Signed in as {user()}")


def pick_event() -> dict | None:
    rows = ev_service.event_rows()
    if not rows:
        st.warning("No events with manifest versions in Lakebase yet. Run uc5_build_manifest.")
        return None
    ids = [r["event_id"] for r in rows]
    cur = st.session_state.get("event_id", ids[0])
    eid = st.sidebar.selectbox("Event", ids, index=ids.index(cur) if cur in ids else 0, key="event_id",
                               format_func=lambda i: f"{i}  ({next(r['event_date'] for r in rows if r['event_id'] == i)})")
    return next(r for r in rows if r["event_id"] == eid)


def session_rows() -> list:
    return st.session_state.setdefault("llm_rows", [])
