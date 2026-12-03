"""U1-4a.3: case cards, explainer, draft note and the deterministic checks (fake serving client, no network)."""
import json
import re
from types import SimpleNamespace as NS

import pandas as pd
import pytest

from core import llm
from uc1_ad_revenue.explain import cards as C, clauses as CL, draft as D, explainer as E, judge as J, runner, sets, text as T
from uc1_ad_revenue.explain.config import load_clauses, load_explain_config

CFG, LIB = load_explain_config(), load_clauses()
LLM = llm.load_llm_config()


def base_row(code="L1", **kw):
    cl = next(c for c in LIB if c["applies_code"] == code)
    ev = {"L1": {"booked_units": 1000000, "delivered_units": 930000, "delivery_pct": 93.0, "net_unit": 0.01},
          "underpaid": {"invoice_id": "INV-1", "billed": 500.0, "paid": 450.0}}.get(code, {"booked_units": 100, "delivered_units": 90})
    r = dict(finding_id="F1", order_line_id="ORD-1001-01", invoice_period="2027-02-01", gap_code=code, band="red", gap_amt=700.0, recoverable_amt=490.0,
             priority_score=300.0, age_days=33, evidence=json.dumps(ev), invoice_id="INV-1" if code == "underpaid" else None, billed=9000.0, billable=9700.0,
             paid=9000.0, advertiser_name="Zorblax North", channel="ctv", billing_basis="1p", clause_id=cl["clause_id"], section_ref=cl["section_ref"],
             clause_title=cl["title"], clause_summary=cl["summary"], offers_makegood=cl["offers_makegood"], case_key="ORD-1001-01")
    r.update(kw)
    return pd.DataFrame([r])


def card(code="L1"):
    ev = pd.DataFrame([{"kind": "invoice_line", "row_id": "IL-9", "order_line_id": "ORD-1001-01", "invoice_period": "2027-02-01", "invoice_id": "INV-1", "amount": 9000.0}])
    return C.build_card(base_row(code), ev)


class Fake:
    def __init__(self, *texts):
        self.texts, self.i = list(texts), 0
        self.chat = NS(completions=NS(create=self.create))

    def create(self, **kw):
        t = self.texts[min(self.i, len(self.texts) - 1)]
        self.i += 1
        return NS(choices=[NS(message=NS(content=json.dumps({"text": t})))], usage=NS(prompt_tokens=700, completion_tokens=90))


GOOD = "The order and the delivery reports disagree for {line_id} in {invoice_period}. Delivery was short by {short_units} units, so {gap_amount} is at stake. See {clause_id}."


def test_card_fields_and_model_view_has_no_numbers():
    c = card()
    v = c["values"]
    assert v["gap_amount"] == "$700.00" and v["booked_units"] == "1,000,000" and v["short_units"] == "70,000" and v["pct_delivered"] == "93.0%"
    assert v["invoice_period"] == "February 2027" and v["days_since_period_end"] == "33" and v["evidence_1"] == "IL-9"
    assert c["direction"] == {"delivery": "short", "billing": "none"} and len(c["systems_disagree"]) == 2
    assert c["clause"]["clause_id"] == "C-DEL-01" and c["clause"]["makegood_first"] is True
    assert not re.search(r"\d", re.sub(r"evidence(_amount)?_\d", "", json.dumps(C.model_view(c))))      # the model sees words and placeholder names only


def test_checks_render_clause_banned_comparison():
    c = card()
    ok = E.check_text(GOOD, c, CFG, LIB)
    assert not any(ok.values())
    assert E.check_text("Delivery was short by 70 units.", c, CFG, LIB)["render"]                       # a digit
    assert E.check_text("See {not_on_card}.", c, CFG, LIB)["render"]                                    # placeholder not on the card
    assert E.check_text("This follows {clause_id} and C-PAY-01.", c, CFG, LIB)["clause"]               # another clause id
    assert E.check_text("The text is final for {gap_amount}.", c, CFG, LIB)["banned"]
    assert E.check_text("We have credited {gap_amount}.", c, CFG, LIB)["banned"]
    assert E.check_text("Your error cost {gap_amount}.", c, CFG, LIB)["banned"]
    assert E.check_text("Delivery was short of the booking. The gap is {gap_amount}.", c, CFG, LIB)["comparison"]
    assert not E.check_text("Delivery was short by {short_units}.", c, CFG, LIB)["comparison"]
    assert llm.comparison_errors("Sales run ahead of peers. See {x}.", {"x"}) and not llm.comparison_errors("Sales run ahead by {x}.", {"x"})
    assert CL.clause_errors("", "Per Section 5.2 of the terms.", c, LIB)                                 # another section reference


def test_fallback_passes_every_shown_check_for_every_rule_code():
    for code in C.LABELS:
        c = C.build_card(base_row(code))
        t = T.fallback_explanation(c)
        assert not any(E.check_shown(t, c, CFG, LIB).values()), (code, t, E.check_shown(t, c, CFG, LIB))


def test_explainer_llm_path_and_fallbacks():
    c, log = card(), llm.CallLog(LLM)
    out = E.explain(c, LLM, CFG, LIB, log, client=Fake(GOOD))
    assert out["source"] == "llm" and "$700.00" in out["text"] and "{" not in out["text"]
    assert log.rows[-1]["outcome"] == "ok" and log.rows[-1]["tier"] == "small"
    for bad in ("Delivery was short by 70,000 units.", "It is final. Delivery was short by {short_units}.", "See C-PAY-01 and {clause_id}. Short by {short_units}.",
                "Delivery was lower than booked."):
        out = E.explain(c, LLM, CFG, LIB, log, client=Fake(bad))
        assert out["source"] == "fallback" and out["text"] == T.fallback_explanation(c) and out["reason"]
    assert E.explain(c, LLM, CFG, LIB, log, client=Fake("See C-PAY-01. Short by {short_units}."))["needs_human"]


def test_draft_adds_closing_lines_by_code_and_withholds_on_failure():
    c, log = card(), llm.CallLog(LLM)
    good = ("Our records for {line_id} in {invoice_period} show a difference of {short_units} units. We would like to offer a makegood so the line can reach its booked units. "
            "Could you confirm or share your report? The amount involved is {gap_amount}.")
    out = D.draft(c, LLM, CFG, LIB, log, client=Fake(good))
    assert out["status"] == "draft" and out["text"].endswith("DRAFT for internal review. Not sent.") and "Reference: C-DEL-01, Section 4.1." in out["text"]
    assert log.rows[-1]["tier"] == "mid"
    assert D.draft(c, LLM, CFG, LIB, log, client=Fake(good + " This is guaranteed."))["status"] == "withheld"
    model_closing = D.draft(c, LLM, CFG, LIB, log, client=Fake(good + " DRAFT for internal review. Not sent."))      # the model adding the marker is not trusted: code adds it once
    assert model_closing["text"].count("DRAFT for internal review. Not sent.") == 2 or model_closing["status"] == "withheld"
    no_mg = C.build_card(base_row("L11"))
    assert D.draft(no_mg, LLM, CFG, LIB, log, client=Fake("We can offer a makegood. Amount {gap_amount}."))["status"] == "withheld"   # makegood not allowed by the clause


def test_sets_and_judge():
    base = pd.concat([base_row("L1", case_key=f"ORD-{i}", order_line_id=f"ORD-{i}", priority_score=100.0 - i) for i in range(6)])
    cs = C.build_cards(base)
    assert [x["case_key"] for x in cs] == [f"ORD-{i}" for i in range(6)]            # highest priority first
    gate = sets.select_gate(cs, [cs[0], cs[1]], 3)
    assert [x["case_key"] for x in gate] == ["ORD-2", "ORD-3", "ORD-4"]             # dev cases are never in the gate set
    log = llm.CallLog(LLM)
    res = runner.run_cases(gate, LLM, CFG, LIB, log, client=Fake(GOOD))
    exp = {(c["case_key"], "L1"): "C-DEL-01" for c in gate}
    j = J.judge(res, CFG, LIB, exp)
    assert j["metrics"]["render_pass"] == 1.0 and j["metrics"]["clause_correct"] == 1.0 and j["metrics"]["banned_shown"] == 0
    assert j["gates"]["explain_fallback"] and j["gates"]["draft_withheld"] and j["metrics"]["shown_texts"] == 6
    rows = J.eval_rows("gate", j, res)
    assert {r[1] for r in rows} == {"llm_explain", "llm_draft"} and all(r[4] in ("met", "missed") for r in rows)
    assert len(runner.usage(log.rows, CFG)) == 2 and runner.latency(log.rows)["n"] == len(log.rows)


def test_dev_set_is_complete_and_written_from_truth():
    dev = sets.load_dev(CFG)
    assert len(dev) == 20 and {d["code"] for d in dev} == set(C.LABELS)
    cl = {c["applies_code"]: c["clause_id"] for c in LIB}
    assert all(d["clause_id"] == cl[d["code"]] and d["expected_gap_amt"] > 0 for d in dev)


def test_budgets_and_tiers_in_config():
    assert CFG["budgets"]["explain"] == {"tier": "small", "tokens_in": 1200, "tokens_out": 200}
    assert CFG["budgets"]["draft"] == {"tier": "mid", "tokens_in": 2500, "tokens_out": 500}
    assert LLM["tiers"]["small"]["endpoint"] == "databricks-gpt-oss-20b" and LLM["tiers"]["mid"]["endpoint"] == "databricks-gpt-oss-120b"
    # the prompts fit their input budgets (4 characters per token, card included)
    for mod, key in ((E, "explain"), (D, "draft")):
        n = sum(len(m["content"]) for m in mod.messages(card())) / 4
        assert n < CFG["budgets"][key]["tokens_in"] * 0.8, (key, n)
