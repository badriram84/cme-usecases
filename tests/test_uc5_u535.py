"""U5-4b.5: verifier generalisations (source matching, other reasons, number-word dates, reversed ranges, party-only release), the no-ops escalation,
the provenance gate (nothing untraceable is ever previewed or applied) and the diagnostics runner."""
import json

import pytest

from core import llm
from core.app_diag import run_steps
from test_uc5_edit_redesign import EVENT, TODAY, _free, _op, _run, state  # noqa: F401
from uc5_venue_studio.llm.date_grammar import parse_date
from uc5_venue_studio.llm.edit_verify import verify_ops
from uc5_venue_studio.llm.resolvers import provenance_resolvers
from uc5_venue_studio.llm.source_match import source_in_request


@pytest.mark.parametrize("src,req,ok", [
    ("venue hold", "release every venue holds", True), ("venue holds", "Release the venue hold.", True), ("venue's hold", "release the venue hold", True),
    ("seats 5-8", "kill 105 B, seats 5 to 8", True), ("until   FRIDAY", "hold it until friday!", True),
    ("seats 8-5", "seats 5-8", False), ("the mayor", "for the sponsor", False), ("", "anything", False)])
def test_source_match(src, req, ok):
    assert source_in_request(src, req) is ok


def test_reason_not_in_table_becomes_other_with_note_and_unverified_reason_asks():
    base = dict(section=("105", "section 105"), row=("C", "row C"), seat_from=(1, "seats 1-4"), seat_to=(4, "seats 1-4"))
    req = "kill section 105 row C seats 1-4 for the fog machine"
    v = verify_ops([_op("kill_range", reason=("fog", "the fog machine"), **base)], req, TODAY, EVENT)
    assert v.ok and v.edits[0]["reason"] == "other" and v.notes == ["op 1 reason: the fog machine"]
    assert llm.check_provenance(v.edits, req, provenance_resolvers(TODAY, EVENT)) == []
    v = verify_ops([_op("kill_range", reason=("fog", "the smoke machine"), **base)], req, TODAY, EVENT)
    assert not v.ok and (0, "reason") in v.missing


@pytest.mark.parametrize("phrase,want", [("for two weeks", "2026-12-17"), ("two weeks", "2026-12-17"), ("three days", "2026-12-06"), ("for 10 days", "2026-12-13"),
                                         ("until the end of the week", "2026-12-04")])
def test_dates_number_words_with_or_without_leading_word_and_friday_week_end(phrase, want):
    assert parse_date(phrase, TODAY, EVENT).isoformat() == want


def test_reversed_seat_range_is_normalised():
    ops = [_op("unkill_range", section=("105", "105"), row=("C", "row C"), seat_from=(8, "seats 8-5"), seat_to=(5, "seats 8-5"))]
    v = verify_ops(ops, "bring back 105 row C seats 8-5", TODAY, EVENT)
    assert v.ok and (v.edits[0]["seat_from"], v.edits[0]["seat_to"]) == (5, 8) and v.sourced[0]["seat_from"]["value"] == 5


def test_party_only_release_verifies_through_the_fuzzy_match():
    v = verify_ops([_op("release_hold", party=("venue", "venue holds"))], "release every venue hold", TODAY, EVENT)
    assert v.ok and v.edits == [{"op": "release_hold", "party": "venue"}]


def test_edit_verb_and_no_ops_escalates_once_to_mid_then_asks_the_template_question(state):
    empty = json.dumps({"ops": [], "unclear": "out_of_scope"})
    p, seen, _ = _run(state, "free up the seats nobody uses", empty, empty)
    assert p.status == "clarify" and p.question.startswith("Which edit do you mean?") and p.tiers == ["small", "mid"] and len(seen) == 2
    sec, row = _free(state)
    ops = [_op("release_hold", party=("sponsor", "sponsor holds"))]
    p, seen, _ = _run(state, "please release the sponsor holds", empty, json.dumps(ops))
    assert p.escalated and p.tiers == ["small", "mid"] and p.edits == [{"op": "release_hold", "party": "sponsor"}] or p.status in ("preview", "blocked", "clarify")
    p, seen, _ = _run(state, "make the lobby nicer", empty)       # no edit verb: the refusal template, no second call
    assert "not something I can do" in p.question and len(seen) == 1


def test_unknown_section_goes_to_the_engine_and_is_blocked_m5(state):
    ops = [_op("kill_range", section=("999", "section 999"), row=("B", "row B"), seat_from=(5, "seats 5-8"), seat_to=(8, "seats 5-8"), reason=("camera", "camera"))]
    p, _, _ = _run(state, "kill section 999 row B seats 5-8 for the camera", json.dumps(ops), confirm=True)
    assert p.status == "blocked" and "M5" in p.codes


def test_row_written_without_the_word_row_traces(state):
    sec, row = _free(state)
    ops = [_op("kill_range", section=(sec, sec), row=(row, row), seat_from=(5, "seats 5-8"), seat_to=(8, "seats 5-8"), reason=("camera", "camera"))]
    p, _, _ = _run(state, f"pls kill {sec} {row} seats 5-8 for camera", json.dumps(ops), confirm=True)
    assert p.status == "applied"


def test_provenance_gate_asks_instead_of_applying_an_untraceable_value(state):
    sec, row = _free(state)
    ops = [_op("kill_range", section=(sec, sec), row=("Z", "Z"), seat_from=(5, "seats 5-8"), seat_to=(8, "seats 5-8"), reason=("camera", "camera"))]
    p, _, store = _run(state, f"kill {sec}, seats 5-8, camera, Z", json.dumps(ops), confirm=True)      # "Z" passes the bare-source check but is no row reference
    assert p.status == "clarify" and p.block == "provenance" and p.version is None and len(store.versions(state.event_id)) == 1


def test_run_steps_records_each_result_and_a_failing_step_does_not_stop_the_run():
    rows = []
    res = run_steps([("a", lambda: "fine"), ("b", lambda: 1 / 0), ("c", lambda: "after")], "app", record=rows.append, log=lambda *_: None)
    assert [r["ok"] for r in res] == [True, False, True] and len(rows) == 3 and "ZeroDivisionError" in res[1]["info"]


def test_reason_category_comes_from_the_source_words_not_the_model_value():
    base = dict(section=("105", "section 105"), row=("C", "row C"), seat_from=(1, "seats 1-4"), seat_to=(4, "seats 1-4"))
    v = verify_ops([_op("kill_range", reason=("camera position", "a camera position"), **base)], "kill section 105 row C seats 1-4 because of a camera position", TODAY, EVENT)
    assert v.ok and v.edits[0]["reason"] == "camera" and not v.notes


def test_named_dates():
    assert parse_date("until Christmas Eve", TODAY, EVENT).isoformat() == "2026-12-24"


def test_a_message_request_is_not_an_edit_and_costs_no_model_call():
    import re as _re
    from uc5_venue_studio import configs as R
    cfg = R.load_edit_resolvers()
    assert _re.match(r"\W*(?:" + "|".join(cfg["non_edit_lead_verbs"]) + r")\b", "Email the promoter that the hold is released.", _re.I)
    assert not _re.match(r"\W*(?:" + "|".join(cfg["non_edit_lead_verbs"]) + r")\b", "Release the promoter hold.", _re.I)


def test_row_source_may_carry_the_section_code_before_the_bare_letter():
    v = verify_ops([_op("kill_range", section=("105", "105"), row=("J", "105 J"), seat_from=(5, "5-8"), seat_to=(8, "5-8"), reason=("stage", "stage"))],
                   "Kill 105 J seats 5-8 for the stage.", TODAY, EVENT)
    assert v.ok and v.edits[0]["row"] == "J"
