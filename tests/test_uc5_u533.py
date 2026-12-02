"""U5-3.3 tests: scoring keys are never truncated or merged, the pricing oracle comes from the generator's value model,
oracle scoring (precision@N, $-weighted recall, sigma table), step_cap as a guardrail (integrity) test, model default."""
import copy
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))

from test_uc5_u53 import pace, season  # noqa: E402,F401
from uc5_helpers import section_inputs  # noqa: E402
from core.eval import score as core_score  # noqa: E402
from uc5_venue_studio.configs import load_guardrails  # noqa: E402
from uc5_venue_studio.gen.writer import folders  # noqa: E402
from uc5_venue_studio.jobs import score as score_job  # noqa: E402
from uc5_venue_studio.manifest.inputs import score_issues  # noqa: E402
from uc5_venue_studio.pricing import engine as price  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TARGETS = yaml.safe_load((ROOT / "config/uc5/pricing_targets.yaml").read_text(encoding="utf-8"))
G = load_guardrails()


# --------------------------------------------------------------------------- Part 0: scoring keys
LONG_A, LONG_B = "EVT-2026-0001-A", "EVT-2026-0001-B"      # equal for the first 14 characters


def test_core_score_keeps_ids_that_differ_after_character_ten_apart():
    assert LONG_A[:10] == LONG_B[:10]
    truth = pd.DataFrame({"event_id": [LONG_A, LONG_B], "section": ["101", "101"], "issue_type": ["x", "x"], "expected_amount": [1.0, 2.0]})
    found = pd.DataFrame({"event_id": [LONG_A], "section": ["101"], "code": ["x"]})
    per, overall = core_score(found, truth, keys=["event_id", "section"], code_col="code")
    assert overall["planted"] == 2 and overall["found"] == 1 and overall["matched"] == 1 and overall["recall"] == 0.5
    assert overall["planted_amount"] == 3.0


def test_core_score_case_and_inner_padding_are_different_keys_but_outer_blanks_are_not():
    t = pd.DataFrame({"event_id": ["E1", "E1", "E1"], "section": ["a1", "A1", "A01"], "issue_type": ["x"] * 3, "expected_amount": [0.0] * 3})
    f = pd.DataFrame({"event_id": ["E1"], "section": ["A1"], "code": ["x"]})
    _, o = core_score(f, t, keys=["event_id", "section"], code_col="code")
    assert o["planted"] == 3 and o["matched"] == 1        # a1, A1 and A01 are three rows
    # leading / trailing blanks (messy client files) are the same key by design: strip only, nothing else
    f2 = pd.DataFrame({"event_id": ["E1"], "section": [" a1 "], "code": ["x"]})
    _, o2 = core_score(f2, t, keys=["event_id", "section"], code_col="code")
    assert o2["matched"] == 1 and o2["found"] == 1


def test_manifest_scoring_does_not_merge_long_ids_or_sections():
    truth = pd.DataFrame({"event_id": [LONG_A, LONG_B], "check_code": ["M1", "M1"], "section": ["SEC-LOWER-0001-X", "SEC-LOWER-0001-Y"], "row": ["A", "A"]})
    found = truth.iloc[[0]]
    _, o = score_issues(found, truth)
    assert o["planted"] == 2 and o["matched"] == 1


def test_pricing_scoring_does_not_merge_long_ids():
    sig = pd.DataFrame({"event_id": [LONG_A], "section": ["SEC-LOWER-0001-X"], "direction": ["increase"], "score": [3.0], "raw_change_pct": [7.5]})
    truth = pd.DataFrame({"event_id": [LONG_A, LONG_B], "section": ["SEC-LOWER-0001-X", "SEC-LOWER-0001-X"], "planted": ["under", "under"],
                          "magnitude_pct": [30.0, 30.0]})
    rows = {r[1]: r for r in score_job.pricing_rows(sig[["event_id", "section", "direction"]], truth, TARGETS)}
    assert rows["ALL"][2] == 2 and rows["ALL"][4] == 1
    oracle = pd.DataFrame({"event_id": [LONG_A, LONG_B], "section_id": ["SEC-LOWER-0001-X"] * 2, "gap_pct": [30.0, 30.0], "gap_source": ["planted"] * 2})
    orows = {r[1]: r for r in score_job.oracle_rows(sig, oracle, TARGETS)}
    assert orows["ORACLE_ALL"][2] == 2 and orows["ORACLE_ALL"][4] == 1


# --------------------------------------------------------------------------- 1. oracle from the value model
def test_noise_classes_are_named_in_config_and_exist():
    gen = yaml.safe_load((ROOT / "config/uc5/gen.yaml").read_text(encoding="utf-8"))
    nc = gen["noise_classes"]
    assert nc["value"] == ["demand.section_noise"]
    for path in nc["value"] + nc["sampling"]:
        a, b = path.split(".")
        assert b in gen[a], path


def test_oracle_gap_follows_the_value_model_and_planted_gaps(season):
    ds, out, _ = season
    o = ds.pricing_oracle
    assert list(o.columns) == ["event_id", "section_id", "face_price", "true_value_price", "gap_pct", "gap_source"]
    assert set(o["gap_source"]) == {"planted", "value_drift"} and o[["event_id", "section_id"]].duplicated().sum() == 0
    csv = pd.read_csv(folders(out)[2] / "pricing_oracle.csv")
    assert len(csv) == len(o)
    # gap is true value / face - 1 in percent
    assert np.allclose(o["true_value_price"] / o["face_price"] - 1, o["gap_pct"] / 100.0, atol=1e-3)
    # planted sections: the value model gives +m% (under) or -m/(1+m) (over) before the section's own value noise
    p = ds.pricing_truth.merge(o, left_on=["event_id", "section"], right_on=["event_id", "section_id"])
    assert len(p) == len(ds.pricing_truth) and (p["gap_source"] == "planted").all()
    el = yaml.safe_load((ROOT / "config/uc5/gen.yaml").read_text(encoding="utf-8"))["demand"]["elasticity"]
    sign = np.where(p["planted"] == "under", 1.0, -1.0)
    base = np.expm1(sign * np.log1p(p["magnitude_pct"] / 100.0)) * 100.0
    assert np.sign(p["gap_pct"]).eq(np.sign(base)).mean() > 0.95                    # the value noise is small next to the planted gap
    assert abs(float(np.median(p["gap_pct"] - base))) < 100 * (math.exp(0.05 / el) - 1) * 4
    # value_drift sections are the others; they are mostly small
    d = o[o["gap_source"] == "value_drift"]
    assert len(d) + len(p) == len(o) and (d["gap_pct"].abs() < 15).mean() > 0.9


def test_oracle_is_deterministic_and_never_uses_engine_output():
    text = (ROOT / "src/uc5_venue_studio/gen/model.py").read_text(encoding="utf-8")
    body = text.split("def _oracle", 1)[1].split("\ndef ", 1)[0]
    code = body.split('"""')[2]
    assert "rng" not in code and "random" not in code              # sampling noise is off: no random draw in the oracle
    assert "engine" not in code and "signal" not in code


# --------------------------------------------------------------------------- 2. oracle scoring
def _toy():
    keys = [("E1", f"S{i}") for i in range(10)]
    # gaps: five material under/over, five not
    gap = [30, -25, 20, -18, 16, 5, -5, 2, -3, 14]
    oracle = pd.DataFrame({"event_id": [k[0] for k in keys], "section_id": [k[1] for k in keys], "gap_pct": gap,
                           "gap_source": ["planted"] * 5 + ["value_drift"] * 5})
    stakes = pd.DataFrame({"event_id": "E1", "section": [k[1] for k in keys], "avg_face": 100.0, "unsold": 10})
    return oracle, stakes


def test_oracle_scoring_counts_right_direction_on_material_sections_only():
    oracle, stakes = _toy()
    d = ["increase", "decrease", "none", "increase", "increase", "increase", "none", "none", "none", "none"]   # S3 wrong way, S5 not material
    sc = [3.0, -3.0, 0.5, 2.5, 2.1, 2.2, 0, 0, 0, 0]
    sig = pd.DataFrame({"event_id": "E1", "section": [f"S{i}" for i in range(10)], "direction": d, "score": sc,
                        "raw_change_pct": [7.5, -7.5, 0, 6.25, 5.25, 5.5, 0, 0, 0, 0]})
    rows = {r[1]: r for r in score_job.oracle_rows(sig, oracle, TARGETS, stakes=stakes)}
    a = rows["ORACLE_ALL"]
    assert a[2] == 5 and a[3] == 5 and a[4] == 3                        # 5 material, 5 flags, 3 right (S0, S1, S4)
    assert a[5] == pytest.approx(3 / 5) and a[6] == pytest.approx(3 / 5)
    assert rows["P_AT_200"][3] == 5 and rows["P_AT_200"][8] == pytest.approx(3 / 5)
    assert rows["RECALL_USD"][8] == pytest.approx((30 + 25 + 16) / (30 + 25 + 20 + 18 + 16))
    assert rows["SRC_planted"][2] == 5 and rows["SRC_value_drift"][2] == 0 and rows["SRC_value_drift"][8] == 5.0
    assert rows["NONMATERIAL_FLAGGED"][3] == 1                          # S5
    assert rows["MERGE_RULE"][7] is False                               # 60% / 60% is under both bars
    assert {"SIGMA_1.5", "SIGMA_2", "SIGMA_2.5", "SIGMA_3"} <= set(rows)
    assert rows["SIGMA_3"][3] == 2 and rows["SIGMA_3"][6] == 1.0


def test_precision_at_n_ranks_by_money_at_stake():
    oracle, stakes = _toy()
    stakes.loc[stakes["section"] == "S5", "unsold"] = 1000                # a false positive with the biggest stake leads the list
    sig = pd.DataFrame({"event_id": "E1", "section": ["S0", "S5"], "direction": ["increase", "increase"], "score": [3, 3],
                        "raw_change_pct": [5.0, 5.0]})
    t = {**TARGETS, "precision_at": 1}
    rows = {r[1]: r for r in score_job.oracle_rows(sig, oracle, t, stakes=stakes)}
    assert rows["P_AT_1"][8] == 0.0                                       # the top-1 flag by $ is the non-material S5
    t2 = {**TARGETS, "precision_at": 2}
    assert {r[1]: r for r in score_job.oracle_rows(sig, oracle, t2, stakes=stakes)}["P_AT_2"][8] == 0.5


def test_merge_rule_row_is_met_by_either_basis():
    oracle, stakes = _toy()
    sig = pd.DataFrame({"event_id": "E1", "section": [f"S{i}" for i in range(5)],
                        "direction": ["increase", "decrease", "increase", "decrease", "increase"], "score": [3, -3, 3, -3, 3],
                        "raw_change_pct": [7.5, -7.5, 5, -4.5, 4]})
    rows = {r[1]: r for r in score_job.oracle_rows(sig, oracle, TARGETS, stakes=stakes)}
    assert rows["MERGE_RULE"][7] is True and rows["MERGE_RULE"][5] == 1.0 and rows["MERGE_RULE"][6] == 1.0
    assert TARGETS["material_gap_pct"] == 15 and TARGETS["oracle_recall"] == 0.70 and TARGETS["precision_at_n"] == 0.80


def test_guardrail_scenario_sections_stay_out_of_oracle_pricing_except_step_cap():
    assert "step_cap" not in score_job.SECTION_SCENARIOS and "deal_floor" in score_job.SECTION_SCENARIOS
    gt = pd.DataFrame({"event_id": ["E1", "E2"], "guardrail": ["step_cap", "deal_floor"], "section": ["S0", "S1"], "price_level": [None, 5.0]})
    scope = score_job.guardrail_scope(gt, pd.DataFrame({"event_id": [], "section": [], "price_level": []}))
    assert scope == {("E2", "S1")}


def test_pricing_code_default_is_per_event_fit():
    assert price.load_pricing_config()["model"]["pooled"] is False


# --------------------------------------------------------------------------- 4. step_cap: a guardrail test, not a detection test
def test_step_cap_fixture_forced_plus_25_is_clipped_to_plus_10_with_the_code():
    for i in range(9):
        cur = 50.0 + 10 * i
        new, codes = price.clamp_step(cur, cur * 1.25, G["max_step_pct"])
        assert new == pytest.approx(cur * 1.10) and codes == ["GUARDRAIL_CAPPED"]
    sig = pd.DataFrame({"raw_change_pct": [25.0] * 9, "change_pct": [10.0] * 9, "reason_codes": ["PACE_AHEAD,GUARDRAIL_CAPPED"] * 9})
    assert score_job.step_cap_integrity(sig, G["max_step_pct"]) == {"n": 9, "clipped": 9}
    bad = sig.assign(change_pct=[10.0] * 8 + [25.0])
    assert score_job.step_cap_integrity(bad, G["max_step_pct"]) == {"n": 9, "clipped": 8}


def test_step_cap_on_the_real_signal_path_clips_every_forced_raw_move(season, pace):
    ds = season[0]
    sec = section_inputs(ds, pace, 14)
    cfg = copy.deepcopy(price.load_pricing_config())
    cfg["signal"]["step_per_point_pct"] = 25.0                           # every flagged section now wants a move of 25% per sigma point
    out = price.section_signals(sec, cfg, G, 3, days_out=14)
    big = out[out["raw_change_pct"].abs() > G["max_step_pct"]]
    assert len(big) >= 9
    assert score_job.step_cap_integrity(out, G["max_step_pct"]) == {"n": len(big), "clipped": len(big)}
    assert (big["change_pct"].abs() <= G["max_step_pct"] + 1e-9).all()
