"""Shared Streamlit bits: current user, tier selector, session usage rows. Imports services only."""
import re

import pandas as pd
import streamlit as st

from services import paths  # noqa: F401,E402  (puts src/ and the app folder on sys.path; must come before any core import)
from core.identity import Reviewers  # noqa: E402


def user() -> str:
    """The signed-in identity, for storing with a decision or version (audit). Never put this on screen: use who()."""
    h = getattr(st.context, "headers", {}) or {}
    return h.get("X-Forwarded-Email") or h.get("X-Forwarded-Preferred-Username") or "app-user"


def tier() -> str:
    return st.session_state.get("tier", "small")


def sidebar():
    st.sidebar.selectbox("LLM tier for Rephrase", ["small", "mid"], key="tier", help="small is the default; mid is the larger model. Drafts always use mid. Logged with every call.")
    st.sidebar.caption(f"Signed in as {who()}")


def session_rows() -> list:
    return st.session_state.setdefault("llm_rows", [])


def reviewers() -> Reviewers:
    if "reviewers" not in st.session_state:
        st.session_state["reviewers"] = Reviewers(user())
    return st.session_state["reviewers"]


def who() -> str:
    return reviewers().label(user())


def clean(text):
    """Text for the screen: identities masked (Reviewer 1) and a doubled dollar sign made single. Non-strings pass through."""
    return re.sub(r"\$\$+", "$", reviewers().mask(text)) if isinstance(text, str) else text


def table(data, **kw):
    """st.dataframe with every cell cleaned (no email, no doubled dollar sign). Accepts a DataFrame or a list of dicts; returns the selection event like st.dataframe."""
    df = data if isinstance(data, pd.DataFrame) else pd.DataFrame(data)
    kw.setdefault("hide_index", True)
    return st.dataframe(df.map(clean) if hasattr(df, "map") else df.applymap(clean), **kw)


def money(x) -> str:
    """'$1,234.50' from a number; a text that already has its dollar sign is returned as it is (never a doubled dollar sign)."""
    return clean(x) if isinstance(x, str) else f"${x:,.2f}"
