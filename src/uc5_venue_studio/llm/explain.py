"""Feature B: "why this price". The model gets a card WITHOUT numbers and returns JSON {"text": "..."} with placeholders such as {current_price}.
Python fills them from the card. A placeholder that is not on the card, a digit written by the model, a banned claim or a capped/within-limits
clash sends the reply back to the deterministic template (always available, logged as a fallback). Code adds the approval line to every text."""
import json
import re
import time

from core import llm
from uc5_venue_studio.llm import explain_text as T
from uc5_venue_studio.llm.explain_text import deterministic_explanation  # noqa: F401

MAX_OUT = 400     # the reply is about 60 tokens; gpt-oss spends the rest of the cap on reasoning
_CAP_CLASH = (re.compile(r"\bcap(?:ped|s)?\b", re.I), re.compile(r"\bwithin (?:the )?limits?\b", re.I))
SYSTEM = ("You explain a ticket price recommendation to a box-office manager. Reply with JSON only: {\"text\": \"...\"}. "
          "Write 3 to 5 short plain sentences, the way a colleague would say it. "
          "You never see or write numbers. Refer to a value only through a placeholder in curly braces from the card's \"placeholders\" list, for example "
          "{current_price} or {change_pct}. Never write a digit or spell out a number, and use no placeholder that is not in the list. "
          "Placeholder values have no minus sign: say {direction} (it renders as up or down) for the move, for example \"the price should go {direction}\", and follow the card's direction and meanings. "
          "Every comparison (a sentence with a comparing word such as higher than, lower than, above, below, behind, ahead, more, less, short, over, or ahead of / behind comparable sections) "
          "must carry a figure placeholder from the list, for example {pace_vs_comps_pct} or {resale_vs_peers_pct}; a sentence with no figure placeholder must not compare. "
          "Curly braces are only for the names in the \"placeholders\" list; the other card fields (pace_meaning, resale_meaning, reasons) are for you to read and are never written in braces. "
          "Do not mention reason codes, field names or the card itself. Do not mention approval or sign-off; the system adds that. "
          "If capped is true, say in one sentence that the engine wanted a move of {uncapped_change_pct} but the step limit of {cap_limit_pct} "
          "holds it to {change_pct}; never say 'capped' and 'within limits' together. If capped is false, do not mention a cap or the step limit.\n"
          "Example: {\"text\": \"Section {section} the engine suggests the price go {direction} from {current_price} to {recommended_price}, a move of {change_pct}. "
          "Sales are running ahead of comparable sections by {pace_vs_comps_pct}.\"}")


def banned_hits(text: str) -> list[str]:
    hits = llm.banned_hits(text, T.CFG["banned_claims"])
    if all(p.search(text) for p in _CAP_CLASH):
        hits.append("capped+within limits")
    return hits


def model_card(card: dict) -> dict:
    """What the model sees: meanings, direction, flags and the names of the placeholders it may use. No number."""
    p, r = card.get("pace_vs_comparables"), card.get("resale_vs_peers")
    return {"direction": card["direction"], "capped": bool(card["guardrails"]["capped"]), "reasons": card["reason_codes"],
            "pace_meaning": p and p["meaning"], "resale_meaning": r and r["meaning"], "event_context": card.get("event_context") or None,
            "placeholders": list(T.placeholder_values(card))}


def messages(card: dict) -> list[dict]:
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "Card:\n" + json.dumps(model_card(card), separators=(",", ":"))}]


def check_shown(text: str, card: dict) -> bool:
    """The render check on the text a user sees: the approval line is there, no placeholder or brace is left, no banned claim, and every
    number is on the card."""
    return (text.endswith(T.APPROVAL_LINE) and not re.search(r"[{}]", text) and not llm.banned_hits(text, T.CFG["banned_claims"])
            and llm.number_check(text, card)[0] and not llm.comparison_errors(text, words=T.COMPARISON_WORDS))


def _fallback(card, reason, kind="other", **extra):
    return {"text": T.deterministic_explanation(card), "source": "fallback", "reason": reason, "kind": kind, "unknown_numbers": [], "template": None, **extra}


def timeout_fallback(card, seconds) -> dict:
    """The template explanation for a screen that stopped waiting for the model (no model text, nothing to render-check)."""
    return _fallback(card, f"the model took longer than {seconds} s", "timeout")


def explain(card: dict, llm_cfg: dict, log, client=None, request_id: str | None = None, tier_name: str = "small") -> dict:
    """{'text', 'source': 'llm'|'fallback', 'reason', 'template' (the model's text with placeholders), 'banned'}. The shown text always passes check_shown."""
    tier = llm.get_tier(llm_cfg, tier_name)
    t0 = time.perf_counter()
    try:
        r = llm.call_endpoint(tier.endpoint, messages(card), max_tokens=MAX_OUT, client=client, reasoning_effort=tier.reasoning_effort)
    except Exception as e:  # endpoint failure
        log.add("explain", tier_name, tier.endpoint, 1, 0, 0, (time.perf_counter() - t0) * 1000, f"fallback:error:{type(e).__name__}", request_id)
        return _fallback(card, f"endpoint error {type(e).__name__}", "endpoint")
    ms = (time.perf_counter() - t0) * 1000

    def done(outcome, reason, **extra):
        log.add("explain", tier_name, tier.endpoint, 1, r.tokens_in, r.tokens_out, ms, outcome, request_id)
        return _fallback(card, reason, outcome.split(":")[1], **extra)

    try:
        tpl = llm.parse_text_reply(r.text)
    except ValueError as e:
        return done("fallback:json", str(e))
    values = T.placeholder_values(card)
    errs = llm.check_template(tpl, values)
    if errs:
        return done("fallback:render_check", "; ".join(errs), template=tpl)
    cmp = llm.comparison_errors(tpl, T.FIGURES, T.COMPARISON_WORDS)
    if cmp:      # a comparing sentence with no card figure behind it
        return done("fallback:comparison", "; ".join(cmp), template=tpl)
    shown = llm.fill(tpl, values)
    hits = banned_hits(shown)
    if hits:
        return done("fallback:banned_phrase", f"banned wording: {hits}", template=tpl, banned=hits)
    shown = T.with_approval(shown)
    if not check_shown(shown, card):      # a filled value or the model's words disagree with the card
        return done("fallback:number_check", "rendered text failed the final check", template=tpl)
    log.add("explain", tier_name, tier.endpoint, 1, r.tokens_in, r.tokens_out, ms, "ok", request_id)
    return {"text": shown, "source": "llm", "reason": None, "unknown_numbers": [], "template": tpl}
