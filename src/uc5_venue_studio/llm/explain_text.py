"""Deterministic parts of "why this price": the placeholder values filled from a card, the template explanation (always available),
and the fixed approval line that code adds to every explanation. No model here."""
from uc5_venue_studio.configs import load_explain_config

CFG = load_explain_config()
APPROVAL_LINE = CFG["approval_line"]


def _fmt(kind: str, v) -> str:
    if kind == "money":
        return f"${abs(float(v)):,.2f}"
    if kind == "pct":
        return f"{abs(float(v)):.1f}%"
    if kind == "word":
        return {"increase": "up", "decrease": "down"}[v]
    return str(v)


COMPARISON_WORDS = tuple(CFG["comparison_words"])      # this use case's comparing words (core.llm.comparison_errors is generic)
FIGURES = [k for k, kind in CFG["placeholders"].items() if kind in ("money", "pct")]      # placeholders that carry a card number


def placeholder_values(card: dict) -> dict[str, str]:
    """{placeholder: text} for every placeholder whose value is on the card (a missing value, such as no pace figure, is not offered)."""
    return {k: _fmt(kind, card[k]) for k, kind in CFG["placeholders"].items() if card.get(k) is not None}


def with_approval(text: str) -> str:
    return f"{text.strip()} {APPROVAL_LINE}"


def deterministic_explanation(card: dict) -> str:
    """From the reason codes only. Every number comes from the card, so it always passes number_check."""
    up = card["direction"] == "increase"
    v = placeholder_values(card)
    s = [f"Section {card['section']}: the engine suggests {'raising' if up else 'lowering'} the price from {v['current_price']} to "
         f"{v['recommended_price']}, a change of {card['change_pct']:+.1f}%."]
    codes, p, r = set(card["reason_codes"]), card.get("pace_vs_comparables"), card.get("resale_vs_peers")
    if "PACE_BEHIND" in codes and p:
        s.append(f"Sales are behind comparable sections ({p['difference_pct']:+.1f}%).")
    if "PACE_AHEAD" in codes and p:
        s.append(f"Sales are ahead of comparable sections ({p['difference_pct']:+.1f}%).")
    if "RESALE_BELOW_PEERS" in codes and r:
        s.append(f"Resale asks are below the peer sections ({r['difference_pct']:+.1f}%).")
    if "RESALE_ABOVE_PEERS" in codes and r:
        s.append(f"Resale asks are above the peer sections ({r['difference_pct']:+.1f}%).")
    if "WEEKDAY" in codes:
        s.append("It is a weekday event, which the pricing allows for.")
    g = card["guardrails"]
    if g.get("capped"):
        s.append(f"The change is limited to {g['max_step_pct']:g}% per step; the uncapped move would have been {g['uncapped_change_pct']:+.1f}%.")
    if "JURISDICTION_CAP" in codes:
        s.append("The venue's jurisdiction markup limit also held the price back.")
    return with_approval(" ".join(s))
