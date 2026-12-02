"""Guardrail scorer suite: one integrity row per registered guardrail (pricing/guardrails). Integrity = every case that could
breach the limit stayed inside it. Detection of the planted scenario sections is scored in the pricing suite, not here."""
import pandas as pd

from uc5_venue_studio.pricing.guardrails import GUARDRAILS
from uc5_venue_studio.scoring.rows import _row


def guardrail_rows(sig: pd.DataFrame, rec: pd.DataFrame, truth: pd.DataFrame, step_pct: float) -> list[tuple]:
    """sig: section signals (event_id, section, reason_codes, raw_change_pct, change_pct). rec: level recommendations
    (event_id, price_level, recommended_face, floor, max_price). truth: guardrail planted rows (for the information in the detail)."""
    out = []
    for mod in GUARDRAILS:
        r = mod.integrity(sig, rec, step_pct)
        planted = int(truth.loc[truth["guardrail"] == mod.NAME, "event_id"].nunique())
        frac = r["ok"] / r["n"] if r["n"] else None
        out.append(_row("guardrails", mod.NAME, r["n"], r["n"], r["ok"], frac, frac, r["n"] > 0 and r["ok"] == r["n"], None,
                        f"integrity: {r['ok']} of {r['n']} {r['what']}. {planted} planted scenarios (their detection is in the pricing suite)"))
    return out
