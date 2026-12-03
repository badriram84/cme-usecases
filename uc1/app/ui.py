"""Shared Streamlit bits: current user, tier selector, session usage rows. Imports services only."""
import streamlit as st


def user() -> str:
    h = getattr(st.context, "headers", {}) or {}
    return h.get("X-Forwarded-Email") or h.get("X-Forwarded-Preferred-Username") or "app-user"


def tier() -> str:
    return st.session_state.get("tier", "small")


def sidebar():
    st.sidebar.selectbox("LLM tier for Rephrase", ["small", "mid"], key="tier", help="small is the default; mid is the larger model. Drafts always use mid. Logged with every call.")
    st.sidebar.caption(f"Signed in as {user()}")


def session_rows() -> list:
    return st.session_state.setdefault("llm_rows", [])


def money(x: float) -> str:
    return f"${x:,.2f}"
