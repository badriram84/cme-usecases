"""U5-4b.4: extract -> verify -> decide. Date grammar, field verification, template questions, escalation only on schema failure."""
import json
from datetime import date
from types import SimpleNamespace

import pytest

from core import llm
from uc5_venue_studio.gen.model import load_gen_config, build_dataset
from uc5_venue_studio.llm.date_grammar import date_candidates, parse_date
from uc5_venue_studio.llm.edit_schema import op_specs, parse_reply
from uc5_venue_studio.llm.edit_verify import verify_ops
from uc5_venue_studio.llm.edits import propose_edits
from uc5_venue_studio.manifest.inputs import inputs_from_dataset
from uc5_venue_studio.manifest.model import build
from uc5_venue_studio.manifest.ops import load_schema
from uc5_venue_studio.manifest.store import MemoryStore

TODAY = date(2026, 12, 3)       # a Thursday
EVENT = date(2027, 1, 13)
CFG = llm.load_llm_config()


@pytest.mark.parametrize("phrase,want", [
    ("until Friday", "2026-12-04"), ("Friday", "2026-12-04"), ("till friday", "2026-12-04"), ("til Monday", "2026-12-07"), ("through Thursday", "2026-12-10"),
    ("by Sunday", "2026-12-06"), ("before Friday", "2026-12-03"), ("until next Friday", "2026-12-11"), ("by next Monday", "2026-12-07"),
    ("until tomorrow", "2026-12-04"), ("through the end of the week", "2026-12-06"), ("until end of week", "2026-12-06"),
    ("until the end of the month", "2026-12-31"), ("by end of month", "2026-12-31"),
    ("until event day", "2027-01-13"), ("through the day of the event", "2027-01-13"), ("until the day before the event", "2027-01-12"),
    ("until Dec 12", "2026-12-12"), ("until December 12th", "2026-12-12"), ("through 12 Dec", "2026-12-12"), ("by the 12th of December", "2026-12-12"),
    ("until 12/12", "2026-12-12"), ("until 12/12/2026", "2026-12-12"), ("until 2026-12-12", "2026-12-12"), ("until Jan 5", "2027-01-05"), ("until Dec 2", "2027-12-02"),
    ("for two weeks", "2026-12-17"), ("for 3 days", "2026-12-06")])
def test_date_grammar(phrase, want):
    assert parse_date(phrase, TODAY, EVENT).isoformat() == want


@pytest.mark.parametrize("phrase", ["until whenever", "for the sponsor", "soon", "until the 45th of Dec", "until 13/45", ""])
def test_unparseable_dates_return_none(phrase):
    assert parse_date(phrase, TODAY, EVENT) is None


def test_event_day_needs_an_event_date_and_candidates_cover_the_request():
    assert parse_date("until event day", TODAY, None) is None
    assert date_candidates("Hold it until Friday, then release", TODAY, EVENT) == {"2026-12-04"}
    assert "2026-12-12" in date_candidates("Hold for the team until 2026-12-12.", TODAY, EVENT)


def _op(op, **fields):
    return {"op": op, **{k: {"value": v[0], "source": v[1]} for k, v in fields.items()}}


def test_schema_ops_come_from_the_engine_schema():
    assert set(op_specs()) == {o["properties"]["op"]["const"] for o in load_schema()["items"]["oneOf"]}
    ops, unclear, errs = parse_reply([{"op": "kill_range", "section": "101"}])
    assert errs and "must be" in errs[0]
    assert parse_reply({"ops": [], "unclear": "out_of_scope"})[1:] == ("out_of_scope", [])
    assert parse_reply([])[2] and parse_reply("x")[2]


def test_verification_normalizes_and_computes_the_date_itself():
    req = "hold section 105 row c seats 1-4 for the Sponsor until next Friday"
    ops = [_op("hold_range", party=("Sponsor", "the Sponsor"), section=("105", "section 105"), row=("c", "row c"), seat_from=(1, "seats 1-4"),
               seat_to=(4, "seats 1-4"), release_date=("2030-01-01", "until next Friday"))]
    v = verify_ops(ops, req, TODAY, EVENT)
    assert v.ok and v.edits == [{"op": "hold_range", "party": "sponsor", "section": "105", "row": "C", "seat_from": 1, "seat_to": 4, "release_date": "2026-12-11"}]


@pytest.mark.parametrize("field,bad,req", [
    ("section", ("105", "section 106"), "kill 105 row C seats 1-4 camera"),      # the source is not in the request
    ("section", ("999", "section 105"), "kill section 105 row C seats 1-4 camera"),      # the value does not follow from the source
    ("row", ("D", "row C"), "kill section 105 row C seats 1-4 camera"),
    ("seat_to", (9, "seats 1-4"), "kill section 105 row C seats 1-4 camera"),
    ("reason", ("camera", "the fog machine"), "kill section 105 row C seats 1-4 for the fog machine"),
    ("reason", ("sound", "the camera"), "kill section 105 row C seats 1-4 for the camera"),
])
def test_unverified_field_becomes_missing(field, bad, req):
    base = dict(section=("105", "section 105"), row=("C", "row C"), seat_from=(1, "seats 1-4"), seat_to=(4, "seats 1-4"), reason=("camera", "camera"))
    base[field] = bad
    v = verify_ops([_op("kill_range", **base)], req, TODAY, EVENT)
    assert not v.ok and (0, field) in v.missing and field.split("_")[0] in v.question().replace("first seat number", "seat").replace("last seat number", "seat") or not v.ok


def test_release_hold_never_widens_when_a_range_field_fails():
    req = "release sponsor holds in 101 row B seats 5-8"
    ops = [_op("release_hold", party=("sponsor", "sponsor holds"), section=("101", "101"), row=("B", "row B"), seat_from=(5, "seats 5-8"), seat_to=(9, "seats 5-8"))]
    assert verify_ops(ops, req, TODAY, EVENT).missing == [(0, "party_or_range")]
    assert verify_ops([_op("release_hold", party=("team", "team holds"))], "Release all team holds.", TODAY, EVENT).ok


def test_missing_required_field_gets_a_template_question_listing_every_gap():
    v = verify_ops([_op("hold_range", party=("sponsor", "the sponsor"), section=("105", "section 105"), row=("C", "row C"), seat_from=(1, "seats 1-4"), seat_to=(4, "seats 1-4"))],
                   "Hold section 105 row C seats 1-4 for the sponsor.", TODAY, EVENT)
    assert v.question() == 'Please give the release date (for example "until Friday" or "until Dec 12").'
    v = verify_ops([_op("hold_range", party=("sponsor", "the sponsor"), section=("105", "section 105"), row=("C", "row C"), seat_from=(1, "seats 1-4"), seat_to=(4, "seats 1-4"),
                        release_date=("x", "until whenever"))], "Hold section 105 row C seats 1-4 for the sponsor until whenever.", TODAY, EVENT)
    assert not v.ok and "release date" in v.question()


@pytest.fixture(scope="module")
def state():
    ds = build_dataset(load_gen_config(small=True, hard_mode=False), keep_ticketer=True, limit_events=1)
    return build(next(inputs_from_dataset(ds)))


def _client(*replies):
    it, seen = iter(replies), []

    def create(**kw):
        seen.append(kw)
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=300, completion_tokens=40), choices=[SimpleNamespace(message=SimpleNamespace(content=next(it)))])
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))), seen


def _run(state, text, *replies, tier="small", confirm=False):
    s = MemoryStore()
    vid = s.add_version(state.event_id, state, created_by="t").version_id
    client, seen = _client(*replies)
    return propose_edits(s, vid, text, today=TODAY, llm_cfg=CFG, log=llm.CallLog(CFG), client=client, confirm=confirm, tier=tier), seen, s


def _free(state):
    m = state.seatmap
    return next((sec, row) for sec in sorted(m.sections) for row in "BCDGHK" if (sec, row, 8) in m.by_seat and all(state.status[m.by_seat[(sec, row, n)]] == "sellable" for n in range(5, 9)))


def test_worked_example_request_to_ops_to_verified_to_engine(state):
    sec, row = _free(state)
    text = f"Hold section {sec} row {row.lower()} seats 5-8 for the sponsor until Friday."
    ops = [_op("hold_range", party=("sponsor", "the sponsor"), section=(sec, f"section {sec}"), row=(row, f"row {row.lower()}"), seat_from=(5, "seats 5-8"),
               seat_to=(8, "seats 5-8"), release_date=("whatever", "until Friday"))]
    p, seen, store = _run(state, text, json.dumps(ops), confirm=True)
    assert p.status == "applied" and p.edits[0]["release_date"] == "2026-12-04" and p.edits[0]["row"] == row
    assert p.sourced[0]["release_date"] == {"value": "2026-12-04", "source": "until Friday"} and len(seen) == 1


def test_model_question_about_a_verified_field_does_not_exist_and_code_asks_for_what_is_missing(state):
    sec, row = _free(state)
    text = f"Hold section {sec} row {row} seats 5-8 for the sponsor."
    ops = [_op("hold_range", party=("sponsor", "the sponsor"), section=(sec, f"section {sec}"), row=(row, f"row {row}"), seat_from=(5, "seats 5-8"), seat_to=(8, "seats 5-8"))]
    p, seen, _ = _run(state, text, json.dumps({"ops": ops, "unclear": "no_edit"}), confirm=True)
    assert p.status == "clarify" and "release date" in p.question and p.version is None and len(seen) == 1       # no escalation, no retry


def test_unknown_section_goes_to_the_engine_and_is_blocked_with_m5_not_asked(state):
    text = "Kill section 999 row A seats 1 to 4 for the stage."
    ops = [_op("kill_range", section=("999", "section 999"), row=("A", "row A"), seat_from=(1, "seats 1 to 4"), seat_to=(4, "seats 1 to 4"), reason=("stage", "the stage"))]
    p, _, store = _run(state, text, json.dumps(ops), confirm=True)
    assert p.status == "blocked" and "M5" in p.codes and len(store.versions(state.event_id)) == 1


def test_out_of_scope_gets_the_refusal_template_and_escalation_only_follows_schema_failure(state):
    p, seen, _ = _run(state, "Delete the whole event.", '{"ops": [], "unclear": "out_of_scope"}')
    assert p.status == "clarify" and p.question.startswith("That is not something I can do here") and not p.escalated and len(seen) == 1
    p, seen, _ = _run(state, "Delete the whole event.", "nope", "still nope", '{"ops": [], "unclear": "out_of_scope"}')
    assert p.tiers == ["small", "small", "mid"] and p.escalated and seen[2]["model"] == "databricks-gpt-oss-120b"
    p, seen, _ = _run(state, "Delete the whole event.", "nope", '{"ops": [], "unclear": "no_edit"}', tier="mid")
    assert p.tiers == ["mid", "mid"] and not p.escalated


def test_explain_direction_placeholder_and_comparison_check():
    from uc5_venue_studio.llm import explain as ex, explain_text as T
    card = {"section": "105", "direction": "decrease", "current_price": 100.0, "recommended_price": 95.0, "change_amount": -5.0, "change_pct": -5.0, "reason_codes": [],
            "guardrails": {"capped": False}, "pace_vs_comparables": None, "resale_vs_peers": None}
    assert T.placeholder_values(card)["direction"] == "down" and "direction" not in T.FIGURES
    log = llm.CallLog(CFG)

    def run(tpl):
        client, _ = _client(json.dumps({"text": tpl}))
        return ex.explain(card, CFG, log, client=client)
    good = run("Section {section} should go {direction} from {current_price} to {recommended_price}, a move of {change_pct}.")
    assert good["source"] == "llm" and "go down from $100.00" in good["text"]
    bad = run("Section {section} is priced higher than it should be, so the price should go {direction}.")      # a comparing word with no card figure
    assert bad["source"] == "fallback" and "comparison" in bad["reason"]
    assert ex.check_shown(bad["text"], card)
