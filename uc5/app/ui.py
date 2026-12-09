"""Shared Streamlit bits: reviewer label, masked tables, event picker, tier selector, session usage rows. Imports services only.
No screen shows an email or user name: every table goes through table(), every shown identity through who()/mask()."""
import pandas as pd
import streamlit as st

from services import events as ev_service
from services.identity import Reviewers, dollars  # noqa: F401  (dollars: re-exported for the pages)


def user() -> str:
    """The signed-in identity, for storing with a decision or version (audit). Never put this on screen: use who()."""
    h = getattr(st.context, "headers", {}) or {}
    return h.get("X-Forwarded-Email") or h.get("X-Forwarded-Preferred-Username") or "app-user"


def reviewers() -> Reviewers:
    if "reviewers" not in st.session_state:
        st.session_state["reviewers"] = Reviewers(user())
    return st.session_state["reviewers"]


def who() -> str:
    return reviewers().label(user())


def mask(text):
    return reviewers().mask(text)


def table(data, **kw):
    """st.dataframe with identities masked. Accepts a DataFrame or a list of dicts."""
    df = data if isinstance(data, pd.DataFrame) else pd.DataFrame(data)
    kw.setdefault("hide_index", True)
    kw.setdefault("use_container_width", True)
    st.dataframe(reviewers().mask_frame(df), **kw)


def tier() -> str:
    return st.session_state.get("tier", "small")


def sidebar():
    st.sidebar.selectbox("LLM tier (edits and explain)", ["small", "mid"], key="tier", help="small = default; mid = larger model. Logged with every call.")
    st.sidebar.caption(f"Signed in as {who()}")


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
