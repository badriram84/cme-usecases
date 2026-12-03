"""U5-4b.2: explanations with placeholders. The model writes {"text": "..."} with placeholders; Python fills them; failures show the template."""
import json
from types import SimpleNamespace

import pytest

from core import llm
from uc5_venue_studio.llm import explain as E
from uc5_venue_studio.llm.cards import build_card
from uc5_venue_studio.llm.explain_text import APPROVAL_LINE, deterministic_explanation

CFG = llm.load_llm_config()
SIG = {"section": "212", "direction": "decrease", "raw_change_pct": -13.4, "change_pct": -10.0, "reason_codes": "PACE_BEHIND,GUARDRAIL_CAPPED",
       "pace_ratio": 0.62, "resale_ratio": 0.91, "current_face": 118.0, "recommended_face": 106.2}
CARD = build_card(SIG, {"dow": "Tue"}, 14, 10)
GOOD = "Section {section} is selling slower than comparable sections, so the price goes down from {current_price} to {recommended_price}."


def _client(text, calls=None):
    def create(**kw):
        (calls if calls is not None else []).append(kw)
        msg = SimpleNamespace(content=text)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)], usage=SimpleNamespace(prompt_tokens=300, completion_tokens=60))
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def _run(text):
    log = llm.CallLog(CFG)
    return E.explain(CARD, CFG, log, client=_client(json.dumps({"text": text}))), log


def test_card_has_the_derived_fields_computed_in_python():
    assert CARD["change_amount"] == pytest.approx(-11.8) and CARD["uncapped_change_pct"] == -13.4 and CARD["cap_limit_pct"] == 10
    assert CARD["capped"] is True and CARD["pace_vs_comps_pct"] == -38.0 and CARD["resale_vs_peers_pct"] == -9.0


def test_good_reply_is_filled_and_gets_the_approval_line():
    out, log = _run(GOOD)
    assert out["source"] == "llm" and out["template"] == GOOD and log.rows[0]["outcome"] == "ok"
    assert out["text"] == ("Section 212 is selling slower than comparable sections, so the price goes down from $118.00 to $106.20. " + APPROVAL_LINE)
    assert E.check_shown(out["text"], CARD)


@pytest.mark.parametrize("text,outcome", [
    ("The price goes to {new_price}.", "fallback:render_check"),               # placeholder not on the card
    ("The price drops to $106.20 from {current_price}.", "fallback:render_check"),     # a digit written by the model
    ("It drops {change_pct} in 3 steps.", "fallback:render_check"),
    ("The new price of {recommended_price} is final price territory.", "fallback:banned_phrase"),
    ("This has been approved, price goes to {recommended_price}.", "fallback:banned_phrase"),
    ("The price is guaranteed to hold at {recommended_price}.", "fallback:banned_phrase"),
    ("The move is capped but within limits at {change_pct}.", "fallback:banned_phrase"),
])
def test_bad_replies_show_the_template(text, outcome):
    out, log = _run(text)
    assert out["source"] == "fallback" and log.rows[0]["outcome"] == outcome
    assert out["text"] == deterministic_explanation(CARD) and E.check_shown(out["text"], CARD) and out["text"].endswith(APPROVAL_LINE)


def test_not_json_or_empty_or_endpoint_error_falls_back():
    for raw in ("plain text, no json", json.dumps({"text": ""}), json.dumps(["x"])):
        out = E.explain(CARD, CFG, llm.CallLog(CFG), client=_client(raw))
        assert out["source"] == "fallback" and E.check_shown(out["text"], CARD)
    boom = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **k: (_ for _ in ()).throw(RuntimeError("x")))))
    out = E.explain(CARD, CFG, llm.CallLog(CFG), client=boom)
    assert out["source"] == "fallback" and "endpoint error" in out["reason"]


def test_model_sees_no_numbers_and_only_card_placeholders():
    seen = []
    E.explain(CARD, CFG, llm.CallLog(CFG), client=_client(json.dumps({"text": GOOD}), seen))
    user = seen[0]["messages"][1]["content"]
    assert not any(ch.isdigit() for ch in user), user
    card = json.loads(user.split("Card:\n")[1])
    assert "section" in card["placeholders"] and "pace_vs_comps_pct" in card["placeholders"] and card["capped"] is True


def test_missing_figure_is_not_offered_as_a_placeholder():
    card = build_card({**SIG, "pace_ratio": None}, None, 14, 10)
    assert "pace_vs_comps_pct" not in E.model_card(card)["placeholders"]
    out = E.explain(card, CFG, llm.CallLog(CFG), client=_client(json.dumps({"text": "Sales are off by {pace_vs_comps_pct}."})))
    assert out["source"] == "fallback"


def test_template_explanation_has_no_banned_claim_and_ends_with_the_fixed_line():
    t = deterministic_explanation(CARD)
    assert E.banned_hits(t) == [] and t.endswith("Recommendation only. Needs approval before any price change.")


def test_core_renderer_is_generic():
    assert llm.check_template("Hi {a} and {b}", {"a"}) == ["placeholder not on the card: {b}"]
    assert llm.check_template("Hi {a}", {"a"}) == [] and llm.check_template("Hi 5 {a}", {"a"}) == ["the text contains a digit"]
    assert llm.fill("Hi {a}", {"a": "x"}) == "Hi x"
    assert llm.banned_hits("It IS   approved.", ["is approved", "final price"]) == ["is approved"]


def test_calls_run_at_the_same_time_and_the_peak_is_measured():
    import time
    from concurrent.futures import ThreadPoolExecutor
    from core.llm import flight

    def create(**kw):
        time.sleep(0.2)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="x"))], usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1))
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    flight.reset()
    t0 = time.time()
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(lambda _: llm.call_endpoint("m", [], client=client), range(8)))
    assert flight.snapshot()["max_in_flight"] >= 3 and flight.snapshot()["calls"] == 8 and time.time() - t0 < 1.2   # 8 x 0.2s serial = 1.6s


def test_each_worker_thread_gets_its_own_client(monkeypatch):
    import sys
    import types
    from concurrent.futures import ThreadPoolExecutor
    made = []
    sdk = types.ModuleType("databricks.sdk")
    sdk.WorkspaceClient = lambda: SimpleNamespace(serving_endpoints=SimpleNamespace(get_open_ai_client=lambda: made.append(object()) or made[-1]))
    monkeypatch.setitem(sys.modules, "databricks.sdk", sdk)
    monkeypatch.setitem(sys.modules, "databricks", types.ModuleType("databricks"))
    from core.llm import base
    with ThreadPoolExecutor(2) as ex:
        got = list(ex.map(lambda _: (base.worker_client(), base.worker_client()), range(2)))
    assert all(a is b for a, b in got) and len(made) <= 2


def test_client_timeout_and_retries_come_from_config(monkeypatch):
    import sys
    import types
    from core.llm import base
    seen = {}
    c = SimpleNamespace(with_options=lambda **kw: seen.update(kw) or "tuned")
    sdk = types.ModuleType("databricks.sdk")
    sdk.WorkspaceClient = lambda: SimpleNamespace(serving_endpoints=SimpleNamespace(get_open_ai_client=lambda: c))
    monkeypatch.setitem(sys.modules, "databricks.sdk", sdk)
    monkeypatch.setitem(sys.modules, "databricks", types.ModuleType("databricks"))
    base._local.client = None
    llm.load_llm_config()
    assert base.worker_client() == "tuned" and seen == {"timeout": 20.0, "max_retries": 2}
    base._local.client = None
