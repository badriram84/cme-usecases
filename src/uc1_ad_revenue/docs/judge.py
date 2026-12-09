"""The docs suite of uc1_llm_eval: accuracy against generator truth, the review queue, provenance re-check, and token / latency usage of the doc_parse calls.
Gates (set before the run): header_exact >= 0.98, line_amount_exact >= 0.95, queue holds every document-error PDF and no other, 0 trusted values
whose text is not on the page, 0 L13 findings from queued PDFs, per call <= 2500 tokens in and <= 1600 out (the highest cap in the chain)."""
import json
from pathlib import Path

from uc1_ad_revenue import scoring_docs as SD
from uc1_ad_revenue.docs import normalize as N, text_extract as X

BUDGET = {"tokens_in": 2500, "tokens_out": 1600}      # out = the highest cap in the docs.yaml chain


def provenance_recheck(lines, pdf_dir: Path) -> int:
    """Trusted lines whose copied strings are NOT all in the PDF's text read again here (must be 0)."""
    bad, cache = 0, {}
    for r in lines.itertuples():
        t = cache.get(r.doc_file)
        if t is None:
            t = cache[r.doc_file] = N.squash(X.read_text((pdf_dir / r.doc_file).read_bytes())[0])
        bad += any(N.squash(p) not in t for p in str(r.source_text).split(" | "))
    return bad


def usage(calls: list[dict]) -> dict:
    lat = sorted(c["latency_ms"] for c in calls if c["tokens_out"] > 0)
    return {"calls": len(calls), "tiers": {t: sum(c["tier"] == t for c in calls) for t in sorted({c["tier"] for c in calls})},
            "tokens_in_max": max((c["tokens_in"] for c in calls), default=0), "tokens_out_max": max((c["tokens_out"] for c in calls), default=0),
            "tokens_in": sum(c["tokens_in"] for c in calls), "tokens_out": sum(c["tokens_out"] for c in calls),
            "failed_calls": sum(c.get("outcome", "ok") != "ok" for c in calls), "est_dbu": round(sum(c["est_dbu"] or 0 for c in calls), 6), "est_cost": round(sum(c["est_cost"] or 0 for c in calls), 4),
            "latency_median_ms": lat[len(lat) // 2] if lat else 0, "latency_p95_ms": lat[int(0.95 * (len(lat) - 1))] if lat else 0}


def judge(docs_truth, lines_truth, planted, docs, lines, queue, l13, calls, pdf_dir: Path) -> dict:
    acc = SD.accuracy(docs_truth, lines_truth, docs, lines, queue, planted)
    u = usage(calls)
    qfiles = set(queue["doc_file"])
    from_q = sum(1 for e in l13["evidence"] if json.loads(e).get("doc_file") in qfiles)
    prov_bad = provenance_recheck(lines, pdf_dir) + int((~lines["checks_passed"].astype(bool)).sum())
    g = {"header_exact": (acc["header_exact"] or 0) >= SD.GATES["header_exact"], "line_amount_exact": (acc["line_amount_exact"] or 0) >= SD.GATES["line_amount_exact"],
         "queue_exact": acc["queued_ok"] == acc["queued_expected"] and not acc["queued_unexpected"], "findings_from_queued_docs_0": from_q == 0,
         "values_without_provenance_0": prov_bad == 0, "per_call_in_within_budget": u["tokens_in_max"] <= BUDGET["tokens_in"],
         "per_call_out_within_budget": u["tokens_out_max"] <= BUDGET["tokens_out"]}
    reasons = queue["reason"].value_counts().to_dict()
    u["read_by"] = {k: int(v) for k, v in lines["read_by"].value_counts().to_dict().items()} if len(lines) else {}
    rows = [("llm", "docs", "gate", code, "met" if ok else "missed", int(n), int(k), int(k), float(k / n) if n else None, None, 0.0, 0.0)
            for code, ok, n, k in (("header_exact", g["header_exact"], acc["header_n"], acc["header_ok"]), ("line_amount_exact", g["line_amount_exact"], acc["line_n"], acc["line_ok"]),
                                   ("queue_exact", g["queue_exact"], acc["queued_expected"], acc["queued_ok"]), ("findings_from_queued_docs_0", g["findings_from_queued_docs_0"], 0, from_q),
                                   ("values_without_provenance_0", g["values_without_provenance_0"], len(lines), prov_bad),
                                   ("per_call_tokens", g["per_call_in_within_budget"] and g["per_call_out_within_budget"], len(calls), u["tokens_in_max"]))]
    return {"acc": acc, "usage": u, "gates": g, "queue_reasons": reasons, "rows": rows, "all_met": all(g.values()), "from_queued": from_q, "prov_bad": prov_bad}
