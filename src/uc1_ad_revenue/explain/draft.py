"""Draft note (mid tier), top cases by priority only: partner-friendly, factual, no blame; offers a makegood before a credit where the clause allows.
Placeholders only, as in the explainer. Code adds the closing lines (the clause reference rendered from the card, then the DRAFT marker); the model
does not. On any failed check the draft is withheld with the reason. A human approves every external note."""
import json

from core import llm
from uc1_ad_revenue.explain import cards, explainer, fields, text as T

FEATURE = "draft"
SYSTEM = ("You draft a short note from a media seller's billing team to an agency or advertiser contact about a billing difference. Reply with JSON only: "
          "{\"text\": \"...\"}. Tone: friendly, factual, no blame; describe what the records show, never who caused it. Write 4 to 6 short sentences, "
          "no greeting line and no sign-off (the system adds the closing lines). You never see or write numbers: refer to a value only through a "
          "placeholder in curly braces from the card's placeholders, for example {gap_amount}. Never write a digit, never spell out a number, and use no "
          "placeholder that is not in the list. Dollar placeholders are money and unit placeholders are counts: never call a dollar placeholder 'units'. "
          "Do not use the words over, under, more, less, short, above, below, ahead, behind, higher or lower unless the same sentence also holds a "
          "placeholder figure. If makegood_first is true, offer a makegood before mentioning any credit; if it is false, do not mention a makegood. "
          "If recoverable is true, do not mention credits or refunds: ask them to confirm the figures or send their records. If recoverable is false, "
          "say the amount is applied to future invoices or refunded on request. Do not state that anything is credited, approved or settled, and do not use "
          "the words final or guaranteed. You may mention the clause only as {clause_id}. "
          "Be specific: use EVERY placeholder in the card's must_use list, each in a sentence that says what it is. Do not tell the agency what internal step comes next.")


def messages(card: dict) -> list[dict]:
    ex = json.dumps({"text": cards.example_text(card, True)})
    system = SYSTEM + " For this rule: " + fields.guidance(card) + " Use ONLY the placeholders listed in the card. Example for this card: " + ex
    return [{"role": "system", "content": system},
            {"role": "user", "content": "Card:\n" + json.dumps(cards.model_view(card), separators=(",", ":"))}]


def draft(card: dict, llm_cfg: dict, cfg: dict, library: list[dict], log, client=None, request_id: str | None = None) -> dict:
    """{'text' (shown, ends with the DRAFT marker) or None, 'status': 'draft'|'withheld', 'reason', 'template', 'checks', 'needs_human'}."""
    b = cfg["budgets"][FEATURE]
    seen = {}

    def validate(parsed):
        raw = parsed.get("text") if isinstance(parsed, dict) else None
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError('the reply must be {"text": "..."}')
        seen["raw"] = raw.strip()
        seen["checks"] = explainer.check_text(seen["raw"], card, cfg, library, FEATURE)
        # a makegood is offered only where the clause allows it
        if not card["clause"]["makegood_first"] and "makegood" in seen["raw"].lower():
            seen["checks"]["banned"] = seen["checks"].get("banned", []) + ["makegood offered where the clause does not allow it"]
        return [e for errs in seen["checks"].values() for e in errs]

    res = llm.run_policy(FEATURE, [(b["tier"], False)], lambda _e: messages(card), validate, llm_cfg, log, client=client,
                         request_id=request_id, max_out=b["tokens_out"])
    raw, checks = seen.get("raw"), seen.get("checks") or {}
    if res.ok:
        shown = llm.fill(raw, card["values"]) + "\n\n" + T.closing_lines(card, cfg)
        post = explainer.check_shown(shown, card, cfg, library, FEATURE)
        if not any(post.values()):
            return {"text": shown, "status": "draft", "reason": None, "template": raw, "checks": checks, "needs_human": False}
        checks = {k: checks.get(k, []) + post[k] for k in post}
    reason = res.error or "; ".join(e for errs in checks.values() for e in errs) or "no reply"
    return {"text": None, "status": "withheld", "reason": reason, "template": raw, "checks": checks, "needs_human": bool(checks.get("clause"))}
