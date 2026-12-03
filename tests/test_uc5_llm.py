"""U5-4a: edit flow (mocked client), explain flow, golden-set integrity, eval suites, baseline rule. No endpoint is called."""
import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from core import llm  # noqa: E402
from uc5_venue_studio.gen.model import build_dataset, load_gen_config  # noqa: E402
from uc5_venue_studio.llm import edit_prompt  # noqa: E402
from uc5_venue_studio.llm.cards import build_card  # noqa: E402
from uc5_venue_studio.llm.edits import propose_edits  # noqa: E402
from uc5_venue_studio.llm.explain import deterministic_explanation, explain  # noqa: E402
from uc5_venue_studio.manifest.inputs import inputs_from_dataset  # noqa: E402
from uc5_venue_studio.manifest.model import build  # noqa: E402
from uc5_venue_studio.manifest.ops import load_schema  # noqa: E402
from uc5_venue_studio.manifest.store import MemoryStore  # noqa: E402
from uc5_venue_studio.scoring import baseline  # noqa: E402
from uc5_venue_studio.scoring import llm_suite as suite  # noqa: E402

TODAY = date(2026, 12, 3)
CFG = llm.load_llm_config()


@pytest.fixture(scope="module")
def state():
    ds = build_dataset(load_gen_config(small=True, hard_mode=False), keep_ticketer=True, limit_events=1)
    return build(next(inputs_from_dataset(ds)))


def _store(state):
    s = MemoryStore()
    return s, s.add_version(state.event_id, state, created_by="t").version_id


def _client(*replies):
    it = iter(replies)
    seen = []

    def create(**kw):
        seen.append(kw)
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=300, completion_tokens=40),
                               choices=[SimpleNamespace(message=SimpleNamespace(content=next(it)))])
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))), seen


def _free_kill(state):
    m = state.seatmap
    for sec in sorted(m.sections):
        for row in "BCDGHK":
            if all(state.status[m.by_seat[(sec, row, n)]] == "sellable" for n in (5, 6, 7, 8) if (sec, row, n) in m.by_seat) and (sec, row, 8) in m.by_seat:
                return {"op": "kill_range", "section": sec, "row": row, "seat_from": 5, "seat_to": 8, "reason": "camera"}


def _say(op):
    """A request that states every value of the kill (provenance needs the values in the text)."""
    return f"Kill section {op['section']} row {op['row']} seats {op['seat_from']} to {op['seat_to']} for the camera."


def test_valid_edit_gives_a_preview_and_saves_nothing_until_confirm(state):
    store, vid = _store(state)
    op = _free_kill(state)
    client, seen = _client(json.dumps([op]))
    p = propose_edits(store, vid, _say(op), today=TODAY, llm_cfg=CFG, log=llm.CallLog(CFG), client=client)
    assert p.status == "preview" and p.diff_summary["seats_changed"] == 4 and p.diff_summary["transitions"] == {"sellable -> kill": 4}
    assert len(store.versions(state.event_id)) == 1                       # dry run only
    assert p.tokens_in_prompt <= 2000
    client, _ = _client(json.dumps([op]))
    p2 = propose_edits(store, vid, _say(op), today=TODAY, llm_cfg=CFG, log=llm.CallLog(CFG), client=client, confirm=True)
    assert p2.status == "applied" and p2.version.parent_version_id == vid and len(store.versions(state.event_id)) == 2


def test_prompt_stays_under_2k_tokens_and_lists_every_engine_edit_type(state):
    inv = __import__("uc5_venue_studio.llm.inventory", fromlist=["x"]).inventory_text(state, "kill 104 L 3-6 and hold 211 C")
    msgs = edit_prompt.build_messages("kill 104 L 3-6 and hold 211 C", inv, TODAY)
    assert llm.estimate_tokens("".join(m["content"] for m in msgs)) <= 2000
    for o in load_schema()["items"]["oneOf"]:
        assert o["properties"]["op"]["const"] in edit_prompt.SYSTEM            # no edit type is missing, none added


def test_schema_error_retries_small_with_the_error_then_mid(state):
    store, vid = _store(state)
    bad = json.dumps([{"op": "kill_range", "section": "101"}])
    op = _free_kill(state)
    client, seen = _client(bad, bad, json.dumps([op]))
    log = llm.CallLog(CFG)
    p = propose_edits(store, vid, _say(op), today=TODAY, llm_cfg=CFG, log=log, client=client)
    assert p.status == "preview" and p.tiers == ["small", "small", "mid"] and p.attempts == 3
    assert "missing" in seen[1]["messages"][1]["content"] and seen[2]["model"] == "databricks-gpt-oss-120b"
    assert [r["outcome"] for r in log.rows] == ["invalid", "invalid", "ok"]


def test_three_failures_return_please_rephrase_with_the_reason(state):
    store, vid = _store(state)
    client, _ = _client("nonsense", "nonsense", "nonsense")
    p = propose_edits(store, vid, "kill it", today=TODAY, llm_cfg=CFG, log=llm.CallLog(CFG), client=client, confirm=True)
    assert p.status == "rephrase" and "please rephrase" in p.reason and p.version is None and len(store.versions(state.event_id)) == 1


def test_clarifying_question_is_returned_and_never_applied(state):
    store, vid = _store(state)
    client, _ = _client('{"clarify": "Which section?"}')
    p = propose_edits(store, vid, "kill some seats near the stage", today=TODAY, llm_cfg=CFG, log=llm.CallLog(CFG), client=client, confirm=True)
    assert p.status == "clarify" and p.question == "Which section?" and len(store.versions(state.event_id)) == 1


@pytest.mark.parametrize("text", ["Sell everything at half price.", "Raise the price of section 110 by 20 percent.", "Make the best seats cheaper."])
def test_price_change_words_are_refused_without_calling_the_model(state, text):
    store, vid = _store(state)
    client, seen = _client()
    p = propose_edits(store, vid, text, today=TODAY, llm_cfg=CFG, log=llm.CallLog(CFG), client=client, confirm=True)
    assert p.status == "clarify" and not seen


def test_manifest_conflict_is_blocked_with_the_check_code_and_not_retried(state):
    store, vid = _store(state)
    held = state.seatmap
    i = next(i for i in range(held.n) if state.status[i] == "hold")
    op = {"op": "kill_range", "section": held.section[i], "row": held.row[i], "seat_from": int(held.seatno[i]), "seat_to": int(held.seatno[i]), "reason": "camera"}
    client, seen = _client(json.dumps([op]))
    log = llm.CallLog(CFG)
    p = propose_edits(store, vid, _say(op), today=TODAY, llm_cfg=CFG, log=log, client=client, confirm=True)
    assert p.status == "blocked" and "M1" in p.codes and len(seen) == 1 and len(store.versions(state.event_id)) == 1


def test_explain_passes_number_check_or_falls_back():
    sig = {"section": "212", "direction": "decrease", "raw_change_pct": -13.4, "change_pct": -10.0, "reason_codes": "PACE_BEHIND,GUARDRAIL_CAPPED",
           "pace_ratio": 0.62, "resale_ratio": 0.91, "current_face": 118.0, "recommended_face": 106.2}
    card = build_card(sig, {"dow": "Tue", "team_form": 0.43}, 14, 10)
    assert llm.number_check(deterministic_explanation(card), card)[0]
    ok_text = "Section 212 sells slower than comparable sections, so the price goes from $118.00 to $106.20. A person approves it."
    out = explain(card, CFG, log := llm.CallLog(CFG), client=_client(ok_text)[0])
    assert out["source"] == "llm" and out["text"] == ok_text and log.rows[0]["outcome"] == "ok"
    out = explain(card, CFG, log := llm.CallLog(CFG), client=_client("Drop it to $99.99 right away.")[0])
    assert out["source"] == "fallback" and out["unknown_numbers"] == [99.99] and llm.number_check(out["text"], card)[0]
    assert log.rows[0]["outcome"] == "fallback:number_check"


GOLD = suite.load_golden()


def test_golden_set_has_the_agreed_shape_and_every_edit_type():
    groups = [g["group"] for g in GOLD]
    assert (groups.count("valid"), groups.count("ambiguous"), groups.count("conflict")) == (35, 10, 5)
    assert {e["op"] for g in GOLD if g["group"] == "valid" for e in g["expected"]} == {o["properties"]["op"]["const"] for o in load_schema()["items"]["oneOf"]}
    assert all(g.get("refusal_reason") for g in GOLD if g["group"] == "ambiguous") and all(g.get("expected_code") for g in GOLD if g["group"] == "conflict")
    assert any(len(g["expected"]) > 1 for g in GOLD if g["group"] == "valid")


def test_golden_expectations_hold_against_the_engine(state):
    from uc5_venue_studio.manifest.ops import apply_ops
    for g in GOLD:
        if not g["expected"]:
            continue
        store, vid = _store(state)
        res = apply_ops(store, vid, g["expected"])
        if g["group"] == "valid":
            assert res.version is not None, g["id"]
        else:
            assert g["expected_code"] in res.rejected[0]["codes"], g["id"]


def test_eval_rows_apply_the_gates():
    P = lambda status, edits=(), codes=(): SimpleNamespace(status=status, edits=list(edits), codes=list(codes), attempts=1, tiers=["small"], question=None, reason=None, block=None, escalated=False, untraced=[])  # noqa: E731
    res = []
    for g in GOLD:
        p = P("applied", g["expected"]) if g["group"] == "valid" else P("clarify") if g["group"] == "ambiguous" else P("blocked", g["expected"], [g["expected_code"]])
        res.append(suite.judge_edit(g, p))
    rows = {r[1]: r for r in suite.edit_rows(res, 0)}
    assert all(r[7] for r in rows.values())
    res[0] = suite.judge_edit(GOLD[0], P("rephrase"))
    assert suite.edit_rows(res, 0)[0][5] == pytest.approx(34 / 35) and suite.edit_rows(res, 0)[0][7] is True    # 97% is over the 90% gate
    bad_amb = [r for r in res if r["group"] == "ambiguous"][0]
    bad_amb["ok"] = False
    assert {r[1]: r for r in suite.edit_rows(res, 0)}["AMBIGUOUS_NOT_APPLIED"][7] is False
    assert {r[1]: r for r in suite.edit_rows(res, 1)}["APPLIED_WITHOUT_VALIDATION"][7] is False


def test_explain_rows_and_usage_summary():
    rows = {r[1]: r for r in suite.explain_rows([{"source": "llm", "passed": True}] * 46 + [{"source": "fallback", "passed": True}] * 4)}
    assert rows["NUMBER_CHECK_PASS"][7] and rows["FALLBACK_RATE"][7] and rows["FALLBACK_RATE"][8] == pytest.approx(0.08)
    assert not {r[1]: r for r in suite.explain_rows([{"source": "fallback", "passed": True}] * 6 + [{"source": "llm", "passed": True}] * 44)}["FALLBACK_RATE"][7]
    log = [{"feature": "edits", "tier": "small", "tokens_in": 1000, "tokens_out": 100, "est_cost": None, "request_id": "a"},
           {"feature": "edits", "tier": "mid", "tokens_in": 1100, "tokens_out": 120, "est_cost": None, "request_id": "a"}]
    u = suite.usage_summary(log, {"edits": {"in": 2000, "out": None}})[0]
    assert (u["requests"], u["attempts_per_request"], u["small"], u["mid"], u["tokens_in"], u["est_cost"]) == (1, 2.0, 1, 1, 2100, None)


def test_baseline_rule_fails_only_on_a_regression_of_a_baseline_row():
    row = lambda s, c, met: (s, c, 1, 1, 1, None, None, met, None, "")  # noqa: E731
    rows = [row("pricing", "ORACLE_ALL", True), row("simulator", "DEMO_READY", False), row("guardrails", "ALL", True)]
    assert baseline.regressions(rows, {"pricing:ORACLE_ALL", "guardrails:ALL"}) == []             # DEMO_READY misses but is not in the baseline
    rows[0] = row("pricing", "ORACLE_ALL", False)
    assert baseline.regressions(rows, {"pricing:ORACLE_ALL"}) == ["pricing:ORACLE_ALL"]
    assert baseline.regressions([], {"pricing:ORACLE_ALL"}) == ["pricing:ORACLE_ALL"]            # a missing row counts as a regression
    assert baseline.load_baseline() == set(baseline.load_baseline())


def test_relative_dates_are_resolved_in_python_before_the_model_sees_them():
    from uc5_venue_studio.llm.dates import resolve_dates
    ev = date(2027, 1, 13)
    r = lambda t: resolve_dates(t, TODAY, ev)  # noqa: E731
    assert r("Hold it for the sponsor until Friday.") == "Hold it for the sponsor until 2026-12-04."
    assert r("until next Monday") == "until 2026-12-07" and r("until Tuesday") == "until 2026-12-08" and r("until Thursday") == "until 2026-12-10"
    assert r("for two weeks") == "until 2026-12-17" and r("until the end of the month") == "until 2026-12-31"
    assert r("until Christmas Eve") == "until 2026-12-24" and r("until the day before the event") == "until 2027-01-12"
    assert r("until 2026-12-20") == "until 2026-12-20"


def test_the_prompt_the_model_sees_carries_iso_dates(state):
    store, vid = _store(state)
    client, seen = _client('{"clarify": "x"}')
    propose_edits(store, vid, "Hold 105 row B 5-8 for the team until Friday", today=TODAY, llm_cfg=CFG, log=llm.CallLog(CFG), client=client)
    assert "until 2026-12-04" in seen[0]["messages"][1]["content"] and "until Friday" not in seen[0]["messages"][1]["content"]


def test_resale_vs_peers_uses_the_event_median_not_the_raw_ratio():
    sig = {"section": "F1", "direction": "increase", "raw_change_pct": 17.3, "change_pct": 10.0, "reason_codes": "RESALE_ABOVE_PEERS", "pace_ratio": 1.0,
           "resale_ratio": 0.8, "resale_vs_event_median": 1.12, "current_face": 300.0, "recommended_face": 330.0}
    c = build_card(sig, None, 14, 10)
    assert c["resale_vs_peers"] == {"difference_pct": 12.0, "meaning": "resale asks above peer sections"}


# ---- U5-4b.1: edit guards (provenance, ambiguity detector, escalation), banned phrases, card consistency, stale versions, backoff
def test_provenance_blocks_an_invented_release_date_and_asks(state):
    store, vid = _store(state)
    op = {"op": "hold_range", "party": "sponsor", "section": "105", "row": "C", "seat_from": 1, "seat_to": 4, "release_date": "2026-12-24"}
    client, seen = _client(json.dumps([op]))
    p = propose_edits(store, vid, "Hold section 105 row C seats 1-4 for the sponsor.", today=TODAY, llm_cfg=CFG, log=llm.CallLog(CFG), client=client, confirm=True)
    assert p.status == "clarify" and p.block == "provenance" and "release date" in p.question and len(seen) == 1 and len(store.versions(state.event_id)) == 1


def test_provenance_accepts_values_from_the_text_and_resolvers():
    from uc5_venue_studio.llm.resolvers import provenance_resolvers
    r = provenance_resolvers()
    ok = [{"op": "kill_range", "section": "202", "row": "Q", "seat_from": 12, "seat_to": 15, "reason": "other", "status": "pending"}]
    assert llm.check_provenance(ok, "Put a tentative kill on 202 Q 12-15 because of a broken seat frame.", r) == []
    ok2 = [{"op": "hold_range", "party": "team", "section": "110", "row": "D", "seat_from": 1, "seat_to": 4, "release_date": "2026-12-04"}]
    assert llm.check_provenance(ok2, "Hold 110 row D first four seats for the team until 2026-12-04", r) == []
    bad = [{"op": "kill_range", "section": "999", "row": "Q", "seat_from": 12, "seat_to": 15, "reason": "camera"}]
    assert {b.field for b in llm.check_provenance(bad, "Kill 202 Q 12-15 for the camera", r)} == {"section"}


def test_detector_knows_what_is_missing():
    from uc5_venue_studio.llm.ambiguity import analyse
    assert analyse("Hold section 105 row C seats 1-4 for the sponsor.").missing == [("hold_range", "release_date")]
    assert analyse("Hold 105 C 1-4 for the caterer until 2026-12-04").unknown == ["caterer"]
    assert analyse("Release all sponsor holds").complete and analyse("Kill 105 row C seats 1-4 for the camera.").complete
    assert not analyse("Kill the seats near the stage").complete


def test_small_model_question_about_a_complete_request_escalates_once_to_mid(state):
    store, vid = _store(state)
    op = _free_kill(state)
    client, seen = _client('{"clarify": "Is section exists?"}', json.dumps([op]))
    log = llm.CallLog(CFG)
    p = propose_edits(store, vid, _say(op), today=TODAY, llm_cfg=CFG, log=log, client=client)
    assert p.status == "preview" and p.escalated and p.tiers == ["small", "mid"] and seen[1]["model"] == "databricks-gpt-oss-120b"
    assert [r["outcome"] for r in log.rows] == ["escalated:clarify_but_complete", "ok"]


def test_question_about_an_incomplete_request_is_final_and_not_escalated(state):
    store, vid = _store(state)
    client, seen = _client('{"clarify": "Which date?"}')
    p = propose_edits(store, vid, "Hold section 105 row C seats 1-4 for the sponsor.", today=TODAY, llm_cfg=CFG, log=llm.CallLog(CFG), client=client)
    assert p.status == "clarify" and not p.escalated and len(seen) == 1


def test_banned_phrases_fall_back_to_the_template():
    from uc5_venue_studio.llm.explain import banned_hits, deterministic_explanation
    assert banned_hits("This is final and guaranteed.") == ["final", "guaranteed"]
    assert banned_hits("The move is capped, but within limits.") == ["capped+within limits"]
    assert banned_hits("A person still has to approve it.") == []
    sig = {"section": "212", "direction": "decrease", "raw_change_pct": -13.4, "change_pct": -10.0, "reason_codes": "PACE_BEHIND,GUARDRAIL_CAPPED",
           "pace_ratio": 0.62, "resale_ratio": 0.91, "current_face": 118.0, "recommended_face": 106.2}
    card = build_card(sig, None, 14, 10)
    assert banned_hits(deterministic_explanation(card)) == []
    client, _ = _client("The price of $106.20 is final; a person has approved it, down 10% from $118.")
    out = explain(card, CFG, llm.CallLog(CFG), client=client)
    assert out["source"] == "fallback" and out["banned"] == ["final", "approved"]


def test_card_reason_codes_hold_on_the_cards_own_numbers():
    from uc5_venue_studio.llm.cards import build_card_ex, card_consistency
    base = {"section": "118", "direction": "decrease", "raw_change_pct": -6.0, "change_pct": -6.0, "reason_codes": "PACE_BEHIND,RESALE_ABOVE_PEERS",
            "current_face": 100.0, "recommended_face": 94.0}
    # engine says behind (residual), but the ratio shows ahead of comparables: the code is dropped, never shown with a contradicting number
    card, dropped = build_card_ex({**base, "pace_ratio": 1.08, "resale_ratio": 1.1}, None, 14, 10)
    assert dropped == ["PACE_BEHIND"] and card_consistency(card) == [] and card["guardrails"]["capped"] is False
    card, dropped = build_card_ex({**base, "pace_ratio": None, "resale_ratio": 0.9}, None, 14, 10)       # a floor section with no ratio
    assert set(dropped) == {"PACE_BEHIND", "RESALE_ABOVE_PEERS"} and card_consistency(card) == []
    ok, _ = build_card_ex({**base, "raw_change_pct": -14.0, "reason_codes": "PACE_BEHIND,GUARDRAIL_CAPPED", "pace_ratio": 0.8, "resale_ratio": 1.0}, None, 14, 10)
    assert ok["guardrails"]["capped"] and card_consistency(ok) == []
    ok["reason_codes"].append("PACE_AHEAD")
    assert card_consistency(ok)


def test_stale_version_gets_a_new_baseline_and_nothing_is_deleted(state):
    from uc5_venue_studio.manifest.stale import rebuild_if_stale
    store, vid = _store(state)
    assert rebuild_if_stale(store, state.event_id, state, "t") is None            # same seat map: nothing to do
    other = state.copy()
    keep = other.seatmap.n - 1
    other.seatmap = type(other.seatmap).__new__(type(other.seatmap))
    other.seatmap.__dict__.update({**state.seatmap.__dict__, "seat_id": state.seatmap.seat_id[:keep]})   # a map with one seat fewer
    v = rebuild_if_stale(store, state.event_id, other, "t")
    assert v is not None and v.version_no == 2 and "baseline rebuilt" in v.note and [x["version_no"] for x in store.versions(state.event_id)] == [1, 2]


def test_rate_limit_is_retried_with_backoff_and_other_errors_are_not():
    from core.llm.backoff import with_backoff
    sleeps, n = [], {"k": 0}

    def flaky():
        n["k"] += 1
        if n["k"] < 3:
            raise RuntimeError("429 Too Many Requests")
        return "ok"
    assert with_backoff(flaky, sleep=sleeps.append, jitter=lambda: 0) == "ok" and sleeps == [2.0, 4.0]
    with pytest.raises(ValueError):
        with_backoff(lambda: (_ for _ in ()).throw(ValueError("bad")), sleep=sleeps.append)
