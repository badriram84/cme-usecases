"""Explainer (small tier): 3 to 5 plain sentences for a billing analyst, JSON {"text": ...} with placeholders only. Any digit from the model fails,
and so does a placeholder not on the card. On any failed check the shown text is the deterministic template built from the card."""
import json

from core import llm
from uc1_ad_revenue.explain import cards, clauses, fields, text as T

FEATURE = "explain"
SYSTEM = ("You explain a revenue-gap case to a billing analyst. Reply with JSON only: {\"text\": \"...\"}. Write 3 to 5 short plain sentences. "
          "You never see or write numbers: refer to a value only through a placeholder in curly braces from the card's placeholders, for example "
          "{gap_amount}. Never write a digit, never spell out a number, and use no placeholder that is not in the list. Dollar placeholders are money, "
          "unit placeholders are counts. Say which two systems disagree and what that means, following the card's rule and direction. "
          "Do not use the words over, under, more, less, short, above, below, ahead, behind, higher or lower unless the same sentence also holds a "
          "placeholder figure. You may mention the clause only as {clause_id}. "
          "Do not promise outcomes and do not use the words final, guaranteed or approved. "
          "Be specific: state the facts an analyst needs by using {gap_amount} and at least two more placeholders from the card's must_use list, each in a "
          "sentence that says what it is. Do not suggest actions: the system adds the next-step line.")


def messages(card: dict) -> list[dict]:
    ex = json.dumps({"text": cards.example_text(card, False)})
    system = SYSTEM + " For this rule: " + fields.guidance(card) + " Use ONLY the placeholders listed in the card. Example for this card: " + ex
    return [{"role": "system", "content": system},
            {"role": "user", "content": "Card:\n" + json.dumps(cards.model_view(card), separators=(",", ":"))}]


def check_text(raw: str, card: dict, cfg: dict, library: list[dict], feature: str = FEATURE) -> dict:
    """All checks on a model text with placeholders: render, banned claims, comparison, clause. Returns {check: [errors]} (all empty = pass)."""
    allowed = set(card["values"])
    res = llm.check_all(raw, allowed, set(card["figures"]), cfg["banned_claims"])
    rendered = llm.fill(raw, {p: card["values"].get(p, "{" + p + "}") for p in llm.placeholders(raw)})     # unknown placeholders stay as written
    res["clause"] = clauses.clause_errors(raw, rendered, card, library)
    res["coverage"] = coverage(llm.used_fields(raw), card, feature)
    return res


def coverage(used, card: dict, feature: str) -> list[str]:
    """Explainer: gap_amount plus at least explain_extra_min more of the rule's fields. Draft: every field of the rule."""
    ef = fields.load_fields()
    req = fields.required(card, ef)
    if feature == "draft":
        return llm.coverage_errors(used, req)
    return llm.coverage_errors(used, req, must=fields.explain_must(card), min_extra=ef["params"]["explain_extra_min"])


def check_shown(text: str, card: dict, cfg: dict, library: list[dict], feature: str = FEATURE) -> dict:
    """The checks on text a person sees: no placeholder or brace left, every number is on the card, no banned wording, every comparison
    carries a figure, and any clause mentioned is the card's."""
    import re
    return {"render": ([] if not re.search(r"[{}]", text) and llm.number_check(text, card["values"])[0] else ["unresolved placeholder or number not on the card"]),
            "banned": llm.banned_errors(text, cfg["banned_claims"]), "comparison": llm.comparison_errors(text),
            "clause": clauses.clause_errors("", text, card, library),
            "coverage": coverage(llm.rendered_fields(text, card["values"]), card, feature)}


def explain(card: dict, llm_cfg: dict, cfg: dict, library: list[dict], log, client=None, request_id: str | None = None) -> dict:
    """{'text' (shown), 'source': 'llm'|'fallback', 'reason', 'template' (model text with placeholders), 'checks', 'needs_human', 'attempts'}."""
    b = cfg["budgets"][FEATURE]
    seen = {}

    def validate(parsed):
        raw = parsed.get("text") if isinstance(parsed, dict) else None
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError('the reply must be {"text": "..."}')
        seen["raw"] = raw.strip()
        seen["checks"] = check_text(seen["raw"], card, cfg, library)
        return [e for errs in seen["checks"].values() for e in errs]

    res = llm.run_policy(FEATURE, [(b["tier"], False)], lambda _e: messages(card), validate, llm_cfg, log, client=client,
                         request_id=request_id, max_out=b["tokens_out"])
    raw, checks = seen.get("raw"), seen.get("checks") or {}
    if res.ok:
        shown = T.shown_explanation(llm.fill(raw, card["values"]), card)
        post = check_shown(shown, card, cfg, library)
        if not any(post.values()):
            return {"text": shown, "source": "llm", "reason": None, "template": raw, "checks": checks, "needs_human": False}
        checks = {k: checks.get(k, []) + post[k] for k in post}
    reason = res.error or "; ".join(e for errs in checks.values() for e in errs) or "no reply"
    return {"text": T.fallback_explanation(card), "source": "fallback", "reason": reason, "template": raw, "checks": checks,
            "needs_human": bool(checks.get("clause"))}
