"""Feature B: "why this price". The LLM turns a card of numbers into 3-5 plain sentences; number_check verifies every number, and a
failed check shows the deterministic explanation built from the reason codes instead (always available, logged as a fallback)."""
import re
import time

from core import llm

# deterministic wording check: a hit sends the reply back to the template. A cap is never also "within limits".
BANNED = re.compile(r"\b(approved|has been changed|final|guaranteed)\b", re.I)
_CAP_CLASH = (re.compile(r"\bcap(?:ped|s)?\b", re.I), re.compile(r"\bwithin (?:the )?limits?\b", re.I))


def banned_hits(text: str) -> list[str]:
    hits = [m.group(0).lower() for m in BANNED.finditer(text)]
    if all(p.search(text) for p in _CAP_CLASH):
        hits.append("capped+within limits")
    return hits

SYSTEM = ("You explain a ticket price recommendation to a box-office manager. Write 3 to 5 short plain sentences, the way a colleague would say it. "
          "Use only the facts and numbers in the card. Money in dollars. Never add, estimate or compute a number that is not in the card. "
          "Do not mention reason codes, field names or the card itself. The price is only a proposal: say a person still has to approve it; never say it has been approved. "
          "If guardrails.capped is true, say the engine wanted the uncapped change but the step limit holds the move to the recommended change; "
          "never say 'capped' and 'within limits' together. If capped is false, do not mention a cap or the step limit.")
MAX_OUT = 400     # the reply is about 60 tokens; gpt-oss spends the rest of the cap on reasoning


def _dollar(x: float) -> str:
    return f"${x:,.2f}"


def deterministic_explanation(card: dict) -> str:
    """From the reason codes only. Every number comes from the card, so it always passes number_check."""
    up = card["direction"] == "increase"
    s = [f"Section {card['section']}: the engine suggests {'raising' if up else 'lowering'} the price from {_dollar(card['current_price'])} to "
         f"{_dollar(card['recommended_price'])}, a change of {card['change_pct']:+.1f}%."]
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
    s.append("A person approves every price before it changes.")
    return " ".join(s)


def messages(card: dict) -> list[dict]:
    import json
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "Card:\n" + json.dumps(card, separators=(",", ":"))}]


def explain(card: dict, llm_cfg: dict, log, client=None, request_id: str | None = None) -> dict:
    """{'text', 'source': 'llm'|'fallback', 'reason', 'unknown_numbers'}. Always returns a text that passed number_check."""
    tier = llm.get_tier(llm_cfg, "small")
    t0 = time.perf_counter()
    try:
        r = llm.call_endpoint(tier.endpoint, messages(card), max_tokens=MAX_OUT, client=client, reasoning_effort=tier.reasoning_effort)
    except Exception as e:  # endpoint failure
        log.add("explain", "small", tier.endpoint, 1, 0, 0, (time.perf_counter() - t0) * 1000, f"fallback:error:{type(e).__name__}", request_id)
        return {"text": deterministic_explanation(card), "source": "fallback", "reason": f"endpoint error {type(e).__name__}", "unknown_numbers": []}
    ms = (time.perf_counter() - t0) * 1000
    ok, bad = llm.number_check(r.text, card) if r.text else (False, [])
    hits = banned_hits(r.text) if ok else []
    if ok and hits:
        log.add("explain", "small", tier.endpoint, 1, r.tokens_in, r.tokens_out, ms, "fallback:banned_phrase", request_id)
        return {"text": deterministic_explanation(card), "source": "fallback", "reason": f"banned wording: {hits}", "unknown_numbers": [], "banned": hits}
    if ok:
        log.add("explain", "small", tier.endpoint, 1, r.tokens_in, r.tokens_out, ms, "ok", request_id)
        return {"text": r.text, "source": "llm", "reason": None, "unknown_numbers": []}
    why = "empty reply" if not r.text else f"numbers not in the card: {bad}"
    log.add("explain", "small", tier.endpoint, 1, r.tokens_in, r.tokens_out, ms, "fallback:number_check" if r.text else "fallback:empty", request_id)
    return {"text": deterministic_explanation(card), "source": "fallback", "reason": why, "unknown_numbers": bad}
