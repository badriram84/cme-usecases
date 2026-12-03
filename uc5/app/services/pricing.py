"""Ranked price recommendations: the same card builder the eval job uses, reading Delta through the warehouse."""
from services import settings, warehouse
from services.cache import card_hash, ttl_cache

DAYS_OUT = (30, 14, 7)


@ttl_cache("pricing.ranked", 60)
def ranked(days_out: int, event_id: str | None = None, n: int = 200) -> list[dict]:
    """Sections ranked by $ at stake: [{event_id, section, card, hash, at_stake...}]. Cards are the explainer's input (guardrail flags included)."""
    from uc5_venue_studio.llm.card_inputs import explain_inputs
    cards = explain_inputs(warehouse.QuerySession(), settings.fq(), int(days_out), 100000)
    out = [{"rank": 0, "event_id": e, "section": s, "card": c, "hash": card_hash(c)} for e, s, c in cards if event_id in (None, e)]
    for i, r in enumerate(out[:n], 1):
        r["rank"] = i
    return out[:n]


def badges(card: dict) -> list[str]:
    """Guardrail badges from the card: which guardrails fired and whether the step limit held the move."""
    g = card["guardrails"]
    b = [c for c in g["fired"]]
    if g["capped"] and "GUARDRAIL_CAPPED" not in b:
        b.append("GUARDRAIL_CAPPED")
    return b or ["within limits"]


def levels(days_out: int, event_id: str) -> list[dict]:
    df = warehouse.level_recs(days_out)
    return df[df.event_id == event_id].sort_values("price_level").to_dict("records")
