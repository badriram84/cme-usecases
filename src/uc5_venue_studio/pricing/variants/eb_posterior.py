"""Variant C: per-event fit; the scores of the whole season are fitted as a mixture (null N(0, s0^2) with s0 from the season's own
spread, plus a material component at +/- m with spread t, weight pi, by EM); a section is flagged when its posterior probability of
being in the material component is at least cfg['eb']['posterior_threshold'] (direction = sign of the score)."""
import numpy as np

NAME = "eb_posterior"


def _norm(z, mu, sd):
    return np.exp(-0.5 * ((z - mu) / sd) ** 2) / (sd * np.sqrt(2 * np.pi))


def fit_posterior(z: np.ndarray, iterations: int = 200) -> tuple[np.ndarray, dict]:
    """Posterior P(material) per score, and the fitted mixture (pi, m, t, s0)."""
    s0 = max(1.4826 * float(np.median(np.abs(z - np.median(z)))), 0.2)
    pi, m, t = 0.07, 3.0, 1.0
    for _ in range(iterations):
        null = (1 - pi) * _norm(z, 0.0, s0)
        alt = pi * 0.5 * (_norm(z, m, t) + _norm(z, -m, t))
        w = alt / np.maximum(null + alt, 1e-300)
        pi = float(np.clip(w.mean(), 0.005, 0.5))
        m = float(np.clip((w * np.abs(z)).sum() / max(w.sum(), 1e-9), 0.5, 10.0))
        t = float(np.clip(np.sqrt((w * (np.abs(z) - m) ** 2).sum() / max(w.sum(), 1e-9)), 0.3, 4.0))
    null = (1 - pi) * _norm(z, 0.0, s0)
    alt = pi * 0.5 * (_norm(z, m, t) + _norm(z, -m, t))
    return alt / np.maximum(null + alt, 1e-300), {"pi": pi, "m": m, "t": t, "s0": s0}


def residuals(sec, cfg, days_out=None, context=None):
    return None


def decide(sig, cfg):
    e = cfg.get("eb", {})
    ok = (sig["sold"] >= cfg["signal"]["min_seats_sold"]).to_numpy()
    post = np.zeros(len(sig))
    if ok.sum() > 20:
        post[ok], _ = fit_posterior(sig["score"].to_numpy(float)[ok], int(e.get("iterations", 200)))
    hit = post >= float(e.get("posterior_threshold", 0.5))
    z = sig["score"].to_numpy(float)
    return sig.assign(posterior=post, direction=np.where(hit & (z < 0), "decrease", np.where(hit & (z > 0), "increase", "none")))
