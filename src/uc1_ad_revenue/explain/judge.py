"""Gate scoring for the explainer and the draft note. Pure functions over the per-case outputs; thresholds come from config/uc1/explain.yaml."""
from uc1_ad_revenue.explain import explainer


def rate(n, d):
    return (n / d) if d else None


def judge(results: list[dict], cfg: dict, library: list[dict], expected_clause: dict) -> dict:
    """results: one dict per case with card, explain (explainer output) and optionally draft. expected_clause: {(case_key, rule_code): clause_id}
    from the generator truth code, never from the engine. Returns the metrics and each gate as met / missed."""
    shown = [(r, "explain", r["explain"]["text"]) for r in results] + [(r, "draft", r["draft"]["text"]) for r in results if r.get("draft") and r["draft"]["text"]]
    post = [explainer.check_shown(t, r["card"], cfg, library, "draft" if kind == "draft" else "explain") for r, kind, t in shown]
    outs = [(r, r["explain"]) for r in results] + [(r, r["draft"]) for r in results if r.get("draft")]
    ok_clause = [r["card"]["clause"]["clause_id"] == expected_clause.get((r["card"]["case_key"], r["card"]["rule_code"]), r["card"]["clause"]["clause_id"])
                 and not o["checks"].get("clause") for r, o in outs]
    n_exp = len(results)
    n_draft = sum(1 for r in results if r.get("draft"))
    m = {"cases": n_exp, "shown_texts": len(shown),
         "render_pass": rate(sum(not p["render"] for p in post), len(post)),
         "coverage_pass": rate(sum(not p["coverage"] for p in post), len(post)),
         "clause_correct": rate(sum(ok_clause), len(ok_clause)),
         "explain_fallback": rate(sum(r["explain"]["source"] == "fallback" for r in results), n_exp),
         "draft_withheld": rate(sum(r["draft"]["status"] == "withheld" for r in results if r.get("draft")), n_draft),
         "banned_shown": sum(bool(p["banned"]) for p in post), "comparison_shown": sum(bool(p["comparison"]) for p in post),
         "needs_human": sum(o["needs_human"] for _, o in outs)}
    g = cfg["gates"]
    gates = {"render_pass": (m["render_pass"] or 0) >= g["render_pass_min"],
             "coverage_pass": (m["coverage_pass"] or 0) >= g["coverage_pass_min"],
             "clause_correct": (m["clause_correct"] or 0) >= g["clause_correct_min"],
             "explain_fallback": (m["explain_fallback"] or 0) <= g["fallback_or_withheld_max"],
             "draft_withheld": (m["draft_withheld"] or 0) <= g["fallback_or_withheld_max"],
             "banned_shown": m["banned_shown"] <= g["banned_shown_max"], "comparison_shown": m["comparison_shown"] <= g["comparison_shown_max"]}
    return {"metrics": m, "gates": gates, "all_met": all(gates.values())}


def eval_rows(set_name: str, j: dict, results: list[dict]) -> list[tuple]:
    """eval_results rows (STAGE_DDL of uc1_score): suites llm_explain and llm_draft, segment = set, code = metric; planted = cases, found = passing,
    recall = the metric rate, precision = null; the gate verdict is in truth_source (met / missed / info)."""
    m, g = j["metrics"], j["gates"]
    n = m["cases"]
    n_draft = sum(1 for r in results if r.get("draft"))

    def row(suite, code, planted, found, val, gate):
        verdict = "info" if set_name == "dev" else ("met" if g[gate] else "missed")
        return ("llm", suite, set_name, code, verdict, planted, found, found, None if val is None else float(val), None, 0.0, 0.0)
    return [row("llm_explain", "render_pass", m["shown_texts"], round((m["render_pass"] or 0) * m["shown_texts"]), m["render_pass"], "render_pass"),
            row("llm_explain", "coverage_pass", m["shown_texts"], round((m["coverage_pass"] or 0) * m["shown_texts"]), m["coverage_pass"], "coverage_pass"),
            row("llm_explain", "clause_correct", n + n_draft, round((m["clause_correct"] or 0) * (n + n_draft)), m["clause_correct"], "clause_correct"),
            row("llm_explain", "fallback", n, round((m["explain_fallback"] or 0) * n), m["explain_fallback"], "explain_fallback"),
            row("llm_draft", "withheld", n_draft, round((m["draft_withheld"] or 0) * n_draft), m["draft_withheld"], "draft_withheld"),
            row("llm_explain", "banned_shown", m["shown_texts"], m["banned_shown"], m["banned_shown"], "banned_shown"),
            row("llm_explain", "comparison_shown", m["shown_texts"], m["comparison_shown"], m["comparison_shown"], "comparison_shown")]
