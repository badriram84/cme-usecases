"""truth/pricing_oracle: the true value of every section from the demand model with the sampling noise off (no random draw)."""
import numpy as np
import pandas as pd

from uc5_venue_studio.gen.demand import value_gap_log


def pricing_oracle(ed, cfg: dict, kind_sec: np.ndarray) -> list[dict]:
    """true_value_price = face x exp(value gap); gap_pct = true / face - 1 in percent; gap_source planted | value_drift."""
    ctx = ed.ctx
    face = pd.Series(ed.face).groupby(ctx.sec_code).mean().to_numpy()
    lg = value_gap_log(ed, cfg["demand"]["elasticity"])
    return [{"event_id": ed.ev["event_id"], "section_id": sec, "face_price": round(float(face[c]), 2),
             "true_value_price": round(float(face[c] * np.exp(lg[c])), 2), "gap_pct": round(float(np.expm1(lg[c]) * 100), 4),
             "gap_source": "planted" if kind_sec[c] != 0 else "value_drift"} for c, sec in enumerate(ctx.sections)]
