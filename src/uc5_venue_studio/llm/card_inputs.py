"""The explainer's inputs: for one decision day, every section with a recommendation as (event_id, section, card), most money at stake first.
`spark` is anything with .sql(text).toPandas(): a Spark session in jobs, a SQL warehouse adapter in the app. Shared by the eval and demo jobs and the app."""
import pandas as pd  # noqa: F401

from uc5_venue_studio.configs import load_guardrails
from uc5_venue_studio.llm.cards import build_card_ex, rank_top

class _Inputs(list):
    """The (event, section, card) list; `.dropped` maps a card to the reason codes the card build removed because its own numbers contradict them."""

    def __init__(self):
        super().__init__()
        self.dropped = {}


def explain_inputs(spark, fq: str, d: int, n: int, offset: int = 0):
    q = lambda sql: spark.sql(sql).toPandas()  # noqa: E731
    sig = q(f"SELECT event_id, section, direction, CAST(raw_change_pct AS DOUBLE) AS raw_change_pct, CAST(change_pct AS DOUBLE) AS change_pct, reason_codes, "
            f"CAST(pace_ratio AS DOUBLE) AS pace_ratio, CAST(resale_ratio AS DOUBLE) AS resale_ratio, CAST(current_face AS DOUBLE) AS current_face, "
            f"CAST(recommended_face AS DOUBLE) AS recommended_face FROM {fq}.gold_price_section_signal WHERE days_out = {d}")
    cells = q(f"SELECT event_id, section, CAST(seats AS INT) AS seats, CAST(sold_to_date AS INT) AS sold, CAST(face_sum AS DOUBLE) AS face_sum FROM {fq}.gold_sales_pace WHERE days_out = {d}")
    st = cells.groupby(["event_id", "section"], as_index=False).agg(seats=("seats", "sum"), sold=("sold", "sum"), face=("face_sum", "sum"))
    st = st.assign(avg_face=st["face"] / st["seats"].clip(lower=1), unsold=st["seats"] - st["sold"])
    ctx = {r["event_id"]: r for r in q(f"SELECT event_id, dow, CAST(month AS INT) AS month, CAST(team_form AS DOUBLE) AS team_form, competing, weather, artist_tier "
                                        f"FROM {fq}.silver_event_context").to_dict("records")}
    sig["resale_vs_event_median"] = sig["resale_ratio"] / sig.groupby("event_id")["resale_ratio"].transform("median")   # the card compares with peers, as the engine does
    top = rank_top(sig, st, offset + n).iloc[offset:]      # offset: skip the sections already used (a fresh slice of the ranked list)
    step = load_guardrails()["max_step_pct"]
    out = _Inputs()
    for r in top.to_dict("records"):
        card, dropped = build_card_ex(r, ctx.get(r["event_id"]), d, step)
        out.append((r["event_id"], r["section"], card))
        if dropped:
            out.dropped[(r["event_id"], r["section"])] = dropped
    return out
