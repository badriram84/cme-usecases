"""Revenue simulator (scorer side only: the pricing engine must not import it, see tests). Counterfactual revenue of the
generator's demand model under three price sets: current face prices, the engine's recommended prices, and oracle prices (true value)
clipped by the same guardrails (step cap, jurisdiction markup cap, deal sheet minimum and maximum).

Price changes apply at the decision day, so seats already sold keep the old price. The seats still unsold sell with a probability q
that starts from what the season actually did (q0 = later sales / unsold seats at the decision day) and moves with the price like
every seat in the generator: logit q = logit q0 - elasticity x ln(price / current face). Sampling noise: the number sold is drawn
around n q with the binomial spread, the same standard-normal draw for all three price sets (common random numbers), averaged over seeds."""
import numpy as np
import pandas as pd

from uc5_venue_studio.scoring.rows import _row


def clip_price(face, target, step_pct: float, cap_pct, deal_min, deal_max) -> np.ndarray:
    """The guardrails a price change must respect (section level): step cap, jurisdiction markup cap on rises, deal sheet limits."""
    face, target = np.asarray(face, float), np.asarray(target, float)
    lo, hi = face * (1 - step_pct / 100.0), face * (1 + step_pct / 100.0)
    cap = np.asarray(cap_pct, float)
    hi = np.where(np.isnan(cap), hi, np.minimum(hi, face * (1 + cap / 100.0)))
    dmax, dmin = np.asarray(deal_max, float), np.asarray(deal_min, float)
    hi = np.where(np.isnan(dmax), hi, np.minimum(hi, np.maximum(dmax, face)))
    lo = np.where(np.isnan(dmin), lo, np.maximum(lo, np.minimum(dmin, face)))
    return np.clip(target, lo, np.maximum(lo, hi))


def revenue(frame: pd.DataFrame, price: np.ndarray, elasticity: float, z: np.ndarray) -> np.ndarray:
    face = frame["avg_face"].to_numpy(float)
    n = np.maximum(frame["seats"].to_numpy(float) - frame["sold"].to_numpy(float), 0.0)
    later = np.clip(frame["final_sold"].to_numpy(float) - frame["sold"].to_numpy(float), 0.0, n)
    q0 = (later + 0.5) / (n + 1.0)
    q = 1 / (1 + np.exp(-(np.log(q0 / (1 - q0)) - elasticity * np.log(price / face))))
    sold_late = np.clip(np.round(n * q + np.sqrt(n * q * (1 - q)) * z), 0.0, n)
    return frame["sold"].to_numpy(float) * face + sold_late * price


def simulate(frame: pd.DataFrame, step_pct: float, elasticity: float, seeds: int = 5) -> pd.DataFrame:
    """frame (one row per event x section): event_id, avg_face, seats, sold, final_sold, engine_price, true_value_price,
    markup_cap_pct, deal_min_price, deal_max_price. Returns per event: revenue under current, engine, oracle (mean over seeds)."""
    face = frame["avg_face"].to_numpy(float)
    clip = lambda t: clip_price(face, t, step_pct, frame["markup_cap_pct"], frame["deal_min_price"], frame["deal_max_price"])  # noqa: E731
    prices = {"current": face, "engine": clip(frame["engine_price"].to_numpy(float)), "oracle": clip(frame["true_value_price"].to_numpy(float))}
    acc = {k: np.zeros(len(frame)) for k in prices}
    for seed in range(seeds):
        z = np.random.default_rng([2026, seed]).standard_normal(len(frame))
        for k, p in prices.items():
            acc[k] += revenue(frame, p, elasticity, z) / seeds
    return pd.DataFrame({"event_id": frame["event_id"].to_numpy(), **{f"rev_{k}": v for k, v in acc.items()}}).groupby("event_id", as_index=False).sum()


def metrics(per_event: pd.DataFrame) -> dict:
    c, e, o = (float(per_event[f"rev_{k}"].sum()) for k in ("current", "engine", "oracle"))
    return {"current": c, "engine": e, "oracle": o, "uplift_capture": (e - c) / (o - c) if o != c else None,
            "revenue_change": e / c - 1 if c else None,
            "events_losing": float((per_event["rev_engine"] < per_event["rev_current"] - 1e-6).mean()) if len(per_event) else None}


def simulator_rows(per_event: pd.DataFrame, targets: dict) -> list[tuple]:
    """REV rows (information) and the DEMO_READY gate row from the targets in config/uc5/pricing_targets.yaml."""
    m = metrics(per_event)
    cap_ok = (m["uplift_capture"] or 0) >= targets["uplift_capture_min"]
    rev_ok = (m["revenue_change"] if m["revenue_change"] is not None else -1) >= targets["revenue_vs_current_min"]
    loss_ok = (m["events_losing"] if m["events_losing"] is not None else 1) <= targets["events_losing_max"]
    n = len(per_event)
    rows = [_row("simulator", "REV_CURRENT", n, n, n, None, None, True, m["current"], "season revenue at current face prices (simulated)"),
            _row("simulator", "REV_ENGINE", n, n, n, None, None, True, m["engine"], "engine recommended prices, guardrails applied"),
            _row("simulator", "REV_ORACLE", n, n, n, None, None, True, m["oracle"], "oracle (true value) prices under the same guardrails"),
            _row("simulator", "UPLIFT_CAPTURE", n, n, n, None, None, True, m["uplift_capture"], "(engine - current) / (oracle - current)"),
            _row("simulator", "REVENUE_CHANGE", n, n, n, None, None, True, m["revenue_change"], "engine vs current, aggregate"),
            _row("simulator", "EVENTS_LOSING", n, int(round((m["events_losing"] or 0) * n)), 0, None, None, True, m["events_losing"],
                 "share of events where the engine's revenue is below current")]
    rows.append(_row("simulator", "DEMO_READY", n, n, 0, None, None, cap_ok and rev_ok and loss_ok, m["uplift_capture"],
                     f"gate: capture {m['uplift_capture']:.1%} >= {targets['uplift_capture_min']:.0%}: {cap_ok}; revenue change "
                     f"{m['revenue_change']:+.2%} >= {targets['revenue_vs_current_min']:.0%}: {rev_ok}; events losing "
                     f"{m['events_losing']:.1%} <= {targets['events_losing_max']:.0%}: {loss_ok}"))
    return rows
