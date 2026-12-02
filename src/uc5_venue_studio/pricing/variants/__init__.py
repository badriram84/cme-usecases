"""Pricing variants, selected by config (pricing.yaml: variant). A variant is a module with
    NAME                                  registry key
    residuals(sec, cfg, days_out, ctx)    season-wide residuals of the logit sold share, or None for the per-event robust fit
    decide(sig, cfg)                      takes the section signals with their scores (in robust sigmas) and sets `direction`
                                          (decrease | increase | none); may add columns (e.g. posterior)
Add a variant by writing a module and listing it in VARIANTS; the engine is not edited."""
import numpy as np

from uc5_venue_studio.pricing.variants import eb_posterior, per_event, pooled

VARIANTS = {m.NAME: m for m in (per_event, pooled, eb_posterior)}


def get(name: str):
    if name not in VARIANTS:
        raise KeyError(f"unknown pricing variant {name!r}; registered: {sorted(VARIANTS)}")
    return VARIANTS[name]


def sigma_direction(score, threshold: float):
    score = np.asarray(score, float)
    return np.where(score <= -threshold, "decrease", np.where(score >= threshold, "increase", "none"))
