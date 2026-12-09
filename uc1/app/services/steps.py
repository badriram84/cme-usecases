"""The smoke steps, shared by the Diagnostics page (runs as the app's identity) and the uc1_app_smoke job (runs as the user): the same service calls
the pages make, end to end. Each step returns an info string or raises. The run id prefixes every llm_calls request_id so the rows can be counted."""
import time
import uuid

from services import cases, lakebase, llm, warehouse
from core import appsupport
from uc1_ad_revenue.explain import explainer as E
from uc1_ad_revenue.explain.config import load_clauses, load_explain_config


def build(who: str, run: str | None = None):
    run = run or f"smoke:{uuid.uuid4().hex[:8]}"
    ctx: dict = {"rows": []}

    def s_queue():
        q = cases.queue()
        ctx["q"], ctx["top"] = q, q.iloc[0]
        t = cases.totals(q)
        return f"{t['cases']} cases, recoverable ${t['recoverable']:,.2f}; top {ctx['top']['case_id']} ({ctx['top']['rule_code']}, {ctx['top']['advertiser']})"

    def s_open():
        # the top case of each kind the demo uses is not needed here; open the top case and check the card is complete
        c = cases.card(ctx["top"]["case_id"])
        ctx["card"] = c
        if not c["clause"]["clause_id"] or not c["values"].get("gap_amount"):
            raise RuntimeError("card is missing its clause or gap amount")
        return f"{c['rule_code']} {c['band']}, {c['n_findings']} month(s), {len(c['evidence'])} evidence rows, clause {c['clause']['clause_id']}"

    def s_l13():
        q = ctx["q"]
        rows = q[q["rule_code"] == "L13"]
        if rows.empty:
            raise RuntimeError("no L13 case in the queue (run uc1_doc_parse, then uc1_build)")
        c = cases.card(rows.iloc[0]["case_id"])
        side = cases.l13_side_by_side(c)
        if side.empty or not (side["differs"] != "").any():
            raise RuntimeError("L13 case has no differing PDF line to show")
        r = side[side["differs"] != ""].iloc[0]
        ctx["l13"] = c
        return f"{c['case_id']} {c['band']} gap {str(c['values']['gap_amount']).replace(chr(36) * 2, chr(36))}: {len(side)} PDF line(s) from {r.doc_file}, line {int(r.line_no)} differs ({r.differs}), source '{str(r.source_text)[:50]}'"

    def s_template():
        t = cases.template(ctx["card"])
        bad = {k: v for k, v in E.check_shown(t["text"] + " " + t["next_step"], ctx["card"], load_explain_config(), load_clauses()).items() if v}
        if bad:
            raise RuntimeError(f"template failed checks: {bad}")
        return f"{len(t['text'])} chars, next step: {t['next_step'][:60]}"

    def s_rephrase():
        r = llm.rephrase(ctx["card"], "small", f"{run}:rephrase")
        ctx["rows"] += r["rows"]
        return f"[{r['source']}] tries {r['tries']}, {r['seconds']}s, tokens {sum(x['tokens_in'] + x['tokens_out'] for x in r['rows'])}" + (f", reason: {r['reason'][:80]}" if r["reason"] else "")

    def s_draft():
        d = llm.draft(ctx["card"], f"{run}:draft")
        ctx["rows"] += d["rows"]
        if d["status"] != "draft":
            raise RuntimeError(f"draft withheld: {d['reason']}")
        ctx["draft"] = d["text"]
        v = lakebase.add_draft_version(ctx["top"]["case_id"] + f"#{run}", d["text"], "model", who)
        return f"draft {len(d['text'])} chars saved as version {v}, {d['seconds']}s"

    def s_edit():
        cid = ctx["top"]["case_id"] + f"#{run}"
        v = lakebase.add_draft_version(cid, ctx["draft"] + "\n(edited in smoke)", "edited", who)
        vs = lakebase.drafts(cid)
        if [x["version"] for x in vs] != [1, 2] or vs[0]["source"] != "model":
            raise RuntimeError(f"expected versions 1 (model) and 2 (edited), got {[(x['version'], x['source']) for x in vs]}")
        return f"edit saved as version {v}; version 1 unchanged"

    def s_decide():
        cid = ctx["top"]["case_id"] + f"#{run}"
        did = lakebase.record_decision(cid, "needs_info", f"{run} smoke check", who)
        if lakebase.states().get(cid, (None,))[0] != "needs_info":
            raise RuntimeError("case state not updated")
        return f"decision {did} recorded, state needs_info (smoke case id; real cases untouched)"

    def s_ledger():
        st = cases.stages()
        q = ctx["q"]
        return " > ".join(f"{k} ${v:,.0f}" for k, v in st) + f"; {len(cases.recoverable_by(q, 'rule_code'))} rule codes, {len(cases.recoverable_by(q, 'advertiser'))} advertisers"

    def s_calls():
        c = warehouse.count_calls(run)
        ctx["usage"] = c
        if c["n"] < len(ctx["rows"]) or not c["n"]:
            raise RuntimeError(f"llm_calls has {c['n']} rows for {run}, expected {len(ctx['rows'])}")
        return f"{c['n']} llm_calls rows, tokens in {c['tokens_in']} out {c['tokens_out']}, est_dbu {c['est_dbu']:.6f}, est_cost ${c['est_cost']:.6f}"

    steps = [("load the queue", s_queue), ("open the top case", s_open), ("open one L13 (PDF) case", s_l13), ("render the template explanation", s_template), ("Rephrase once", s_rephrase),
             ("generate one draft", s_draft), ("save an edited draft version", s_edit), ("record a decision", s_decide), ("load the ledger summary", s_ledger),
             ("confirm llm_calls rows", s_calls)]
    return steps, ctx, run


def page_timings(ctx: dict) -> list[tuple[str, float, float]]:
    """First load (cache cleared) and cached seconds for the service calls behind each page."""
    cid = ctx["top"]["case_id"]
    pages = {"Queue": lambda: (cases.queue(), lakebase.states()), "Case": lambda: (cases.card(cid), lakebase.drafts(cid), lakebase.decisions(cid)),
             "Ledger summary": lambda: (cases.stages(), cases.recoverable_by(cases.queue(), "rule_code")), "Usage": lambda: warehouse.usage_totals()}
    out = []
    for name, fn in pages.items():
        appsupport.clear()
        t0 = time.perf_counter(); fn(); first = time.perf_counter() - t0
        t0 = time.perf_counter(); fn(); again = time.perf_counter() - t0
        out.append((name, first, again))
    return out


def cold_start() -> list[tuple[str, float]]:
    """One-time costs of a new session (SDK sign-in, Lakebase token and connection), timed before anything is cached."""
    out = []
    for name, fn in (("SDK sign-in", warehouse.client), ("Lakebase connect", lakebase.conn)):
        t0 = time.perf_counter(); fn(); out.append((name, time.perf_counter() - t0))
    return out
