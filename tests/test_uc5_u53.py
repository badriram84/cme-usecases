"""U5-3 tests: manifest follow-ups (M11, all-or-nothing edits, warnings, ops seats), hard mode (decoys, messiness), the pricing
guardrails, forecast, price signals and the allotment sanity rules."""
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))

from core.sqlrun import load_statements  # noqa: E402
from uc5_helpers import pace_from_dataset, section_inputs  # noqa: E402
from uc5_venue_studio.allotment import engine as allot  # noqa: E402
from uc5_venue_studio.configs import load_guardrails  # noqa: E402
from uc5_venue_studio.forecast import ai as ai_mod  # noqa: E402
from uc5_venue_studio.forecast import comparables as cmp_mod  # noqa: E402
from uc5_venue_studio.gen.model import build_dataset, load_gen_config  # noqa: E402
from uc5_venue_studio.gen.writer import generate, ingest_table  # noqa: E402
from uc5_venue_studio.jobs import score as score_job  # noqa: E402
from uc5_venue_studio.jobs.build_manifest import run as build_run  # noqa: E402,F401
from uc5_venue_studio.manifest.checks import check_event, load_check_config, run_checks  # noqa: E402
from uc5_venue_studio.manifest.inputs import inputs_from_dataset  # noqa: E402
from uc5_venue_studio.manifest.model import build  # noqa: E402
from uc5_venue_studio.manifest.ops import apply_ops  # noqa: E402
from uc5_venue_studio.manifest.store import MemoryStore  # noqa: E402
from uc5_venue_studio.pricing import engine as price  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CFG = load_check_config()


@pytest.fixture(scope="module")
def season(tmp_path_factory):
    out = tmp_path_factory.mktemp("uc5hard") / "standard"
    ds = generate(load_gen_config(small=True, hard_mode=True), out, keep_ticketer=True)
    results = {}
    for inp in inputs_from_dataset(ds):
        results[inp.event_id] = (inp,) + check_event(inp, CFG)
    return ds, out, results


@pytest.fixture(scope="module")
def pace(season):
    return pace_from_dataset(season[0])


def _found(results):
    return pd.concat([r[3].assign(event_id=e) for e, r in results.items()], ignore_index=True)


# --------------------------------------------------------------------------- M11, edits, warnings, ops seats
def _first_clean(results):
    return next(r for r in results.values() if r[3].empty)


def test_m11_kill_on_accessible_seat_even_inside_an_accessible_hold(season):
    inp, st, _, _ = _first_clean(season[2])
    m = inp.seatmap
    ada = int(np.flatnonzero(m.acc)[0])
    sec, row, no = m.section[ada], m.row[ada], int(m.seatno[ada])
    kill = pd.DataFrame([{"section": sec, "row": row, "seat_from": no, "seat_to": no, "reason": "other", "status": "confirmed"}])
    free = type(inp)(**{**inp.__dict__, "kills": pd.concat([inp.kills, kill], ignore_index=True)})
    got = run_checks(free, CFG)
    assert "M11" in set(got["check_code"]) and CFG["severity"]["M11"] == "red"
    hold = pd.DataFrame([{"party": "artist", "section": sec, "row": row, "seat_from": no, "seat_to": no + 1,
                          "release_date": inp.event_date, "accessible_flag": True}])
    both = type(inp)(**{**free.__dict__, "holds": pd.concat([inp.holds, hold], ignore_index=True)})
    got = run_checks(both, CFG)
    assert {"M11", "M1"} <= set(got["check_code"])          # inside an accessible hold: still caught, and it overlaps the hold
    assert set(run_checks(type(inp)(**{**inp.__dict__, "holds": pd.concat([inp.holds, hold], ignore_index=True)}), CFG)["check_code"]) == set()


def test_planted_m11_and_two_errors_on_the_same_seat(season):
    ds, _, results = season
    truth = ds.manifest_errors
    assert "M11" in set(truth["check_code"])
    per, overall = score_job.score_issues(_found(results), truth)
    assert overall["recall"] >= 0.95 and overall["precision"] >= 0.95
    both = truth[truth["check_code"].isin(["M3", "M9"])].groupby(["event_id", "section", "row"])["check_code"].nunique()
    assert (both == 2).any()                                  # an accessible seat with M3 and M9 on it


def test_edits_are_all_or_nothing_and_list_every_failing_op(season):
    inp, st, _, _ = _first_clean(season[2])
    store = MemoryStore()
    v1 = store.add_version(inp.event_id, build(inp), created_by="t")
    m = v1.state.seatmap
    free = [int(i) for i in np.flatnonzero(v1.state.status == "sellable")[:3]]
    good = {"op": "kill_range", "reason": "camera", "section": m.section[free[0]], "row": m.row[free[0]],
            "seat_from": int(m.seatno[free[0]]), "seat_to": int(m.seatno[free[0]])}
    ada = int(np.flatnonzero(m.acc)[0])
    bad_kill = {"op": "kill_range", "reason": "other", "section": m.section[ada], "row": m.row[ada],
                "seat_from": int(m.seatno[ada]), "seat_to": int(m.seatno[ada])}
    bad_hold = {"op": "hold_range", "party": "artist", "release_date": "2099-01-01", "section": m.section[free[1]],
                "row": m.row[free[1]], "seat_from": int(m.seatno[free[1]]), "seat_to": int(m.seatno[free[1]])}
    r = apply_ops(store, v1.version_id, [good, bad_kill, bad_hold])
    assert r.version is None and r.applied == 0 and len(store.versions(inp.event_id)) == 1   # the good op was not saved
    assert [(x["index"], x["codes"]) for x in r.rejected] == [(1, ["M11"]), (2, ["M7"])]      # every failing op, with its code
    ok = apply_ops(store, v1.version_id, [good])
    assert ok.applied == 1 and ok.version is not None and not ok.rejected


def test_op_on_a_breakage_already_in_the_starting_version_is_a_warning(season):
    inp, _, _, _ = _first_clean(season[2])
    m = inp.seatmap
    ada = int(np.flatnonzero(m.acc)[0])
    kill = pd.DataFrame([{"section": m.section[ada], "row": m.row[ada], "seat_from": int(m.seatno[ada]),
                          "seat_to": int(m.seatno[ada]), "reason": "other", "status": "confirmed"}])
    broken = type(inp)(**{**inp.__dict__, "kills": pd.concat([inp.kills, kill], ignore_index=True)})
    store = MemoryStore()
    v1 = store.add_version(inp.event_id, build(broken), created_by="t")
    op = {"op": "unkill_range", "section": m.section[ada], "row": m.row[ada], "seat_from": int(m.seatno[ada]),
          "seat_to": int(m.seatno[ada])}
    r = apply_ops(store, v1.version_id, [op])
    assert r.version is not None and r.rejected == []
    assert r.warnings and r.warnings[0]["codes"] == ["M11"] and r.warnings[0]["index"] == 0


def test_operational_seats_per_event_and_waterfall_line(season):
    ds, _, results = season
    for eid, (inp, st, w, _) in results.items():
        t = ds.ticketer[eid]
        n = int((t["status"] == "ops").sum())
        assert 10 <= n <= 30, eid
        assert len(inp.ops_seats) == n
        assert w["accessible_ops"] == int(inp.seatmap.protected.sum()) + n - int((st.status == "kill")[inp.seatmap.protected].sum()) \
            or w["reconciles"]
        assert w["reconciles"]


# --------------------------------------------------------------------------- hard mode
def test_hard_mode_writes_decoys_and_none_are_flagged(season):
    ds, out, results = season
    decoys = ds.decoys
    assert set(decoys["decoy_type"]) == {"aisle_pair", "release_on_event_day", "unkill", "within_tolerance",
                                         "same_seat_number"}
    assert (out.parent / "truth" / "decoys.csv").exists()
    fp = score_job.decoy_false_positives(_found(results), decoys, ds.manifest_errors)
    assert fp.empty, fp
    assert (decoys[decoys["decoy_type"] == "release_on_event_day"]["check_code"] == "M7").all()
    ev = ds.tables["events"].set_index("event_id")
    h = ds.tables["holds"]
    for r in decoys[decoys["decoy_type"] == "release_on_event_day"].itertuples():
        rows = h[(h["event_id"] == r.event_id) & (h["section"] == r.section) & (h["row"] == r.row)]
        assert (pd.to_datetime(rows["release_date"]).dt.date == pd.to_datetime(ev.loc[r.event_id, "event_date"]).date()).any()
    sn = decoys[decoys["decoy_type"] == "same_seat_number"]
    assert sn["section"].nunique() >= 2                       # same seat numbers, different sections


def test_decoy_cases_each_survive_the_check_that_would_flag_them(season):
    ds, _, results = season
    # within tolerance: the M8 decoy events have a deviation inside the 2% tolerance but not zero
    for r in ds.decoys[ds.decoys["decoy_type"] == "within_tolerance"].itertuples():
        w = results[r.event_id][2]
        assert 1.4 <= abs(w["variance_pct"]) <= 2.0 and "M8" not in set(results[r.event_id][3]["check_code"])
    # aisle pair: the companion is far from its accessible seat but paired
    pairs = ds.tables["seats"].dropna(subset=["aisle_pair_seat_id"])
    assert len(pairs) >= 8 and (pairs["is_accessible"] | pairs["is_companion"]).all()
    # pending then confirmed: the same range is in the kill sheet twice, pending first
    for r in ds.decoys[ds.decoys["decoy_type"] == "pending_then_confirmed"].itertuples():
        k = ds.tables["kill_sheet"]
        k = k[(k["event_id"] == r.event_id) & (k["section"] == r.section) & (k["row"] == r.row) & (k["seat_from"] == r.seat)]
        assert list(k["status"])[:2] == ["pending", "confirmed"]


def test_messy_copy_has_range_text_and_messy_cells_and_checks_still_work(season):
    ds, out, results = season
    kill = pd.concat([pd.read_json(p) for p in (out.parent / "client_x").glob("kill_sheet*.json")])
    assert "Seats" in kill.columns and "From Seat" not in kill.columns
    text = kill["Seats"].astype(str)
    assert text.str.contains(r"^\d+-\d+$").any() and text.str.contains(r"^\d+ to \d+$").any()
    holds = pd.read_csv(out.parent / "client_x" / "holds.csv", dtype=str)
    sec = pd.concat([kill["Sec"].astype(str), holds["Sec"].astype(str)])
    assert (sec != sec.str.strip()).any()                      # trailing spaces
    clean, rej = ingest_table(out, "client_x", "kill_sheet")
    assert len(rej) == 0 and len(clean) == len(ds.tables["kill_sheet"])
    found, ids = score_job.messy_found(out)
    assert len(ids) == min(30, len(ds.tables["events"]))
    truth = ds.manifest_errors[ds.manifest_errors["event_id"].isin(ids)]
    per, overall = score_job.score_issues(found, truth)
    assert overall["planted"] > 0 and overall["recall"] >= 0.95 and overall["precision"] >= 0.95
    assert score_job.decoy_false_positives(found, ds.decoys[ds.decoys["event_id"].isin(ids)], truth).empty


# --------------------------------------------------------------------------- pricing guardrails
G = load_guardrails()


def test_guardrail_max_step_10_percent():
    p, c = price.clamp_step(100.0, 130.0, G["max_step_pct"])
    assert p == pytest.approx(110.0) and c == ["GUARDRAIL_CAPPED"]
    p, c = price.clamp_step(100.0, 70.0, G["max_step_pct"])
    assert p == pytest.approx(90.0) and c == ["GUARDRAIL_CAPPED"]
    assert price.clamp_step(100.0, 105.0, G["max_step_pct"]) == (105.0, [])


def test_guardrail_decreases_allowed_or_blocked():
    assert G["allow_decrease"] is True and price.clamp_step(100.0, 95.0, 10, True)[0] == 95.0
    assert price.clamp_step(100.0, 95.0, 10, False) == (100.0, ["DECREASE_BLOCKED"])


def test_guardrail_jurisdiction_cap_and_deal_ceiling():
    assert price.max_price(100.0, None, 5.0) == (pytest.approx(105.0), "JURISDICTION_CAP")
    assert price.max_price(100.0, 102.0, 5.0) == (102.0, "DEAL_CEILING")
    assert price.max_price(100.0, None, None) == (None, None)
    assert price.all_in(100.0, 12, 10) == 110.0 and price.all_in(100.0, 12, None) == 112.0   # fee cap applies


def test_guardrail_accessible_never_above_cheapest_level_in_section():
    fixed, lowered = price.enforce_parity({1: 100.0, 2: 80.0, 3: 85.0, 4: 60.0})
    assert fixed == {1: 100.0, 2: 80.0, 3: 80.0, 4: 60.0} and lowered == {3}
    sec_levels = {"101": {1, 2, 3}, "102": {2, 3, 4}}
    assert price.parity_violations(fixed, sec_levels, {"101": 3, "102": 4}) == []
    assert price.parity_violations({1: 100.0, 2: 80.0, 3: 85.0}, {"101": {1, 2, 3}}, {"101": 3}) == ["101"]


def test_levels_merge_to_at_most_six():
    m = price.merge_levels({1: 300, 2: 200, 3: 150, 4: 140, 5: 100, 6: 60, 7: 30}, {k: 100 for k in range(1, 8)}, 6)
    assert max(m.values()) == 6 and m[3] == m[4]              # the two closest prices merge


def test_level_recommendations_respect_every_guardrail(season, pace):
    ds = season[0]
    fcfg, pcfg = cmp_mod.load_forecast_config(), price.load_pricing_config()
    d = fcfg["decision_days_out"]
    sec = section_inputs(ds, pace, d)
    sec["markup_cap_pct"] = 3.0                                # a tight jurisdiction cap
    comp = cmp_mod.Comparables(pace, ds.tables["events"], fcfg)
    at_d = pace[pace["days_out"] == d]
    sig = price.section_signals(sec, pcfg, G, 3)
    lv = price.level_recommendations(at_d, sig, cmp_mod.pace_table(at_d, comp, d), pcfg, G, 3)
    assert (lv["change_pct"].abs() <= G["max_step_pct"] + 0.02).all()
    assert (lv["recommended_face"] <= lv["ceiling"] + 0.011).all() and (lv["recommended_face"] >= lv["floor"] - 0.011).all()
    up = lv[lv["change_pct"] > 0]
    assert (up["change_pct"] <= 3.0 + 0.02).all()              # jurisdiction cap 3% on increases
    assert lv.groupby("event_id")["price_level"].nunique().max() <= G["max_levels"]
    for _, g in lv.groupby("event_id"):
        p = g.sort_values("price_level")["recommended_face"].tolist()
        assert all(a >= b - 1e-9 for a, b in zip(p, p[1:]))    # prices never rise with the level number: accessible parity
    assert lv["reason_codes"].str.len().gt(0).all()
    assert (lv["all_in_price"] >= lv["recommended_face"]).all()


def test_price_signals_find_planted_pricing(season, pace):
    ds = season[0]
    sec = section_inputs(ds, pace, 14)
    sig = price.section_signals(sec, price.load_pricing_config(), G, 3)
    t = yaml.safe_load((ROOT / "config/uc5/pricing_targets.yaml").read_text(encoding="utf-8"))
    rows = {r[1]: r for r in score_job.pricing_rows(sig, ds.pricing_truth, t)}
    # the planted gaps sit in noise now (confounders, section noise): the floor targets are scored on the full season by
    # uc5_score; on this small season the engine only has to be clearly better than chance (8% of sections are planted)
    assert rows["ALL"][5] >= 0.30 and rows["ALL"][6] >= 0.40, rows["ALL"]
    assert rows["over"][5] >= 0.30 and rows["under"][5] >= 0.20
    dec = sig[sig["direction"] == "decrease"]
    assert (dec["change_pct"] < 0).all() and dec["reason_codes"].str.contains("RESALE_BELOW_PEERS|PACE_BEHIND").all()


# --------------------------------------------------------------------------- forecast
def test_forecast_p80_below_p50_within_seats_and_accurate(season, pace):
    ds = season[0]
    fcfg = cmp_mod.load_forecast_config()
    comp = cmp_mod.Comparables(pace, ds.tables["events"], fcfg)
    actual = pace[pace["days_out"] == 0].groupby("event_id", as_index=False)["sold_to_date"].sum().rename(columns={"sold_to_date": "final_sold"})
    for d, tgt in fcfg["targets"]["mape_event"].items():
        cells = cmp_mod.forecast_cells(pace[pace["days_out"] == d], comp, d)
        assert (cells["forecast_p80"] <= cells["forecast_p50"]).all()
        assert (cells["forecast_p50"] >= cells["sold_to_date"]).all() and (cells["forecast_p50"] <= cells["seats"]).all()
        assert set(cells["method"]) == {"comparables_pace_curve"}
        tot = cmp_mod.event_totals(cells)
        ok = [e for e in tot["event_id"] if comp.comps(e, d)[1] != "all other events"]
        m = cmp_mod.mape(tot[tot["event_id"].isin(ok)], actual)
        assert m["mape"] <= tgt and m["n"] >= 20, (d, m)
        assert 0.6 <= m["coverage_p80"] <= 1.0


def test_pace_compares_with_similar_finished_events(season, pace):
    ds = season[0]
    comp = cmp_mod.Comparables(pace, ds.tables["events"], cmp_mod.load_forecast_config())
    last = ds.tables["events"].sort_values("event_date")["event_id"].iloc[-1]
    idx, group = comp.comps(last, 14)
    assert len(idx) >= 3 and group != "all other events"
    ev = comp.events
    assert (ev.iloc[idx]["event_dt"] <= ev[ev["event_id"] == last]["event_dt"].iloc[0] - pd.Timedelta(days=14)).all()
    pt = cmp_mod.pace_table(pace[(pace["days_out"] == 14) & (pace["event_id"] == last)], comp, 14)
    assert (pt["pace_ratio"].dropna() > 0).all() and (pt["seats"] > 0).all()


def test_ai_allocation_never_exceeds_seats_left_and_keeps_p80_below_p50():
    cells = pd.DataFrame({"event_id": "E1", "section": ["101", "102", "103"], "price_level": 1, "days_out": 14,
                          "seats": [100, 50, 10], "sold_to_date": [60, 10, 9]})
    rem = pd.DataFrame({"event_id": ["E1"], "price_level": [1], "rem_p50": [95.0], "rem_p80": [40.0]})
    out = ai_mod.allocate(cells, rem)
    assert (out["forecast_p50"] <= out["seats"]).all() and (out["forecast_p80"] <= out["forecast_p50"]).all()
    assert out["method"].eq("ai_forecast").all() and (out["forecast_p50"] - out["sold_to_date"]).sum() <= 95 + 3


def test_method_choice_prefers_ai_forecast_unless_much_worse():
    from uc5_venue_studio.jobs.forecast import choose_method
    cfg = cmp_mod.load_forecast_config()
    days = cfg["backtest_days_out"]
    cmp_bt = {d: {"mape": 0.02} for d in days}
    assert choose_method(cfg, {d: {"mape": 0.025} for d in days}, cmp_bt)[0] == "ai_forecast"
    worse_at_30 = {**{d: {"mape": 0.02} for d in days}, 30: {"mape": 0.07}}
    method, why = choose_method(cfg, worse_at_30, cmp_bt)
    assert method == "comparables_pace_curve" and "30 days" in why           # one bad point is enough to fall back
    assert choose_method(cfg, None, cmp_bt)[0] == "comparables_pace_curve"


# --------------------------------------------------------------------------- allotment sanity
A = allot.load_allotment_config()


def _sec(**kw):
    base = {"event_id": "E1", "section": "110", "event_date": date(2027, 6, 30), "seats": 200, "held_seats": 0, "sold": 100,
            "forecast_p50": 150, "forecast_p80": 140, "avg_face": 100.0, "deal_min_price": 30.0, "markup_cap_pct": 20.0,
            "ada_seats": 4, "direction": "none", "first_release": None}
    return {**base, **kw}


def test_allotment_no_action_on_a_sold_out_section():
    assert allot.decide(_sec(sold=200, forecast_p50=200, forecast_p80=200), A, 14) is None
    b = allot.board(pd.DataFrame([_sec(sold=200, forecast_p50=200, forecast_p80=200), _sec(section="111")]), A, 14)
    assert list(b["section"]) == ["111"]


def test_allotment_no_partner_when_p80_unsold_is_zero():
    r = allot.decide(_sec(forecast_p50=200, forecast_p80=200, sold=150), A, 14)
    assert r["action"] == "hold" and r["expected_unsold_p80"] == 0 and "SELLS_OUT_P80" in r["reason_codes"]
    big = allot.decide(_sec(forecast_p50=100, forecast_p80=90), A, 14)
    assert big["action"] == "allot_partner" and big["expected_unsold_p80"] > 0


def test_allotment_partner_floor_never_below_deal_minimum_and_jurisdiction_cap():
    r = allot.decide(_sec(avg_face=40.0, deal_min_price=38.0, forecast_p50=100, forecast_p80=90), A, 14)
    assert r["action"] == "allot_partner" and r["floor_price"] == 38.0 and "FLOOR_DEAL_MIN" in r["reason_codes"]
    assert r["max_price"] == 48.0 and r["floor_price"] <= r["max_price"] and "JURISDICTION_CAP" in r["reason_codes"]
    many = allot.board(pd.DataFrame([_sec(section=str(100 + i), avg_face=float(30 + 7 * i), deal_min_price=float(25 + 6 * i),
                                          forecast_p50=100, forecast_p80=90) for i in range(12)]), A, 14)
    p = many[many["action"] == "allot_partner"]
    mins = {str(100 + i): float(25 + 6 * i) for i in range(12)}
    assert len(p) and all(r.floor_price >= mins[r.section] for r in p.itertuples())


def test_allotment_release_holds_on_their_own_date_and_accessible_seats_stay_locked():
    r = allot.decide(_sec(held_seats=60, forecast_p50=100, forecast_p80=90), A, 14)
    assert r["action"] == "release_holds" and r["by_date"] == date(2027, 6, 16) + pd.Timedelta(days=A["release_notice_days"]).to_pytimedelta()
    assert r["qty"] <= 60 and "ADA_LOCKED" in r["reason_codes"]
    assert r["qty"] <= r["seats_left"]                         # counts never include the locked accessible seats
    assert "ADA_LOCKED" not in allot.decide(_sec(ada_seats=0, forecast_p50=100, forecast_p80=90), A, 14)["reason_codes"]
    later = allot.decide(_sec(held_seats=60, forecast_p50=100, forecast_p80=90, first_release=date(2027, 6, 21)), A, 14)
    assert later["by_date"] == date(2027, 6, 21)               # the hold's own release date
    past = allot.decide(_sec(held_seats=60, forecast_p50=100, forecast_p80=90, first_release=date(2027, 6, 1)), A, 14)
    assert past["by_date"] == date(2027, 6, 16)                # never before the decision day


def test_allotment_order_rescale_then_release_then_partner():
    cut = allot.decide(_sec(held_seats=60, forecast_p50=100, forecast_p80=90, direction="decrease", change_pct=-6.0), A, 14)
    assert cut["action"] == "rescale" and "WITHIN_GUARDRAILS" in cut["reason_codes"]       # a cut comes before holds and partners
    blocked = allot.decide(_sec(forecast_p50=100, forecast_p80=90, direction="decrease", change_pct=0.0), A, 14)
    assert blocked["action"] == "allot_partner"                # the guardrails left no cut, so the next remedy applies
    rel = allot.decide(_sec(held_seats=60, forecast_p50=100, forecast_p80=90), A, 14)
    assert rel["action"] == "release_holds"                    # holds come before partners
    assert allot.decide(_sec(forecast_p50=170, forecast_p80=160), A, 14)["action"] == "hold"    # little unsold: nothing to do


def test_allotment_partner_cap_and_window():
    r = allot.decide(_sec(forecast_p50=100, forecast_p80=90), A, 30)     # 110 seats unsold even cautiously, 200 seats
    assert r["action"] == "allot_partner"
    assert r["qty"] == int(A["partner_cap_share"] * 200) and "PARTNER_CAPPED" in r["reason_codes"]       # at most 25% of the section
    assert r["by_date"] == date(2027, 6, 30) - pd.Timedelta(days=A["partner_max_days_before"]).to_pytimedelta()
    assert "PARTNER_WINDOW" in r["reason_codes"]               # 30 days out: not earlier than 10 days before the event
    near = allot.decide(_sec(forecast_p50=100, forecast_p80=90), A, 7)
    assert near["by_date"] == date(2027, 6, 23) and "PARTNER_WINDOW" not in near["reason_codes"]       # already inside the window


def test_allotment_board_end_to_end_on_the_small_season(season, pace):
    ds = season[0]
    sec = section_inputs(ds, pace, 14)
    cells = cmp_mod.forecast_cells(pace[pace["days_out"] == 14], cmp_mod.Comparables(pace, ds.tables["events"], cmp_mod.load_forecast_config()), 14)
    f = cells.groupby(["event_id", "section"], as_index=False)[["forecast_p50", "forecast_p80"]].sum()
    sec = sec.merge(f, on=["event_id", "section"])
    b = allot.board(sec, A, 14)
    assert set(b["action"]) <= set(allot.ACTIONS) and len(b)
    soldout = sec[sec["seats"] - sec["sold"] <= 0]
    assert not b.merge(soldout[["event_id", "section"]]).shape[0]
    pa = b[b["action"] == "allot_partner"]
    assert (pa["expected_unsold_p80"] > 0).all()
    mins = ds.tables["deal_sheet"].set_index("event_id")["min_price"]
    assert all(r.floor_price >= float(mins[r.event_id]) - 1e-9 for r in pa.itertuples())
    assert b["reason_codes"].str.len().gt(0).all() and b["by_date"][b["action"].isin(["release_holds", "allot_partner"])].notna().all()


# --------------------------------------------------------------------------- bundle, SQL, DDL
def test_new_sql_renders_and_ddl_has_no_drops():
    vals = {"catalog": "c", "schema": "s", "grid": "0, 7", "days_out": 14, "interval_width": 0.6, "horizon_date": "2000-12-31",
            "w_view": 0.6, "w_dist": 0.4}
    for f in ("forecast/10_sales_pace.sql", "forecast/20_sales_daily.sql", "forecast/30_ai_forecast.sql",
              "forecast/35_ai_remaining.sql", "forecast/40_write_forecast.sql", "pricing/10_section_inputs.sql",
              "pricing/20_write_price.sql", "pricing/30_write_allotment.sql", "score/10_write_eval.sql", "score/20_forecast_totals.sql"):
        stmts = load_statements(ROOT / "sql" / "uc5" / f, vals)
        assert stmts and not any("${" in s for s in stmts), f
    text = (ROOT / "sql/uc5/ddl/70_hard_mode_and_forecast.sql").read_text(encoding="utf-8").upper()
    assert "DROP " not in text and "ALTER TABLE" in text
    for t in ("GOLD_SELLTHROUGH_FORECAST", "TRUTH_DECOYS", "GOLD_PRICE_SECTION_SIGNAL", "GOLD_SALES_PACE"):
        assert f"CREATE TABLE IF NOT EXISTS ${{CATALOG}}.${{SCHEMA}}.{t}" in text
    fc = text.split("GOLD_SELLTHROUGH_FORECAST (", 1)[1].split(") USING DELTA", 1)[0]
    for c in ("EVENT_ID", "SECTION", "PRICE_LEVEL", "DAYS_OUT", "SOLD_TO_DATE", "FORECAST_P50", "FORECAST_P80", "METHOD", "CREATED_AT"):
        assert c in fc


def test_jobs_and_variables_in_the_bundle():
    spec = yaml.safe_load((ROOT / "uc5/resources/uc5_jobs.yml").read_text(encoding="utf-8").replace("\r\n", "\n"))["resources"]["jobs"]
    assert {"uc5_forecast", "uc5_price", "uc5_allot", "uc5_score", "uc5_build_manifest"} <= set(spec)
    b = spec["uc5_build_manifest"]["tasks"][0]["spark_python_task"]["parameters"]
    assert b[b.index("--as-of-date") + 1] == "${var.as_of_date}"
    g = spec["uc5_generate"]["tasks"][0]["spark_python_task"]["parameters"]
    assert g[g.index("--hard-mode") + 1] == "${var.hard_mode}"
    assert "--warehouse-id" in spec["uc5_forecast"]["tasks"][0]["spark_python_task"]["parameters"]
    bundle = yaml.safe_load((ROOT / "uc5/databricks.yml").read_text(encoding="utf-8").replace("\r\n", "\n"))["variables"]
    assert bundle["as_of_date"]["default"] == "today" and bundle["hard_mode"]["default"] == "true"


def test_hard_mode_flag_is_on_by_default_and_can_be_switched_off():
    assert load_gen_config(small=True)["hard_mode"] is True
    off = build_dataset(load_gen_config(small=True, hard_mode=False), limit_events=4)
    assert off.decoys.empty and off.tables["seats"]["aisle_pair_seat_id"].isna().all()


def test_bundles_are_separate_and_job_names_do_not_overlap():
    names = {}
    for uc in ("uc1", "uc5"):
        jobs = {}
        for f in (ROOT / uc / "resources").glob("*.yml"):
            jobs.update(yaml.safe_load(f.read_text(encoding="utf-8").replace("\r\n", "\n"))["resources"].get("jobs", {}))
        names[uc] = {j["name"] for j in jobs.values()}
        assert yaml.safe_load((ROOT / uc / "databricks.yml").read_text(encoding="utf-8"))["bundle"]["name"].startswith(f"cme_{uc}_")
    assert not names["uc1"] & names["uc5"]
    assert all(n.startswith("uc1_") for n in names["uc1"]) and all(n.startswith("uc5_") for n in names["uc5"])



# --------------------------------------------------------------------------- realism (confounders, guardrail scenarios, unkill)
def test_live_kills_drop_a_kill_that_a_newer_sheet_released():
    from uc5_venue_studio.manifest.inputs import live_kills
    k = pd.DataFrame([
        {"section": "110", "row": "A", "seat_from": 1, "seat_to": 6, "reason": "camera", "status": "confirmed"},
        {"section": "110", "row": "A", "seat_from": 1, "seat_to": 6, "reason": "camera", "status": "released"},
        {"section": "110", "row": "B", "seat_from": 3, "seat_to": 4, "reason": "other", "status": "confirmed"},
        {"section": "111", "row": "A", "seat_from": 1, "seat_to": 6, "reason": "other", "status": "pending"}])
    got = live_kills(k)
    assert list(zip(got["section"], got["row"], got["status"])) == [("110", "B", "confirmed"), ("111", "A", "pending")]
    assert live_kills(k.iloc[[0, 2]]).shape[0] == 2          # no release row: untouched


def test_unkill_decoy_is_in_the_truth_with_a_released_row_and_a_hold(season):
    ds = season[0]
    d = ds.decoys[ds.decoys["decoy_type"] == "unkill"]
    assert len(d) >= 2 and (d["check_code"] == "M1").all()
    kills = ds.tables["kill_sheet"]
    assert "released" in set(kills["status"])
    r = d.iloc[0]
    k = kills[(kills["event_id"] == r["event_id"]) & (kills["section"] == r["section"]) & (kills["row"] == r["row"])]
    assert {"confirmed", "released"} <= set(k["status"])


def test_guardrail_scenarios_are_planted_and_section_gaps_are_in_the_pricing_truth(season):
    ds = season[0]
    g = ds.guardrails
    assert set(g["guardrail"]) == {"step_cap", "jurisdiction_cap", "deal_floor", "ada_parity"}
    pt = ds.pricing_truth.set_index(["event_id", "section"])
    for r in g[g["guardrail"].isin(["step_cap", "jurisdiction_cap"])].itertuples():
        assert (r.event_id, r.section) in pt.index
    ev = ds.tables["events"].set_index("event_id")
    assert (ev.loc[g[g["guardrail"] == "jurisdiction_cap"]["event_id"], "state"] == "JUR-A").all()
    assert g[g["guardrail"] == "deal_floor"]["price_level"].notna().all() and g[g["guardrail"] == "ada_parity"]["price_level"].notna().all()
    for r in g[g["guardrail"] == "ada_parity"].itertuples():       # two neighbouring levels priced within a few percent
        lp = ds.ticketer[r.event_id].groupby("price_level")["face_price"].first()
        assert 0 < 1 - lp[r.price_level] / lp[r.price_level - 1] <= 0.031 and len(lp) <= 6


def test_resale_follows_demand_not_the_planted_label(season, pace):
    """Planted sections lean the right way, but the resale ratio overlaps with fair sections: it comes from the demand model."""
    ds = season[0]
    sec = section_inputs(ds, pace, 14)
    m = sec.merge(ds.pricing_truth, on=["event_id", "section"], how="left")
    m["rel"] = m["resale_ratio"] / m.groupby("event_id")["resale_ratio"].transform("median")
    fair, over, under = m[m["planted"].isna()]["rel"], m[m["planted"] == "over"]["rel"], m[m["planted"] == "under"]["rel"]
    assert over.median() < fair.median() < under.median()
    assert (over > fair.quantile(0.25)).mean() > 0.15 and (under < fair.quantile(0.75)).mean() > 0.15     # overlap: noise matters


def test_confounders_and_realistic_sell_through(season):
    ds = season[0]
    ctx = ds.context
    assert set(ctx.columns) == {"event_id", "dow", "month", "team_form", "competing", "weather", "artist_tier"}   # known in advance; no planted columns
    assert ctx["weather"].any() and ctx["competing"].any()
    cat = ds.tables["events"].set_index("event_id")["category"]
    is_concert = cat.reindex(ctx["event_id"]).to_numpy() == "concert"
    assert set(ctx[is_concert]["artist_tier"]) <= {"A", "B", "C"} and ctx[~is_concert]["artist_tier"].eq("").all()
    seats = ds.tables["seats"][["seat_id", "section"]].drop_duplicates("seat_id")
    rows = []
    for eid, t in ds.ticketer.items():
        sellable = t[t["status"].isin(["sold", "available"]) & ~t["is_accessible"] & ~t["is_companion"]].merge(seats, on="seat_id")
        up = sellable["section"].astype(str).str.startswith("2")
        sold = sellable["status"] == "sold"
        rows.append((cat[eid], sold.mean(), sold[~up].mean(), sold[up].mean()))
    df = pd.DataFrame(rows, columns=["cat", "all", "lower", "upper"])
    assert 0.6 <= df["all"].mean() <= 0.95 and (df["lower"] > df["upper"]).mean() > 0.9        # upper bowl sells less
    assert df["all"].min() < df["all"].mean() - 0.05                                            # a few soft events


def test_section_step_cap_and_jurisdiction_cap_in_the_signal():
    rng = np.random.default_rng(5)
    n = 24
    val = np.linspace(0.2, 0.9, n)
    sold = (600 / (1 + np.exp(-(0.3 + 2.5 * (val - 0.5) + rng.normal(0, 0.12, n))))).astype(int)
    sold[10] = 598                                           # one section far hotter than its value says
    base = pd.DataFrame({"event_id": "E1", "section": [str(100 + i) for i in range(n)], "event_date": date(2027, 6, 30),
                         "seats": np.full(n, 600), "sold": sold, "seat_value": val, "resale_ratio": 1.0 + 0.02 * rng.normal(size=n),
                         "avg_face": 80.0, "markup_cap_pct": 20.0})
    base.loc[10, "resale_ratio"] = 1.8
    pcfg = price.load_pricing_config()
    sig = price.section_signals(base, pcfg, G, 3).set_index("section")
    assert sig.loc["110", "direction"] == "increase" and sig.loc["110", "raw_change_pct"] > G["max_step_pct"]
    assert sig.loc["110", "change_pct"] == G["max_step_pct"] and "GUARDRAIL_CAPPED" in sig.loc["110", "reason_codes"]
    assert sig.loc["110", "recommended_face"] == pytest.approx(80.0 * 1.10)
    capped = price.section_signals(base.assign(markup_cap_pct=5.0), pcfg, G, 3).set_index("section")
    assert capped.loc["110", "change_pct"] == 5.0 and "JURISDICTION_CAP" in capped.loc["110", "reason_codes"]
    assert (capped["change_pct"].clip(lower=0) <= 5.0 + 1e-9).all()


def test_guardrail_scoring_is_integrity_per_registered_guardrail():
    sig = pd.DataFrame({"event_id": ["E1", "E1", "E2"], "section": ["110", "111", "110"],
                        "reason_codes": ["GUARDRAIL_CAPPED", "NO_SIGNAL", "GUARDRAIL_CAPPED,JURISDICTION_CAP"],
                        "raw_change_pct": [14.0, 0.0, 12.0], "change_pct": [10.0, 0.0, 5.0]})
    rec = pd.DataFrame({"event_id": ["E3", "E3"], "price_level": [5, 6], "reason_codes": ["", "DEAL_FLOOR"], "current_face": [45.0, 40.0],
                        "recommended_face": [45.0, 40.0], "floor": [40.0, 40.0], "max_price": [50.0, None]})
    truth = pd.DataFrame({"event_id": ["E1", "E2", "E3", "E4"], "guardrail": ["step_cap", "jurisdiction_cap", "deal_floor", "ada_parity"],
                          "section": ["110", "110", "", ""], "price_level": [None, None, 6, 3]})
    rows = {r[1]: r for r in score_job.guardrail_rows(sig, rec, truth, 10.0)}
    assert rows["step_cap"][2] == 2 and rows["step_cap"][4] == 2 and rows["step_cap"][5] == 1.0
    assert all(rows[g][7] for g in ("step_cap", "jurisdiction_cap", "deal_floor", "ada_parity"))
    bad = rec.assign(recommended_face=[55.0, 30.0])                       # above the limit, below the floor, rising with the level
    rows = {r[1]: r for r in score_job.guardrail_rows(sig, bad, truth, 10.0)}
    assert not rows["jurisdiction_cap"][7] and not rows["deal_floor"][7]


def test_forecast_mlflow_logging_never_fails_the_job():
    from uc5_venue_studio.jobs.forecast import log_mlflow
    cfg = cmp_mod.load_forecast_config()
    msg = log_mlflow(cfg, object(), {"comparables_pace_curve": {30: {"mape": 0.03, "coverage_p80": 0.9, "n": 10}}, "ai_forecast": None},
                     "comparables_pace_curve", "test", 14)
    assert isinstance(msg, str) and msg.startswith("MLflow")
