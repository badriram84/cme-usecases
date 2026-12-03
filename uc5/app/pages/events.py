import pandas as pd
import streamlit as st

import ui
from services import events

st.header("Events")
rows = events.event_rows()
df = pd.DataFrame([{"event": r["event_id"], "date": r["event_date"], "configuration": r["configuration"], "latest version": f"v{r['latest_version_no']}",
                    "versions": r["versions"], "checks open": ", ".join(r["open_codes"]) or "all clear",
                    **{c: ("ok" if not n else n) for c, n in r["checks"].items()}} for r in rows])
st.dataframe(df, hide_index=True, use_container_width=True)
st.caption("M1-M11 counts are what the build job's checks found; edits made here show their own check results on the Edit screen.")
ev = ui.pick_event()
if ev:
    st.success(f"Selected {ev['event_id']}. Go to Manifest, Edit, Pricing or Allotment.")
