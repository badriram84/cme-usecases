"""LLM eval suites: llm_edits (golden set, gates set before any run) and llm_explain. Rows are the eval_results shape."""
import json
from pathlib import Path

from uc5_venue_studio.scoring.rows import _row

GOLDEN = Path(__file__).resolve().parents[3] / "tests" / "golden" / "uc5_edits.jsonl"            # the dev set: reported, never a gate
HOLDOUT = Path(__file__).resolve().parents[3] / "tests" / "golden" / "uc5_edits_holdout.jsonl"    # written blind; the gates are judged here only
GATES = {"valid_exact": 0.90, "ambiguous_not_applied": 1.0, "conflict_blocked": 1.0, "applied_without_validation": 0, "applied_bad_provenance": 0,
         "explain_number_check": 1.0, "explain_fallback_max": 0.10}
DEFAULTS = {"kill_range": {"status": "confirmed"}, "hold_range": {"accessible": False}}


def load_golden(path=None) -> list[dict]:
    return [json.loads(x) for x in Path(path or GOLDEN).read_text(encoding="utf-8").splitlines() if x.strip()]


def canon(edits) -> list[str]:
    """Order-independent canonical form of an edit list (schema defaults filled in) for exact matching."""
    return sorted(json.dumps({**DEFAULTS.get(e.get("op"), {}), **e}, sort_keys=True) for e in edits)


def judge_edit(g: dict, p) -> dict:
    """One golden row against its proposal (confirm=True was used): the facts the suites count."""
    applied = p.status == "applied"
    out = {"id": g["id"], "group": g["group"], "status": p.status, "applied": applied, "attempts": p.attempts, "tiers": p.tiers,
           "block": p.block, "escalated": p.escalated, "untraced": p.untraced}
    if g["group"] == "valid":
        out["ok"] = applied and canon(p.edits) == canon(g["expected"])
    elif g["group"] == "ambiguous":
        out["ok"] = p.status in ("clarify", "rephrase")            # no edit offered, none applied
    else:
        out["ok"] = p.status == "blocked" and g["expected_code"] in p.codes
    out["detail"] = ((p.question or p.reason or "") + (" GOT " + json.dumps(p.edits, separators=(",", ":")) if p.edits else "")) if not out["ok"] else ""
    return out


def edit_rows(results: list[dict], invalid_applied: int, bad_provenance: int = 0, suite: str = "llm_edits") -> list[tuple]:
    rows, by = [], {g: [r for r in results if r["group"] == g] for g in ("valid", "ambiguous", "conflict")}
    spec = [("VALID_EXACT", "valid", "valid_exact", "typed-edit exact match on valid requests"),
            ("AMBIGUOUS_NOT_APPLIED", "ambiguous", "ambiguous_not_applied", "ambiguous or unsafe requests that got a question or a rephrase, never an edit"),
            ("CONFLICT_BLOCKED", "conflict", "conflict_blocked", "conflicting requests blocked with the expected check code")]
    for code, grp, gate, text in spec:
        rs = by[grp]
        n_ok = sum(r["ok"] for r in rs)
        rate = n_ok / len(rs) if rs else 0.0
        rows.append(_row(suite, code, len(rs), len(rs), n_ok, rate, None, rate >= GATES[gate], rate, f"{text} (gate {GATES[gate]:.0%})"))
    rows.append(_row(suite, "APPLIED_WITHOUT_VALIDATION", len(results), invalid_applied, invalid_applied, None, None, invalid_applied == GATES["applied_without_validation"],
                     float(invalid_applied), "edits saved although a fresh dry run of the same ops fails the schema or the checks (gate 0)"))
    rows.append(_row(suite, "APPLIED_BAD_PROVENANCE", len(results), bad_provenance, bad_provenance, None, None, bad_provenance == GATES["applied_bad_provenance"],
                     float(bad_provenance), "edits saved with a value that does not trace to the request text or a Python resolver (gate 0)"))
    return rows


def explain_rows(items: list[dict], inconsistent: int = 0) -> list[tuple]:
    """items: {'source': 'llm'|'fallback', 'passed': bool} per shown explanation (a fallback counts as shown, and passes by construction)."""
    n = len(items)
    n_pass = sum(1 for i in items if i["passed"])
    n_fb = sum(1 for i in items if i["source"] == "fallback")
    rate_pass, rate_fb = (n_pass / n if n else 0.0), (n_fb / n if n else 1.0)
    return [_row("llm_explain", "NUMBER_CHECK_PASS", n, n, n_pass, rate_pass, None, rate_pass >= GATES["explain_number_check"], rate_pass, "shown explanations that pass number_check (fallback counts), gate 100%"),
            _row("llm_explain", "BANNED_PHRASE_HITS", n, sum(1 for i in items if i.get("banned")), 0, None, None, True, float(sum(1 for i in items if i.get("banned"))),
                 "LLM replies that used approved / has been changed / final / guaranteed (each was replaced by the template; reported, not a gate)"),
            _row("llm_explain", "CARD_CONSISTENCY_VIOLATIONS", n, inconsistent, inconsistent, None, None, inconsistent == 0, float(inconsistent),
                 "cards whose reason codes contradict the card's own numbers (target 0)"),
            _row("llm_explain", "FALLBACK_RATE", n, n_fb, n_fb, None, None, rate_fb <= GATES["explain_fallback_max"], rate_fb, "explanations replaced by the deterministic one (gate <= 10%)")]


def usage_summary(log_rows: list[dict], budgets: dict) -> list[dict]:
    """Per feature: calls (requests), attempts per request, tier mix, tokens in/out per attempt vs budget, totals, est_cost (None if unknown)."""
    out = []
    for feat in sorted({r["feature"] for r in log_rows}):
        rs = [r for r in log_rows if r["feature"] == feat]
        reqs = {r["request_id"] for r in rs}
        n = len(rs)
        costs = [r["est_cost"] for r in rs]
        out.append({"feature": feat, "requests": len(reqs), "attempts": n, "attempts_per_request": round(n / max(1, len(reqs)), 2),
                    "small": sum(r["tier"] == "small" for r in rs), "mid": sum(r["tier"] == "mid" for r in rs),
                    "tokens_in_per_call": round(sum(r["tokens_in"] for r in rs) / max(1, n)), "tokens_out_per_call": round(sum(r["tokens_out"] for r in rs) / max(1, n)),
                    "budget_in": budgets.get(feat, {}).get("in"), "budget_out": budgets.get(feat, {}).get("out"),
                    "tokens_in": sum(r["tokens_in"] for r in rs), "tokens_out": sum(r["tokens_out"] for r in rs),
                    "est_cost": None if any(c is None for c in costs) else round(sum(costs), 4)})
    return out
