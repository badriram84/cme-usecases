"""Run the explainer and the draft note over a list of cards with a small worker pool (core calls with backoff), and summarize latency and usage."""
from concurrent.futures import ThreadPoolExecutor

from uc1_ad_revenue.explain import draft as D, explainer as E


def run_cases(cards: list[dict], llm_cfg: dict, cfg: dict, library: list[dict], log, client=None, drafts: bool = True) -> list[dict]:
    """One result per card: {'card', 'explain', 'draft'}. Drafts only for the top `top_n_draft` cards by priority (cards must be sorted high to low)."""
    n_draft = cfg["top_n_draft"] if drafts else 0

    def one(i_card):
        i, card = i_card
        rid = f"{card['case_key']}:{card['rule_code']}"
        out = {"card": card, "explain": E.explain(card, llm_cfg, cfg, library, log, client=client, request_id=rid)}
        if i < n_draft:
            out["draft"] = D.draft(card, llm_cfg, cfg, library, log, client=client, request_id=rid)
        return out
    with ThreadPoolExecutor(cfg["workers"]) as ex:
        return list(ex.map(one, enumerate(cards)))


def latency(rows: list[dict]) -> dict:
    """Per-call latency (ms) over calls that returned tokens: median and p95."""
    lat = sorted(r["latency_ms"] for r in rows if r["tokens_out"] > 0)
    if not lat:
        return {"n": 0, "median_ms": 0, "p95_ms": 0, "max_ms": 0}
    return {"n": len(lat), "median_ms": lat[len(lat) // 2], "p95_ms": lat[int(0.95 * (len(lat) - 1))], "max_ms": lat[-1]}


def usage(rows: list[dict], cfg: dict) -> list[dict]:
    """Per feature: calls, tier mix, mean and max tokens per call against the budget, totals, est_dbu and est_cost."""
    out = []
    for feat in sorted({r["feature"] for r in rows}):
        rs = [r for r in rows if r["feature"] == feat]
        b = cfg["budgets"].get(feat, {})
        out.append({"feature": feat, "calls": len(rs), "tiers": {t: sum(r["tier"] == t for r in rs) for t in sorted({r["tier"] for r in rs})},
                    "tokens_in_mean": round(sum(r["tokens_in"] for r in rs) / len(rs)), "tokens_in_max": max(r["tokens_in"] for r in rs), "budget_in": b.get("tokens_in"),
                    "tokens_out_mean": round(sum(r["tokens_out"] for r in rs) / len(rs)), "tokens_out_max": max(r["tokens_out"] for r in rs), "budget_out": b.get("tokens_out"),
                    "tokens_in": sum(r["tokens_in"] for r in rs), "tokens_out": sum(r["tokens_out"] for r in rs),
                    "est_dbu": round(sum(r["est_dbu"] or 0 for r in rs), 6), "est_cost": round(sum(r["est_cost"] or 0 for r in rs), 4)})
    return out
