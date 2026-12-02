"""The generator's demand model: the logit of a seat's sale probability, and the lasting value gap of a section.
Event-wide terms (demand draw, confounders) move every section alike; section terms (planted gap shock, value noise, level shock)
change what a section is worth and enter through the price elasticity: logit shift = elasticity x ln(true value / face)."""
import numpy as np


def seat_logit(ed, d: dict, demand: float, surplus) -> np.ndarray:
    ctx = ed.ctx
    logit = (demand + ed.adj + 2.0 * (ctx.rank - 0.5) + d["elasticity"] * surplus + ed.shock[ctx.sec_code]
             + ed.sec_noise[ctx.sec_code] - np.where(ctx.protected, 1.0, 0.0) - d["upper_bowl"] * ctx.upper)
    if ed.lvl_shock is not None:
        logit = logit + ed.lvl_shock[ed.level - 1]
    return logit


def value_gap_log(ed, elasticity: float) -> np.ndarray:
    """ln(true value / face) per section: planted shock + value noise + the section's mean level shock (ada_parity scenario)."""
    import pandas as pd
    ctx = ed.ctx
    lvl = (pd.Series(ed.lvl_shock[ed.level - 1]).groupby(ctx.sec_code).mean().to_numpy()
           if ed.lvl_shock is not None else 0.0)
    return (ed.shock + ed.sec_noise + lvl) / elasticity
