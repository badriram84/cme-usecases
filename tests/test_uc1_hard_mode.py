"""UC1 hard mode: generator switch, edge bands, noise self-check, scoring suites, and the repo hygiene guards."""
import re
from pathlib import Path

import pandas as pd
import pytest

from uc1_ad_revenue import scoring
from uc1_ad_revenue.gen.model import build_dataset, load_gen_config

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def clean():
    return build_dataset(load_gen_config(small=True))


@pytest.fixture(scope="module")
def hard():
    return build_dataset(load_gen_config(small=True, hard_mode=True))


def test_default_is_clean_and_has_no_noise_truth(clean):
    assert load_gen_config()["hard_mode"] is False
    tf = clean.truth.to_frame()
    assert set(tf["source"]) == {"planted"} and clean.stats["noise_truth_rows"] == 0
    assert "edge_l3_planted" not in clean.stats


def test_hard_adds_edge_band_gaps_only_on_top_of_clean(clean, hard):
    c, h = clean.truth.to_frame(), hard.truth.to_frame()
    assert hard.stats["edge_l3_planted"] > 0 and hard.stats["edge_noise_lines"] > 0
    # Exact on every code, payments included: each generator module has its own random stream, so hard mode cannot shift clean draws.
    # Each double-gap line adds TWO truth rows (L1 and L11).
    planted = lambda f: int(((f["source"] == "planted")).sum())  # noqa: E731
    extra = sum(hard.stats[k] for k in ("mid_month_rate_l11", "mid_month_basis_l4", "edge_l1", "edge_l11", "edge_underpaid"))
    assert planted(h) == planted(c) + hard.stats["edge_l3_planted"] + 2 * hard.stats["double_gap_l1_l11"] + extra
    assert all(hard.stats[k] > 0 for k in ("mid_month_rate_l11", "mid_month_basis_l4", "edge_l1", "edge_l11", "edge_underpaid"))
    by = lambda f: f[f["source"] == "planted"]["gap_code"].value_counts()  # noqa: E731
    assert by(h).get("overpaid", 0) == by(c).get("overpaid", 0)
    assert by(h).get("underpaid", 0) == by(c).get("underpaid", 0) + hard.stats["edge_underpaid"]
    edge = h[h["description"].str.contains("edge band")]
    assert len(edge) == hard.stats["edge_l3_planted"] and set(edge["gap_code"]) == {"L3"}


def test_edge_bands_are_where_the_config_says(hard):
    """Digital line-months: 1P/3P gap lands in 9.0-9.9% (noise) or 10.1-11% (planted L3) for the edge lines."""
    d1 = hard.tables["delivery_1p"].groupby("ad_server_line_id")["impressions"].sum()
    gaps = []
    ords = hard.tables["orders"].set_index("ad_server_line_id")
    d3 = hard.tables["verification_3p"].groupby("ad_server_line_id")["measured_impressions"].sum()
    for a in d1.index:
        if a in ords.index:
            gaps.append(float((d1[a] - d3[a]) / d1[a] * 100))
    assert any(9.0 <= g <= 9.9 for g in gaps) or any(10.1 <= g <= 11.1 for g in gaps)


def _frames():
    truth = pd.DataFrame({"order_line_id": ["A", "B", "C", "N"], "invoice_period": ["2027-01-01"] * 4,
                          "gap_code": ["L3", "L3", "L1", "L3"], "expected_gap_amt": [100.0, 50.0, 10.0, 5.0],
                          "source": ["planted", "planted", "planted", "noise"]})
    findings = pd.DataFrame({"order_line_id": ["A", "C", "D", "N", "X"], "invoice_period": ["2027-01-01"] * 5,
                             "gap_code": ["L3", "L1", "L3", "L3", "L3"], "gap_amt": [100.0, 10.0, 7.0, 5.0, 3.0],
                             "confidence": [0.9, 0.9, 0.6, 0.6, 0.5]})
    decoys = pd.DataFrame({"order_line_id": ["X", "Y"], "invoice_period": ["2027-01-01"] * 2,
                           "looks_like_code": ["L3", "L3"]})
    ledger = pd.DataFrame({"order_line_id": ["A", "B", "C"], "invoice_period": ["2027-01-01"] * 3,
                           "billable_amt": [1000.0, 1000.0, 20.0]})
    return findings, truth, decoys, ledger


def test_suites_noise_truth_counts_decoys_do_not():
    rows = scoring.score_all(*_frames())
    by = {(r["suite"], r["segment"], r["code"], r["truth_source"]): r for r in rows}
    g = by[("gaps", None, "ALL", "all")]
    assert (g["planted"], g["found"], g["true_positives"]) == (4, 4, 3)      # N (noise truth) counts; X (decoy) does not
    assert by[("gaps", None, "ALL", "planted")]["true_positives"] == 2 and by[("gaps", None, "ALL", "noise")]["found"] == 1
    dec = by[("decoys", "L3", "L3", None)]
    assert (dec["planted"], dec["found"]) == (2, 1)                           # X flagged, Y ignored
    assert by[("noise", None, "ALL", None)]["found"] == 1                     # D: no truth, no decoy
    assert by[("size_band", "5-20%", "ALL", "planted")]["planted"] == 2       # A 10%, B 5%
    assert by[("size_band", "over 20%", "ALL", "planted")]["true_positives"] == 1   # C: 10/20 found
    assert by[("confidence", "high", "ALL", None)]["precision"] == 1.0


def test_decoy_kinds_and_amount_diffs():
    findings, truth, decoys, ledger = _frames()
    decoys["decoy_id"] = ["L3_higher-001", "L3_outage-001"]
    by = {(r["suite"], r["segment"]): r for r in scoring.score_all(findings, truth, decoys, ledger)}
    assert by[("decoys", "L3_higher")]["found"] == 1 and by[("decoys", "L3_outage")]["found"] == 0
    per, top = scoring.amount_diffs(findings, truth)
    assert per.set_index("gap_code").loc["L3", "n"] == 2 and len(top) <= 5


def test_floors():
    rows = scoring.score_all(*_frames())
    assert not scoring.floors_met(rows, "clean") and not scoring.floors_met(rows, "hard")


def test_rules_and_transforms_never_read_truth():
    pat = re.compile(r"truth_|decoy|[\\/]truth[\\/]|planted", re.I)
    for folder in ("transform", "rules"):
        for f in (ROOT / "sql" / "uc1" / folder).glob("*.sql"):
            assert not pat.search(f.read_text(encoding="utf-8")), f"{f.name} references truth or decoy data"


def test_no_email_in_config_uc1_or_resources():
    for base in ("config", "uc1", "uc5/resources", "resources"):
        for f in (ROOT / base).rglob("*"):
            if f.is_file() and f.suffix in {".yml", ".yaml", ".sql", ".py", ".md", ".json"} and ".databricks" not in f.parts and not {"src", "config", "sql"} & set(f.relative_to(ROOT / base).parts[1:2]):   # vendored copies in app/ are git-ignored
                assert "@" not in f.read_text(encoding="utf-8", errors="ignore"), f"@ found in {f.relative_to(ROOT)}"


def test_clean_floors_gate_recall_and_precision_only():
    assert set(scoring.FLOORS["clean"]) == {"recall", "precision"}
    rows = [{"suite": "gaps", "code": "ALL", "truth_source": "all", "recall": 1.0, "precision": 1.0, "planted": 1, "found": 1,
             "true_positives": 1, "amount_planted": 100.0, "amount_found": 80.0, "segment": None}]
    assert scoring.floors_met(rows, "clean") and not scoring.floors_met(rows, "hard")   # $ recall 80% is not gated in clean


def test_hard_decoys_one_per_kind_clean_has_none(clean, hard):
    assert len(clean.decoys) == 0 and all(len(clean.tables[t]) == 0 for t in ("io_amendment", "fee_waiver", "credit_memo", "vendor_outage"))
    kinds = set(hard.decoys["decoy_id"].str.rsplit("-", n=1).str[0])
    assert {"L1_makegood", "L1_credit", "L3_higher", "L3_outage", "L4_amend", "L10_waiver", "L11_amend", "CM_rebill"} - {"L10_waiver"} <= kinds
    # payment truth is invoice-level (keyed on the first line of the invoice) and fixed by the payments stream, so it can share a line-month
    # with a line-level decoy; the line-level codes never do
    tf = hard.truth.to_frame()
    tf = tf[~tf["gap_code"].isin(["overpaid", "underpaid"])]
    assert not set(zip(hard.decoys["order_line_id"], hard.decoys["invoice_period"])) & set(zip(tf["order_line_id"], tf["invoice_period"]))
    cm = hard.tables["credit_memo"]
    assert set(cm["reverses_credit_memo_id"].dropna()) <= set(cm["credit_memo_id"])


def test_line_ids_are_not_truncated_when_matching():
    """ORD-1012-01 and ORD-1012-02 are different lines (an old 10-character cut merged them)."""
    truth = pd.DataFrame({"order_line_id": ["ORD-1012-01", "ORD-1012-02"], "invoice_period": ["2027-01-01"] * 2,
                          "gap_code": ["L2", "L2"], "expected_gap_amt": [100.0, 5.0], "source": ["planted"] * 2})
    findings = pd.DataFrame({"order_line_id": ["ORD-1012-01"], "invoice_period": ["2027-01-01"], "gap_code": ["L2"],
                             "gap_amt": [100.0], "confidence": [0.9]})
    ledger = pd.DataFrame({"order_line_id": ["ORD-1012-01"], "invoice_period": ["2027-01-01"], "billable_amt": [1000.0]})
    rows = scoring.score_all(findings, truth, truth.iloc[:0].assign(looks_like_code=[]), ledger)
    g = next(r for r in rows if r["suite"] == "gaps" and r["code"] == "ALL" and r["truth_source"] == "all")
    assert (g["planted"], g["true_positives"]) == (2, 1)


def test_holdout_decoys_have_their_own_suite_and_join_no_main_count():
    findings, truth, decoys, ledger = _frames()
    decoys = decoys.assign(decoy_id=["L3_x-001", "H_new_kind-001"], holdout=[False, True])
    rows = scoring.score_all(findings, truth, decoys, ledger)
    by = {(r["suite"], r["segment"]): r for r in rows}
    assert by[("decoys", "ALL")]["planted"] == 1 and by[("decoys", "ALL")]["found"] == 1      # X is a holdout row in the frames: not counted here
    assert (by[("holdout", "H_new_kind")]["planted"], by[("holdout", "H_new_kind")]["found"]) == (1, 0)  # Y ignored
    assert by[("noise", None)]["found"] == 1                                                  # a finding on a holdout line-month is not noise either
