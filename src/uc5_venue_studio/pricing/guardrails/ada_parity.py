"""Accessible parity: prices never rise with the level number, so accessible seats (on the cheapest level) are never dearer."""

NAME = "ada_parity"


def enforce_parity(prices: dict[int, float]) -> tuple[dict[int, float], set[int]]:
    """Prices may not rise with the level number (level 1 is the dearest), so the cheapest level of a section, where its
    accessible seats sit, is never dearer than another level of that section. Returns (prices, levels that were lowered)."""
    out, lowered = dict(prices), set()
    prev = None
    for lvl in sorted(out):
        if prev is not None and out[lvl] > out[prev] + 1e-9:
            out[lvl], _ = out[prev], lowered.add(lvl)
        prev = lvl
    return out, lowered


def parity_violations(level_price: dict[int, float], section_levels: dict[str, set[int]],
                      accessible_level: dict[str, int]) -> list[str]:
    """Sections whose accessible seats are priced above the cheapest level present in the section."""
    bad = []
    for sec, lvl in accessible_level.items():
        cheapest = min(level_price[k] for k in section_levels[sec])
        if level_price[lvl] > cheapest + 1e-9:
            bad.append(sec)
    return bad


def integrity(sig, rec, step_pct: float) -> dict:
    """Within each event, the recommended price never rises with the level number (no accessible seat dearer than a cheaper level)."""
    ok = 0
    groups = list(rec.sort_values(["event_id", "price_level"]).groupby("event_id"))
    for _, g in groups:
        p = g["recommended_face"].to_numpy()
        ok += int(len(p) < 2 or (p[1:] <= p[:-1] + 0.011).all())
    return {"n": len(groups), "ok": ok, "what": "events whose level prices do not rise with the level number"}
