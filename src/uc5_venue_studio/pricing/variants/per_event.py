"""Variant A: every event fitted on its own sections; flag at |score| >= threshold sigma."""
NAME = "per_event"


def residuals(sec, cfg, days_out=None, context=None):
    return None


def decide(sig, cfg):
    from uc5_venue_studio.pricing.variants import sigma_direction
    return sig.assign(direction=sigma_direction(sig["score"], cfg["signal"]["threshold"]))
